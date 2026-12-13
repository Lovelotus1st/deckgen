#!/usr/bin/env python3
"""One command -> narrated MP4.
  python pipeline.py deck.json [-o final.mp4] [-t template] [-p palette] [--dry-run] [--scale 1|2]
Needs: ffmpeg + ffprobe on PATH, `pip install playwright` + `playwright install chromium`.
ElevenLabs key: env ELEVENLABS_API_KEY, the UI field, or a prompt. It is never written to disk."""
import argparse, asyncio, getpass, hashlib, json, os, pathlib, random, shutil, subprocess, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
import build as B

DEFAULT_VOICE, DEFAULT_MODEL = 'JBFqnCBsd6RMkjVDRZzb', 'eleven_multilingual_v2'   # values from ElevenLabs' docs example
GEMINI_DEFAULT_VOICE, GEMINI_DEFAULT_MODEL = 'Kore', 'gemini-3.8-flash-tts'
EDGE_DEFAULT_VOICE = B.edge_voices()[0][1]
SUPPORTED_TTS_PROVIDERS = ('edge', 'elevenlabs', 'gemini')
MAX_PARALLEL_TTS = 3
TTS_MAX_ATTEMPTS = 3
EDGE_TTS_MAX_ATTEMPTS = TTS_MAX_ATTEMPTS  # kept as a compatibility alias

def validate_tts_provider(provider):
    provider = (provider or 'edge').strip().lower()
    if provider not in SUPPORTED_TTS_PROVIDERS:
        raise RuntimeError('Unsupported TTS provider %r. Choose edge, elevenlabs, or gemini.' % provider)
    return provider

def load_env_file(path=None):
    env_path = pathlib.Path(path) if path else B.ROOT / '.env'
    values = {}
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding='utf-8').splitlines():
        line = raw_line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        values[key.strip()] = value
    return values

def gemini_api_key():
    return os.environ.get('GEMINI_API_KEY') or load_env_file().get('GEMINI_API_KEY')

def gemini_style_prompt(style_id):
    for label, style_value, prompt in B.gemini_styles():
        if style_value == style_id:
            return prompt
    return ''

def tts_cache_hash(provider, voice, model, text, voice_settings, dry_run, style=None):
    return hashlib.sha1(json.dumps([
        provider, voice, model if provider in ('elevenlabs', 'gemini') else '', text, voice_settings, dry_run, style or ''
    ]).encode()).hexdigest()

def prepare_tts_text(text):
    text = text.strip()
    if text and text[-1] not in '.!?:': text += '.'
    return text

def format_srt_timestamp(milliseconds):
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1_000)
    return '%02d:%02d:%02d,%03d' % (hours, minutes, seconds, millis)

def build_srt(subtitles):
    cues = []; cursor = 0
    for text, duration in subtitles:
        text = ' '.join(text.split())
        if not text: continue
        end = cursor + max(0, int(round(duration * 1000)))
        cues.append('%d\n%s --> %s\n%s' % (
            len(cues) + 1, format_srt_timestamp(cursor), format_srt_timestamp(end), text))
        cursor = end
    return '\n\n'.join(cues) + ('\n' if cues else '')

def _tool(name):
    p = shutil.which(name)
    if not p: raise RuntimeError('%s not found on PATH. Install FFmpeg (Windows: winget install Gyan.FFmpeg) and reopen the terminal.' % name)
    return p

def _run(cmd):
    options = {'capture_output': True, 'text': True}
    if os.name == 'nt':
        options['creationflags'] = subprocess.CREATE_NO_WINDOW
    r = subprocess.run(cmd, **options)
    if r.returncode: raise RuntimeError('Command failed: %s\n%s' % (cmd[0], (r.stderr or '')[-1200:]))
    return r.stdout

def tts(text, key, voice, model, path, vs=None, lang=None):
    body = {'text': text, 'model_id': model}
    if vs: body['voice_settings'] = vs
    if lang: body['language_code'] = lang
    req = urllib.request.Request('https://api.elevenlabs.io/v1/text-to-speech/%s?output_format=mp3_44100_128' % voice,
        data=json.dumps(body).encode(), headers={'xi-api-key': key, 'Content-Type': 'application/json', 'Accept': 'audio/mpeg'})
    try:
        with urllib.request.urlopen(req, timeout=180) as r: path.write_bytes(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError('ElevenLabs error %s: %s' % (e.code, e.read().decode('utf8', 'ignore')[:400]))

def edge_tts(text, voice, path, log=print):
    return EdgeTTSProvider().synthesize(text, None, voice, '', path, log=log)


def _edge_tts_once(text, voice, path):
    try:
        import edge_tts
    except ImportError:
        raise RuntimeError('Edge TTS missing. Run: pip install edge-tts')
    async def synthesize():
        communicate = edge_tts.Communicate(text=text, voice=voice)
        await communicate.save(str(path))
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(synthesize())
    else:
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(asyncio.run, synthesize()).result()

def gemini_tts(text, key, voice, model, path, style=None):
    import base64
    url = 'https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent' % model
    style_prompt = gemini_style_prompt(style)
    spoken_text = style_prompt + (' ' + text if style_prompt else text)
    body = {
        'contents': [{'parts': [{'text': spoken_text}]}],
        'generationConfig': {
            'responseModalities': ['AUDIO'],
            'speechConfig': {
                'voiceConfig': {
                    'prebuiltVoiceConfig': {'voiceName': voice}
                }
            },
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={'x-goog-api-key': key, 'Content-Type': 'application/json'},
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as response:
            result = json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        detail = e.read().decode('utf-8', 'ignore')[:400]
        raise RuntimeError('Gemini TTS synthesis failed: HTTP %s: %s' % (e.code, detail))
    except urllib.error.URLError as e:
        raise RuntimeError('Gemini TTS synthesis failed: %s' % str(e.reason))
    try:
        inline = result['candidates'][0]['content']['parts'][0]['inlineData']
        audio = base64.b64decode(inline['data'])
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise RuntimeError('Gemini returned no usable audio data: %s' % str(e))
    if not audio:
        raise RuntimeError('Gemini returned no usable audio data')

    source_path = path.with_suffix('.wav')
    source_path.write_bytes(audio)
    try:
        _run([
            _tool('ffmpeg'), '-y', '-loglevel', 'error',
            '-i', str(source_path),
            '-c:a', 'libmp3lame', str(path),
        ])
    finally:
        source_path.unlink(missing_ok=True)

class TTSProvider:
    """Common provider contract for synthesis, voice discovery and cache identity."""
    name = None

    def synthesize(self, text, key, voice, model, path, voice_settings=None, language=None, style=None, log=print):
        for attempt in range(TTS_MAX_ATTEMPTS):
            try:
                return self._synthesize_once(text, key, voice, model, pathlib.Path(path), voice_settings, language, style, log)
            except Exception as e:
                retryable = self._is_retryable(e)
                if not retryable or attempt == TTS_MAX_ATTEMPTS - 1:
                    raise self._format_error(e, retried=retryable) from e
                delay = 2 ** (attempt + 1) + random.random()
                log('%s temporary error; retrying in %.1f seconds (%d/%d): %s' % (
                    self.name, delay, attempt + 1, TTS_MAX_ATTEMPTS, str(e)))
                time.sleep(delay)

    def _synthesize_once(self, text, key, voice, model, path, voice_settings, language, style, log):
        raise NotImplementedError

    def _is_retryable(self, error):
        code = getattr(error, 'code', None)
        if code in (408, 425, 429) or (isinstance(code, int) and 500 <= code <= 599):
            return True
        message = str(error).lower()
        if any(' %d:' % status in message for status in (408, 425, 429, 500, 502, 503, 504)):
            return True
        return any(term in message for term in (
            'close code 1006', 'service closed the connection', 'connection closed',
            'connection reset', 'connection refused', 'server disconnected',
            'rate limit', 'too many requests', 'http 408', 'http 425', 'http 429',
            'http 500', 'http 502', 'http 503', 'http 504', 'timed out', 'timeout',
        ))

    def _format_error(self, error, retried=False):
        return error

    def list_voices(self, key=None):
        raise NotImplementedError

    def cache_key(self, voice, model, text, voice_settings=None, dry_run=False, style=None):
        return tts_cache_hash(self.name, voice, model, text, voice_settings, dry_run, style)


class EdgeTTSProvider(TTSProvider):
    name = 'edge'

    def _synthesize_once(self, text, key, voice, model, path, voice_settings, language, style, log):
        _edge_tts_once(text, voice, path)

    def _format_error(self, error, retried=False):
        if str(error).startswith('Edge TTS missing.'):
            return error
        suffix = ' after %d attempts' % TTS_MAX_ATTEMPTS if retried else ''
        return RuntimeError('Edge TTS synthesis failed%s: %s' % (suffix, str(error)))

    def list_voices(self, key=None):
        return B.edge_voices()


class ElevenLabsTTSProvider(TTSProvider):
    name = 'elevenlabs'

    def _synthesize_once(self, text, key, voice, model, path, voice_settings, language, style, log):
        tts(text, key, voice, model, path, voice_settings, language)

    def list_voices(self, key=None):
        if not key:
            raise RuntimeError('ElevenLabs API key is required to list voices.')
        req = urllib.request.Request('https://api.elevenlabs.io/v1/voices', headers={'xi-api-key': key})
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                payload = json.loads(response.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            raise RuntimeError('ElevenLabs error %s: %s' % (e.code, e.read().decode('utf8', 'ignore')[:400]))
        return [(str(v.get('name', v.get('voice_id', ''))), str(v.get('voice_id', '')))
                for v in payload.get('voices', []) if v.get('voice_id')]


class GeminiTTSProvider(TTSProvider):
    name = 'gemini'

    def _synthesize_once(self, text, key, voice, model, path, voice_settings, language, style, log):
        gemini_tts(text, key, voice, model, path, style)

    def list_voices(self, key=None):
        return B.gemini_voices()


class MockTTSProvider(TTSProvider):
    """Deterministic provider for tests; it never makes a network request."""
    name = 'mock'

    def __init__(self, voices=None, audio=b'mock audio', failures=()):
        self.voices = list(voices or [('Mock voice', 'mock-voice')])
        self.audio = audio
        self.failures = list(failures)
        self.calls = 0

    def _synthesize_once(self, text, key, voice, model, path, voice_settings, language, style, log):
        self.calls += 1
        if self.failures:
            failure = self.failures.pop(0)
            if failure:
                raise failure
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.audio)

    def list_voices(self, key=None):
        return list(self.voices)


TTS_PROVIDER_TYPES = {
    'edge': EdgeTTSProvider,
    'elevenlabs': ElevenLabsTTSProvider,
    'gemini': GeminiTTSProvider,
}


def get_tts_provider(name):
    name = validate_tts_provider(name)
    return TTS_PROVIDER_TYPES[name]()


def _synthesize_audio(provider, text, key, voice, model, path, voice_settings, language, log, gemini_style=None):
    provider_impl = get_tts_provider(provider) if isinstance(provider, str) else provider
    provider_impl.synthesize(
        text, key, voice, model, path, voice_settings, language, gemini_style, log)

def run(json_path, out=None, template='default', palette=None, colors=None, api_key=None, voice=None, model=None,
        dry_run=False, scale=1, motion=None, log=print, tts_provider='edge', gemini_style=None, format='16:9'):
    tts_provider = validate_tts_provider(tts_provider)
    # Fail on deck errors before locating tools, starting Chromium or synthesizing audio.
    B.load_deck(json_path)
    ffmpeg, ffprobe = _tool('ffmpeg'), _tool('ffprobe')
    try: from playwright.sync_api import sync_playwright
    except ImportError: raise RuntimeError('Playwright missing. Run:  pip install playwright   then   playwright install chromium')
    deck = B.load_deck(json_path); S = deck.get('settings', {}); nar = S.get('narration', {}); vid = S.get('video', {})
    selected_format = B.normalize_format(format, deck)
    stage_width, stage_height = B.FORMATS[selected_format]
    if tts_provider == 'elevenlabs':
        voice = voice or nar.get('voice_id') or os.environ.get('ELEVENLABS_VOICE_ID') or DEFAULT_VOICE
        model = model or nar.get('model_id') or DEFAULT_MODEL
        key = api_key or os.environ.get('ELEVENLABS_API_KEY')
        if not key and not dry_run:
            if sys.stdin and sys.stdin.isatty(): key = getpass.getpass('ElevenLabs API key (kept in memory only): ')
            if not key: raise RuntimeError('No ElevenLabs API key. Paste it in the UI, set ELEVENLABS_API_KEY, or use --dry-run.')
    elif tts_provider == 'gemini':
        voice = voice or nar.get('gemini_voice') or GEMINI_DEFAULT_VOICE
        model = model or nar.get('gemini_model') or GEMINI_DEFAULT_MODEL
        gemini_style = gemini_style or nar.get('gemini_style') or 'natural'
        key = api_key or gemini_api_key()
        if not key and not dry_run:
            if sys.stdin and sys.stdin.isatty(): key = getpass.getpass('Gemini API key (kept in memory only): ')
            if not key: raise RuntimeError('No Gemini API key. Paste it in the UI, set GEMINI_API_KEY, or add it to .env. Use --dry-run to skip TTS.')
    else:
        voice = voice or nar.get('edge_voice_id') or os.environ.get('EDGE_TTS_VOICE') or EDGE_DEFAULT_VOICE
        model = model or ''
        key = api_key or None
    tts_engine = get_tts_provider(tts_provider)
    fps, pad, hold = int(vid.get('fps', 30)), float(vid.get('pad', 0.5)), float(vid.get('hold', 1.5))
    motion = motion or vid.get('motion', 'reveal')
    if motion not in ('reveal', 'full', 'off'): raise RuntimeError('motion must be reveal, full or off')
    jp = pathlib.Path(json_path); out = pathlib.Path(out) if out else B.default_output_path(jp, '.mp4')
    out.parent.mkdir(parents=True, exist_ok=True)
    wd = B.OUTPUT_DIR / (jp.stem + '_build'); [(wd / d).mkdir(parents=True, exist_ok=True) for d in ('audio', 'frames', 'clips')]
    log('Building deck HTML…'); html = B.build(jp, wd / 'deck.html', template, palette, colors, selected_format)
    mf_path = wd / 'audio' / 'manifest.json'; mf = json.loads(mf_path.read_text()) if mf_path.is_file() else {}
    with sync_playwright() as pw:
        try: br = pw.chromium.launch()
        except Exception as e: raise RuntimeError('Could not start Chromium (%s). Run:  playwright install chromium' % str(e).splitlines()[0])
        page = br.new_page(viewport={'width': stage_width, 'height': stage_height}, device_scale_factor=scale)
        page.goto(html.resolve().as_uri()); page.wait_for_function('window.deck'); page.evaluate('deck.setInstant(%s)' % ('true' if motion == 'off' else 'false'))
        plan = page.evaluate('deck.plan()')
        for w in page.evaluate('deck.warnings'): log('⚠ ' + w)
        voiced = sum(1 for p in plan if p['voice'].strip())
        log('Plan: %d states, %d with narration%s' % (len(plan), voiced, ' (dry run: silent placeholder audio)' if dry_run else ''))
        if not voiced: log('⚠ No "voice" text found: add a "timeline" to the JSON for narration.')
        audio_jobs = {}
        if not dry_run:
            for n, p in enumerate(plan, 1):
                text = prepare_tts_text(p['voice'].strip())
                if not text: continue
                name = '%02d_%02d' % (p['slideIndex'] + 1, p['step'] + 1)
                audio = wd / 'audio' / (name + '.mp3')
                h = tts_engine.cache_key(voice, model, text, nar.get('voice_settings'), dry_run, gemini_style)
                if mf.get(name, {}).get('hash') != h or not audio.is_file():
                    audio_jobs[name] = (n, text, audio)
        pending_audio = {}
        audio_job_iter = iter(audio_jobs.items())
        clips = []; subtitles = []; gt = 0.0
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL_TTS) as audio_pool:
            def fill_audio_queue():
                while len(pending_audio) < MAX_PARALLEL_TTS:
                    try: name, (n, text, audio) = next(audio_job_iter)
                    except StopIteration: return
                    log('[%d/%d] %s narrating…' % (n, len(plan), name))
                    pending_audio[name] = audio_pool.submit(
                        _synthesize_audio, tts_engine, text, key, voice, model, audio,
                        nar.get('voice_settings'), nar.get('language_code'), log, gemini_style)
            fill_audio_queue()
            for n, p in enumerate(plan, 1):
                name = '%02d_%02d' % (p['slideIndex'] + 1, p['step'] + 1); narration = p['voice'].strip(); text = prepare_tts_text(narration); audio = None; dur = float(p['hold'] or hold)
                if text:
                    audio = wd / 'audio' / (name + '.mp3')
                    h = tts_engine.cache_key(voice, model, text, nar.get('voice_settings'), dry_run, gemini_style)
                    if mf.get(name, {}).get('hash') == h and audio.is_file(): log('[%d/%d] %s audio cached' % (n, len(plan), name))
                    else:
                        if dry_run:
                            estimate = max(1.0, len(text.split()) / 2.5); _run([ffmpeg, '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=mono', '-t', '%.2f' % estimate, '-c:a', 'libmp3lame', str(audio)])
                        else:
                            pending_audio.pop(name).result()
                            fill_audio_queue()
                    d = float(_run([ffprobe, '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(audio)]).strip())
                    mf[name] = {'hash': h, 'duration': d}; mf_path.write_text(json.dumps(mf, indent=1))
                    subtitles.append((narration, d))
                    dur = max(d + pad, float(p['hold'] or 0))
                page.evaluate('([i,j])=>deck.showStep(i,j)', [p['slideIndex'], p['step']]); page.evaluate('document.fonts.ready')
                img = wd / 'frames' / (name + '.png'); seq = None
                size = '%d:%d' % (stage_width * scale, stage_height * scale)
                if motion == 'off': page.wait_for_timeout(60); page.screenshot(path=str(img))
                else:   # step the page's own CSS animations frame by frame (deterministic, no screen recording)
                    T = page.evaluate('deck.motion.begin()'); seek = 'a=>deck.motion.seek(a[0],a[1])'
                    nf = int((min(T, dur * 1000) if motion == 'reveal' else dur * 1000) / 1000 * fps + 0.999) + (1 if motion == 'reveal' else 0)
                    seq = wd / 'frames' / name; seq.mkdir(exist_ok=True)
                    for k in range(max(nf, 1)):
                        tt = k * 1000.0 / fps; page.evaluate(seek, [min(tt, T), gt + tt]); page.screenshot(path=str(seq / ('%04d.jpg' % (k + 1))), type='jpeg', quality=92)
                    gt += (max(nf, 1) - 1) * 1000.0 / fps if motion == 'reveal' else dur * 1000
                    page.evaluate(seek, [T, gt]); page.screenshot(path=str(img))   # final state of the step as PNG
                clip = wd / 'clips' / (name + '.mp4'); a = ['-i', str(audio)] if audio else ['-f', 'lavfi', '-t', '%.3f' % dur, '-i', 'anullsrc=r=44100:cl=stereo']
                vin = ['-framerate', str(fps), '-i', str(seq / '%04d.jpg')] if seq else ['-loop', '1', '-framerate', str(fps), '-i', str(img)]
                vf = ('tpad=stop_mode=clone:stop_duration=%.3f,' % dur if seq else '') + 'scale=%s:flags=lanczos,format=yuv420p' % size
                _run([ffmpeg, '-y', '-loglevel', 'error', *vin, *a, '-t', '%.3f' % dur, '-vf', vf, '-c:v', 'libx264', *([] if seq else ['-tune', 'stillimage']), '-crf', '18', '-r', str(fps),
                      '-af', 'apad,aresample=44100,aformat=channel_layouts=stereo', '-c:a', 'aac', '-b:a', '192k', str(clip)])
                if seq: shutil.rmtree(seq, ignore_errors=True)
                clips.append(clip); log('[%d/%d] %s  %.1fs' % (n, len(plan), name, dur))
        br.close()
    (wd / 'plan.json').write_text(json.dumps(plan, indent=1, ensure_ascii=False))
    lst = wd / 'clips.txt'; lst.write_text(''.join("file 'clips/%s'\n" % c.name for c in clips))
    log('Assembling MP4…'); _run([ffmpeg, '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', str(lst), '-c', 'copy', '-movflags', '+faststart', str(out)])
    out.with_suffix('.srt').write_text(build_srt(subtitles), encoding='utf-8')
    log('Done: %s' % out); return out

if __name__ == '__main__':
    a = argparse.ArgumentParser(); a.add_argument('json'); a.add_argument('-o'); a.add_argument('-t', default='default'); a.add_argument('-p')
    a.add_argument('-c', nargs='*', default=[]); a.add_argument('--voice'); a.add_argument('--model');     a.add_argument('--tts', choices=['edge', 'elevenlabs', 'gemini'], default='edge', help='TTS provider (default: edge)')
    a.add_argument('--gemini-style', choices=[style_id for _, style_id, _ in B.gemini_styles()], default='natural', help='Gemini speaking style')
    a.add_argument('--scale', type=int, default=1, choices=[1, 2]); a.add_argument('--motion', choices=['reveal', 'full', 'off'], help='reveal=animate each reveal (default), full=animate the whole step, off=stills')
    a.add_argument('--format', choices=['16:9', '9:16', '16x9', '9x16'], default='16:9', help='slide aspect ratio (default: 16:9)')
    a.add_argument('--dry-run', action='store_true', help='silent placeholder audio, no ElevenLabs credits used'); x = a.parse_args(); B.check_install()
    try: run(x.json, x.o, x.t, x.p, dict(c.split('=', 1) for c in x.c), None, x.voice, x.model, x.dry_run, x.scale, x.motion, tts_provider=x.tts, gemini_style=x.gemini_style, format=x.format)
    except (RuntimeError, ValueError) as e: a.error(str(e))
