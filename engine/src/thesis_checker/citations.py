"""Finds citations in the text and compares them with the reference list.

Nothing here needs an outside service. The checks lean towards staying quiet: a citation style this code doesn't
understand should give one note, not a page of false alarms.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from itertools import combinations
from typing import Protocol

from .models import Citation, CitationProblem, Reference, ReferenceResult
from .text import family_keys, fold, fold_word, same_name, similarity, spell_out
from .uncapitalised import family_names
from .wordlists import PARTICLES


class TextBlock(Protocol):
    text: str
    raised: list[tuple[int, int]]
    linked: list[tuple[int, int]]


_YEARS = r"(?:1[5-9]\d\d|20\d\d)[a-z]?(?![\d-])"
_IN_BRACKETS = re.compile(r"[(\[]([^()\[\]]{3,400})[)\]]")
_AFTER_NAME = re.compile(rf"\s*[(\[]\s*({_YEARS}(?:\s*[,;&]\s*{_YEARS})*)\s*(?:[,:;][^()\[\]]*)?[)\]]")
_YEAR = re.compile(rf"(?<![\d.:/-]){_YEARS}")
_NUMBERS = re.compile(r"\[(\d{1,4}(?:\s*[-–—,;]\s*\d{1,4})*)(?:\s*[,:]\s*(?:pp?|ch|fig|sec|§)\.?[^\]]*)?\]", re.I)
_LOCATOR = re.compile(r"\b(?:pp?|ch|chap|sec|fig|vol|para|paras|l|ll|S|ff?)\.\s*[\divxlc–-]+.*$|:\s*\d[\d–, -]*$", re.I)
_FOR_EXAMPLE = re.compile(r"\b(?:e\.\s?g|i\.\s?e|c\.\s?f)\b\.?,?", re.I)
_WORD = re.compile(r"[^\W\d_][\w'’ʼ‐-]*\.?|&|,")
_JOINERS = {"and", "&", "und", "et", "y", "e", "en", "och", "og", "ve", "dan"}
_ORG_WORDS = {
    "of", "for", "the", "on", "in", "to", "at", "para", "do", "dos", "das", "des", "für", "pour", "per", "und",
}  # fmt: skip
_LEAD_INS = {
    "see", "cf", "eg", "ie", "also", "for", "example", "instance", "in", "as", "cited", "by", "compare", "adapted",
    "from", "after", "reviewed", "review", "quoted", "citing", "e.g", "i.e", "e.g.", "i.e.", "cf.", "vgl", "siehe",
    "voir", "ver", "cit", "apud", "source", "data", "translated", "modified", "based", "on", "according", "to", "and",
}  # fmt: skip
_NOT_NAMES = {
    # months and dates
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
    "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec", "spring", "summer",
    "autumn", "fall", "winter",
    # parts of a document
    "table", "figure", "fig", "chapter", "section", "appendix", "equation", "eq", "step", "phase", "version", "study",
    "experiment", "sample", "wave", "round", "act", "article", "no", "vol", "ibid", "note", "box", "part", "model",
    # words that open a sentence
    "however", "in", "as", "see", "the", "while", "although", "but", "and", "by", "for", "from", "since", "when", "a",
    "according", "following", "similarly", "both", "also", "moreover", "furthermore", "like", "unlike", "after", "an",
    "before", "recently", "thus", "therefore", "here", "with", "to", "of", "on", "at", "this", "that", "these", "those",
    "if", "because", "whereas", "additionally", "finally", "first", "second", "third", "indeed", "later", "earlier",
    "using", "based", "contrary", "consistent", "notably", "likewise", "conversely", "then", "until", "it", "he", "she",
}  # fmt: skip


def text_around(text: str, start: int, end: int, reach: int = 70) -> str:
    """The words either side of a citation, so the author can find it."""
    left, right = max(0, start - reach), min(len(text), end + reach)
    while 0 < left < start and not text[left - 1].isspace():
        left += 1
    while end < right < len(text) and not text[right].isspace():
        right -= 1
    middle = " ".join(text[left:right].split())
    return ("… " if left else "") + middle + (" …" if right < len(text) else "")


def find_citations(blocks: Iterable[TextBlock], references: Sequence[Reference], numbered: bool) -> list[Citation]:
    """Citations typed by hand. Those made by a reference manager are already known."""
    blocks = list(blocks)
    if numbered:
        found = [c for block in blocks for c in _bracketed_numbers(block)]
        return found or [c for block in blocks for c in _raised_numbers(block, len(references))]
    names = {person.family for r in references for person in r.authors}
    names |= {name for r in references if not r.authors for name in family_names(r.raw).values()}
    uncapitalised = {fold_word(name) for name in names if name[:1].islower()}
    return [c for block in blocks for c in _author_year(block, uncapitalised)]


def _outside(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    return all(end <= a or start >= b for a, b in spans)


def _expand(numbers: str) -> list[int]:
    found: list[int] = []
    for part in re.split(r"[,;]", numbers):
        ends = [int(n) for n in re.findall(r"\d+", part)]
        if len(ends) == 2 and ends[0] < ends[1] <= ends[0] + 200:
            found += range(ends[0], ends[1] + 1)
        else:
            found += ends
    return found


def _bracketed_numbers(block: TextBlock) -> list[Citation]:
    text = re.sub(r"\](\s*[-–—]\s*)\[", lambda m: " " + m.group(1).strip().center(len(m.group(1))) + " ", block.text)
    found = []
    for match in _NUMBERS.finditer(text):
        numbers = _expand(match.group(1))
        if 0 not in numbers and _outside(block.linked, *match.span()):  # [0, 1] is an interval, not a citation
            around = text_around(block.text, *match.span())
            found.append(Citation(text=block.text[match.start() : match.end()], context=around, numbers=numbers))
    return found


def _raised_numbers(block: TextBlock, count: int) -> list[Citation]:
    """Superscript numbers. Exponents look the same, so numbers beyond the end of the list are ignored."""
    found = []
    for start, end in block.raised:
        text = block.text[start:end].strip()
        if re.fullmatch(r"[\d\s,;–—-]+", text) and _outside(block.linked, start, end):
            numbers = [n for n in _expand(text) if 0 < n <= count]
            if numbers:
                found.append(Citation(text=text, context=text_around(block.text, start, end), numbers=numbers))
    return found


def _author_year(block: TextBlock, uncapitalised: set[str]) -> list[Citation]:
    """Names need a capital, except for those that the list prints without one, such as "hooks" and "boyd"."""
    text = block.text
    found: list[tuple[int, Citation]] = []
    for match in _AFTER_NAME.finditer(text):  # Smith and Jones (2019)
        names, start = _names_before(text, match.start(), uncapitalised)
        if names and _outside(block.linked, start, match.end()):
            for year in _YEAR.findall(match.group(1)):
                found.append((start, _citation(text, start, match.end(), names, year)))
    for match in _IN_BRACKETS.finditer(text):  # (Smith & Jones, 2019; Brown et al., 2018)
        if not _outside(block.linked, *match.span()):
            continue
        at = match.start(1)
        for part in match.group(1).split(";"):
            names, years = _names_and_years(part, uncapitalised)
            for year in years:
                found.append((at, _citation(text, at, at + len(part), names, year)))
            at += len(part) + 1
    return [citation for _, citation in sorted(found, key=lambda item: item[0])]


def _citation(text: str, start: int, end: int, names: list[str], year: str) -> Citation:
    printed = " ".join(text[start:end].split())
    return Citation(text=printed, context=text_around(text, start, end), names=names, year=year)


def _names_before(text: str, end: int, uncapitalised: set[str]) -> tuple[list[str], int]:
    """Read backwards from the bracket for as long as the words could be a list of names."""
    begin = max(0, end - 160)
    names: list[str] = []
    start, last, joined = end, end, True
    for match in reversed(list(_WORD.finditer(text, begin, end))):
        word = match.group()
        name = re.sub(r"['’]s?$", "", word)
        bare = fold_word(word.rstrip("."))
        if text[match.end() : last].strip():
            break
        if word == "," or bare in ("et", "al") or word == "&" or bare in _JOINERS:
            if not names and bare not in ("et", "al"):
                break
            joined = True
        elif fold_word(name) in uncapitalised or (
            word[0].isupper() and bare not in _NOT_NAMES and not word.endswith(".")
        ):
            names.append(name)
            start, joined = match.start(), False
        elif bare in PARTICLES and names:
            start = match.start()
        elif bare in _ORG_WORDS and names and not joined:
            pass  # Organization for Economic Co-operation and Development (2019)
        else:
            break
        last = match.start()
    return names[::-1], start


def _names_and_years(part: str, uncapitalised: set[str]) -> tuple[list[str], list[str]]:
    part = _LOCATOR.sub("", _FOR_EXAMPLE.sub(" ", part))
    first = _YEAR.search(part)
    if not first:
        return [], []
    names: list[str] = []
    for word in _WORD.findall(part[: first.start()]):
        bare = fold_word(word.rstrip("."))
        if word in (",", "&") or bare in _JOINERS or bare in PARTICLES or bare in ("al", "eds", "ed"):
            continue
        if bare in uncapitalised:
            names.append(word.rstrip("."))
        elif word[0].isupper() and bare not in _NOT_NAMES:
            if not re.fullmatch(r"[A-Z]\.?(?:-[A-Z]\.?)?", word):  # an initial
                names.append(word.rstrip("."))
        elif bare in _NOT_NAMES and word[0].isupper():
            return [], []  # (March 2019), (Table 3, 2019)
        elif bare not in _LEAD_INS and bare not in _ORG_WORDS:
            return [], []  # ordinary prose that mentions a year
    return names, _YEAR.findall(part) if names else []


class _Listed:
    """One reference, seen the way a citation in the text would refer to it."""

    def __init__(self, reference: Reference) -> None:
        self.reference = reference
        self.years = set(_YEAR.findall(reference.raw)) | ({str(reference.year)} if reference.year else set())
        years = _YEAR.search(reference.raw)
        head = reference.raw[: years.start()] if years and years.start() > 3 else reference.raw
        printed = [w.rstrip(".") for w in _WORD.findall(head)][:60]
        self.words = [w for w in map(fold_word, printed) if len(w) > 1]
        self.words += [spell_out(w) for w in printed if not w.isascii()]
        if reference.authors:
            self.first = family_keys(reference.authors[0])
            self.words += [key for person in reference.authors for key in family_keys(person)]
        else:
            self.first = set(self.words[:2])
        capitals = re.findall(r"\b[^\W\d_]", " ".join(w for w in head.split()[:12] if w[:1].isupper()))
        self.initials = "".join(capitals).casefold()

    def named(self, names: list[str]) -> bool:
        for name in names:
            word = fold_word(name)
            if any(same_name(own, form) for own in self.words for form in {word, spell_out(name)}):
                return True
            if name.isupper() and 2 <= len(name) <= 8 and self.initials.startswith(word):
                return True  # WHO for World Health Organization
        return False

    def dated(self, year: str) -> bool:
        return year in self.years or any(year[:4] == own[:4] for own in self.years)


def cross_check(
    references: Sequence[Reference], citations: Sequence[Citation], blocks: Iterable[TextBlock], numbered: bool
) -> tuple[list[CitationProblem], list[str]]:
    """Cited but not listed, listed but not cited, and duplicates. Fills in which reference each citation means."""
    duplicates = find_duplicates(references)
    if not citations:
        return duplicates, [
            "No citations were recognised in the text, so they weren’t compared with the reference list."
        ]
    if numbered:
        problems, unclear = _check_numbers(references, citations)
    else:
        problems, unclear = _check_names(references, citations, fold(" ".join(block.text for block in blocks)))
    if unclear:
        note = (
            "The citations in the text couldn’t be matched to the reference list reliably, so missing and unused "
            "references aren’t reported."
        )
        return duplicates, [note]
    return problems + duplicates, []


def _check_numbers(
    references: Sequence[Reference], citations: Sequence[Citation]
) -> tuple[list[CitationProblem], bool]:
    by_label = {r.label: r.id for r in references if r.label}
    problems: list[CitationProblem] = []
    cited: set[str] = {id for c in citations for id in c.reference_ids}
    missing: set[int] = set()
    for citation in citations:
        for number in citation.numbers:
            if id_ := by_label.get(str(number)):
                citation.reference_ids.append(id_)
                cited.add(id_)
            elif number not in missing:
                missing.add(number)
                text = f"[{number}] is cited, but the list has no number {number}."
                problems.append(CitationProblem(kind="not_listed", text=text, context=citation.context))
    unused = [r for r in references if r.label and r.id not in cited]
    unclear = len(unused) > len(references) / 2 or len(missing) > max(3, len(references) / 5)
    problems += [CitationProblem(kind="never_cited", text=r.raw, reference_ids=[r.id]) for r in unused]
    return problems, unclear


def _check_names(
    references: Sequence[Reference], citations: Sequence[Citation], body: str
) -> tuple[list[CitationProblem], bool]:
    listed = [_Listed(r) for r in references]
    problems: list[CitationProblem] = []
    cited: set[str] = {id for c in citations for id in c.reference_ids}
    typed = [c for c in citations if c.names and c.year]
    reported: set[tuple[str, str]] = set()
    unmatched = 0
    for citation in typed:
        year = citation.year or ""
        same_person = [entry for entry in listed if entry.named(citation.names)]
        matches = [entry for entry in same_person if entry.dated(year)]
        exact = [entry for entry in matches if year in entry.years]
        citation.reference_ids = [entry.reference.id for entry in exact or matches]
        cited.update(citation.reference_ids)
        if matches:
            continue
        unmatched += 1
        key = (fold_word(citation.names[0]), year)
        if key not in reported:
            reported.add(key)
            other = next((e for e in same_person if e.first & {fold_word(n) for n in citation.names} and e.years), None)
            years = " and ".join(sorted(other.years)) if other else ""
            text = f"“{citation.text}” is cited, but isn’t in the list."
            if other:
                text = f"“{citation.text}” is cited, but the list has {years} for this author."
            ids = [other.reference.id] if other else []
            problems.append(CitationProblem(kind="not_listed", text=text, context=citation.context, reference_ids=ids))
    unused = [e for e in listed if e.reference.id not in cited and not _mentioned(e, body)]
    problems += [
        CitationProblem(kind="never_cited", text=e.reference.raw, reference_ids=[e.reference.id]) for e in unused
    ]
    managed = len(citations) - len(typed)
    unclear = len(unused) > len(references) / 2 or (unmatched > 5 and unmatched > (len(typed) + managed) * 0.4)
    return problems, unclear


def _mentioned(entry: _Listed, body: str) -> bool:
    """A looser look for one reference: the first author's name shortly before the year, or the start of its title.

    `body` is already folded, because doing that once per reference would be slow for a long thesis.
    """
    for name in entry.first:
        for year in entry.years:
            if re.search(rf"\b{re.escape(name)}\b.{{0,120}}\b{year[:4]}", body):
                return True
    title = fold(entry.reference.title or "").split()[:6]
    return len(title) >= 3 and " ".join(title) in body


def find_duplicates(references: Sequence[Reference]) -> list[CitationProblem]:
    """The same work listed twice: the same DOI, or the same title and year."""
    keys = [(r, fold(r.title or r.raw), r.year or _first_year(r.raw)) for r in references]
    problems = []
    for (a, text_a, year_a), (b, text_b, year_b) in combinations(keys, 2):
        same_doi = bool(a.doi) and a.doi == b.doi
        close = abs(len(text_a) - len(text_b)) <= 0.15 * max(len(text_a), len(text_b))
        same_text = year_a == year_b and close and len(text_a) > 15 and similarity(text_a, text_b) >= 0.94
        if same_doi or (same_text and not _numbers_differ(text_a, text_b)):
            problems.append(CitationProblem(kind="duplicate", text=b.raw, reference_ids=[a.id, b.id]))
    return problems


def find_repeated_works(
    results: Iterable[ReferenceResult], known: Iterable[CitationProblem] = ()
) -> list[CitationProblem]:
    """Two references printed in different ways that turned out to be the same work. Leaves out the `known` ones."""
    reported = {id for problem in known if problem.kind == "duplicate" for id in problem.reference_ids[1:]}
    first: dict[tuple[str, int | None], Reference] = {}
    problems = []
    for result in results:
        reference = result.reference
        if result.match and result.match.url:
            key = (result.match.url, reference.year or _first_year(reference.raw))  # another year, another edition
            if key in first and reference.id not in reported:
                ids = [first[key].id, reference.id]
                problems.append(CitationProblem(kind="duplicate", text=reference.raw, reference_ids=ids))
            first.setdefault(key, reference)
    return problems


def _numbers_differ(a: str, b: str) -> bool:
    """Annual report 7 and annual report 8 look alike but aren't. Pages 263-291 and 263-91 are the same."""
    one, other = Counter(re.findall(r"\d+", a)), Counter(re.findall(r"\d+", b))

    def missing(these: Counter[str], those: Counter[str]) -> bool:
        others = [n for n in those - these if len(n) > 1]
        return any(len(x) < 2 or not any(y.endswith(x) or x.endswith(y) for y in others) for x in these - those)

    return missing(one, other) and missing(other, one)


def _first_year(text: str) -> int | None:
    match = _YEAR.search(text)
    return int(match.group()[:4]) if match else None
