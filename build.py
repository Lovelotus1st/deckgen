#!/usr/bin/env python3
"""python build.py deck.json [-o out.html] [-t template] [-p palette] [-c key=#hex ...]"""
import json, argparse, math, pathlib, re, time
ROOT = pathlib.Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / 'output'
SHELL = '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Deck</title><style>\n{css}\n</style></head><body><div id="stage"></div><script>\n{js}\n</script></body></html>'
KEYS = ['bg', 's1', 's2', 'ln', 'tx', 'mu', 'cyan', 'violet', 'amber', 'green', 'red']

REQUIRED = ['core/engine.js', 'templates/default.css', 'templates/templates.json', 'palettes.json', 'edge-voices.json', 'gemini-voices.json', 'gemini-styles.json', 'pronunciations.json']

def default_output_path(json_path, suffix):
    return OUTPUT_DIR / (pathlib.Path(json_path).stem + suffix)

def check_install():
    miss = [f for f in REQUIRED if not (ROOT / f).is_file()]
    if miss: raise SystemExit('Missing files - keep the folder structure from the zip:\n  ' + '\n  '.join(miss))

def _json(p):
    try:
        return json.loads((ROOT / p).read_text(encoding='utf-8'))
    except json.JSONDecodeError as e:
        raise ValueError('Invalid JSON in %s at line %d, column %d: %s' % (
            p, e.lineno, e.colno, e.msg))
def templates(): return _json('templates/templates.json')
def palettes(): return _json('palettes.json')

def edge_voices():
    """Return configured Edge TTS voices as (label, voice_id) pairs."""
    data = _json('edge-voices.json')
    if not isinstance(data, list):
        raise ValueError('edge-voices.json must contain a list')
    voices = []
    seen = set()
    for item in data:
        if not isinstance(item, dict):
            raise ValueError('Each Edge TTS voice must be an object')
        label = str(item.get('label', '')).strip()
        voice_id = str(item.get('id', '')).strip()
        if not voice_id:
            raise ValueError('Each Edge TTS voice needs an "id"')
        if voice_id in seen:
            continue
        seen.add(voice_id)
        voices.append((label or voice_id, voice_id))
    if not voices:
        raise ValueError('edge-voices.json needs at least one voice')
    return voices

def _config_entries(filename, id_key='id'):
    data = _json(filename)
    if not isinstance(data, list):
        raise ValueError('%s must contain a list' % filename)
    entries = []
    seen = set()
    for item in data:
        if not isinstance(item, dict):
            raise ValueError('Each entry in %s must be an object' % filename)
        label = str(item.get('label', '')).strip()
        value = str(item.get(id_key, '')).strip()
        if not value:
            raise ValueError('Each entry in %s needs an "%s"' % (filename, id_key))
        if value in seen:
            continue
        seen.add(value)
        entries.append((label or value, value))
    if not entries:
        raise ValueError('%s needs at least one entry' % filename)
    return entries

def gemini_voices():
    return _config_entries('gemini-voices.json')

def gemini_styles():
    data = _json('gemini-styles.json')
    if not isinstance(data, list):
        raise ValueError('gemini-styles.json must contain a list')
    styles = []
    seen = set()
    for item in data:
        if not isinstance(item, dict):
            raise ValueError('Each Gemini style must be an object')
        label = str(item.get('label', '')).strip()
        prompt = str(item.get('prompt', '')).strip()
        style_id = str(item.get('id', '')).strip()
        if not style_id:
            raise ValueError('Each Gemini style needs an "id"')
        if style_id in seen:
            continue
        seen.add(style_id)
        styles.append((label or style_id, style_id, prompt))
    if not styles:
        raise ValueError('gemini-styles.json needs at least one style')
    return styles


def pronunciations():
    """Return case-sensitive whole-word TTS replacements from pronunciations.json."""
    data = _json('pronunciations.json')
    if not isinstance(data, dict):
        raise ValueError('pronunciations.json must contain a JSON object mapping terms to spoken forms')
    result = {}
    for term, spoken in data.items():
        if not isinstance(term, str) or not term.strip():
            raise ValueError('Each pronunciation term must be a non-empty string')
        if not isinstance(spoken, str) or not spoken.strip():
            raise ValueError('Pronunciation for %r must be a non-empty spoken form' % term)
        result[term] = spoken
    return result


BLOCK_REQUIRED = {
    'text': ('text',), 'cards': ('items',), 'chain': ('items',),
    'chips': ('items',), 'compare': ('columns',), 'chat': ('messages',),
    'stat': ('value',), 'code': ('code',), 'hub': ('center', 'nodes'),
    'diagram': ('nodes',),
}
BLOCK_TYPES = set(BLOCK_REQUIRED)
COLOR_NAMES = set(KEYS)


def validate_deck(deck):
    """Validate a parsed deck and return all actionable, JSON-path errors."""
    errors = []

    def error(path, message, context=''):
        prefix = (context + ' ') if context else ''
        errors.append('%s%s: %s' % (prefix, path, message))

    if not isinstance(deck, dict):
        return ['$: deck must be a JSON object']
    slides = deck.get('slides')
    if not isinstance(slides, list) or not slides:
        return ['slides: must be a non-empty array']
    if 'title' in deck and not isinstance(deck['title'], str):
        error('title', 'must be a string')
    if 'settings' in deck and isinstance(deck['settings'], dict) and 'font_family' in deck['settings']:
        family = deck['settings']['font_family']
        if not isinstance(family, str) or not family.strip() or not re.fullmatch(r'[A-Za-z0-9 _,-]+', family):
            error('settings.font_family', 'must be a font family name or comma-separated list of names')

    ids = {}
    slide_refs = {}
    for i, slide in enumerate(slides):
        path = 'slides[%d]' % i
        if not isinstance(slide, dict):
            error(path, 'must be an object')
            continue
        sid = slide.get('id')
        if not isinstance(sid, str) or not sid.strip():
            error(path + '.id', 'is required and must be a non-empty string')
        elif sid in ids:
            error(path + '.id', 'duplicates slides[%d].id (%r)' % (ids[sid], sid), 'slide %r' % sid)
        else:
            ids[sid] = i

        context = 'slide %r' % (sid if isinstance(sid, str) else str(i))
        if 'title' not in slide or not isinstance(slide.get('title'), str) or not slide['title'].strip():
            error(path + '.title', 'is required and must be a non-empty string', context)
        for field in ('kicker',):
            if field in slide and not isinstance(slide[field], str):
                error(path + '.' + field, 'must be a string', context)
        for field in ('voice_id', 'language_code'):
            if field in slide and (not isinstance(slide[field], str) or not slide[field].strip()):
                error(path + '.' + field, 'must be a non-empty string', context)
        if 'hero' in slide:
            hero = slide['hero']
            if not isinstance(hero, dict):
                error(path + '.hero', 'must be an object', context)
            else:
                if 'icon' not in hero:
                    error(path + '.hero.icon', 'is required', context)
                elif not isinstance(hero['icon'], str) or not hero['icon'].strip():
                    error(path + '.hero.icon', 'must be a non-empty string', context)
                if 'caption' in hero and not isinstance(hero['caption'], str):
                    error(path + '.hero.caption', 'must be a string', context)

        layout = slide.get('layout', 'stack')
        if layout not in ('stack', 'split', 'center'):
            error(path + '.layout', 'must be one of: stack, split, center', context)
        block_lists = []
        if layout == 'split':
            for field in ('left', 'right'):
                value = slide.get(field, [])
                if not isinstance(value, list):
                    error(path + '.' + field, 'must be an array', context)
                else:
                    block_lists.append((field, value))
        for field in ('blocks',):
            value = slide.get(field, [])
            if not isinstance(value, list):
                error(path + '.' + field, 'must be an array', context)
            else:
                block_lists.append((field, value))
        # The renderer counts split columns first, then blocks, regardless of key order.
        ref_names = {'title'}
        if isinstance(slide.get('hero'), dict):
            ref_names.add('hero')
        block_index = 0
        for field, blocks in block_lists:
            for j, block in enumerate(blocks):
                bpath = '%s.%s[%d]' % (path, field, j)
                ref = 'b%d' % block_index
                block_index += 1
                if not isinstance(block, dict):
                    error(bpath, 'must be an object', context)
                    continue
                kind = block.get('type')
                if not isinstance(kind, str) or kind not in BLOCK_TYPES:
                    error(bpath + '.type', 'unknown block type %r (supported: %s)' % (kind, ', '.join(sorted(BLOCK_TYPES))), context)
                    continue
                if 'ref' in block:
                    if not isinstance(block['ref'], str) or not block['ref'].strip():
                        error(bpath + '.ref', 'must be a non-empty string', context)
                    else:
                        ref = block['ref']
                for required in BLOCK_REQUIRED[kind]:
                    if required not in block:
                        error(bpath + '.' + required, 'is required for a %s block' % kind, context)
                if ref in ref_names:
                    error(bpath + '.ref', 'reference %r is already used on this slide' % ref, context)
                else:
                    ref_names.add(ref)
                _validate_block(block, kind, bpath, context, ref, ref_names, error)
        slide_refs[i] = ref_names

    settings = deck.get('settings', {})
    if not isinstance(settings, dict):
        error('settings', 'must be an object')
    else:
        if 'autoplay' in settings and (isinstance(settings['autoplay'], bool) or not isinstance(settings['autoplay'], (int, float)) or not math.isfinite(settings['autoplay']) or settings['autoplay'] <= 0):
            error('settings.autoplay', 'must be a positive number of milliseconds')
        if 'format' in settings and settings['format'] not in ('16:9', '9:16', '16x9', '9x16'):
            error('settings.format', 'must be 16:9 or 9:16')
        for name in ('palette', 'theme'):
            if name in settings and (not isinstance(settings[name], str) or settings[name] not in palettes()):
                error('settings.' + name, 'must name a palette in palettes.json')
        if 'colors' in settings:
            colors = settings['colors']
            if not isinstance(colors, dict):
                error('settings.colors', 'must be an object')
            else:
                for key, value in colors.items():
                    if key not in COLOR_NAMES:
                        error('settings.colors.' + str(key), 'is not a supported color key')
                    if not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
                        error('settings.colors.' + str(key), 'must be a six-digit hex color such as #4fd1f5')
        narration = settings.get('narration', {})
        if not isinstance(narration, dict):
            error('settings.narration', 'must be an object')
        else:
            for key in ('edge_voice_id', 'voice_id', 'model_id', 'gemini_voice', 'gemini_model', 'gemini_style', 'language_code'):
                if key in narration and (not isinstance(narration[key], str) or not narration[key].strip()):
                    error('settings.narration.' + key, 'must be a non-empty string')
            if 'voice_settings' in narration and not isinstance(narration['voice_settings'], dict):
                error('settings.narration.voice_settings', 'must be an object')
        video = settings.get('video', {})
        if not isinstance(video, dict):
            error('settings.video', 'must be an object')
        else:
            fps = video.get('fps', 30)
            if isinstance(fps, bool) or not isinstance(fps, int) or not 1 <= fps <= 120:
                error('settings.video.fps', 'must be a whole number from 1 to 120')
            for key, default, allow_zero in (('pad', 0.5, True), ('hold', 1.5, False), ('transition_duration', 0.5, False)):
                value = video.get(key, default)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0 or (not allow_zero and value == 0):
                    error('settings.video.' + key, 'must be a finite %snumber' % ('non-negative ' if allow_zero else 'positive '))
            if 'motion' in video and video['motion'] not in ('reveal', 'full', 'off'):
                error('settings.video.motion', 'must be reveal, full, or off')
            if 'transition' in video and video['transition'] not in ('none', 'fade'):
                error('settings.video.transition', 'must be none or fade')
            if 'burn_subtitles' in video and not isinstance(video['burn_subtitles'], bool):
                error('settings.video.burn_subtitles', 'must be a boolean')
            for field in ('music', 'subtitle_font'):
                if field in video and (not isinstance(video[field], str) or not video[field].strip()):
                    error('settings.video.' + field, 'must be a non-empty string')
            if 'music_volume' in video and (isinstance(video['music_volume'], bool) or
                    not isinstance(video['music_volume'], (int, float)) or not math.isfinite(video['music_volume']) or
                    not 0 < video['music_volume'] <= 1):
                error('settings.video.music_volume', 'must be a number greater than 0 and at most 1')

    timeline = deck.get('timeline', [])
    if not isinstance(timeline, list):
        error('timeline', 'must be an array')
    else:
        for ti, entry in enumerate(timeline):
            tpath = 'timeline[%d]' % ti
            if not isinstance(entry, dict):
                error(tpath, 'must be an object')
                continue
            sid = entry.get('slide')
            if isinstance(sid, str) and sid in ids:
                si = ids[sid]
                refs = slide_refs.get(si, set())
                slide_context = 'slide %r' % sid
            elif isinstance(sid, int) and not isinstance(sid, bool) and 0 <= sid < len(slides):
                si = sid
                refs = slide_refs.get(si, set())
                slide_context = 'slide %r (legacy index %d)' % (slides[si].get('id', si), sid)
            else:
                error(tpath + '.slide', 'must reference an existing slide id', 'timeline entry %d' % ti)
                refs = set()
                slide_context = 'slide %r' % sid
            steps = entry.get('steps')
            if not isinstance(steps, list) or not steps:
                error(tpath + '.steps', 'must be a non-empty array', slide_context)
                continue
            for sj, step in enumerate(steps):
                spath = '%s.steps[%d]' % (tpath, sj)
                context = '%s step %d' % (slide_context, sj + 1)
                if not isinstance(step, dict):
                    error(spath, 'must be an object', context)
                    continue
                if 'voice' in step and (not isinstance(step['voice'], str) or not step['voice'].strip()):
                    error(spath + '.voice', 'must be a non-empty string when provided', context)
                for field in ('voice_id', 'language_code', 'subtitle'):
                    if field in step and (not isinstance(step[field], str) or not step[field].strip()):
                        error(spath + '.' + field, 'must be a non-empty string when provided', context)
                if 'hold' in step and (isinstance(step['hold'], bool) or not isinstance(step['hold'], (int, float)) or not math.isfinite(step['hold']) or step['hold'] <= 0):
                    error(spath + '.hold', 'must be a positive number of seconds', context)
                show = step.get('show', [])
                if show == 'all':
                    continue
                if isinstance(show, str):
                    show = [show]
                if not isinstance(show, list):
                    error(spath + '.show', 'must be an array of element references or "all"', context)
                    continue
                for ri, ref in enumerate(show):
                    rpath = '%s.show[%d]' % (spath, ri)
                    if not isinstance(ref, str) or ref not in refs:
                        error(rpath, 'reference %r does not resolve on this slide' % ref, context)
    return errors


def _validate_block(block, kind, path, context, ref, refs, error):
    def register(value, item_path):
        if not isinstance(value, str) or not value.strip():
            error(item_path + '.ref', 'must be a non-empty string', context)
        elif value in refs:
            error(item_path + '.ref', 'reference %r is already used on this slide' % value, context)
        else:
            refs.add(value)

    def array(field):
        value = block.get(field)
        if not isinstance(value, list):
            error(path + '.' + field, 'must be an array', context)
            return []
        return value

    def add_items(field, text_fields=('text',)):
        for index, item in enumerate(array(field)):
            item_path = '%s.%s[%d]' % (path, field, index)
            item_ref = item.get('ref') if isinstance(item, dict) else None
            register(item_ref if item_ref is not None else '%s.%d' % (ref, index), item_path)
            if kind == 'chips' and isinstance(item, str):
                continue
            if not isinstance(item, dict):
                error(item_path, 'must be an object%s' % (' or string' if kind == 'chips' else ''), context)
                continue
            for field in text_fields:
                if field not in item or not isinstance(item[field], str) or not item[field].strip():
                    error(item_path + '.' + field, 'is required and must be a non-empty string', context)

    if kind == 'text':
        if not isinstance(block.get('text'), str) or not block['text'].strip(): error(path + '.text', 'must be a non-empty string', context)
        if 'size' in block and (isinstance(block['size'], bool) or not isinstance(block['size'], (int, float)) or not math.isfinite(block['size']) or not 28 <= block['size'] <= 60): error(path + '.size', 'must be between 28 and 60', context)
    elif kind == 'cards': add_items('items', ('title',))
    elif kind == 'chain': add_items('items')
    elif kind == 'chips': add_items('items')
    elif kind == 'chat':
        for i, item in enumerate(array('messages')):
            ip = '%s.messages[%d]' % (path, i)
            if not isinstance(item, dict): error(ip, 'must be an object', context); continue
            if item.get('from') not in ('user', 'bot'): error(ip + '.from', 'must be user or bot', context)
            if not isinstance(item.get('text'), str) or not item['text'].strip(): error(ip + '.text', 'must be a non-empty string', context)
            register(item.get('ref', '%s.%d' % (ref, i)), ip)
    elif kind == 'compare':
        for i, item in enumerate(array('columns')):
            ip = '%s.columns[%d]' % (path, i)
            if not isinstance(item, dict): error(ip, 'must be an object', context); continue
            register(item.get('ref', '%s.%d' % (ref, i)), ip)
            if not isinstance(item.get('title'), str) or not item['title'].strip(): error(ip + '.title', 'must be a non-empty string', context)
            if 'steps' in item:
                if not isinstance(item['steps'], list):
                    error(ip + '.steps', 'must be an array', context)
                else:
                    for j, step in enumerate(item['steps']):
                        step_path = '%s.steps[%d]' % (ip, j)
                        if isinstance(step, str): continue
                        if not isinstance(step, dict): error(step_path, 'must be a string or object', context)
                        elif not isinstance(step.get('text'), str) or not step['text'].strip(): error(step_path + '.text', 'must be a non-empty string', context)
    elif kind == 'stat':
        if not isinstance(block.get('value'), (str, int, float)) or isinstance(block.get('value'), bool): error(path + '.value', 'must be a string or number', context)
    elif kind == 'code':
        if not isinstance(block.get('code'), str): error(path + '.code', 'must be a string', context)
        terminal = block.get('terminal', [])
        if not isinstance(terminal, list): error(path + '.terminal', 'must be an array', context)
        else: refs.update('%s.%d' % (ref, i) for i, line in enumerate(terminal) if isinstance(line, str))
    elif kind == 'hub':
        center = block.get('center')
        if not isinstance(center, dict): error(path + '.center', 'must be an object', context)
        else:
            if not isinstance(center.get('title'), str) or not center['title'].strip(): error(path + '.center.title', 'must be a non-empty string', context)
            register(center.get('ref', ref + '.center'), path + '.center')
        for i, item in enumerate(array('nodes')):
            ip = '%s.nodes[%d]' % (path, i)
            if not isinstance(item, dict): error(ip, 'must be an object', context); continue
            if not isinstance(item.get('title'), str) or not item['title'].strip(): error(ip + '.title', 'must be a non-empty string', context)
            register(item.get('ref', '%s.%d' % (ref, i)), ip)
    elif kind == 'diagram':
        node_ids = set()
        for i, item in enumerate(array('nodes')):
            ip = '%s.nodes[%d]' % (path, i)
            if not isinstance(item, dict): error(ip, 'must be an object', context); continue
            nid = item.get('id')
            if not isinstance(nid, str) or not nid: error(ip + '.id', 'must be a non-empty string', context)
            elif nid in node_ids: error(ip + '.id', 'must be unique within the diagram', context)
            else: node_ids.add(nid)
            if not isinstance(item.get('label'), str) or not item['label'].strip(): error(ip + '.label', 'must be a non-empty string', context)
        if 'direction' in block and block['direction'] not in ('LR', 'TB'):
            error(path + '.direction', 'must be LR or TB', context)
        edges = block.get('edges', [])
        if not isinstance(edges, list): error(path + '.edges', 'must be an array', context)
        else:
            for i, edge in enumerate(edges):
                ep = '%s.edges[%d]' % (path, i)
                if not isinstance(edge, list) or len(edge) not in (2, 3): error(ep, 'must be [from, to] or [from, to, label]', context); continue
                for end, value in (('from', edge[0]), ('to', edge[1])):
                    if not isinstance(value, str) or value not in node_ids: error(ep, '%s node id %r does not exist' % (end, value), context)
        # Diagram step refs are based on distinct computed layers. Validation can
        # safely expose the layer indices implied by the renderer's longest path.
        if node_ids:
            layers = {node_id: 0 for node_id in node_ids}
            for _ in node_ids:
                for edge in edges if isinstance(edges, list) else []:
                    if isinstance(edge, list) and len(edge) >= 2 and isinstance(edge[0], str) and isinstance(edge[1], str) and edge[0] in layers and edge[1] in layers:
                        layers[edge[1]] = max(layers[edge[1]], min(len(node_ids), layers[edge[0]] + 1))
            refs.update('%s.%d' % (ref, layer) for layer in set(layers.values()))

def load_deck(path):
    p = pathlib.Path(path)
    if not p.is_file(): raise ValueError('JSON file not found: %s' % path)
    try: d = json.loads(p.read_text(encoding='utf-8'))
    except json.JSONDecodeError as e: raise ValueError('Invalid JSON: %s' % e)
    errors = validate_deck(d)
    if errors:
        raise ValueError('Deck validation failed:\n- ' + '\n- '.join(errors))
    return d

def resolve_colors(template='default', palette=None, deck=None, colors=None):
    """palette priority: argument > deck.settings.palette/theme > template default. Then deck colors, then overrides."""
    s = (deck or {}).get('settings', {})
    name = palette or s.get('palette') or s.get('theme') or templates().get(template, {}).get('palette', 'agents')
    P = palettes()
    if name not in P: raise ValueError('Unknown palette "%s" (have: %s)' % (name, ', '.join(P)))
    return name, {**P[name], **s.get('colors', {}), **(colors or {})}

FORMATS = {
    '16:9': (1920, 1080),
    '9:16': (1080, 1920),
    '16x9': (1920, 1080),
    '9x16': (1080, 1920),
}

def normalize_format(value=None, deck=None):
    value = value or (deck or {}).get('settings', {}).get('format') or '16:9'
    key = str(value).strip().lower().replace('-', ':').replace(' ', '')
    if key in ('16:9', '16x9'): return '16:9'
    if key in ('9:16', '9x16'): return '9:16'
    raise ValueError('Unknown format "%s" (have: 16:9, 9:16)' % value)

def build(json_path, out=None, template='default', palette=None, colors=None, format=None):
    T = templates()
    if template not in T: raise ValueError('Unknown template "%s" (have: %s)' % (template, ', '.join(T)))
    deck = load_deck(json_path)
    name, cols = resolve_colors(template, palette, deck, colors)
    selected_format = normalize_format(format, deck)
    deck.setdefault('settings', {}).update(palette=name, colors=cols, format=selected_format)
    css = (ROOT / 'templates/default.css').read_text(encoding='utf-8')   # base is always included
    if template != 'default': css += '\n' + (ROOT / ('templates/%s.css' % template)).read_text(encoding='utf-8')
    font_family = deck.get('settings', {}).get('font_family')
    if font_family:
        css_names = ', '.join('"%s"' % family.strip() for family in font_family.split(','))
        css += '\n:root{--deck-font:%s,sans-serif}' % css_names
    js = (ROOT / 'core/engine.js').read_text(encoding='utf-8').replace('/*DECK*/null', json.dumps(deck, ensure_ascii=False).replace('</', '<\\/'))
    out = pathlib.Path(out) if out else default_output_path(json_path, '.html')
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(SHELL.replace('{css}', css).replace('{js}', js), encoding='utf-8')
    return out


def watch_build(json_path, out=None, template='default', palette=None, colors=None, format=None,
                interval=0.5, stop_event=None, build_fn=None, log=print):
    """Rebuild HTML when a deck file's size or modification time changes."""
    source = pathlib.Path(json_path)
    build_fn = build_fn or build
    last_signature = object()
    log('Watching %s; press Ctrl+C to stop.' % source)
    while stop_event is None or not stop_event.is_set():
        try:
            stat = source.stat()
            signature = (stat.st_mtime_ns, stat.st_size)
        except OSError as error:
            signature = None
            if signature != last_signature:
                log('Watch error: %s' % error)
            last_signature = None
        if signature is not None and signature != last_signature:
            try:
                output = build_fn(source, out, template, palette, colors, format)
                log('wrote %s' % output)
            except (OSError, ValueError) as error:
                log('Build failed: %s' % error)
            last_signature = signature
        if stop_event is not None:
            stop_event.wait(interval)
        else:
            time.sleep(interval)

if __name__ == '__main__':
    a = argparse.ArgumentParser(); a.add_argument('json'); a.add_argument('-o'); a.add_argument('-t', default='default'); a.add_argument('-p')
    a.add_argument('-c', nargs='*', default=[], help='color overrides, e.g. cyan=#ff00aa')
    a.add_argument('--format', choices=['16:9', '9:16', '16x9', '9x16'], default='16:9')
    a.add_argument('--watch', action='store_true', help='rebuild the HTML deck whenever the JSON file changes')
    x = a.parse_args()
    try:
        check_install()
        args = (x.json, x.o, x.t, x.p, dict(c.split('=', 1) for c in x.c), x.format)
        if x.watch:
            watch_build(*args)
        else:
            print('wrote', build(*args))
    except (ValueError, RuntimeError) as e:
        a.error(str(e))
