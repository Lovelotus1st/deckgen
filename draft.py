#!/usr/bin/env python3
"""Turn a plain-text outline or script into an editable Deck Generator JSON draft."""
import argparse
import json
import pathlib
import re


HEADING = re.compile(r'^(?:#{1,3}\s+|slide\s+\d+\s*:\s*|\d+[.)]\s+)(.+)$', re.I)
TITLE = re.compile(r'^title\s*:\s*(.+)$', re.I)
LIST_MARKER = re.compile(r'^(?:[-*+•]\s+|\d+[.)]\s+)')


def _slug(text, index, used):
    base = re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-') or 'slide-%d' % index
    candidate, suffix = base, 2
    while candidate in used:
        candidate = '%s-%d' % (base, suffix)
        suffix += 1
    used.add(candidate)
    return candidate


def _script_title(text):
    first = re.split(r'(?<=[.!?])\s+', text.strip(), maxsplit=1)[0]
    return first if len(first) <= 58 else first[:55].rsplit(' ', 1)[0] + '…'


def parse_outline(text, default_title='Untitled deck'):
    lines = [line.rstrip() for line in text.replace('\r\n', '\n').replace('\r', '\n').split('\n')]
    deck_title = default_title
    content = []
    sections, current = [], None
    for line in lines:
        title_match = TITLE.match(line.strip())
        if title_match and not sections and current is None:
            deck_title = title_match.group(1).strip() or deck_title
            continue
        heading = HEADING.match(line.strip())
        if heading:
            if current is not None:
                sections.append(current)
            current = {'title': heading.group(1).strip(), 'lines': []}
        elif current is not None:
            current['lines'].append(line.strip())
        else:
            content.append(line.strip())
    if current is not None:
        sections.append(current)

    if sections and content:
        preamble = '\n'.join(line for line in content if line)
        if preamble:
            sections.insert(0, {'title': _script_title(preamble), 'lines': [preamble]})
    elif not sections:
        paragraphs, paragraph = [], []
        for line in content:
            if line:
                paragraph.append(line)
            elif paragraph:
                paragraphs.append(paragraph)
                paragraph = []
        if paragraph:
            paragraphs.append(paragraph)
        for paragraph in paragraphs:
            raw_lines = [part.strip() for part in paragraph if part.strip()]
            cleaned = [LIST_MARKER.sub('', part) for part in raw_lines]
            if len(cleaned) > 1 and all(LIST_MARKER.match(part) for part in raw_lines):
                heading = cleaned[0]
                narration = ' '.join(cleaned)
            else:
                narration = ' '.join(cleaned)
                heading = _script_title(narration)
            sections.append({'title': heading, 'lines': [narration]})

    if not sections:
        if deck_title != default_title:
            sections.append({'title': deck_title, 'lines': [deck_title]})
        else:
            raise ValueError('The outline or script is empty; add slide headings or text.')

    used, slides, timeline = set(), [], []
    for index, section in enumerate(sections, 1):
        parts = [LIST_MARKER.sub('', line).strip() for line in section['lines'] if line.strip()]
        narration = ' '.join(parts) or section['title']
        slide_id = _slug(section['title'], index, used)
        blocks = [{'type': 'text', 'text': '\n'.join(parts)}] if parts else []
        slide = {'id': slide_id, 'title': section['title']}
        if blocks:
            slide['blocks'] = blocks
        slides.append(slide)
        step = {'voice': narration, 'show': ['title'] + (['b0'] if blocks else [])}
        timeline.append({'slide': slide_id, 'steps': [step]})
    return {'title': deck_title, 'slides': slides, 'timeline': timeline}


def draft_file(source, output, title=None):
    source = pathlib.Path(source)
    output = pathlib.Path(output)
    deck = parse_outline(source.read_text(encoding='utf-8-sig'), title or source.stem)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(deck, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('text_file', help='plain-text outline, Markdown outline, or script')
    parser.add_argument('-o', '--output', required=True, help='path for the draft deck JSON')
    parser.add_argument('--title', help='deck title override')
    args = parser.parse_args()
    try:
        print('wrote', draft_file(args.text_file, args.output, args.title))
    except OSError as error:
        parser.error(str(error))
