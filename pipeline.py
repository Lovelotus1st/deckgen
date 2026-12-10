#!/usr/bin/env python3
"""One command -> narrated MP4.
  python pipeline.py deck.json [-o final.mp4] [-t template] [-p palette] [--dry-run] [--scale 1|2]
Needs: ffmpeg + ffprobe on PATH, `pip install playwright` + `playwright install chromium`.
ElevenLabs key: env ELEVENLABS_API_KEY, the UI field, or a prompt. It is never written to disk."""
import argparse, asyncio, getpass, hashlib, json, os, pathlib, shutil, subprocess, sys, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
import build as B

DEFAULT_VOICE, DEFAULT_MODEL = 'JBFqnCBsd6RMkjVDRZzb', 'eleven_multilingual_v2'   # values from ElevenLabs' docs example
EDGE_DEFAULT_VOICE = 'en-US-AndrewNeural'
SUPPORTED_TTS_PROVIDERS = ('edge', 'elevenlabs')

def validate_tts_provider(provider):
    provider = (provider or 'edge').strip().lower()
    if provider not in SUPPORTED_TTS_PROVIDERS:
        raise RuntimeError('Unsupported TTS provider %r. Choose edge or elevenlabs.' % provider)
    return provider

def tts_cache_hash(provider, voice, model, text, voice_settings, dry_run):
    return hashlib.sha1(json.dumps([
        provider, voice, model if provider == 'elevenlabs' else '', text, voice_settings, dry_run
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

def edge_tts(text, voice, path):
    try:
        import edge_tts
    except ImportError:
        raise RuntimeError('Edge TTS missing. Run: pip install edge-tts')
    async def synthesize():
        communicate = edge_tts.Communicate(text=text, voice=voice)
        await communicate.save(str(path))
    try:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            asyncio.run(synthesize())
        else:
            with ThreadPoolExecutor(max_workers=1) as executor:
                executor.submit(asyncio.run, synthesize()).result()
    except Exception as e:
        raise RuntimeError('Edge TTS synthesis failed: %s' % str(e))

def run(json_path, out=None, template='default', palette=None, colors=None, api_key=None, voice=None, model=None,
        dry_run=False, scale=1, motion=None, log=print, tts_provider='edge'):
    tts_provider = validate_tts_provider(tts_provider)
    ffmpeg, ffprobe = _tool('ffmpeg'), _tool('ffprobe')
    try: from playwright.sync_api import sync_playwright
    except ImportError: raise RuntimeError('Playwright missing. Run:  pip install playwright   then   playwright install chromium')
    deck = B.load_deck(json_path); S = deck.get('settings', {}); nar = S.get('narration', {}); vid = S.get('video', {})
    if tts_provider == 'elevenlabs':
        voice = voice or nar.get('voice_id') or os.environ.get('ELEVENLABS_VOICE_ID') or DEFAULT_VOICE
        model = model or nar.get('model_id') or DEFAULT_MODEL
        key = api_key or os.environ.get('ELEVENLABS_API_KEY')
        if not key and not dry_run:
            if sys.stdin and sys.stdin.isatty(): key = getpass.getpass('ElevenLabs API key (kept in memory only): ')
            if not key: raise RuntimeError('No ElevenLabs API key. Paste it in the UI, set ELEVENLABS_API_KEY, or use --dry-run.')
    else:
        voice = voice or nar.get('edge_voice_id') or os.environ.get('EDGE_TTS_VOICE') or EDGE_DEFAULT_VOICE
        model = model or ''
        key = api_key or None
    fps, pad, hold = int(vid.get('fps', 30)), float(vid.get('pad', 0.5)), float(vid.get('hold', 1.5))
    motion = motion or vid.get('motion', 'reveal')
    if motion not in ('reveal', 'full', 'off'): raise RuntimeError('motion must be reveal, full or off')
    jp = pathlib.Path(json_path); out = pathlib.Path(out) if out else B.default_output_path(jp, '.mp4')
    out.parent.mkdir(parents=True, exist_ok=True)
    wd = B.OUTPUT_DIR / (jp.stem + '_build'); [(wd / d).mkdir(parents=True, exist_ok=True) for d in ('audio', 'frames', 'clips')]
    log('Building deck HTML…'); html = B.build(jp, wd / 'deck.html', template, palette, colors)
    mf_path = wd / 'audio' / 'manifest.json'; mf = json.loads(mf_path.read_text()) if mf_path.is_file() else {}
    with sync_playwright() as pw:
        try: br = pw.chromium.launch()
        except Exception as e: raise RuntimeError('Could not start Chromium (%s). Run:  playwright install chromium' % str(e).splitlines()[0])
        page = br.new_page(viewport={'width': 1920, 'height': 1080}, device_scale_factor=scale)
        page.goto(html.resolve().as_uri()); page.wait_for_function('window.deck'); page.evaluate('deck.setInstant(%s)' % ('true' if motion == 'off' else 'false'))
        plan = page.evaluate('deck.plan()')
        for w in page.evaluate('deck.warnings'): log('⚠ ' + w)
        voiced = sum(1 for p in plan if p['voice'].strip())
        log('Plan: %d states, %d with narration%s' % (len(plan), voiced, ' (dry run: silent placeholder audio)' if dry_run else ''))
        if not voiced: log('⚠ No "voice" text found: add a "timeline" to the JSON for narration.')
        clips = []; subtitles = []; gt = 0.0
        for n, p in enumerate(plan, 1):
            name = '%02d_%02d' % (p['slideIndex'] + 1, p['step'] + 1); narration = p['voice'].strip(); text = prepare_tts_text(narration); audio = None; dur = float(p['hold'] or hold)
            if text:
                audio = wd / 'audio' / (name + '.mp3')
                h = tts_cache_hash(tts_provider, voice, model, text, nar.get('voice_settings'), dry_run)
                if mf.get(name, {}).get('hash') == h and audio.is_file(): log('[%d/%d] %s audio cached' % (n, len(plan), name))
                else:
                    if dry_run:
                        estimate = max(1.0, len(text.split()) / 2.5); _run([ffmpeg, '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=mono', '-t', '%.2f' % estimate, '-c:a', 'libmp3lame', str(audio)])
                    else:
                        log('[%d/%d] %s narrating…' % (n, len(plan), name))
                        if tts_provider == 'elevenlabs':
                            tts(text, key, voice, model, audio, nar.get('voice_settings'), nar.get('language_code'))
                        else:
                            edge_tts(text, voice, audio)
                d = float(_run([ffprobe, '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(audio)]).strip())
                mf[name] = {'hash': h, 'duration': d}; mf_path.write_text(json.dumps(mf, indent=1))
                subtitles.append((narration, d))
                dur = max(d + pad, float(p['hold'] or 0))
            page.evaluate('([i,j])=>deck.showStep(i,j)', [p['slideIndex'], p['step']]); page.evaluate('document.fonts.ready')
            img = wd / 'frames' / (name + '.png'); seq = None; size = '%d:%d' % (1920 * scale, 1080 * scale)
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
    a.add_argument('-c', nargs='*', default=[]); a.add_argument('--voice'); a.add_argument('--model'); a.add_argument('--tts', choices=['edge', 'elevenlabs'], default='edge', help='TTS provider (default: edge)')
    a.add_argument('--scale', type=int, default=1, choices=[1, 2]); a.add_argument('--motion', choices=['reveal', 'full', 'off'], help='reveal=animate each reveal (default), full=animate the whole step, off=stills')
    a.add_argument('--dry-run', action='store_true', help='silent placeholder audio, no ElevenLabs credits used'); x = a.parse_args(); B.check_install()
    try: run(x.json, x.o, x.t, x.p, dict(c.split('=', 1) for c in x.c), None, x.voice, x.model, x.dry_run, x.scale, x.motion, tts_provider=x.tts)
    except RuntimeError as e: sys.exit('ERROR: ' + str(e))
