"""Align ordered, bounded sections in EPUB, audiobook and Kindle coordinates."""
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from difflib import SequenceMatcher
import re
import unicodedata

MAP_VERSION = 2
_SMALL = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split()
_TENS = dict(zip('twenty thirty forty fifty sixty seventy eighty ninety'.split(), range(20, 100, 10)))
_ROMAN = re.compile(r'x{0,3}(?:ix|iv|v?i{0,3})')
_SEPARATOR = re.compile(r'\s+-\s+|\s*[–—]\s*|:\s+(?=chapter\s)', re.I)


def _number(token):
    if token.isdecimal():
        return int(token)
    if token in _SMALL:
        return _SMALL.index(token)
    words = token.replace('-', ' ').split()
    if words and words[0] in _TENS:
        if len(words) == 1:
            return _TENS[words[0]]
        if len(words) == 2 and words[1] in _SMALL[1:10]:
            return _TENS[words[0]] + _SMALL.index(words[1])
    if token and _ROMAN.fullmatch(token):
        return token.count('x')*10 + token.count('v')*5 + token.count('i') - 2*int('iv' in token or 'ix' in token)


def _words(text):
    return ' '.join(re.findall(r'[^\W_]+', unicodedata.normalize('NFKC', text).casefold()))


def chapter_key(label):
    """Preserve the kind of a numbered section, ignoring its subtitle."""
    label = unicodedata.normalize('NFKC', label).casefold().strip()
    chapter = re.search(r'\bchapter\s+', label)
    if chapter:
        label = label[chapter.start():]
    match = re.match(r'(chapter|part|book|section)\s+#?\s*([\w-]+(?:\s+(?:one|two|three|four|five|six|seven|eight|nine)\b)?)', label)
    if match:
        number = _number(match[2])
        if number is not None:
            return f'{match[1]} {number}'
    number = _number(label)
    if number is not None:
        return f'chapter {number}'
    special = re.match(r'^(prologue|epilogue)\b(?:[.:–—-]|$)', label)
    if special:
        return special[1]
    # A named series can have subtitles or a "#". Keep decimals like "2.0" intact.
    named = re.fullmatch(r'(.+?)\s+#?\s*(\d+)(?:(?:\s*[:–—]|\.\s+).*)?', label)
    if named:
        prefix, value = named.groups()
        return f'{_words(prefix)} {int(value)}'
    return _words(label)


@dataclass(frozen=True)
class Section:
    label: str
    parents: tuple
    key: str
    start: int
    end: int


def _sections(entries, limit, minimum=0):
    """Always end at the next native boundary, including unmatched sections."""
    result = []
    for item in reversed(entries):
        label, start, *path = item
        if type(start) is not int or not minimum <= start <= limit:
            raise ValueError('Invalid section order or position')
        if start == limit:
            if not result:
                raise ValueError('Empty final section')
            # Nested TOCs can point the container and first child at one offset.
            continue
        parents = tuple(chapter_key(name) for name in (path[0] if path else ()))
        parts = [chapter_key(part) for part in _SEPARATOR.split(label)]
        # A dash can introduce a child section or a subtitle. Prefer the
        # explicit chapter token, then the last numbered non-container label.
        leaf = next((i for i, part in enumerate(parts) if part.startswith('chapter ')), None)
        if leaf is None:
            leaf = next((i for i in reversed(range(len(parts)))
                         if parts[i] in ('prologue', 'epilogue') or
                         (not parts[i].startswith(('part ', 'book ')) and re.search(r' \d+$', parts[i]))),
                        len(parts)-1)
        parents += tuple(parts[:leaf])
        key = parts[leaf]
        result.append(Section(label, parents, key, start, limit))
        limit = start
    return result[::-1]


def _groups(sections):
    result = defaultdict(list)
    for section in sections:
        if section.parents:
            result[section.parents].append(section.key)
    return result


def _parent_aliases(left, right):
    """Permit a spelling variation only with a unique, ordered group of children."""
    a, b = _groups(left), _groups(right)
    def signatures(groups):
        return Counter(tuple(keys) for keys in groups.values())
    ac, bc = signatures(a), signatures(b)
    candidates = {tuple(keys): name for name, keys in b.items()}
    aliases = {}
    for name, keys in a.items():
        sequence = tuple(keys)
        if name in b or len(set(keys)) < 3 or ac[sequence] != 1 or bc[sequence] != 1:
            continue
        other = candidates[sequence]
        if (other not in a and name[:-1] == other[:-1]
                and SequenceMatcher(None, name[-1], other[-1]).ratio() >= 0.9):
            aliases[name] = other
    return aliases


def _pairs(left, right):
    def numbered(sections):
        return [s.key for s in sections if s.key.startswith('chapter ')]
    if numbered(left) != numbered(right):
        raise ValueError('Numbered chapter sequences differ')
    aliases = _parent_aliases(left, right)
    source, dest = defaultdict(list), defaultdict(list)
    for section in left:
        source[section.key].append(section)
    for section in right:
        dest[section.key].append(section)
    for key, group in source.items():
        matches = dest[key]
        if not key or len(group) != len(matches):
            continue
        for first, second in zip(group, matches):
            if first.parents and second.parents:
                if aliases.get(first.parents, first.parents) != second.parents:
                    if key.startswith('chapter '):
                        raise ValueError('Chapter parents differ')
                    continue
                if len(group) > 1 and not key.startswith('chapter '):
                    if (sum(s.parents == first.parents for s in group) != 1
                            or sum(s.parents == second.parents for s in matches) != 1):
                        continue
            elif len(group) > 1 and not key.startswith('chapter '):
                continue
            yield first, second


def _text_pairs(left, right):
    """Personal-document tables use original EPUB labels, even in legacy maps."""
    by_label = defaultdict(deque)
    for section in left:
        by_label[section.label].append(section)
    counts = Counter(s.label for s in right)
    if any(len(by_label[label]) != count for label, count in counts.items()):
        raise ValueError('Ambiguous text-verified section labels')
    pairs = []
    for other in right:
        original = by_label[other.label].popleft()
        if other.parents and original.parents != other.parents:
            raise ValueError('Text-verified parent changed')
        if pairs and original.start < pairs[-1][0].end:
            raise ValueError('Text-verified sections differ in order')
        pairs.append((original, other))
    return pairs


def _bounded_pairs(left, right, pairs):
    """Drop a range if only one edition has an intervening unmatched section."""
    def gaps(sections, matched):
        # A story title immediately before its first child is a container,
        # even when the other format includes the story only as a prefix.
        gaps_after = set()
        previous = None
        for i, section in enumerate(sections):
            if section.start in matched:
                previous = section.start
            elif (i+1 == len(sections)
                  or sections[i+1].parents != (*section.parents, section.key)):
                gaps_after.add(previous)
        return gaps_after

    ebook_gaps = gaps(left, {a.start for a, _ in pairs})
    other_gaps = gaps(right, {b.start for _, b in pairs})
    return [(a, b) for a, b in pairs if (a.start in ebook_gaps) == (b.start in other_gaps)]


class SectionMap:
    """Bidirectional section ranges. Never interpolate through a gap."""
    def __init__(self, entries, length, other, limit, *, minimum=0, verified=False):
        left = _sections(entries, length)
        right = _sections(other, limit, minimum)
        if verified:
            pairs = _text_pairs(left, right)
        else:
            pairs = sorted(_pairs(left, right), key=lambda p: p[0].start)
        generic = {'prologue', 'epilogue', 'introduction', 'preface', 'foreword', 'afterword',
                   'acknowledgments', 'contents', 'copyright', 'closing', 'opening', 'credits'}
        if len(pairs) < 2:
            raise ValueError('Too few matching sections')
        if any(prev[1].end > cur[1].start for prev, cur in zip(pairs, pairs[1:])):
            raise ValueError('Matched sections differ in order')
        pairs = _bounded_pairs(left, right, pairs)
        if not pairs or (not verified and all(a.key in generic for a, _ in pairs)):
            raise ValueError('No distinctive sections have reliable boundaries')
        self.rows = [(a.label, a.start, a.end, b.start, b.end) for a, b in pairs]
        matched_left = {a.start for a, _ in pairs}
        matched_right = {b.start for _, b in pairs}
        self.summary = {
            'unmatched': [s.label[:90] for s in left if s.start not in matched_left][:12],
            'other_unmatched': [s.label[:90] for s in right if s.start not in matched_right][:12],
            'matched': len(pairs), 'total': len(left), 'other_total': len(right),
            'coverage': round(sum(a.end-a.start for a, _ in pairs)/length, 5),
            'other_coverage': round(sum(b.end-b.start for _, b in pairs)/(limit-minimum), 5),
            'method': 'text' if verified else 'headings',
        }

    def contains_pair(self, anchor, location):
        return any(first <= anchor < last and start <= location < end
                   for _, first, last, start, end in self.rows)

    def convert(self, value, *, reverse=False, nearest=False):
        for label, first, last, start, end in self.rows:
            if reverse:
                first, last, start, end = start, end, first, last
            if first <= value < last:
                numerator = (value-first)*(end-start)
                step = round(numerator/(last-first)) if nearest else numerator//(last-first)
                return min(end-1, start+step), label
        raise ValueError('Position is outside the matched sections')
