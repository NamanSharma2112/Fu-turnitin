"""Compares titles, and finds a record's title inside a printed reference."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from .guess import guess_title
from .models import Record
from .printed import Printed, canonical_words, content, without_edition
from .text import plain
from .wordlists import LANGUAGE_WORDS, OPPOSITES

_RETRACTED = re.compile(r"^\W*(?:retracted(?:\s+article)?|withdrawn|removed|temporary removal)\b\W*", re.I)
_CHAPTER_NUMBER = re.compile(r"^\s*(?:chapter\s+\w+\s*[.:–-]?\s+|\d{1,3}\.\s+)", re.I)
_SUBTITLE = re.compile(r"\s*(?::|\s[-–—]\s|\?|\.\s|;)\s*")
_STOP = re.compile(r"""[.?!:;,"“”„«»()\[\]/|\n]|\s[-–—]+\s|[‘’']\s|\s[‘’']""")
_VENUE_FOLLOWS = re.compile(r"(?:[^\W\d_a-z]\w*\.?,?\s+){1,6}\d")
_Edit = tuple[list[str], list[str]]


class Title(Enum):
    SAME = 3
    SIMILAR = 2
    DIFFERENT = 1


@dataclass
class TitleMatch:
    verdict: Title
    printed: str = ""
    span: tuple[int, int] | None = None  # where it stands in the printed words
    generic: bool = True  # too short to point to one work
    partial: bool = False  # the record's title says more than the printed one
    subtitle_unknown: bool = False  # the printed title says more than the record's


def match_title(printed: Printed, record: Record) -> TitleMatch:
    titles = (record.title, *record.other_titles)
    options = [o for recorded in titles for o in _compare_versions(printed, recorded, record.venue or "")]
    if not options:
        return TitleMatch(Title.DIFFERENT)
    return max(options, key=lambda o: (o[0].verdict.value, o[1], len(o[0].printed)))[0]


def _compare_versions(printed: Printed, recorded: str, venue: str) -> list[tuple[TitleMatch, float]]:
    """A reference may fairly print a title as recorded, or leave out its subtitle or chapter number."""
    title = without_edition(_RETRACTED.sub("", plain(recorded)))
    versions = [canonical_words(title), canonical_words(_CHAPTER_NUMBER.sub("", title))]
    full = [o for words in versions if words and (o := _compare_one(printed, words))]
    if any(o[0].verdict is Title.SAME for o in full):
        return full
    full = [(_as_part(printed, match, versions[0]) or match, agreement) for match, agreement in full]
    main = canonical_words(main_title(title))
    if len(content(main)) >= 2 and main not in versions and (short := _compare_one(printed, main)):
        match, agreement = short
        subtitle = versions[0][len(main) :]
        if match.verdict is Title.SAME and (
            match.subtitle_unknown
            or _prints_part_of(printed, match.span, subtitle)
            or (len(content(subtitle)) >= 2 and _goes_on(printed, match.span, venue))
        ):
            # Both have a subtitle, and they aren't the same.
            match = TitleMatch(Title.SIMILAR, _with_subtitle(printed, match), match.span, match.generic)
        full.append((match, agreement))
    return full


def _prints_part_of(printed: Printed, title: tuple[int, int] | None, subtitle: list[str]) -> bool:
    """Whether some of the words of a subtitle follow the main title in print."""
    if title is None or not content(subtitle):
        return False
    following = printed.words[title[1] : title[1] + len(subtitle) + 3]
    wanted = set(content(subtitle))
    return len(wanted & set(following)) >= 0.4 * len(wanted)


def _goes_on(printed: Printed, title: tuple[int, int] | None, venue: str) -> bool:
    """Whether the printed title says more after these words, going by the usual layouts.

    Official papers need this: many begin with "Communication from the Commission to the European Parliament".
    """
    guess = guess_span(printed)
    if title is None or guess is None or not guess[0] <= title[0] < guess[1]:
        return False
    known = set(canonical_words(venue))
    return sum(w not in known and not w.isdigit() for w in content(printed.words[title[1] : guess[1]])) >= 3


def _with_subtitle(printed: Printed, match: TitleMatch) -> str:
    if match.span is None:
        return match.printed
    _, end = _widen(printed, match.span[1], match.span[1] + 1) if match.span[1] < len(printed.words) else match.span
    return printed.show(match.span[0], end)


def _as_part(printed: Printed, match: TitleMatch, recorded: list[str]) -> TitleMatch | None:
    """Some records run the title together with a series name, a translation or a note about funding."""
    own = canonical_words(without_edition(match.printed))
    guess = guess_title(printed.reference)
    for words, shown, span in ((own, match.printed, match.span), (canonical_words(guess), guess, None)):
        if len(content(words)) < 4 or len(recorded) <= len(words):
            continue
        for start in range(len(recorded) - len(words) + 1):
            end = start + len(words)
            if recorded[start][0] == words[0][0] and not edits(words, recorded[start:end]):
                found = span or (None if printed.reference.title else _closest(printed.words, words))
                if _prints_part_of(printed, found, recorded[end:]):
                    return None  # the title goes on in print, and differently
                return TitleMatch(Title.SAME, shown, found, _is_generic(words), partial=True)
    return None


def main_title(title: str) -> str:
    return _SUBTITLE.split(title.strip(), maxsplit=1)[0]


def _judge(printed: list[str], recorded: list[str]) -> tuple[Title, float]:
    differing = edits(printed, recorded)
    size = max(len(content(printed)), len(content(recorded)), 1)
    agreement = 1 - sum(max(len(a), len(b)) for a, b in differing) / size
    return (Title.SAME if not differing else Title.SIMILAR if agreement >= 0.6 else Title.DIFFERENT), agreement


def _is_generic(words: list[str]) -> bool:
    return len(content(words)) < 4 and sum(map(len, words)) < 22


def _compare_one(printed: Printed, recorded: list[str]) -> tuple[TitleMatch, float] | None:
    if title := printed.reference.title:
        full = canonical_words(without_edition(title))
        short = canonical_words(main_title(title))
        verdict, agreement = _judge(full, recorded)
        if verdict is not Title.SAME and len(content(short)) >= 2 and _judge(short, recorded)[0] is Title.SAME:
            return TitleMatch(Title.SAME, title, None, _is_generic(short), subtitle_unknown=True), 1.0
        return TitleMatch(verdict, title, None, _is_generic(full)), agreement
    window = _window(printed, recorded)
    if window is None:
        return None
    start, end = _widen(printed, *window)
    words = printed.words[start:end]
    verdict, agreement = _judge(words, recorded)
    after = printed.gap(end - 1) if end < len(printed.words) else ""
    more = verdict is Title.SAME and (":" in after or bool(re.search(r"\s[-–—]\s", after)))
    return TitleMatch(verdict, printed.show(start, end), (start, end), _is_generic(words), False, more), agreement


def _closest(words: list[str], wanted: list[str]) -> tuple[int, int] | None:
    """The stretch of `words` most like `wanted`."""
    target, joined = " ".join(wanted), " ".join(words)
    if len(target) < 3 or len(target) > len(joined) + 3:
        return None
    if len(wanted) == 1:
        return next(((i, i + 1) for i, w in enumerate(words) if w == target), None)
    found = fuzz.partial_ratio_alignment(target, joined, score_cutoff=55)
    if found is None:
        return None
    starts, at = [], 0
    for word in words:
        starts.append(at)
        at += len(word) + 1
    first = max((i for i, s in enumerate(starts) if s <= found.dest_start + 1), default=0)
    last = max((i for i, s in enumerate(starts) if s < found.dest_end - 1), default=first)
    return first, last + 1


def _window(printed: Printed, recorded: list[str]) -> tuple[int, int] | None:
    """Where the recorded title stands in the reference, to the exact word."""
    if exact := _ignoring_spaces(printed.words, "".join(recorded)):
        return exact
    near = _closest(printed.words, recorded)
    if near is None or len(recorded) == 1:
        return near
    first, last = near
    options = []
    for start in range(max(0, first - 2), first + 5):
        for end in range(max(start + 1, last - 4), min(len(printed.words), last + 2) + 1):
            # Between equally close stretches, take the one that doesn't run across a full stop or a quotation mark.
            stops = sum(bool(re.search(r'[.,?!)(“”"]', printed.gap(i))) for i in range(start, end - 1))
            distance = Levenshtein.distance(printed.words[start:end], recorded)
            options.append((distance, stops, abs(start - first) + abs(end - last), start, end))
    return min(options)[-2:] if options else None


def _ignoring_spaces(words: list[str], wanted: str) -> tuple[int, int] | None:
    """Finds a title even if text copied from a PDF has stray spaces or hyphens inside its words."""
    at = "".join(words).find(wanted) if len(wanted) >= 12 else -1
    if at < 0:
        return None
    start = end = None
    position = 0
    for i, word in enumerate(words):
        if position == at:
            start = i
        position += len(word)
        if position == at + len(wanted):
            end = i + 1
    return (start, end) if start is not None and end is not None else None


def _widen(printed: Printed, start: int, end: int) -> tuple[int, int]:
    """Carry on to where the printed title really stops.

    Without this, the invented title "Deep learning for crop insurance" would match the real paper "Deep learning".
    """
    first, last = start, end
    while last < len(printed.words) and last - end < 25:
        rest = printed.text[printed.tokens[last].start :][:60]
        if _STOP.search(printed.gap(last - 1)) or printed.words[last].isdigit() or _VENUE_FOLLOWS.match(rest):
            break
        last += 1
    while first > 0 and start - first < 25:
        before = printed.show(first - 1, first)
        if _STOP.search(printed.gap(first - 1)) or before.isdigit() or (len(before) <= 3 and before.isupper()):
            break
        first -= 1
    return first, last


def edits(printed: list[str], recorded: list[str]) -> list[_Edit]:
    """The stretches where two titles really differ, leaving out small words, spelling and spacing."""
    blocks: list[_Edit] = []
    adjoining = False
    for op in Levenshtein.opcodes(printed, recorded):
        a, b = printed[op.src_start : op.src_end], recorded[op.dest_start : op.dest_end]
        if op.tag == "equal":
            adjoining = False
            continue
        if adjoining:
            blocks[-1] = (blocks[-1][0] + a, blocks[-1][1] + b)
        else:
            blocks.append((a, b))
        adjoining = True
    return [(content(a), content(b)) for a, b in blocks if not _same_words(a, b)]


def _same_words(a: list[str], b: list[str]) -> bool:
    for left, right in ((a, b), (content(a), content(b))):
        # "BRAF V600E" and "BRAFV600E", "in-stability" and "instability"
        if "".join(left) == "".join(right) or (len(left) == len(right) and all(map(_same_word, left, right))):
            return True
        if left and right and _same_word("".join(left), "".join(right)):
            return True
        extra = left or right
        if not (left and right) and all(re.fullmatch(r"1[5-9]\d\d|20\d\d", w) for w in extra):
            return True  # a year added to the title of a report
    return False


def _same_word(a: str, b: str) -> bool:
    """The same word in another spelling, with a typo, or in the plural."""
    if a == b or {a, b} == {"i", "1"}:
        return True
    if min(len(a), len(b)) == 1 and a[0] == b[0] and (a + b).isalpha():
        return True  # E. coli and Escherichia coli
    if any(c.isdigit() for c in a + b) or min(len(a), len(b)) < 4 or a[0] != b[0]:
        return False
    if any((a.startswith(x) and b.startswith(y)) or (a.startswith(y) and b.startswith(x)) for x, y in OPPOSITES):
        return False
    short, long = sorted((a, b), key=len)
    if long.startswith(short) and len(long) - len(short) <= 3:
        return True
    if sorted(a) == sorted(b):
        return True  # centre and center, form and from
    if len(short) == 4:
        return len(long) == 5 and Levenshtein.distance(a, b) == 1  # srum, serum
    return Levenshtein.distance(a, b) <= (1 if len(short) < 8 else 2)  # centre, center


def _language(words: list[str]) -> str | None:
    counts = {code: sum(w in small for w in words) for code, small in LANGUAGE_WORDS.items()}
    best = max(counts, key=lambda code: counts[code])
    return best if counts[best] >= 2 and list(counts.values()).count(counts[best]) == 1 else None


def in_another_language(printed: str, recorded: str) -> bool:
    a, b = canonical_words(printed), canonical_words(recorded)
    one, other = _language(a), _language(b)
    if one and other:
        return one != other
    # An English title of any length has at least one of these small words.
    english = {"the", "of", "and", "for", "with", "by", "from", "to"}
    foreign, text = (a, printed) if other == "en" else (b, recorded)
    small = set().union(*(words for code, words in LANGUAGE_WORDS.items() if code != "en")) | {"la", "le", "de"}
    looks_foreign = not text.isascii() or len(small & set(foreign)) >= 2
    return "en" in (one, other) and len(foreign) >= 4 and not english & set(foreign) and looks_foreign


def guess_span(printed: Printed) -> tuple[int, int] | None:
    """Where the likeliest title stands, for a reference whose real title isn't known."""
    words = canonical_words(guess_title(printed.reference))
    return _closest(printed.words, words) if len(content(words)) >= 3 else None
