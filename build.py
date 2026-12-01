#!/usr/bin/env python3
"""python build.py deck.json [-o out.html] [-t template] [-p palette] [-c key=#hex ...]"""
import json, argparse, pathlib
ROOT = pathlib.Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / 'output'
SHELL = '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Deck</title><style>\n{css}\n</style></head><body><div id="stage"></div><script>\n{js}\n</script></body></html>'
KEYS = ['bg', 's1', 's2', 'ln', 'tx', 'mu', 'cyan', 'violet', 'amber', 'green', 'red']

REQUIRED = ['core/engine.js', 'templates/default.css', 'templates/templates.json', 'palettes.json']

def default_output_path(json_path, suffix):
    return OUTPUT_DIR / (pathlib.Path(json_path).stem + suffix)

def check_install():
    miss = [f for f in REQUIRED if not (ROOT / f).is_file()]
    if miss: raise SystemExit('Missing files - keep the folder structure from the zip:\n  ' + '\n  '.join(miss))

def _json(p): return json.loads((ROOT / p).read_text(encoding='utf-8'))
def templates(): return _json('templates/templates.json')
def palettes(): return _json('palettes.json')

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

def build(json_path, out=None, template='default', palette=None, colors=None):
    T = templates()
    if template not in T: raise ValueError('Unknown template "%s" (have: %s)' % (template, ', '.join(T)))
    deck = load_deck(json_path)
    name, cols = resolve_colors(template, palette, deck, colors)
    deck.setdefault('settings', {}).update(palette=name, colors=cols)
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
    check_install(); x = a.parse_args()
    print('wrote', build(x.json, x.o, x.t, x.p, dict(c.split('=', 1) for c in x.c)))
