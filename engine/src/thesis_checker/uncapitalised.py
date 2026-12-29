"""Names that are written without a capital, such as "hooks, b.", "boyd, danah m." and "deFruyt, F."

Everywhere else, a capital is what tells names from other words.
"""

from __future__ import annotations

import re

from .text import fold_word
from .wordlists import NOT_A_NAME

_WITH_INITIALS = re.compile(  # but not "costs, J. Econ.", the rest of a broken line
    r"\s*([a-z][\w'’-]+),\s*(?>(?:\b(?:[a-z]\.|[A-Z]\b\.?)[\s,-]*){1,4})(?!\s*[A-Z][a-z]+\.)"
)
_WITH_FIRST_NAME = re.compile(r"\s*([a-z][\w'’-]+),\s*[^\W\d_][\w'’-]*(?:\s[^\W\d_]\b\.?)*(?=[.,]|\s*\(|\s(?:and|&)\s)")
_LATER = re.compile(
    r"(?:[,;&]|\band)\s+(?:([a-z][\w'’-]*[A-Z][\w'’-]+),\s*[A-Z]\.|([a-z][\w'’-]+),\s*(?!e\.\s?g|i\.\s?e)[a-z]\.)"
)
_FIRST_LETTER = re.compile(r"(?<![\w'’-])[a-z]")


def starts_with_a_name(text: str, *, surely: bool = False) -> bool:
    """`surely` leaves out what could also be the rest of a sentence, such as "costs, London, 2001"."""
    return _first(text, surely) is not None


def family_names(reference: str) -> dict[int, str]:
    """The family names without a capital in a printed reference, by position."""
    return {start: reference[start:end] for start, end, _ in _names(reference)}


def with_capitals(reference: str) -> str:
    """The same text, for rules that look for capitals. Every letter keeps its position."""
    for start, _, end in _names(reference):
        name = _FIRST_LETTER.sub(lambda letter: letter.group().upper(), reference[start:end])
        reference = reference[:start] + name + reference[end:]
    return reference


def _names(reference: str) -> list[tuple[int, int, int]]:
    """Where each family name starts and ends, and where its first name or initials end."""
    first = _first(reference)
    later = _LATER.finditer(reference)
    found = [(*first.span(1), first.end())] if first else []
    return found + [(*match.span(match.lastindex or 1), match.end()) for match in later]


def _first(text: str, surely: bool = False) -> re.Match[str] | None:
    match = _WITH_INITIALS.match(text) or (None if surely else _WITH_FIRST_NAME.match(text))
    return match if match and fold_word(match.group(1)) not in NOT_A_NAME else None
