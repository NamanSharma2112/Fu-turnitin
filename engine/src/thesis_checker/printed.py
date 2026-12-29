"""A reference as printed, prepared for looking things up in it."""

from __future__ import annotations

import re

from .models import Reference
from .text import Token, plain, tokens
from .wordlists import SAME_WORD, STOPWORDS

_ADDRESS = re.compile(r"(?:https?://|www\.)\S+|\bdoi\s*:?\s*10\.\S+|\b10\.\d{4,9}/\S+|\barxiv\s*:\s*\S+", re.I)
_BROKEN_WORD = re.compile(r"(?<=[^\W\d_])[-‐]\s+(?=[a-zß-ÿ])(?!(?:and|or|und|oder|et|ou|y|o|e|to)\b)")
_GLUED_YEAR = re.compile(r"(?<=[a-zß-ÿ]{3})(?=(?:19|20)\d\d\b)")
_PAGE_RANGE = re.compile(r"(?<![\d(])(\d{1,6})\s*[-–—‒±]\s*(\d{1,6})(?![\d)])")
_YEAR = re.compile(r"(?<![\d/.])(1[5-9]\d\d|20\d\d)(?=[a-z]?\b)(?!\d|/\d)")
_EDITION = re.compile(
    r"\(?\b(?:\d+\s?(?:st|nd|rd|th|\.)|first|second|third|fourth|fifth|rev(?:ised)?\.?|new)\s+(?:ed\b\.?|edition|aufl\w*\.?)"
    r"[^)]*\)?|\bedition\b|\baufl(?:age)?\b|\breprint(?:ed)?\b|\bed(?:ic|iç)[aã]o\b|\bedici[oó]n\b",
    re.I,
)
_EARLY_VERSION = re.compile(
    r"\b(?:arxiv|biorxiv|medrxiv|ssrn|psyarxiv|preprint|working paper|discussion paper|mimeo|manuscript|submitted|"
    r"in press|forthcoming)\b",
    re.I,
)
_GREEK = re.compile(r"^(\d*)(alpha|beta|gamma|delta|epsilon|kappa|lambda|sigma|omega|mu)(?=\w{0,2}$)")


def canonical(word: str) -> str:
    """One form for words that are printed in several ways, such as two and 2, or NF-κB, NF-kappaB and NF-kB."""
    word = _GREEK.sub(lambda m: m.group(1) + m.group(2)[0], SAME_WORD.get(word, word))
    return word.replace("ae", "e").replace("oe", "e") if len(word) > 4 else word


def canonical_words(text: str) -> list[str]:
    return [canonical(token.word) for token in tokens(plain(text))]


def content(words: list[str]) -> list[str]:
    return [w for w in words if w not in STOPWORDS]


def without_edition(title: str) -> str:
    return _EDITION.sub(" ", title)


def join_broken_words(text: str) -> str:
    """Undo line-end hyphens, as in "conver- gence"."""
    return _BROKEN_WORD.sub("", text)


def separate_years(text: str) -> str:
    """Puts back a lost space, as in "Experiments in strategic interaction2003"."""
    return _GLUED_YEAR.sub(" ", text)


class Printed:
    """Make it once per reference, then compare it with as many records as needed."""

    def __init__(self, reference: Reference) -> None:
        self.reference = reference
        whole = join_broken_words(plain(reference.raw))
        self.text = separate_years(_ADDRESS.sub(" ", whole))
        self.tokens: list[Token] = tokens(self.text)
        self.words = [canonical(t.word) for t in self.tokens]
        self.is_early_version = bool(reference.arxiv or _EARLY_VERSION.search(whole))
        self.has_edition = bool(_EDITION.search(self.text))
        self.numbers = {n.lstrip("0") for n in re.findall(r"(?<![a-z])[a-z]*\d+", self.text.casefold())}
        self.page_ranges = [(m.group(1).lstrip("0"), m.group(2)) for m in _PAGE_RANGE.finditer(self.text)]
        without_pages = _PAGE_RANGE.sub(_drop_pages, self.text)
        self._years = [(int(m.group(1)), m.start()) for m in _YEAR.finditer(without_pages)]
        arxiv = [f"10.48550/arxiv.{reference.arxiv}"] if reference.arxiv else []
        self.dois = list(dict.fromkeys(([reference.doi] if reference.doi else []) + arxiv))

    def years(self, title: tuple[int, int] | None) -> list[int]:
        """The years printed outside the title. Years inside one, as in "Deaths: final data for 2010", don't count."""
        if self.reference.year:
            return [self.reference.year]
        if title is None:
            return [year for year, _ in self._years]
        start, end = self.tokens[title[0]].start, self.tokens[title[1] - 1].end
        return [year for year, at in self._years if not start <= at < end] or [year for year, _ in self._years]

    def show(self, start: int, end: int) -> str:
        """The printed text of some of the words."""
        return self.text[self.tokens[start].start : self.tokens[end - 1].end] if start < end else ""

    def gap(self, after: int) -> str:
        """What stands between one word and the next."""
        return self.text[self.tokens[after].end : self.tokens[after + 1].start]


def _drop_pages(match: re.Match[str]) -> str:
    """Pages 1998-2004 aren't years, but (1998-2004) may well be. Keeps the length, so positions still hold."""
    first, second = match.groups()
    before = match.string[match.start() - 1 : match.start()]
    return match.group() if len(first) == 4 and len(second) == 4 and before == "(" else " " * len(match.group())
