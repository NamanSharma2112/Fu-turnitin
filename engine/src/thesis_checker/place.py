"""Reads where a work appeared, such as "47(2), 263-291". That often finds a work faster than its title does."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .printed import Printed

_YEAR = r"(?:1[5-9]|20)\d\d"
_PAGE = r"[a-z]{0,2}\d{1,7}"
_DASH = r"\s*[-–—‒]\s*"
# "S. 103" is German for page 103, but the S in "S103" is part of the number.
_PAGES_WORD = r"(?:(?:pages?|pp?|págs?|pags?|str|seiten?|art(?:icle)?)\.?\s*:?\s*|[sс](?:\.\s*|\s+))"
_ISSUE_WORD = r"(?:no?|nr|n[º°]|n[uú]m(?:ber)?|iss(?:ue)?|vol|heft|h|fasc|supp?l)\.?"
_VOLUME_AND_PAGE = re.compile(
    rf"""
    (?<!\d\.)(?<![\d\-–/])(?!{_YEAR}(?!\d))(?P<volume>\d{{1,4}})(?![^\W_])
    (?:
        [,;:.]?\s*\([^()]{{1,25}}\)            # (2) or (Feb., 1987)
      | [,;:.]?\s*{_ISSUE_WORD}\s*[\w/–-]{{1,9}}  # no. 2
      | [,;:.]?\s*{_YEAR}(?=[,;:.\s])          # , 2003
      | \s*/\s*\d{{1,3}}                       # 47/2
    ){{0,3}}
    (?:\s*[,;:.]\s*|\s+)
    (?P<word>{_PAGES_WORD})?(?P<first>{_PAGE})(?![^\W_])(?:{_DASH}(?P<last>{_PAGE}))?
    """,
    re.I | re.X,
)
_PAGE_RANGE = re.compile(rf"(?<![^\W_])(?<!\d[./])(?P<first>{_PAGE}){_DASH}(?P<last>{_PAGE})(?![^\W_]|/\d)", re.I)


@dataclass(frozen=True)
class Place:
    """Enough to single out a work together with its year: volume and first page, or first and last page."""

    first_page: str
    volume: str | None = None
    last_page: str | None = None


def find_places(printed: Printed) -> list[Place]:
    """The most telling one first."""
    text = printed.text
    if title := printed.reference.title:
        text = text.replace(title, " ")
    places: list[Place] = []
    pairs = [m for m in _VOLUME_AND_PAGE.finditer(text) if m["word"] or m["last"] or not _is_year(m["first"])]
    if pairs:
        # The place comes last in most styles. One with a page range or "p." beats a bare pair of numbers.
        best = max(reversed(pairs), key=lambda m: bool(m["last"] or m["word"]))
        places.append(Place(best["first"], volume=best["volume"]))
    for pages in reversed(list(_PAGE_RANGE.finditer(text))):
        first, last = pages["first"], pages["last"]
        if not (_is_year(first) and _is_year(last)):
            places.append(Place(first, last_page=_complete(first, last)))
            break
    return places


def _is_year(text: str) -> bool:
    return bool(re.fullmatch(_YEAR, text))


def _complete(first: str, last: str) -> str:
    """Pages 263-91 end on page 291."""
    return first[: len(first) - len(last)] + last if len(last) < len(first) and last.isdigit() else last
