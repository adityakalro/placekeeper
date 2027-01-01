"""Offline EPUB/KFX text matching. No network access or progress writes.

Amazon's legacy sidecar coordinates are NOT KFX character positions. The
location bridge below is experimental and must be validated for each document.
"""
from __future__ import annotations

import argparse
from array import array
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import compress
import json
from pathlib import Path
import re
import unicodedata
from zipfile import ZipFile

from placekeeper.mapping.epub import body, package, text_runs
from placekeeper.storage import file_sha256


PUNCTUATION = {'’': "'", '‘': "'", '“': '"', '”': '"', '\u00ad': ''}


ASCII_WHITESPACE = bytes(code for code in range(128) if chr(code).isspace())
ASCII_KEEP_MASK = bytes(not chr(code).isspace() for code in range(256))
MIXED_TEXT_SPANS = re.compile(r'[\x00-\x7f]+|[^\x00-\x7f]')


def ascii_spans(text, start):
    # Cap temporary byte strings for EPUBs with very large text nodes.
    for offset in range(0, len(text), 65536):
        raw = text[offset:offset+65536].encode('ascii')
        value = raw.translate(None, ASCII_WHITESPACE)
        if value:
            positions = range(start+offset, start+offset+len(raw))
            if len(value) != len(raw):
                positions = compress(positions, raw.translate(ASCII_KEEP_MASK))
            yield value.decode('ascii'), positions


def normalized_spans(text):
    if text.isascii():
        yield from ascii_spans(text, 0)
        return
    for match in MIXED_TEXT_SPANS.finditer(text):
        value = match[0]
        if value.isascii():
            yield from ascii_spans(value, match.start())
        else:
            folded = ''.join(PUNCTUATION.get(char, char)
                             for char in unicodedata.normalize('NFKC', value)
                             if not char.isspace())
            if folded:
                yield folded, (match.start(),) * len(folded)


@dataclass
class TextIndex:
    text: str
    coordinates: Sequence

    @classmethod
    def make(cls, runs, *, include_text=True):
        chunks, coordinates = [], Coordinates()
        for text, coordinate in runs:
            relative = isinstance(coordinate, int)
            first = coordinate if relative else coordinate(0)
            string = isinstance(first, str)
            if coordinates.string is None:
                coordinates.string = string
                coordinates.relative = relative
                if string or relative:
                    coordinates.values = array('H')
            elif (coordinates.string, coordinates.relative) != (string, relative):
                raise ValueError('Mixed coordinate domains')
            if string:
                prefix, zero = first.rsplit('.', 1)
                if zero != '0' or coordinate(1) != prefix + '.1':
                    raise ValueError('Unsupported text-node coordinate function')
            start = len(coordinates)
            if (string or relative) and len(text) > 65536 and coordinates.values.typecode == 'H':
                coordinates.values = array('I', coordinates.values)
            run_chunks = []
            check_range = relative and (first < 0 or first + len(text) > 2**64)
            for value, offsets in normalized_spans(text):
                if include_text:
                    run_chunks.append(value)
                if check_range:
                    offsets = tuple(offsets)
                    if not 0 <= first + offsets[0] <= first + offsets[-1] < 2**64:
                        raise OverflowError('KFX coordinate is out of range')
                if string or relative:
                    coordinates.values.extend(offsets)
                else:
                    for offset in offsets:
                        position = coordinate(offset)
                        try:
                            coordinates.values.append(position)
                        except OverflowError:
                            if position < 0 or coordinates.values.typecode != 'I':
                                raise
                            coordinates.values = array('Q', coordinates.values)
                            coordinates.values.append(position)
            if include_text:
                chunks.append(''.join(run_chunks))
            if len(coordinates) > start and (string or relative):
                coordinates.starts.append(start)
                if string:
                    coordinates.prefixes.append(prefix)
                    coordinates.nodes[prefix] = (start, len(coordinates))
                else:
                    coordinates.bases.append(first)
        return cls(''.join(chunks), coordinates)

    def unique_match(self, other, index):
        # Require substantial context; grow in both directions for repeated
        # passages. Never silently select the first occurrence.
        for radius in (100, 250, 750, 2000):
            start, end = max(0, index-radius), min(len(self.text), index+radius)
            needle = self.text[start:end]
            if len(needle) < 40:
                continue
            found = other.text.find(needle)
            if found >= 0 and other.text.find(needle, found+1) < 0:
                return found + index-start
        raise ValueError('No unique exact text context; mapping needs review')

    def mutual_match(self, other, index):
        """Require the selected passage to identify the same source position."""
        matched = self.unique_match(other, index)
        if other.unique_match(self, matched) != index:
            raise ValueError('Passage does not match uniquely in both editions')
        return matched


class Coordinates(Sequence):
    """Compact integers plus one XPath prefix per text node.

    Avoid retaining millions of Python strings on the Pi Zero. XPath lookup is
    a node lookup and bounded binary search, rather than a full-book scan.
    """
    def __init__(self):
        self.values=array('I')
        self.starts=[]
        self.prefixes=[]
        self.nodes={}
        self.string=None
        self.relative=False
        self.bases=[]

    def __len__(self):return len(self.values)

    def __getitem__(self,index):
        if isinstance(index,slice):
            return [self[i] for i in range(*index.indices(len(self)))]
        if index<0:index+=len(self)
        if not 0<=index<len(self):raise IndexError('Coordinate index out of range')
        value=self.values[index]
        if not self.string and not self.relative:return value
        node=bisect_right(self.starts,index)-1
        if self.relative:return self.bases[node]+value
        return f'{self.prefixes[node]}.{value}'

    def __eq__(self,other):
        return isinstance(other,Sequence) and len(self)==len(other) and all(a==b for a,b in zip(self,other))

    def index(self,value,start=0,stop=None):
        stop=len(self) if stop is None else min(stop,len(self))
        if self.string:
            try:
                prefix,offset=value.rsplit('.',1)
                if int(offset)<0:raise ValueError('Negative text offset')
                low,high=self.nodes[prefix]
                index=bisect_left(self.values,int(offset),max(start,low),min(stop,high))
                if index<min(stop,high) and self.values[index]==int(offset):return index
            except (ValueError,KeyError,AttributeError):pass
            raise ValueError('Coordinate is absent')
        if self.relative:
            return super().index(value, start, stop)
        return self.values.index(value,start,stop)

    def at_or_after(self,value):
        prefix,offset=value.rsplit('.',1)
        if int(offset)<0:raise ValueError('Negative text offset')
        if prefix not in self.nodes:raise ValueError('XPointer text node is absent')
        low,high=self.nodes[prefix]
        index=bisect_left(self.values,int(offset),low,high)
        if index>=high:raise ValueError('XPointer offset exceeds text node')
        return index

    def __contains__(self,value):
        try:self.index(value);return True
        except ValueError:return False


def epub_index(path, *, include_text=True):
    def runs():
        with ZipFile(path) as z:
            _, _, _, files = package(z)
            for fragment, filename in enumerate(files, 1):
                prefix = f'/body/DocFragment[{fragment}]/body'
                for xpath, text in text_runs(body(z, filename), prefix):
                    yield text, lambda offset, path=xpath: f'{path}.{offset}'
    return TextIndex.make(runs(), include_text=include_text)


def kfx_index(path):
    data = json.loads(Path(path).read_text())['data']
    positions = [r['position'] for r in data if r['type'] == 1]
    if positions != sorted(positions):
        raise ValueError('KFX content is not in monotonic reading order')
    return TextIndex.make((r['content'], r['position'])
                          for r in data if r['type'] == 1)


def epub_position_details(path, xpointer):
    """Protocol fallback: spine byte weight times visible chapter text fraction.

The XPath remains authoritative. This is a layout-independent estimate for
firmware that has not built a pagination cache for the destination chapter.
"""
    match = re.fullmatch(r'/body/DocFragment\[(\d+)\]/body(.*)/text\(\)\[(\d+)\]\.(\d+)', xpointer)
    if not match:
        raise ValueError('Unsupported EPUB XPointer')
    fragment, ancestry, node, offset = match.groups()
    spine_index, node, offset = int(fragment)-1, int(node), int(offset)
    with ZipFile(path) as z:
        _, _, _, spine = package(z)
        if not 0 <= spine_index < len(spine):
            raise ValueError('Spine index is absent')
        sizes = [z.getinfo(href).file_size for href in spine]
        chapter = body(z, spine[spine_index])
    target = f'/body{ancestry}/text()[{node}]'
    before, found = 0, None
    for xpath, text in text_runs(chapter, '/body'):
        if xpath == target:
            if offset > len(text):
                raise ValueError('Text offset exceeds node length')
            found = before+offset
        before += len(text)
    total_size = sum(sizes)
    if found is None or not before or not total_size:
        raise ValueError('No visible text at the requested coordinate')
    fraction = found/before
    return {'spine': spine_index, 'visible_text_offset': found,
            'chapter_text_fraction': fraction,
            'percentage': (sum(sizes[:spine_index])+sizes[spine_index]*fraction)/total_size,
            'percentage_method': 'EPUB spine XHTML byte weights and chapter visible-text fraction; fallback only'}


def anchor_from_percentage(path, coordinates, fraction):
    """Estimate a readable anchor using the same spine weights as epub_position_details."""
    if not coordinates:
        raise ValueError('EPUB has no readable text')
    if fraction == 1:
        return len(coordinates) - 1
    with ZipFile(path) as archive:
        _, _, _, spine = package(archive)
        sizes = [archive.getinfo(href).file_size for href in spine]
        remaining = fraction * sum(sizes)
        for fragment, (href, size) in enumerate(zip(spine, sizes), 1):
            if remaining >= size:
                remaining -= size
                continue
            chapter = body(archive, href)
            prefix = f'/body/DocFragment[{fragment}]/body'
            runs = [(xpath, len(text)) for xpath, text in text_runs(chapter, prefix)]
            offset = int(remaining / size * sum(length for _, length in runs))
            for xpath, length in runs:
                if offset < length and xpath in coordinates.nodes:
                    low, high = coordinates.nodes[xpath]
                    index = bisect_left(coordinates.values, offset, low, high)
                    if index < high:
                        return index
                offset = max(0, offset - length)
            # A blank chapter or trailing whitespace maps to the next readable run.
            remaining = 0
    return len(coordinates) - 1


class Mapper:
    def __init__(self, epub, content, locations, *, epub_text=None, kfx_text=None):
        self.epub = epub_index(epub) if epub_text is None else epub_text
        self.kfx = kfx_index(content) if kfx_text is None else kfx_text
        self.identical = self.epub.text == self.kfx.text
        self.locations = json.loads(Path(locations).read_text())
        self.starts = [r['position'] for r in self.locations]
        if self.starts != sorted(self.starts):
            raise ValueError('Location positions must be monotonic')
        if [r['location'] for r in self.locations] != list(range(1, len(self.locations)+1)):
            raise ValueError('Location table has missing location numbers')

    def from_xpointer(self, xpointer):
        # Skip whitespace within the same text node.
        index = self.epub.coordinates.at_or_after(xpointer)
        matched = index if self.identical else self.epub.mutual_match(self.kfx, index)
        pid = self.kfx.coordinates[matched]
        location = bisect_right(self.starts, pid)
        if not location:
            raise ValueError('Position precedes location table')
        lower = (location-1)*150
        return {'xpointer': xpointer, 'kfx_position': pid, 'kindle_location': location,
                'sidecar_range': [lower, lower+149],
                'suggested_forward_position': lower+149,
                'precision': 'location bucket; legacy sidecar bridge requires document validation'}

    def from_sidecar(self, position):
        if position < 0:
            raise ValueError('Negative position')
        location = position//150+1
        if location > len(self.locations):
            raise ValueError('Position exceeds location table')
        # A legacy location bucket does not expose a precise intra-location
        # offset. Select its first real text character, avoiding false precision.
        pid = self.starts[location-1]
        index = bisect_right(self.kfx.coordinates, pid-1)
        if index >= len(self.kfx.coordinates):
            raise ValueError('No text at this location')
        matched = index if self.identical else self.kfx.mutual_match(self.epub, index)
        return {'sidecar_position': position, 'kindle_location': location,
                'xpointer': self.epub.coordinates[matched],
                'precision': 'start of location bucket'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--epub', required=True, type=Path)
    parser.add_argument('--content', required=True, type=Path)
    parser.add_argument('--locations', required=True, type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--xpointer')
    group.add_argument('--sidecar', type=int)
    args = parser.parse_args()
    mapper = Mapper(args.epub, args.content, args.locations)
    result = mapper.from_xpointer(args.xpointer) if args.xpointer else mapper.from_sidecar(args.sidecar)
    result['fingerprints'] = {name: file_sha256(path)
                              for name, path in [('epub', args.epub), ('content', args.content), ('locations', args.locations)]}
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
