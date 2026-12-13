#!/usr/bin/env python3
"""Export a deck to a multi-page PDF and/or one PNG per slide."""
import argparse
import pathlib

import build as B


def export_slides(json_path, pdf=None, png_dir=None, template='default', palette=None, colors=None, format=None):
    deck = B.load_deck(json_path)
    selected_format = B.normalize_format(format, deck)
    width, height = B.FORMATS[selected_format]
    html = B.build(json_path, B.OUTPUT_DIR / (pathlib.Path(json_path).stem + '_export.html'),
                   template, palette, colors, selected_format)
    pdf_path = pathlib.Path(pdf) if pdf else None
    png_path = pathlib.Path(png_dir) if png_dir else None
    if pdf_path:
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
    if png_path:
        png_path.mkdir(parents=True, exist_ok=True)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        raise RuntimeError('Playwright missing. Run: pip install playwright then playwright install chromium') from error
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport={'width': width, 'height': height}, device_scale_factor=1)
            page.goto(html.resolve().as_uri())
            page.wait_for_function('window.deck')
            page.evaluate('deck.setInstant(true)')
            page.evaluate('document.fonts.ready')
            if png_path:
                for index in range(len(deck['slides'])):
                    page.evaluate('(i)=>deck.showSlide(i,deck.stepCount(i)-1)', index)
                    page.evaluate('document.fonts.ready')
                    page.screenshot(path=str(png_path / ('slide-%02d.png' % (index + 1))))
            if pdf_path:
                page.evaluate("document.querySelectorAll('.s').forEach(s=>s.classList.remove('hv'))")
                page.add_style_tag(content=(
                    '@media print {'
                    'html,body{height:auto!important;overflow:visible!important;background:#fff!important}'
                    '#stage{position:static!important;left:0!important;top:0!important;transform:none!important;'
                    'width:%dpx!important;height:auto!important;overflow:visible!important}'
                    '.s{display:flex!important;position:relative!important;inset:auto!important;width:%dpx!important;'
                    'height:%dpx!important;break-after:page;page-break-after:always}'
                    '.s:last-child{break-after:auto;page-break-after:auto}'
                    '.st{opacity:1!important;transform:none!important}.hero{display:none!important}'
                    '}' % (width, width, height)))
                page.pdf(path=str(pdf_path), width='%dpx' % width, height='%dpx' % height,
                         print_background=True, prefer_css_page_size=True)
        finally:
            browser.close()
    return pdf_path, png_path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('json')
    parser.add_argument('--pdf', help='write a multi-page PDF')
    parser.add_argument('--png-dir', help='write one PNG per slide into this directory')
    parser.add_argument('-t', '--template', default='default')
    parser.add_argument('-p', '--palette')
    parser.add_argument('-c', nargs='*', default=[], help='color overrides, e.g. cyan=#ff00aa')
    parser.add_argument('--format', choices=['16:9', '9:16', '16x9', '9x16'])
    args = parser.parse_args()
    if not args.pdf and not args.png_dir:
        parser.error('choose --pdf, --png-dir, or both')
    try:
        B.check_install()
        pdf, png = export_slides(args.json, args.pdf, args.png_dir, args.template, args.palette,
                                 dict(item.split('=', 1) for item in args.c), args.format)
        if pdf:
            print('wrote', pdf)
        if png:
            print('wrote PNG slides to', png)
    except (ValueError, RuntimeError) as error:
        parser.error(str(error))
