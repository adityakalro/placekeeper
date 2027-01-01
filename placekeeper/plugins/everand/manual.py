"""User-entered edition boundaries and checkpoints. No network or sync journal."""
import json
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from placekeeper.mapping.chapters import epub_entries
from placekeeper.mapping.sections import MAP_VERSION, SectionMap
from placekeeper.mapping.text import epub_index
from placekeeper.plugins.library.storage import book_path
from placekeeper.storage import file_sha256, private_json

FORMATS = ('ebook', 'audio')


def boundaries(kind, toc):
    if not isinstance(toc, str) or not toc.strip():
        raise ValueError('Enter the complete section list in order.')
    entries = []
    start = 0
    for line in toc.strip().splitlines():
        label = line.strip()
        length = 10000  # basis points within one ebook section
        if kind == 'audio':
            seconds, _, label = label.partition(' ')
            if not seconds.isascii() or not seconds.isdecimal() or len(seconds) > 6 or not int(seconds):
                raise ValueError('Start each audio line with the positive duration in seconds and a space.')
            length = int(seconds)
        if not label.strip() or len(label) > 256 or len(entries) >= 500:
            raise ValueError('Use up to 500 nonempty headings of at most 256 characters.')
        entries.append((label.strip(), start))
        start += length
    return entries, start


def describe(kind, entries, native):
    index = max(i for i, (_, start) in enumerate(entries) if start <= native)
    label, start = entries[index]
    offset = native - start
    value = f'{offset}s' if kind == 'audio' else f'{offset / 100:g}%'
    return f'{index + 1}. {label} · {value} into section'


def handle(root, data):
    path = book_path(root, data.get('id'))
    if not path.is_file():
        raise ValueError('EPUB missing. Upload the matching edition and reopen the book.')
    state = path.with_name('everand.json')
    saved = json.loads(state.read_text()) if state.exists() else {}
    action = data.get('action')
    if action == 'open':
        return {'saved': saved}
    kind = data.get('format')
    if kind not in FORMATS or action not in ('save', 'clear', 'preview', 'headings'):
        raise ValueError('Choose an ebook or audiobook checkpoint.')
    if action == 'clear':
        saved.pop(kind, None)
        private_json(state, saved)
        return {'saved': saved}
    if action != 'headings' and data.get('confirmed') is not True:
        raise ValueError('Check access, edition and section order in Everand first.')
    if file_sha256(path)[:32] != data['id']:
        raise ValueError('The EPUB changed. Upload the matching edition again.')
    try:
        coordinates = epub_index(path, include_text=False).coordinates
        local = epub_entries(path, coordinates, hierarchy=True)
    except (AttributeError, BadZipFile, KeyError, IndexError, ParseError, StopIteration, TypeError,
            RuntimeError, ValueError):
        raise ValueError('Cannot map this EPUB. Check its text and table of contents.') from None
    if action == 'headings':
        # A nested container may share its start with the first child.
        headings = {start: ' '.join(label.split()) for label, start, _ in local}
        if not headings or len(headings) > 500:
            raise ValueError('The EPUB needs between 1 and 500 readable section headings.')
        return {'headings': list(headings.values())}
    entries, limit = boundaries(kind, data.get('toc'))
    mapping = SectionMap(local, len(coordinates), entries, limit)
    result = {'summary': mapping.summary}
    if action == 'preview':
        other = saved.get('audio' if kind == 'ebook' else 'ebook')
        if other is None:
            raise ValueError('Save the other format first to preview a handoff.')
        if other.get('version') != MAP_VERSION:
            raise ValueError('Section mapping changed. Verify and save the source position again.')
        native, _ = mapping.convert(other['anchor'], nearest=True)
        return dict(result, target=describe(kind, entries, native))

    number = data.get('section')
    offset = data.get('offset')
    if type(number) is not int or not 1 <= number <= len(entries):
        raise ValueError('Enter the section number counting from 1 in your list.')
    start = entries[number - 1][1]
    end = entries[number][1] if number < len(entries) else limit
    if type(offset) is not int or not 0 <= offset < end - start:
        raise ValueError('Use elapsed seconds below the section duration or a percentage from 0 to 99.99.')
    native = start + offset
    anchor, label = mapping.convert(native, reverse=True)
    row = next(row for row in mapping.rows if row[1] <= anchor < row[2])
    percent = (anchor - row[1]) * 100 // (row[2] - row[1])
    saved[kind] = dict(version=MAP_VERSION, toc=data['toc'].strip(), section=number, offset=offset,
                       position=describe(kind, entries, native), anchor=anchor,
                       epub=f'{label} · about {percent}% into section', summary=mapping.summary)
    private_json(state, saved)
    return dict(result, saved=saved)
