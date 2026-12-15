#!/usr/bin/env python3
"""One command -> narrated MP4.
  python pipeline.py deck.json [-o final.mp4] [-t template] [-p palette] [--dry-run] [--scale 1|2]
Needs: ffmpeg + ffprobe on PATH, `pip install playwright` + `playwright install chromium`.
ElevenLabs key: env ELEVENLABS_API_KEY, the UI field, or a prompt. It is never written to disk."""
import argparse, asyncio, getpass, hashlib, json, math, os, pathlib, queue, random, re, shutil, subprocess, sys, tempfile, threading, time, unicodedata, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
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

KEYRING_SERVICE = 'Deck Generator'


def load_keyring_api_key(provider):
    try:
        import keyring
    except ImportError:
        return ''
    try:
        return keyring.get_password(KEYRING_SERVICE, provider) or ''
    except Exception:
        return ''


def store_keyring_api_key(provider, api_key):
    if not api_key:
        raise RuntimeError('Enter an API key before saving it to the OS keyring.')
    try:
        import keyring
    except ImportError as error:
        raise RuntimeError('Optional keyring support is not installed. Run: pip install keyring') from error
    try:
        keyring.set_password(KEYRING_SERVICE, provider, api_key)
    except Exception as error:
        raise RuntimeError('Could not store the API key in the OS keyring: %s' % type(error).__name__) from error


def gemini_api_key():
    return (os.environ.get('GEMINI_API_KEY') or load_env_file().get('GEMINI_API_KEY') or
            load_keyring_api_key('gemini'))

def gemini_style_prompt(style_id):
    for label, style_value, prompt in B.gemini_styles():
        if style_value == style_id:
            return prompt
    return ''

def tts_cache_hash(provider, voice, model, text, voice_settings, dry_run, style=None, language=None):
    values = [
        provider, voice, model if provider in ('elevenlabs', 'gemini') else '', text, voice_settings, dry_run, style or ''
    ]
    if provider == 'gemini':
        values.append('interactions-api-v1')
    # Keep hashes for existing no-language jobs stable; only distinguish when the
    # selected synthesis engine actually receives a language parameter.
    if provider == 'elevenlabs' and language:
        values.append(language)
    return hashlib.sha1(json.dumps(values).encode()).hexdigest()

def prepare_tts_text(text):
    text = text.strip()
    if text and text[-1] not in '.!?:': text += '.'
    return text


def _pronunciation_word_char(char):
    return char == '_' or char.isalnum() or unicodedata.category(char).startswith('M')


def apply_pronunciations(text, dictionary):
    """Apply exact-case, Unicode whole-word replacements to TTS text only."""
    if not text or not dictionary:
        return text
    terms = sorted(dictionary, key=len, reverse=True)
    pattern = re.compile('|'.join(re.escape(term) for term in terms))
    def replace(match):
        start, end = match.span()
        if start and _pronunciation_word_char(text[start - 1]):
            return match.group(0)
        if end < len(text) and _pronunciation_word_char(text[end]):
            return match.group(0)
        return dictionary[match.group(0)]
    return pattern.sub(replace, text)


def resolve_tts_overrides(deck, step, default_voice, default_language=None):
    slide = deck['slides'][step['slideIndex']]
    voice = step.get('voice_id') or slide.get('voice_id') or default_voice
    language = step.get('language_code') or slide.get('language_code') or default_language
    return voice, language

def format_srt_timestamp(milliseconds):
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1_000)
    return '%02d:%02d:%02d,%03d' % (hours, minutes, seconds, millis)

def build_srt(subtitles):
    cues = []; cursor = 0
    for text, duration in subtitles:
        text = ' '.join(text.split())
        end = cursor + max(0, int(round(duration * 1000)))
        if text:
            cues.append('%d\n%s --> %s\n%s' % (
                len(cues) + 1, format_srt_timestamp(cursor), format_srt_timestamp(end), text))
        cursor = end
    return '\n\n'.join(cues) + ('\n' if cues else '')


def build_chapter_outputs(deck, steps):
    """Return YouTube timestamps and FFmetadata chapters from planned step durations."""
    timestamps, chapters = [], []
    cursor_ms = 0
    for item in steps:
        step = item['step']
        slide_index = step['slideIndex']
        title = deck['slides'][slide_index].get('title') or deck['slides'][slide_index].get('id', 'Slide')
        if not chapters or chapters[-1]['slide_index'] != slide_index:
            start = cursor_ms
            total_seconds = start // 1000
            hours, remainder = divmod(total_seconds, 3600)
            minutes, seconds = divmod(remainder, 60)
            stamp = '%d:%02d:%02d' % (hours, minutes, seconds) if hours else '%d:%02d' % (minutes, seconds)
            timestamps.append('%s %s' % (stamp, ' '.join(title.split())))
            chapters.append({'slide_index': slide_index, 'start': start, 'title': title})
        cursor_ms += max(0, int(round(item['duration'] * 1000)))
    for index, chapter in enumerate(chapters):
        chapter['end'] = chapters[index + 1]['start'] if index + 1 < len(chapters) else cursor_ms
    metadata = [';FFMETADATA1']
    for chapter in chapters:
        if chapter['end'] <= chapter['start']:
            continue
        safe_title = str(chapter['title']).replace('\\', '\\\\').replace('=', '\\=').replace(';', '\\;').replace('#', '\\#').replace('\n', '\\n')
        metadata.extend(['[CHAPTER]', 'TIMEBASE=1/1000', 'START=%d' % chapter['start'],
                         'END=%d' % chapter['end'], 'title=%s' % safe_title])
    return '\n'.join(timestamps) + ('\n' if timestamps else ''), '\n'.join(metadata) + '\n'


def ffmpeg_subtitle_filter(path, font=None):
    value = str(pathlib.Path(path).resolve()).replace('\\', '/')
    value = value.replace(':', r'\:').replace("'", r"\'").replace(',', r'\,')
    result = "subtitles='%s'" % value
    if font:
        safe_font = re.sub(r'[^A-Za-z0-9 _-]', '', str(font))
        result += ":force_style='FontName=%s'" % safe_font
    return result


def build_assembly_command(ffmpeg, clip_list, chapter_path, output_path, music=None,
                           music_volume=0.25, subtitles=None, subtitle_font=None):
    command = [ffmpeg, '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', str(clip_list)]
    if music:
        command.extend(['-stream_loop', '-1', '-i', str(music)])
    chapter_index = 1 + (1 if music else 0)
    command.extend(['-i', str(chapter_path)])
    if music:
        graph = ('[1:a]volume=%.4f[bg];[bg][0:a]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=250[duck];'
                 '[0:a][duck]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[mix]') % music_volume
        command.extend(['-filter_complex', graph, '-map', '0:v:0', '-map', '[mix]'])
    else:
        command.extend(['-map', '0'])
    if subtitles:
        command.extend(['-vf', ffmpeg_subtitle_filter(subtitles, subtitle_font)])
    command.extend(['-map_metadata', str(chapter_index), '-map_chapters', str(chapter_index)])
    command.extend(['-c:v', 'libx264' if subtitles else 'copy'])
    if subtitles:
        command.extend(['-crf', '18', '-preset', 'medium'])
    if music:
        command.extend(['-c:a', 'aac', '-b:a', '192k'])
    else:
        command.extend(['-c:a', 'copy'])
    command.extend(['-movflags', '+faststart', str(output_path)])
    return command

def _tool(name):
    p = shutil.which(name)
    if not p:
        install_hint = ' (Windows: winget install Gyan.FFmpeg; macOS: brew install ffmpeg; Debian/Ubuntu: sudo apt install ffmpeg)' if name in ('ffmpeg', 'ffprobe') else ''
        raise RuntimeError('%s not found on PATH.%s' % (name, install_hint))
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

def gemini_request_body(text, voice, model, style=None):
    annotation = {'type': 'speech_metadata'}
    style_text = gemini_style_prompt(style)
    if style_text:
        annotation['style'] = style_text
    return {
        'model': model,
        'input': [{'type': 'user_input', 'content': [{'type': 'text', 'text': text,
                                                       'annotations': [annotation]}]}],
        'response_format': {'type': 'audio'},
        'generation_config': {'speech_config': [{'voice': voice}]},
    }


def extract_gemini_audio(result):
    """Extract audio bytes from Gemini Interactions SDK-style or REST responses."""
    import base64
    try:
        encoded = result.get('output_audio', {}).get('data')
        if not encoded:
            for step in reversed(result.get('steps', [])):
                if step.get('type') != 'model_output':
                    continue
                audio_parts = [part.get('data') for part in step.get('content', [])
                               if part.get('type') == 'audio' and part.get('data')]
                if audio_parts:
                    encoded = audio_parts[-1]
                    break
        audio = base64.b64decode(encoded) if encoded else b''
    except (AttributeError, TypeError, ValueError) as error:
        raise RuntimeError('Gemini returned no usable audio data: %s' % error) from error
    if not audio:
        raise RuntimeError('Gemini returned no usable audio data')
    return audio


def gemini_tts(text, key, voice, model, path, style=None):
    url = 'https://generativelanguage.googleapis.com/v1beta/interactions'
    body = gemini_request_body(text, voice, model, style)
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
    audio = extract_gemini_audio(result)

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

    def cache_key(self, voice, model, text, voice_settings=None, dry_run=False, style=None, language=None):
        return tts_cache_hash(self.name, voice, model, text, voice_settings, dry_run, style, language)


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


def _atomic_json(path, data):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                         prefix=path.name + '.', suffix='.tmp', delete=False) as f:
            temp_path = pathlib.Path(f.name)
            json.dump(data, f, indent=1, ensure_ascii=False)
        os.replace(temp_path, path)
    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink()


def _read_manifest(path):
    try:
        value = json.loads(pathlib.Path(path).read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def cached_audio_for_step(work_dir, name, expected_hash):
    audio_dir = pathlib.Path(work_dir) / 'audio'
    entry = _read_manifest(audio_dir / 'manifest.json').get(name, {})
    audio = audio_dir / (name + '.mp3')
    if isinstance(entry, dict) and entry.get('hash') == expected_hash and audio.is_file():
        return audio
    return None


def _signature_hash(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), default=str)
    return hashlib.sha256(data.encode('utf-8')).hexdigest()


def frame_cache_hash(environment_hash, slide, step, show_history, duration,
                     motion, fps, scale, stage, animation_ms, frame_count, global_start, global_end):
    visual_step = {key: step.get(key) for key in ('slideIndex', 'step', 'show', 'hold')}
    return _signature_hash({
        'environment': environment_hash, 'slide': slide, 'step': visual_step, 'show_history': show_history,
        'duration': duration, 'motion': motion, 'fps': fps, 'scale': scale,
        'stage': stage, 'animation_ms': animation_ms, 'frame_count': frame_count,
        'global_start': global_start, 'global_end': global_end,
    })


def clip_cache_hash(frame_hash, audio_hash, duration, fps, size, transition=None):
    values = {
        'frame': frame_hash, 'audio': audio_hash, 'duration': duration,
        'fps': fps, 'size': size, 'codec': 'libx264-aac',
    }
    if transition and any(transition):
        values['transition'] = transition
    return _signature_hash(values)


def _render_environment_hash(template, deck, palette, colors, selected_format):
    _, resolved_colors = B.resolve_colors(template, palette, deck, colors)
    css_paths = [B.ROOT / 'templates' / 'default.css']
    if template != 'default':
        css_paths.append(B.ROOT / 'templates' / ('%s.css' % template))
    assets = [(path.name, path.read_bytes().decode('utf-8')) for path in css_paths]
    assets.append(('engine.js', (B.ROOT / 'core' / 'engine.js').read_bytes().decode('utf-8')))
    autoplay = deck.get('settings', {}).get('autoplay')
    return _signature_hash({'assets': assets, 'colors': resolved_colors, 'format': selected_format,
                            'autoplay': autoplay, 'font_family': deck.get('settings', {}).get('font_family')})


class RenderManifest:
    """Thread-safe, atomically persisted per-step frame and clip checkpoints."""
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.entries = _read_manifest(self.path)
        self.lock = threading.Lock()

    def get(self, name):
        with self.lock:
            entry = self.entries.get(name, {})
            return dict(entry) if isinstance(entry, dict) else {}

    def update(self, name, **values):
        with self.lock:
            entry = self.entries.setdefault(name, {})
            if not isinstance(entry, dict):
                entry = self.entries[name] = {}
            entry.update(values)
            _atomic_json(self.path, self.entries)


def _step_name(step):
    return '%02d_%02d' % (step['slideIndex'] + 1, step['step'] + 1)


def _audio_duration(ffprobe, audio):
    duration = float(_run([ffprobe, '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(audio)]).strip())
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError('Audio has an invalid duration: %s' % audio)
    return duration


def _create_silent_audio(ffmpeg, path, seconds):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _run([ffmpeg, '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=mono',
          '-t', '%.2f' % seconds, '-c:a', 'libmp3lame', str(path)])


def _frame_outputs_valid(wd, name, motion, frame_count, manifest_entry, frame_hash):
    if manifest_entry.get('frame_hash') != frame_hash:
        return False
    if not (pathlib.Path(wd) / 'frames' / (name + '.png')).is_file():
        return False
    if motion == 'off':
        return True
    sequence = pathlib.Path(wd) / 'frames' / name
    return sequence.is_dir() and all((sequence / ('%04d.jpg' % i)).is_file() for i in range(1, frame_count + 1))


def _capture_frame(page, task, fps, motion):
    name, step = task['name'], task['step']
    page.evaluate('([i,j])=>deck.showStep(i,j)', [step['slideIndex'], step['step']])
    page.evaluate('document.fonts.ready')
    image_path = pathlib.Path(task['image'])
    if motion == 'off':
        page.wait_for_timeout(60)
        page.screenshot(path=str(image_path))
        return
    sequence = pathlib.Path(task['sequence'])
    if sequence.exists():
        shutil.rmtree(sequence, ignore_errors=True)
    sequence.mkdir(parents=True, exist_ok=True)
    animation_ms = page.evaluate('deck.motion.begin()')
    seek = 'a=>deck.motion.seek(a[0],a[1])'
    frame_count = max(task['frame_count'], 1)
    for frame in range(frame_count):
        elapsed = frame * 1000.0 / fps
        page.evaluate(seek, [min(elapsed, animation_ms), task['global_start'] + elapsed])
        page.screenshot(path=str(sequence / ('%04d.jpg' % (frame + 1))), type='jpeg', quality=92)
    page.evaluate(seek, [animation_ms, task['global_end']])
    page.screenshot(path=str(image_path))


def _capture_frame_workers(tasks, html, stage_width, stage_height, scale, fps, motion, jobs, manifest, log):
    if not tasks:
        return
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError('Playwright missing. Run:  pip install playwright   then   playwright install chromium')
    work = queue.Queue()
    for task in tasks:
        work.put(task)
    for _ in range(min(jobs, len(tasks))):
        work.put(None)
    failures = []
    failures_lock = threading.Lock()

    def worker():
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch()
            except Exception as e:
                raise RuntimeError('Could not start Chromium (%s). Run:  playwright install chromium' % str(e).splitlines()[0])
            try:
                page = browser.new_page(viewport={'width': stage_width, 'height': stage_height}, device_scale_factor=scale)
                page.goto(pathlib.Path(html).resolve().as_uri())
                page.wait_for_function('window.deck')
                page.evaluate('deck.setInstant(%s)' % ('true' if motion == 'off' else 'false'))
                while True:
                    task = work.get()
                    if task is None:
                        break
                    try:
                        _capture_frame(page, task, fps, motion)
                        manifest.update(task['name'], frame_hash=task['frame_hash'], frame_count=task['frame_count'])
                        log('[%d/%d] %s frame cached' % (task['number'], task['total'], task['name']))
                    except Exception as e:
                        with failures_lock:
                            failures.append((task['name'], e))
            finally:
                browser.close()

    with ThreadPoolExecutor(max_workers=min(jobs, len(tasks))) as pool:
        futures = [pool.submit(worker) for _ in range(min(jobs, len(tasks)))]
        for future in as_completed(futures):
            future.result()
    if failures:
        name, error = failures[0]
        raise RuntimeError('Frame capture failed for %s: %s' % (name, error)) from error


def _encode_clip(ffmpeg, task, fps, duration, stage_width, stage_height, scale):
    clip = pathlib.Path(task['clip'])
    temp_clip = clip.with_name(clip.stem + '.tmp' + clip.suffix)
    image = pathlib.Path(task['image'])
    sequence = pathlib.Path(task['sequence'])
    audio = task.get('audio')
    if audio:
        audio_input = ['-i', str(audio)]
    else:
        audio_input = ['-f', 'lavfi', '-t', '%.3f' % duration, '-i', 'anullsrc=r=44100:cl=stereo']
    if task['motion'] == 'off':
        video_input = ['-loop', '1', '-framerate', str(fps), '-i', str(image)]
    else:
        video_input = ['-framerate', str(fps), '-i', str(sequence / '%04d.jpg')]
    size = '%d:%d' % (stage_width * scale, stage_height * scale)
    vf = ('tpad=stop_mode=clone:stop_duration=%.3f,' % duration if task['motion'] != 'off' else '') + 'scale=%s:flags=lanczos,format=yuv420p' % size
    fade = task.get('fade_duration', 0)
    if fade:
        if task.get('fade_in'):
            vf += ',fade=t=in:st=0:d=%.3f:color=black' % fade
        if task.get('fade_out'):
            vf += ',fade=t=out:st=%.3f:d=%.3f:color=black' % (max(0, duration - fade), fade)
    try:
        _run([ffmpeg, '-y', '-loglevel', 'error', *video_input, *audio_input, '-t', '%.3f' % duration,
              '-vf', vf, '-c:v', 'libx264', *([] if task['motion'] != 'off' else ['-tune', 'stillimage']),
              '-crf', '18', '-r', str(fps), '-af', 'apad,aresample=44100,aformat=channel_layouts=stereo',
              '-c:a', 'aac', '-b:a', '192k', str(temp_clip)])
        os.replace(temp_clip, clip)
    finally:
        if temp_clip.exists():
            temp_clip.unlink()


def _encode_clip_workers(ffmpeg, tasks, fps, stage_width, stage_height, scale, jobs, manifest, log):
    errors = []
    if tasks:
        def encode_one(task):
            _encode_clip(ffmpeg, task, fps, task['duration'], stage_width, stage_height, scale)
            manifest.update(task['name'], clip_hash=task['clip_hash'])
            log('[%d/%d] %s  %.1fs' % (task['number'], task['total'], task['name'], task['duration']))
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = {pool.submit(encode_one, task): task for task in tasks}
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception as e:
                    errors.append((futures[future]['name'], e))
    if errors:
        name, error = errors[0]
        raise RuntimeError('Clip encoding failed for %s: %s' % (name, error)) from error

def run(json_path, out=None, template='default', palette=None, colors=None, api_key=None, voice=None, model=None,
        dry_run=False, scale=1, motion=None, log=print, tts_provider='edge', gemini_style=None, format='16:9', jobs=3,
        burn_subtitles=False, music=None, subtitle_font=None):
    tts_provider = validate_tts_provider(tts_provider)
    if isinstance(jobs, bool) or not isinstance(jobs, int) or not 1 <= jobs <= 32:
        raise RuntimeError('jobs must be a whole number from 1 to 32')
    # Fail on deck errors before locating tools, starting Chromium or synthesizing audio.
    deck = B.load_deck(json_path)
    ffmpeg, ffprobe = _tool('ffmpeg'), _tool('ffprobe')
    try: from playwright.sync_api import sync_playwright
    except ImportError: raise RuntimeError('Playwright missing. Run:  pip install playwright   then   playwright install chromium')
    settings = deck.get('settings', {})
    narration_settings = settings.get('narration', {})
    video_settings = settings.get('video', {})
    burn_subtitles = bool(burn_subtitles or video_settings.get('burn_subtitles', False))
    music = music or video_settings.get('music')
    music_volume = float(video_settings.get('music_volume', 0.25))
    subtitle_font = subtitle_font or video_settings.get('subtitle_font')
    selected_format = B.normalize_format(format, deck)
    stage_width, stage_height = B.FORMATS[selected_format]
    if tts_provider == 'elevenlabs':
        voice = voice or narration_settings.get('voice_id') or os.environ.get('ELEVENLABS_VOICE_ID') or DEFAULT_VOICE
        model = model or narration_settings.get('model_id') or DEFAULT_MODEL
        key = api_key or os.environ.get('ELEVENLABS_API_KEY') or load_keyring_api_key('elevenlabs')
        if not key and not dry_run:
            if sys.stdin and sys.stdin.isatty(): key = getpass.getpass('ElevenLabs API key (kept in memory only): ')
            if not key: raise RuntimeError('No ElevenLabs API key. Paste it in the UI, set ELEVENLABS_API_KEY, or use --dry-run.')
    elif tts_provider == 'gemini':
        voice = voice or narration_settings.get('gemini_voice') or GEMINI_DEFAULT_VOICE
        model = model or narration_settings.get('gemini_model') or GEMINI_DEFAULT_MODEL
        gemini_style = gemini_style or narration_settings.get('gemini_style') or 'natural'
        key = api_key or gemini_api_key()
        if not key and not dry_run:
            if sys.stdin and sys.stdin.isatty(): key = getpass.getpass('Gemini API key (kept in memory only): ')
            if not key: raise RuntimeError('No Gemini API key. Paste it in the UI, set GEMINI_API_KEY, or add it to .env. Use --dry-run to skip TTS.')
    else:
        voice = voice or narration_settings.get('edge_voice_id') or os.environ.get('EDGE_TTS_VOICE') or EDGE_DEFAULT_VOICE
        model = model or ''
        key = api_key or None
    tts_engine = get_tts_provider(tts_provider)
    fps, pad, hold = int(video_settings.get('fps', 30)), float(video_settings.get('pad', 0.5)), float(video_settings.get('hold', 1.5))
    motion = motion or video_settings.get('motion', 'reveal')
    if motion not in ('reveal', 'full', 'off'): raise RuntimeError('motion must be reveal, full or off')
    source_path = pathlib.Path(json_path)
    if music:
        music = pathlib.Path(music)
        if not music.is_absolute():
            music = source_path.resolve().parent / music
        if not music.is_file():
            raise RuntimeError('Background music file not found: %s' % music)
    out = pathlib.Path(out) if out else B.default_output_path(source_path, '.mp4')
    out.parent.mkdir(parents=True, exist_ok=True)
    work_dir = B.OUTPUT_DIR / (source_path.stem + '_build')
    for folder in ('audio', 'frames', 'clips'):
        (work_dir / folder).mkdir(parents=True, exist_ok=True)
    log('Building deck HTML?')
    html = B.build(source_path, work_dir / 'deck.html', template, palette, colors, selected_format)
    audio_manifest_path = work_dir / 'audio' / 'manifest.json'
    audio_manifest = _read_manifest(audio_manifest_path)
    pronunciation_map = B.pronunciations()
    render_manifest = RenderManifest(work_dir / 'render-manifest.json')
    environment_hash = _render_environment_hash(template, deck, palette, colors, selected_format)
    audio_jobs = {}
    audio_steps = {}
    subtitles = []
    secondary_subtitles = []

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as e:
            raise RuntimeError('Could not start Chromium (%s). Run:  playwright install chromium' % str(e).splitlines()[0])
        try:
            page = browser.new_page(viewport={'width': stage_width, 'height': stage_height}, device_scale_factor=scale)
            page.goto(html.resolve().as_uri())
            page.wait_for_function('window.deck')
            page.evaluate('deck.setInstant(%s)' % ('true' if motion == 'off' else 'false'))
            plan = page.evaluate('deck.plan()')
            for warning in page.evaluate('deck.warnings'):
                log('? ' + warning)
            voiced = sum(1 for item in plan if item['voice'].strip())
            log('Plan: %d states, %d with narration%s' % (
                len(plan), voiced, ' (dry run: silent placeholder audio)' if dry_run else ''))
            if not voiced:
                log('? No "voice" text found: add a "timeline" to the JSON for narration.')

            for number, step in enumerate(plan, 1):
                name = _step_name(step)
                narration = step['voice'].strip()
                text = prepare_tts_text(apply_pronunciations(narration, pronunciation_map))
                step_voice, step_language = resolve_tts_overrides(
                    deck, step, voice, narration_settings.get('language_code'))
                if not text:
                    audio_steps[name] = {'audio': None, 'hash': None, 'duration': None, 'narration': narration,
                                         'voice_id': step_voice, 'language_code': step_language}
                    continue
                audio = work_dir / 'audio' / (name + '.mp3')
                audio_hash = tts_engine.cache_key(
                    step_voice, model, text, narration_settings.get('voice_settings'), dry_run, gemini_style, step_language)
                cached = audio_manifest.get(name, {}).get('hash') == audio_hash and audio.is_file()
                if cached:
                    try:
                        duration = _audio_duration(ffprobe, audio)
                    except (RuntimeError, ValueError):
                        cached = False
                if cached:
                    audio_steps[name] = {'audio': audio, 'hash': audio_hash, 'duration': duration, 'narration': narration,
                                         'voice_id': step_voice, 'language_code': step_language}
                    log('[%d/%d] %s audio cached' % (number, len(plan), name))
                else:
                    job = {'number': number, 'text': text, 'audio': audio, 'hash': audio_hash, 'narration': narration,
                           'voice_id': step_voice, 'language_code': step_language}
                    if dry_run:
                        job['silent_seconds'] = max(1.0, len(text.split()) / 2.5)
                    audio_jobs[name] = job

            def synthesize_audio_job(job):
                if dry_run:
                    _create_silent_audio(ffmpeg, job['audio'], job['silent_seconds'])
                else:
                    _synthesize_audio(tts_engine, job['text'], key, job['voice_id'], model, job['audio'],
                                      narration_settings.get('voice_settings'), job['language_code'],
                                      log, gemini_style)

            audio_errors = []
            if audio_jobs:
                with ThreadPoolExecutor(max_workers=jobs) as pool:
                    futures = {}
                    for name, job in audio_jobs.items():
                        log('[%d/%d] %s narrating?' % (job['number'], len(plan), name))
                        futures[pool.submit(synthesize_audio_job, job)] = (name, job)
                    for future in as_completed(futures):
                        name, job = futures[future]
                        try:
                            future.result()
                            duration = _audio_duration(ffprobe, job['audio'])
                            audio_manifest[name] = {'hash': job['hash'], 'duration': duration}
                            _atomic_json(audio_manifest_path, audio_manifest)
                            audio_steps[name] = {'audio': job['audio'], 'hash': job['hash'], 'duration': duration,
                                                 'narration': job['narration'], 'voice_id': job['voice_id'],
                                                 'language_code': job['language_code']}
                            log('[%d/%d] %s audio ready' % (job['number'], len(plan), name))
                        except Exception as e:
                            audio_errors.append((name, e))
                if audio_errors:
                    name, error = audio_errors[0]
                    raise RuntimeError('Audio generation failed for %s: %s' % (name, error)) from error

            steps = []
            for step in plan:
                name = _step_name(step)
                info = audio_steps[name]
                duration = float(step['hold'] or hold)
                if info['audio']:
                    duration = max(info['duration'] + pad, float(step['hold'] or 0))
                    subtitles.append((info['narration'], info['duration']))
                else:
                    subtitles.append(('', duration))
                secondary_subtitles.append((step.get('subtitle') or '', info['duration'] or duration))
                steps.append({'name': name, 'step': step, 'audio': info['audio'], 'audio_hash': info['hash'],
                              'duration': duration, 'narration': info['narration']})

            # Measure animation offsets in plan order, matching the original renderer.
            frame_tasks = []
            global_time = 0.0
            show_by_slide = {}
            for number, item in enumerate(steps, 1):
                step = item['step']
                duration = item['duration']
                name = item['name']
                page.evaluate('([i,j])=>deck.showStep(i,j)', [step['slideIndex'], step['step']])
                page.evaluate('document.fonts.ready')
                animation_ms = 0.0
                if motion == 'off':
                    frame_count = 0
                    global_start = global_end = global_time
                else:
                    animation_ms = float(page.evaluate('deck.motion.begin()'))
                    frame_count = int((min(animation_ms, duration * 1000) if motion == 'reveal' else duration * 1000)
                                      / 1000 * fps + 0.999) + (1 if motion == 'reveal' else 0)
                    frame_count = max(frame_count, 1)
                    global_start = global_time
                    global_end = global_time + ((frame_count - 1) * 1000.0 / fps if motion == 'reveal' else duration * 1000)
                    page.evaluate('a=>deck.motion.seek(a[0],a[1])', [animation_ms, global_end])
                    global_time = global_end
                image = work_dir / 'frames' / (name + '.png')
                sequence = work_dir / 'frames' / name
                visible_steps = show_by_slide.setdefault(step['slideIndex'], [])
                visible_steps.append(step.get('show', []))
                frame_hash = frame_cache_hash(
                    environment_hash, deck['slides'][step['slideIndex']], step, visible_steps,
                    duration, motion, fps, scale, [stage_width, stage_height],
                    animation_ms, frame_count, global_start, global_end)
                video_options = video_settings
                fade_duration = float(video_options.get('transition_duration', 0.5)) if video_options.get('transition') == 'fade' else 0
                previous_slide = steps[number - 2]['step']['slideIndex'] if number > 1 else None
                next_slide = steps[number]['step']['slideIndex'] if number < len(steps) else None
                fade_in = bool(fade_duration and previous_slide is not None and previous_slide != step['slideIndex'])
                fade_out = bool(fade_duration and next_slide is not None and next_slide != step['slideIndex'])
                transition_key = [fade_in, fade_out, fade_duration] if fade_in or fade_out else None
                clip_hash = clip_cache_hash(
                    frame_hash, item['audio_hash'], duration, fps, [stage_width * scale, stage_height * scale], transition_key)
                clip = work_dir / 'clips' / (name + '.mp4')
                task = {
                    'number': number, 'total': len(steps), 'name': name, 'step': step,
                    'image': str(image), 'sequence': str(sequence), 'clip': str(clip),
                    'audio': str(item['audio']) if item['audio'] else None,
                    'duration': duration, 'frame_count': frame_count, 'frame_hash': frame_hash,
                    'clip_hash': clip_hash, 'motion': motion,
                    'fade_in': fade_in, 'fade_out': fade_out, 'fade_duration': fade_duration if (fade_in or fade_out) else 0,
                    'global_start': global_start, 'global_end': global_end,
                }
                steps[number - 1]['task'] = task
                frame_tasks.append(task)
        finally:
            browser.close()

    capture_tasks, encode_tasks, clips = [], [], []
    for item in steps:
        task = item['task']
        entry = render_manifest.get(task['name'])
        clip = pathlib.Path(task['clip'])
        if entry.get('clip_hash') == task['clip_hash'] and clip.is_file():
            log('[%d/%d] %s clip cached' % (task['number'], task['total'], task['name']))
        else:
            if not _frame_outputs_valid(work_dir, task['name'], motion, task['frame_count'], entry, task['frame_hash']):
                capture_tasks.append(task)
            else:
                log('[%d/%d] %s frames cached' % (task['number'], task['total'], task['name']))
            encode_tasks.append(task)
        clips.append(clip)

    _capture_frame_workers(capture_tasks, html, stage_width, stage_height, scale, fps, motion, jobs, render_manifest, log)

    _encode_clip_workers(ffmpeg, encode_tasks, fps, stage_width, stage_height, scale, jobs, render_manifest, log)

    (work_dir / 'plan.json').write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding='utf-8')
    out.with_suffix('.srt').write_text(build_srt(subtitles), encoding='utf-8')
    secondary_path = out.with_name(out.stem + '.2.srt')
    if any((text or '').strip() for text, _ in secondary_subtitles):
        secondary_path.write_text(build_srt(secondary_subtitles), encoding='utf-8')
    elif secondary_path.exists():
        secondary_path.unlink()
    clip_list = work_dir / 'clips.txt'
    clip_list.write_text(''.join("file 'clips/%s'\n" % clip.name for clip in clips), encoding='utf-8')
    timestamps, chapter_metadata = build_chapter_outputs(deck, steps)
    out.with_name(out.stem + '.timestamps.txt').write_text(timestamps, encoding='utf-8')
    chapter_path = work_dir / 'chapters.ffmeta'
    chapter_path.write_text(chapter_metadata, encoding='utf-8')
    temp_out = out.with_name(out.stem + '.tmp' + out.suffix)
    log('Assembling MP4?')
    try:
        subtitle_path = out.with_suffix('.srt') if burn_subtitles else None
        command = build_assembly_command(ffmpeg, clip_list, chapter_path, temp_out, music, music_volume,
                                         subtitle_path, subtitle_font)
        _run(command)
        os.replace(temp_out, out)
    finally:
        if temp_out.exists():
            temp_out.unlink()
    log('Done: %s' % out)
    return out

if __name__ == '__main__':
    a = argparse.ArgumentParser(); a.add_argument('json'); a.add_argument('-o'); a.add_argument('-t', default='default'); a.add_argument('-p')
    a.add_argument('-c', nargs='*', default=[]); a.add_argument('--voice'); a.add_argument('--model');     a.add_argument('--tts', choices=['edge', 'elevenlabs', 'gemini'], default='edge', help='TTS provider (default: edge)')
    a.add_argument('--gemini-style', choices=[style_id for _, style_id, _ in B.gemini_styles()], default='natural', help='Gemini speaking style')
    a.add_argument('--scale', type=int, default=1, choices=[1, 2]); a.add_argument('--motion', choices=['reveal', 'full', 'off'], help='reveal=animate each reveal (default), full=animate the whole step, off=stills')
    a.add_argument('--format', choices=['16:9', '9:16', '16x9', '9x16'], default='16:9', help='slide aspect ratio (default: 16:9)')
    a.add_argument('--jobs', type=int, default=3, help='parallel TTS, frame-render and FFmpeg jobs (1-32, default: 3)')
    a.add_argument('--burn-subtitles', action='store_true', help='burn the primary SRT subtitles into the MP4')
    a.add_argument('--music', help='background music file; ducked under narration')
    a.add_argument('--subtitle-font', help='font family for burned-in subtitles (must be installed)')
    a.add_argument('--dry-run', action='store_true', help='silent placeholder audio, no ElevenLabs credits used'); x = a.parse_args(); B.check_install()
    try: run(x.json, x.o, x.t, x.p, dict(c.split('=', 1) for c in x.c), None, x.voice, x.model, x.dry_run, x.scale, x.motion, tts_provider=x.tts, gemini_style=x.gemini_style, format=x.format, jobs=x.jobs, burn_subtitles=x.burn_subtitles, music=x.music, subtitle_font=x.subtitle_font)
    except (RuntimeError, ValueError) as e: a.error(str(e))
