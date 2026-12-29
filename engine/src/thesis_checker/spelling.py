"""Slips in a title that don't stop it from being recognised, but that the author will want to correct."""

from __future__ import annotations

import re

from rapidfuzz.distance import Levenshtein

from .models import Record
from .printed import canonical
from .text import Token, fold, plain, spell_out, tokens
from .titles import same_word

# British and American spellings are both right.
_BRITISH = [
    (re.compile(pattern), american)
    for pattern, american in [
        (r"our", "or"), (r"re(s?)$", r"er\1"), (r"(?<=[iy])s(?=[eia])", "z"), (r"ogue", "og"), (r"mme", "m"),
        (r"ll(?=ing|ed|er|or|ment|ful)", "l"), (r"(?<=def|lic|off)ence", "ense"), (r"dgement", "dgment"),
        (r"sulph", "sulf"), (r"grey", "gray"), (r"ageing", "aging"), (r"aluminium", "aluminum"),
    ]
]  # fmt: skip


def title_slips(printed: str, record: Record) -> list[tuple[str, str]]:
    """Words that are spelled differently, as printed and as recorded."""
    own = tokens(plain(printed))
    versions = [_compare(plain(printed), own, plain(title)) for title in (record.title, *record.other_titles)]
    return max(versions, key=lambda version: (version[0], -len(version[1])))[1]


def _compare(printed: str, own: list[Token], recorded: str) -> tuple[int, list[tuple[str, str]]]:
    """How many words are the same, and the slips."""
    theirs = tokens(recorded)
    equal, slips = 0, []
    for op in Levenshtein.opcodes([canonical(t.word) for t in own], [canonical(t.word) for t in theirs]):
        ours, others = own[op.src_start : op.src_end], theirs[op.dest_start : op.dest_end]
        if op.tag == "equal":
            equal += len(ours)
        elif len(ours) == len(others):
            pairs = [(printed[a.start : a.end], recorded[b.start : b.end]) for a, b in zip(ours, others, strict=True)]
            slips += [pair for pair in pairs if _is_slip(*pair)]
    return equal, slips


def _is_slip(printed: str, recorded: str) -> bool:
    if fold(printed) == spell_out(recorded) or spell_out(printed) == fold(recorded):
        return False  # Übung and Uebung
    a, b = canonical(fold(printed)), canonical(fold(recorded))
    if a == b or min(len(a), len(b)) < 4 or not same_word(a, b):
        return False
    if abs(len(a) - len(b)) > 2:  # half of a compound, as in "road map" and "roadmap"
        return False
    return _american(a) != _american(b)


def _american(word: str) -> str:
    for pattern, american in _BRITISH:
        word = pattern.sub(american, word)
    return word
