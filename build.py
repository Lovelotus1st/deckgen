#!/usr/bin/env python3
"""python build.py deck.json [-o out.html] [-t template] [-p palette] [-c key=#hex ...]"""
import json, argparse, pathlib
ROOT = pathlib.Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / 'output'
SHELL = '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Deck</title><style>\n{css}\n</style></head><body><div id="stage"></div><script>\n{js}\n</script></body></html>'
KEYS = ['bg', 's1', 's2', 'ln', 'tx', 'mu', 'cyan', 'violet', 'amber', 'green', 'red']

REQUIRED = ['core/engine.js', 'templates/default.css', 'templates/templates.json', 'palettes.json', 'edge-voices.json', 'gemini-voices.json', 'gemini-styles.json']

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

def load_deck(path):
    p = pathlib.Path(path)
    if not p.is_file(): raise ValueError('JSON file not found: %s' % path)
    try: d = json.loads(p.read_text(encoding='utf-8'))
    except json.JSONDecodeError as e: raise ValueError('Invalid JSON: %s' % e)
    if not isinstance(d, dict) or not isinstance(d.get('slides'), list) or not d['slides']:
        raise ValueError('JSON needs a non-empty "slides" list')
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
    js = (ROOT / 'core/engine.js').read_text(encoding='utf-8').replace('/*DECK*/null', json.dumps(deck, ensure_ascii=False).replace('</', '<\\/'))
    out = pathlib.Path(out) if out else default_output_path(json_path, '.html')
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(SHELL.replace('{css}', css).replace('{js}', js), encoding='utf-8')
    return out

if __name__ == '__main__':
    a = argparse.ArgumentParser(); a.add_argument('json'); a.add_argument('-o'); a.add_argument('-t', default='default'); a.add_argument('-p')
    a.add_argument('-c', nargs='*', default=[], help='color overrides, e.g. cyan=#ff00aa')
    a.add_argument('--format', choices=['16:9', '9:16', '16x9', '9x16'], default='16:9')
    check_install(); x = a.parse_args()
    print('wrote', build(x.json, x.o, x.t, x.p, dict(c.split('=', 1) for c in x.c), x.format))
