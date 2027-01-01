"""Approximate ebook/audio handoffs using matched chapter boundaries."""
from collections import defaultdict
import re
import unicodedata
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from placekeeper.mapping.epub import anchor_paths, body, package, resolve
from placekeeper.mapping.sections import SectionMap, chapter_key


def _toc_links(tree, html):
    parents = {child: node for node in tree.iter() for child in node}
    if html:
        items = tree.findall('.//{*}a')
        def link(item):
            return ''.join(item.itertext()).strip(), item.get('href')
    else:
        items = tree.findall('.//{*}navPoint')
        def link(item):
            return item.find('{*}navLabel/{*}text').text.strip(), item.find('{*}content').get('src')
    for item in items:
        ancestors = []
        node = parents.get(item)
        while node is not None:
            if html and node.tag.rsplit('}', 1)[-1] == 'li':
                parent = node.find('{*}a')
                if parent is None:
                    parent = node.find('{*}span')
                if parent is not None and parent is not item:
                    ancestors.append(link(parent)[0])
            elif not html and node.tag.rsplit('}', 1)[-1] == 'navPoint':
                ancestors.append(link(node)[0])
            node = parents.get(node)
        yield *link(item), tuple(reversed(ancestors))


def epub_entries(epub, coordinates, *, hierarchy=False):
    with ZipFile(epub) as book:
        opf_path, manifest, spine, files = package(book)
        fragments = {}
        for fragment, filename in enumerate(files, 1):
            fragments.setdefault(filename, fragment)
        nav = next((item for item in manifest.values() if 'nav' in item.get('properties', '').split()), None)
        toc_item = nav if nav is not None else manifest.get(spine.get('toc'))
        if toc_item is None:
            raise ValueError('EPUB has no supported table of contents')
        toc_path = resolve(opf_path, toc_item.get('href'))
        toc = ET.fromstring(book.read(toc_path))
        if nav is not None:
            navigation = next(n for n in toc.iter() if n.tag.rsplit('}', 1)[-1] == 'nav'
                and 'toc' in n.get('{http://www.idpf.org/2007/ops}type', '').split())
        links = _toc_links(navigation if nav is not None else toc, nav is not None)
        starts_by_path = {}
        for node, index in zip(coordinates.prefixes, coordinates.starts):
            while node and node not in starts_by_path:
                starts_by_path[node] = index
                node = node.rpartition('/')[0]
        anchors_by_file = {}
        entries = []
        for label, href, parents in links:
            path, _, anchor = href.partition('#')
            target_file = resolve(toc_path, path)
            if target_file not in fragments:
                continue
            fragment = fragments[target_file]
            prefix = f'/body/DocFragment[{fragment}]/body'
            if anchor:
                if target_file not in anchors_by_file:
                    paths = defaultdict(list)
                    for anchor_id, xpath in anchor_paths(body(book, target_file), prefix):
                        paths[anchor_id].append(xpath)
                    anchors_by_file[target_file] = paths
                found = anchors_by_file[target_file].get(unquote(anchor), ())
                if len(found) != 1:
                    raise ValueError('EPUB chapter anchor is ambiguous')
                prefix = found[0]
            start = starts_by_path.get(prefix)
            if start is None:
                if chapter_key(label).startswith('chapter '):
                    raise ValueError('EPUB chapter has no readable text')
                continue
            entries.append((label, start, parents) if hierarchy else (label, start))
    starts = [entry[1] for entry in entries]
    if starts != sorted(starts):
        raise ValueError('EPUB table of contents is not in reading order')
    return entries


class ChapterMap:
    def __init__(self, epub, coordinates, timing, *, aliases=None):
        entries = epub_entries(epub, coordinates, hierarchy=True)
        audio_entries = []
        prior = -1
        for label, start in timing['chapters']:
            if type(start) is not int or not prior <= start < timing['duration']:
                raise ValueError('Invalid audio boundary')
            prior = start
            # Libby repeats a chapter label when that chapter continues in a new file.
            continuation = re.search(r'\s+\(\d+:\d+(?::\d+)?\)$', label)
            if continuation:
                base = label[:continuation.start()]
                if audio_entries and unicodedata.normalize('NFKC', base).casefold() == unicodedata.normalize('NFKC', audio_entries[-1][0]).casefold():
                    continue
                raise ValueError('Audio continuation has no matching chapter')
            if audio_entries and audio_entries[-1][1] == start:
                raise ValueError('Audio sections share a start time')
            audio_entries.append((label, start))
        if aliases:
            labels = [label for label, _ in audio_entries]
            if any(labels.count(label) != 1 for label in aliases):
                raise ValueError('Manual track labels must be unique')
            audio_entries = [(aliases.get(label, label), start) for label, start in audio_entries]
        self.sections = SectionMap(entries, len(coordinates), audio_entries, timing['duration'])
        if aliases:
            self.sections.summary['method'] = 'manual'
        self.rows = self.sections.rows
        self.coordinates = coordinates

    def to_audio(self, xpointer):
        return self.sections.convert(self.coordinates.at_or_after(xpointer), nearest=True)

    def to_text(self, milliseconds):
        index, label = self.sections.convert(milliseconds, reverse=True)
        return self.coordinates[index], label
