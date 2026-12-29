"""Compares the printed authors with the recorded ones.

This matters more than any other check. The commonest kind of invented reference is a real paper with made-up authors.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum

from .models import Person, Record, RefType
from .printed import Printed
from .text import family_keys, fold, same_name, spell_out, tokens
from .titles import guess_span
from .uncapitalised import family_names
from .wordlists import NOT_A_NAME, PARTICLES

_ORGANISATION = re.compile(
    r"\b(?:group|consortium|investigators?|collaborat\w+|committee|commission|society|association|council|ministry|"
    r"institut\w*|universit\w*|organi[sz]ation|department|agency|office|bureau|centre|center|foundation|network|team|"
    r"bank|programme?|union|nations|government|service|authority|board|federation|academy|akadem\w*|gesellschaft|"
    r"verein|minist[eè]\w*|panel|trial\w*|study)\b",
    re.I,
)


_SEPARATOR = re.compile(r"[,;&/|:()\n]|\s[-–—]\s")
_PARTICLE_FIRST = re.compile(r"([a-z]+)['’]?[A-Z][a-zß-ÿ]")
_SLAVIC = re.compile(r"(?<=[sc]k)(?:iy|ii|yi|yy|ij|i|y)$")
_JOURNAL = re.compile(r",\s*(?:[^\W\d_][\w&]*\.?\s+){1,7}[A-Z]?\d")


class Names(Enum):
    SAME = 3
    PARTLY = 2
    DIFFERENT = 1
    UNPRINTED = 0  # the reference names nobody
    UNKNOWN = -1  # they can't be compared: none recorded, or in another script


@dataclass
class NamesMatch:
    verdict: Names
    strangers: list[str] = field(default_factory=list)  # printed names the record doesn't have
    left_out: int = 0  # recorded authors the reference doesn't mention
    printed: set[str] = field(default_factory=set)  # every word taken for part of a name
    slips: list[tuple[str, str]] = field(default_factory=list)  # spelled differently: as printed, as recorded


@dataclass
class _Group:
    """Words that belong to one name, such as "Mary Jones" or "Jones"."""

    words: list[str]
    shown: str
    initials: str = ""

    def spellings(self) -> set[str]:
        """How a database may have it: Müller-Lüdenscheidt as muller, mullerludenscheidt, mueller and so on."""
        umlauts = [spell_out(self.shown[t.start : t.end]) for t in tokens(self.shown) if t.word in self.words]
        return {*self.words, "".join(self.words), *umlauts, "".join(umlauts)} - {""}


def match_names(printed: Printed, record: Record, title: tuple[int, int] | None) -> NamesMatch:
    authors = record.authors
    if printed.reference.authors:
        groups = [_Group(sorted(family_keys(p)), str(p), fold(p.given)[:1]) for p in printed.reference.authors]
    else:
        groups = _printed_groups(printed, record, title)
    if not groups:
        return NamesMatch(Names.UNPRINTED)
    words = {w for g in groups for w in g.words}
    theirs = [family_keys(a) for a in authors]
    if not authors or _latin(w for g in groups for w in g.words) != _latin(k for keys in theirs for k in keys):
        return NamesMatch(Names.UNKNOWN, printed=words)

    owners: list[int | None] = []
    for i, group in enumerate(groups):
        # In "Adeyemi, John W." the second part is only a first name. In "Rafidah, K., Azizah, A." each stands alone.
        alone = not i or bool(groups[i - 1].initials) or owners[i - 1] is not None
        owners.append(_owner(group, authors, theirs, alone=alone))
    strangers = [
        group.shown
        for i, group in enumerate(groups)
        if owners[i] is None and not _is_given_name(group, i, owners, authors) and not _ORGANISATION.search(group.shown)
    ]
    matched = len({o for o in owners if o is not None})
    if not matched:
        is_organisation = any(_ORGANISATION.search(g.shown) for g in groups)
        return NamesMatch(Names.UNKNOWN if is_organisation else Names.DIFFERENT, strangers, printed=words)
    left_out = max(0, len(authors) - len(groups)) if printed.reference.authors else 0
    people = [a for a in authors if not _ORGANISATION.search(str(a))]
    # Some records keep only one of the authors, and those of books and reports often leave a few out. If all that are
    # recorded are printed, the others are only mentioned in a note.
    complete = bool(record.doi) and record.type in (RefType.ARTICLE, RefType.CONFERENCE)
    if not strangers or len(people) == 1 or (matched >= len(authors) and not complete):
        slips = [
            slip
            for group, owner in zip(groups, owners, strict=True)
            if owner is not None and (slip := _slip(group, authors[owner], theirs))
        ]
        return NamesMatch(Names.SAME, strangers, left_out, words, slips)
    return NamesMatch(Names.PARTLY, strangers, left_out, words)


def _slip(group: _Group, author: Person, theirs: list[set[str]]) -> tuple[str, str] | None:
    """A name that was recognised although it's spelled differently."""
    forms = {_SLAVIC.sub("i", form) for form in group.spellings()}  # Kandinsky, Kandinskii
    if any(forms & {_SLAVIC.sub("i", key) for key in keys} for keys in theirs):
        return None
    if not any(same_name(key, form) for key in family_keys(author) for form in forms):
        return None  # it was recognised by something else, such as an acronym
    in_full = " " in group.shown and " " not in author.family
    return group.shown, str(author) if in_full else author.family


def _owner(group: _Group, authors: list[Person], theirs: list[set[str]], *, alone: bool = True) -> int | None:
    """Which recorded author this printed name belongs to."""
    forms = group.spellings()
    for i, keys in enumerate(theirs):
        if any(same_name(key, form) for key in keys for form in forms):
            return i
    for i, author in enumerate(authors):
        names = fold(str(author)).split()
        if alone and len(group.words) == 1 and group.initials and len(group.words[0]) >= 4 and group.words[0] in names:
            others = {w[0] for w in names if w != group.words[0]}
            if set(group.initials) <= others:
                return i  # "Rafidah, K." for Rafidah Kamarudin, who has no family name
        if _acronym(str(author)) in group.words or (author.family.isupper() and _acronym(group.shown) in theirs[i]):
            return i  # WHO for World Health Organization, or the other way round
    return None


def _is_given_name(group: _Group, at: int, owners: list[int | None], authors: list[Person]) -> bool:
    """In "Lowery, David", the word David belongs to the author before it. In "John R, Wright", John to the next."""
    if len(group.words) > 2:
        return False
    for neighbour in (at - 1, at + 1):
        if 0 <= neighbour < len(owners) and (owner := owners[neighbour]) is not None:
            given = fold(authors[owner].given).split() or [""]
            same_initials = group.words[0].startswith(given[0]) and set(group.initials) <= {w[:1] for w in given}
            if same_name(given[0], group.words[0]) or (len(given[0]) <= 1 and same_initials):
                return True
    return False


def _printed_groups(printed: Printed, record: Record, title: tuple[int, int] | None) -> list[_Group]:
    """The names printed before the title. If the title comes first, the ones after it."""
    if title:
        if before := _groups(printed, 0, title[0]):
            return before
        # A title that comes first is followed by names, but also by places and publishers. Trust only known names.
        theirs = [family_keys(a) for a in record.authors]
        after = _groups(printed, title[1], title[1] + 14)
        return [g for g in after if _owner(g, record.authors, theirs) is not None]
    if guess := guess_span(printed):
        return _groups(printed, 0, guess[0])
    year = next((i for i, w in enumerate(printed.words) if i and re.fullmatch(r"1[5-9]\d\d|20\d\d", w)), 24)
    venue = fold(record.venue or "").split()
    # With no title in between, the journal follows straight after the names, and then its volume.
    groups = _groups(printed, 0, min(year, 60))
    journal = _JOURNAL.search(printed.text)
    before_journal = printed.text[: journal.start()] if journal else printed.text
    return [
        g
        for g in groups
        if g.shown in before_journal and not any(v.startswith(w) for w in g.words if len(w) > 1 for v in venue)
    ]


def _groups(printed: Printed, start: int, end: int) -> list[_Group]:
    """Splits a printed author list at its commas, semicolons and "and"s. Handles "Smith, J." and "J. Smith" alike."""
    chosen = printed.tokens[start:end]
    text = printed.text
    uncapitalised = family_names(text)
    shown = [text[t.start : t.end] for t in chosen]
    long_words = [s for s in shown if len(s) > 3]
    capitals = bool(long_words) and sum(s.isupper() for s in long_words) > 0.5 * len(long_words)
    groups: list[_Group] = []
    current: _Group | None = None
    began = 0
    waiting = ""  # initials that may belong to the name before or after them
    for i, (token, word) in enumerate(zip(chosen, shown, strict=True)):
        gap = text[chosen[i - 1].end : token.start] if i else ""
        dotted = text[token.end : token.end + 1] == "."
        is_initials = (word.isupper() and len(word) <= (2 if capitals else 3)) or (len(word) == 2 and dotted and groups)
        has_capital = word[0].isupper() or _joined(word) or token.start in uncapitalised
        is_name = has_capital and token.word not in NOT_A_NAME and not token.word.isdigit()
        if _SEPARATOR.search(gap) or not (is_initials or is_name or token.word in PARTICLES):
            if waiting and groups:
                groups[-1].initials += waiting
            current, waiting = None, ""
        if is_initials:
            if current:
                current.initials += token.word
            else:
                waiting += token.word
        elif is_name and token.word not in PARTICLES:
            if current is None:
                current = _Group([], "", waiting)
                groups.append(current)
                began, waiting = token.start, ""
            current.words.append(token.word)
            current.shown = text[began : token.end]
    if waiting and groups:
        groups[-1].initials += waiting
    if not groups and 0 < len(chosen) <= 3:
        # Some databases print a lone surname without its capital.
        groups = [_Group([t.word], w) for t, w in zip(chosen, shown, strict=True) if len(w) > 1 and w.isalpha()]
    return groups


def _joined(word: str) -> bool:
    """d'Errico and deFruyt, but not mRNA or arXiv."""
    match = _PARTICLE_FIRST.match(word)
    return match is not None and match.group(1) in PARTICLES | {"d", "dell"}


def _latin(words: Iterable[str]) -> bool:
    letters = "".join(words)
    return not letters or sum(c.isascii() for c in letters) >= len(letters) / 2


def _acronym(name: str) -> str:
    return "".join(w[0] for w in re.findall(r"[^\W\d_]+", name) if w[0].isupper()).casefold()


def name_list(authors: list[Person]) -> str:
    shown = ", ".join(str(a) for a in authors[:6])
    return shown + (f" and {len(authors) - 6} more" if len(authors) > 6 else "")
