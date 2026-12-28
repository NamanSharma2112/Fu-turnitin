"""Builds a Reference from separate fields, whichever file they came from."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote

from ..models import Person, Reference, RefType
from ..text import plain, split_name

# Wiley's older ones have angle brackets inside, as in "10.1002/(sici)1097-0258(1998)17:8<873::aid-sim779>3.0.co;2-i".
_DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"<>{}|\\^`]+(?:<[^\s<>]{3,30}>\d\.\d\.[^\s\"<>{}|\\^`]+)?", re.I)
# A DOI doesn't end like this. If one does, it was broken at the end of a line, as in "10.4194/1303-2712- v12_4_21".
_BROKEN = re.compile(r"(?<=[-_/])\s+(?=[^\s\"<>{}|\\^`]*\d)")
_ARCHIVES = (
    r"(?:astro-ph|cond-mat|gr-qc|hep-(?:ex|lat|ph|th)|math(?:-ph)?|nlin|nucl-(?:ex|th)|physics|quant-ph|cs|q-bio)"
)
_ARXIV = re.compile(
    r"(?:arxiv\s*:?\s*|arxiv\.org/(?:abs|pdf)/|10\.48550/arxiv\.)(\d{4}\.\d{4,5})"
    rf"|\b({_ARCHIVES}(?:\.[a-z]{{2}})?/\d{{7}})\b",
    re.I,
)
_YEAR = re.compile(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)")
_PRINTED_TWICE = re.compile(r"^(10\.\d{4,9}/)(.+?)(?:https?:.*|\1.*)$", re.I)
_CLOSERS = {")": "(", "]": "[", ">": "<"}


def find_doi(text: str) -> str | None:
    """The first DOI in the text, in lower case, without the punctuation that follows it."""
    text = unquote(text)
    match = _DOI.search(text)
    if not match:
        return None
    if broken := _BROKEN.match(text, match.end()):
        match = _DOI.search(text[: broken.start()] + text[broken.end() :], match.start())
        assert match
    doi = _PRINTED_TWICE.sub(r"\1\2", match.group())
    while doi:
        last = doi[-1]
        # A closing bracket belongs to the DOI only if it was opened inside it.
        if last in ".,;:'’”*" or (last in _CLOSERS and doi.count(last) > doi.count(_CLOSERS[last])):
            doi = doi[:-1]
        else:
            break
    return doi.lower()


def find_arxiv(text: str) -> str | None:
    match = _ARXIV.search(text)
    return (match.group(1) or match.group(2)).lower() if match else None


def find_year(text: str) -> int | None:
    match = _YEAR.search(text)
    return int(match.group()) if match else None


@dataclass
class Fields:
    """What a citation manager or bibliography file says about one work."""

    label: str = ""
    type: RefType = RefType.OTHER
    title: str = ""
    authors: list[Person] = field(default_factory=list)
    more_authors: bool = False
    year: int | None = None
    venue: str = ""
    volume: str = ""
    issue: str = ""
    pages: str = ""
    publisher: str = ""
    doi: str = ""
    url: str = ""

    def reference(self, id: str) -> Reference:
        where = " ".join((self.doi, self.url, self.venue, self.pages))
        doi = find_doi(self.doi) or find_doi(self.url)
        return Reference(
            id=id,
            raw=self.printed(doi),
            label=self.label,
            type=self.type,
            title=plain(self.title) or None,
            authors=self.authors,
            more_authors=self.more_authors,
            year=self.year,
            venue=plain(self.venue) or None,
            doi=doi,
            arxiv=find_arxiv(where),
        )

    def printed(self, doi: str | None) -> str:
        """The fields put together the way a reference list would print them."""
        names = [f"{p.family}, {p.given}" if p.given else p.family for p in self.authors[:10]]
        if self.more_authors or len(self.authors) > 10:
            names.append("et al.")
        volume = self.volume + (f"({self.issue})" if self.issue else "")
        parts = [
            "; ".join(names) + (f" ({self.year})" if self.year else ""),
            plain(self.title),
            ", ".join(p for p in (plain(self.venue), volume, self.pages) if p),
            plain(self.publisher),
            f"https://doi.org/{doi}" if doi else self.url,
        ]
        return ". ".join(p.strip().rstrip(".") for p in parts if p.strip())


def people(names: list[str]) -> list[Person]:
    return [split_name(name) for name in names if name.strip()]
