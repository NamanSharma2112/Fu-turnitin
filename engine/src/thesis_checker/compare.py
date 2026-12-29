"""Decides whether a database record is the work a reference describes, and where the two disagree.

A printed reference isn't split into parts first, because that guesswork is where most checkers go wrong. Instead the
record's details are looked for in the printed text: its title, its authors, its year, its volume and first page.

Calling a reference verified needs the title and the authors to agree. A search result that merely looks alike never
counts, and neither does one whose authors can't be compared.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from .guess import guess_title
from .models import Difference, Record, RefType
from .names import Names, NamesMatch, match_names, name_list
from .printed import Printed, canonical_words, content
from .spelling import title_slips
from .text import fold
from .titles import Title, TitleMatch, in_another_language, match_title
from .wordlists import STOPWORDS

__all__ = ["Printed", "Verdict", "compare"]

_YEAR = re.compile(r"\b(?:1[5-9]\d\d|20\d\d)\b")
_VENUE_FILLER = frozenset(
    "journal international press university publishers publishing publications company books verlag editions editorial "
    "proceedings conference review letters annals archives bulletin transactions ltd inc gmbh".split()
)


class Year(Enum):
    SAME = 3
    CLOSE = 2  # one off, as online and print dates often are
    UNKNOWN = 1
    DIFFERENT = 0


@dataclass
class Verdict:
    """How one record compares with one reference."""

    record: Record
    title: TitleMatch
    names: NamesMatch
    year: Year
    same_pages: bool  # the first page agrees, and so does the last one, the volume or the journal
    same_venue: bool
    same_doi: bool
    same_work: bool = False
    differences: list[Difference] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def dated(self) -> bool:
        return self.year in (Year.SAME, Year.CLOSE)

    @property
    def agrees(self) -> bool:
        """It's the same work, there's nothing to correct, and the year is right."""
        return self.same_work and not self.differences and self.year is not Year.DIFFERENT

    @property
    def certain(self) -> bool:
        """No other record is likely to fit better. If only the year is off, there may be another version."""
        return self.agrees or (self.same_work and (self.same_pages or self.year is not Year.DIFFERENT))

    @property
    def close(self) -> bool:
        """Not found to be the same work, but worth a look: the title is the same, or like it and by the same author."""
        same_author = self.names.verdict in (Names.SAME, Names.PARTLY)
        if self.title.verdict is Title.SAME and self.title.generic:
            return same_author and len(content(canonical_words(self.title.printed))) >= 2
        return self.title.verdict is Title.SAME or (self.title.verdict is Title.SIMILAR and same_author)

    @property
    def rank(self) -> tuple[int, ...]:
        """Higher is a better match. The version whose pages or journal are printed is the one the author means."""
        return (
            self.same_work,
            self.agrees,
            self.same_pages or (self.same_work and self.same_venue),
            -len(self.differences),
            self.names.verdict.value + self.title.verdict.value,
            self.year.value,
            self.same_doi,
            self.same_pages + self.same_venue,
            -len(self.notes),
        )


def compare(printed: Printed, record: Record) -> Verdict:
    title = match_title(printed, record)
    found = title.span if title.verdict is not Title.DIFFERENT else None
    after_title = printed.words[found[1] :] if found else printed.words
    venue = any(_venue_printed(after_title, name) for name in [record.venue, *record.other_venues])
    verdict = Verdict(
        record=record,
        title=title,
        names=match_names(printed, record, found),
        year=_compare_years(printed.years(found), _recorded_years(record, title)),
        same_pages=_same_pages(printed, record, venue),
        same_venue=venue,
        same_doi=any(doi in printed.dois for doi in [record.doi, *record.other_dois]),
    )
    verdict.same_work = _is_same_work(verdict, printed)
    if verdict.same_work:
        _describe(verdict, printed)
    return verdict


def _is_same_work(v: Verdict, printed: Printed) -> bool:
    names, pinned = v.names.verdict, v.same_pages or v.same_doi
    if names is Names.UNKNOWN:
        return False
    if v.title.verdict is Title.SAME:
        if names is Names.SAME:
            reissued = v.same_venue and len(content(canonical_words(v.title.printed))) >= 2
            return pinned or v.dated or reissued or not (v.title.generic or v.title.partial)
        if names is Names.PARTLY:
            return pinned or v.dated
        if names is Names.UNPRINTED:
            return not v.title.generic and v.dated and (pinned or v.same_venue)
        # Another work can share a title, above all a review of a book. So made-up authors on a real paper are only
        # called a difference when the paper itself is pinned down by its journal, pages or DOI.
        return not v.title.generic and (pinned or (v.dated and v.same_venue))
    if names not in (Names.SAME, Names.PARTLY):
        return False
    if v.title.verdict is Title.SIMILAR:
        return pinned or (names is Names.SAME and v.dated and v.same_venue)
    if v.same_doi and names is Names.SAME:
        return v.year is not Year.DIFFERENT or printed.is_early_version
    if not (v.same_pages and v.dated):
        return False
    if _prints_other_title(printed, v) and not in_another_language(guess_title(printed.reference), v.record.title):
        # Volume and page numbers often coincide, so a paper with another title has to be in the same journal.
        return v.same_venue
    return v.same_venue or names is Names.SAME


def _describe(v: Verdict, printed: Printed) -> None:
    """Write down what differs, and what the author may want to know without it being an error."""
    record = v.record

    def differs(name: str, own: str, theirs: str) -> None:
        v.differences.append(Difference(field=name, printed=own, found=theirs))  # type: ignore[arg-type]

    if v.title.verdict is not Title.SAME:
        shown = v.title.printed if v.title.verdict is Title.SIMILAR else guess_title(printed.reference)
        if shown and in_another_language(shown, record.title):
            v.notes.append(f"The database has this title in another language: “{record.title}”.")
        elif v.title.verdict is Title.SIMILAR or (shown and _prints_other_title(printed, v)):
            differs("title", shown, record.title)
        else:
            v.notes.append(f"No title is printed. This is “{record.title}”.")
    elif v.title.partial or v.title.subtitle_unknown:
        v.notes.append(f"The database gives the title as “{record.title}”.")

    if v.names.verdict in (Names.PARTLY, Names.DIFFERENT):
        differs("authors", ", ".join(v.names.strangers), name_list(record.authors))
    elif v.names.verdict is Names.UNPRINTED:
        v.notes.append("The reference doesn’t name an author.")
    elif v.names.strangers:
        v.notes.append(f"The database doesn’t list {', '.join(v.names.strangers)} as an author.")
    elif v.names.left_out and not printed.reference.more_authors:
        v.notes.append(
            f"The database lists {len(record.authors)} authors. The reference leaves out {v.names.left_out}."
        )

    in_title = title_slips(v.title.printed, record) if v.title.verdict is Title.SAME else []
    for own_word, their_word in [*v.names.slips, *in_title]:
        v.notes.append(f"Check the spelling of “{own_word}”. The database has “{their_word}”.")

    if v.year in (Year.CLOSE, Year.DIFFERENT):
        own = min(printed.years(v.title.span), key=lambda y: min(abs(y - r) for r in record.years))
        theirs = min(record.years, key=lambda r: abs(r - own))
        if v.year is Year.CLOSE:
            v.notes.append(f"The database gives {theirs}. Online and print dates are often a year apart.")
        elif _may_be_another_version(v, printed):
            v.notes.append(f"The database gives {theirs}. Check the year, unless you used another edition or version.")
        else:
            differs("year", str(own), str(theirs))


def _may_be_another_version(v: Verdict, printed: Printed) -> bool:
    """Books are reissued, software has versions, and working papers come out years later. That's no mistake."""
    reissued = (RefType.BOOK, RefType.CHAPTER, RefType.PREPRINT, RefType.SOFTWARE, RefType.DATASET)
    if v.record.type in reissued or printed.reference.type in reissued:
        return True
    if printed.has_edition or printed.is_early_version:
        return True
    # A paper can come out at a conference first and in a journal later. That needs another place to be printed.
    after = printed.words[v.title.span[1] :] if v.title.span else fold(printed.reference.venue or "").split()
    return not (v.same_pages or v.same_venue) and sum(len(w) >= 3 and not w.isdigit() for w in after) >= 2


def _prints_other_title(printed: Printed, v: Verdict) -> bool:
    """Some styles leave the title out. If enough words are neither names nor the journal, there was a title."""
    if printed.reference.title:
        return True
    venue = fold(v.record.venue or "").split()
    known = v.names.printed | {w for a in v.record.authors for w in fold(str(a)).split()}
    words = [t for t in printed.tokens if len(t.word) >= 4 and not t.word.isdigit()]
    # Short words with a full stop are mostly abbreviations, as in "Prep. Pap. Am. Chem. Soc."
    left = {t.word for t in words if len(t.word) > 5 or printed.text[t.end : t.end + 1] != "."} - known - STOPWORDS
    return sum(not any(name.startswith(word) for name in venue) for word in left) >= 3


def _recorded_years(record: Record, title: TitleMatch) -> list[int]:
    """Reprints are dated anew, but their titles often still say when the work first came out."""
    in_title = set(_YEAR.findall(record.title)) - set(_YEAR.findall(title.printed))
    return record.years + ([int(y) for y in in_title] if title.verdict is not Title.DIFFERENT else [])


def _compare_years(printed: list[int], recorded: list[int]) -> Year:
    if not printed or not recorded:
        return Year.UNKNOWN
    apart = min(abs(p - r) for p in printed for r in recorded)
    return Year.SAME if apart == 0 else Year.CLOSE if apart == 1 else Year.DIFFERENT


def _same_pages(printed: Printed, record: Record, venue: bool) -> bool:
    page, last_page, volume = (
        (value or "").casefold().strip().lstrip("0") for value in (record.first_page, record.last_page, record.volume)
    )
    if not page or page not in printed.numbers:
        return False
    if (volume and volume != page and volume in printed.numbers) or (venue and len(page) >= 2):
        return True
    # Pages 637-641 are often shortened to 637-41.
    return len(last_page) >= 2 and any(a == page and last_page.endswith(b) for a, b in printed.page_ranges)


def _venue_printed(words: list[str], venue: str | None) -> bool:
    """Whether the journal or publisher is printed, in full, abbreviated, or as an acronym."""
    return any(_one_venue(words, name) for name in re.split(r"[()/]", venue or "") if name.strip())


def _one_venue(words: list[str], venue: str) -> bool:
    wanted = [w for w in fold(venue).split() if w not in STOPWORDS]
    acronym = "".join(w[0] for w in wanted)
    if len(acronym) >= 3 and acronym in words:
        return True
    telling = [w for w in wanted if w not in _VENUE_FILLER and len(w) > 1] or wanted
    printed = [w for w in words if w not in STOPWORDS and not w.isdigit()]
    hits = sum(any(w == p or (len(p) >= 2 and len(w) >= 4 and w.startswith(p)) for p in printed) for w in telling)
    return bool(telling) and hits >= 0.7 * len(telling)
