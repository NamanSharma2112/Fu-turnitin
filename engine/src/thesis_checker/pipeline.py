"""Runs the whole reference check: look the works up, compare, and decide.

The steps go from quick to slow, and a reference drops out as soon as a record agrees with it:

1. by DOI, many at a time
2. by year, volume and first page, which finds the very version that is cited and doesn't mind a misspelt title
3. by title, several at a time, and then by half a title
4. for whatever is left, one search each in Crossref and DataCite

OpenAlex holds nearly everything the other two do and answers quickly, so it goes first. Crossref takes several
seconds for a single search. It confirms differences in one quick lookup, and gets the leftovers for a limited time.

A reference that nobody can find is reported as "Couldn't verify", never as fake.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from time import monotonic

import httpx

from .compare import Printed, Verdict, compare
from .guess import guess_title
from .models import Difference, Record, Reference, ReferenceResult, Status
from .names import Names
from .place import find_places
from .printed import canonical_words, content
from .services import Crossref, DataCite, DoiRegistry, OpenAlex, ServiceDown
from .services.base import USER_AGENT, OnSend, batches
from .text import family_keys, plain, tokens
from .titles import Title, main_title

Progress = Callable[[int, int], None]
TITLES_PER_SEARCH = 8
LAST_SEARCHES = 150.0  # seconds; searching one by one finds few more, so it mustn't keep everybody waiting
_GREEK = {"alpha", "beta", "gamma", "delta", "epsilon", "kappa", "lambda", "sigma", "omega", "mu", "phi"}


@dataclass(frozen=True)
class Settings:
    openalex_key: str | None = None  # optional
    contact: str | None = None  # optional: an email address for whoever runs this, which makes Crossref faster


@dataclass
class _Case:
    """One reference on its way through the check."""

    printed: Printed
    title: list[str]  # the words to search for
    fragments: list[list[str]]  # parts of the title, for when a word in it is misspelt
    verdicts: list[Verdict] = field(default_factory=list)
    searched: list[str] = field(default_factory=list)  # services that answered
    silent: dict[str, str] = field(default_factory=dict)  # services that didn't, and why
    doi_owner: Record | None = None  # the work the printed DOI belongs to, if it's another one
    doi_unregistered: bool = False

    @property
    def reference(self) -> Reference:
        return self.printed.reference

    @property
    def best(self) -> Verdict | None:
        return max(self.verdicts, key=lambda v: v.rank, default=None)

    @property
    def found(self) -> bool:
        """It's this work, and no other version is likely to fit better."""
        return self.best is not None and self.best.certain

    @property
    def settled(self) -> bool:
        """A record agrees with it, or Crossref, which has it from the publisher, confirms a difference."""
        best = self.best
        return best is not None and (best.agrees or (best.certain and best.record.service == Crossref.name))

    @property
    def closest(self) -> Verdict | None:
        """The nearest record: the same title, or else a similar one by the same author."""
        same = [v for v in self.verdicts if v.title.verdict is Title.SAME and not v.title.generic]
        similar = [
            v
            for v in self.verdicts
            if v.title.verdict is Title.SIMILAR and v.names.verdict in (Names.SAME, Names.PARTLY)
        ]
        return max(same or similar, key=lambda v: (v.names.verdict.value, v.year.value), default=None)

    def weigh(self, records: Iterable[Record]) -> None:
        words = {t.word for t in self.printed.tokens} | set(self.printed.words)
        self.verdicts += [compare(self.printed, r) for r in records if _has_something_in_common(words, r)]


def _has_something_in_common(words: set[str], record: Record) -> bool:
    """A cheap test that saves comparing hundreds of works that happen to share a page number."""
    title = set(content(canonical_words(record.title)))
    names = {key for person in record.authors[:20] for key in family_keys(person)}
    return bool(names & words) or len(title & words) >= 0.4 * len(title)


async def check_references(
    references: Sequence[Reference],
    settings: Settings | None = None,
    *,
    on_progress: Progress | None = None,
    on_send: OnSend | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[ReferenceResult]:
    """Checks every reference. `on_send` is told about everything that leaves this machine."""
    settings = settings or Settings()
    headers = {"User-Agent": USER_AGENT + (f" (mailto:{settings.contact})" if settings.contact else "")}
    async with httpx.AsyncClient(headers=headers, transport=transport, follow_redirects=True) as client:
        return await _Check(client, settings, references, on_progress, on_send).run()


class _Check:
    def __init__(
        self,
        client: httpx.AsyncClient,
        settings: Settings,
        references: Sequence[Reference],
        on_progress: Progress | None,
        on_send: OnSend | None,
    ) -> None:
        self.crossref = Crossref(client, settings.contact, on_send)
        self.datacite = DataCite(client, on_send)
        self.openalex = OpenAlex(client, settings.openalex_key, on_send)
        self.registry = DoiRegistry(client, on_send)
        self.cases = [_Case(Printed(r), search_words(r), title_fragments(r)) for r in references]
        self._on_progress = on_progress

    @property
    def open(self) -> list[_Case]:
        return [c for c in self.cases if not c.settled]

    async def run(self) -> list[ReferenceResult]:
        dois: dict[str, list[_Case]] = {}
        for case in self.cases:
            for doi in case.printed.dois:
                dois.setdefault(doi, []).append(case)
        known = await _ask([], self.openalex.name, self.openalex.by_doi(list(dois)))
        self._weigh_doi_owners(dois, known or {})
        self._report()
        missing = {doi: cases for doi, cases in dois.items() if doi not in (known or {})}
        await asyncio.gather(self._look_up_missing_dois(missing), self._ask_openalex())
        await self._ask_crossref_about_matches(self.open)
        await self._search_one_by_one([c for c in self.open if not c.found])
        return [_result(case) for case in self.cases]

    async def _ask_openalex(self) -> None:
        if self.openalex.has_key:
            await self._check_lists(self.open)
            self._report()
        await self._look_up_places(self.open)
        self._report()
        await self._search_titles(self.open, lambda case: [case.title] if case.title else [])
        self._report()
        await self._search_titles([c for c in self.open if not c.found], lambda case: case.fragments)
        self._report()

    def _report(self, unfinished: int | None = None) -> None:
        if self._on_progress:
            left = len(self.open) if unfinished is None else unfinished
            self._on_progress(len(self.cases) - left, len(self.cases))

    @staticmethod
    def _weigh_doi_owners(dois: dict[str, list[_Case]], records: dict[str, Record]) -> None:
        for doi, record in records.items():
            for case in dois.get(doi, []):
                verdict = compare(case.printed, record)
                case.verdicts.append(verdict)
                if doi == case.reference.doi and not verdict.same_work:
                    case.doi_owner = record

    async def _look_up_missing_dois(self, dois: dict[str, list[_Case]]) -> None:
        """DOIs that OpenAlex doesn't have. If no database does, doi.org says whether they exist at all."""
        if not dois:
            return
        crossref, datacite, registered = await asyncio.gather(
            _ask([], self.crossref.name, self.crossref.by_doi(list(dois))),
            _ask([], self.datacite.name, self.datacite.by_doi(list(dois))),
            _ask([], self.registry.name, asyncio.gather(*(self.registry.is_registered(d) for d in dois))),
        )
        found = (datacite or {}) | (crossref or {})
        self._weigh_doi_owners(dois, found)
        for (doi, cases), exists in zip(dois.items(), registered or [], strict=False):
            for case in cases:
                case.doi_unregistered = not exists and doi not in found and doi == case.reference.doi

    async def _check_lists(self, cases: list[_Case]) -> None:
        """OpenAlex's own reference check, which needs a key."""
        found = await _ask(cases, self.openalex.name, self.openalex.check([c.reference for c in cases]))
        for case in cases:
            case.weigh((found or {}).get(case.reference.id, []))

    async def _look_up_places(self, cases: list[_Case]) -> None:
        async def look_up(case: _Case) -> None:
            years = case.printed.years(None)
            for place in find_places(case.printed) if years else []:
                case.weigh(await _ask([case], self.openalex.name, self.openalex.by_place(years, place)) or [])
                if case.found:
                    return

        await asyncio.gather(*(look_up(case) for case in cases))

    async def _search_titles(self, cases: list[_Case], titles: Callable[[_Case], list[list[str]]]) -> None:
        # Short titles match thousands of works, so they share a call with other short ones and not with long ones.
        searches = [(case, words) for case in cases for words in titles(case)]
        searches.sort(key=lambda search: len(content(search[1])))

        async def search(batch: Sequence[tuple[_Case, list[str]]]) -> None:
            asked = self.openalex.search([words for _, words in batch])
            records = await _ask([case for case, _ in batch], self.openalex.name, asked)
            found = [(record, set(canonical_words(record.title))) for record in records or []]
            for case, words in batch:
                wanted = set(words)
                case.weigh(record for record, theirs in found if len(wanted & theirs) >= 0.6 * len(wanted))

        await asyncio.gather(*(search(batch) for batch in batches(searches, TITLES_PER_SEARCH)))

    async def _ask_crossref_about_matches(self, cases: list[_Case]) -> None:
        """Before reporting a difference, see what the publisher's own record says. All in one quick lookup."""
        wanted: dict[str, list[_Case]] = {}
        for case in cases:
            near = case.best if case.best and case.best.same_work else case.closest
            if near and near.record.doi:
                wanted.setdefault(near.record.doi, []).append(case)
        if not wanted:
            return
        try:
            records = await self.crossref.by_doi(list(wanted))
        except ServiceDown:
            return
        for doi, record in records.items():
            for case in wanted.get(doi, []):
                case.weigh([record])

    async def _search_one_by_one(self, cases: list[_Case]) -> None:
        # Those with a volume and page number go first, because Crossref is likelier to have them.
        cases = sorted(cases, key=lambda case: not find_places(case.printed))
        deadline = monotonic() + LAST_SEARCHES
        turns = {service: asyncio.Semaphore(service.caller.at_once) for service in (self.crossref, self.datacite)}
        unfinished = len(cases)

        async def search(case: _Case, service: Crossref | DataCite, text: str | None) -> None:
            async with turns[service]:
                # If OpenAlex didn't answer, these two are all there is, and the author has to wait for them.
                in_time = monotonic() < deadline or self.openalex.name in case.silent
                if text and in_time and not case.settled:
                    case.weigh(await _ask([case], service.name, service.search(text)) or [])

        async def finish(case: _Case) -> None:
            nonlocal unfinished
            await asyncio.gather(
                search(case, self.crossref, _search_text(case.reference)),
                search(case, self.datacite, " ".join(case.title)),
            )
            unfinished -= 1
            self._report(unfinished)

        await asyncio.gather(*(finish(case) for case in cases))
        self._report(0)


async def _ask[T](cases: Iterable[_Case], service: str, question: Awaitable[T]) -> T | None:
    """The answer, or None if the service is down. Either way the cases remember it."""
    try:
        answer = await question
    except ServiceDown as problem:
        for case in cases:
            case.silent[service] = problem.reason
        return None
    for case in cases:
        if service not in case.searched:
            case.searched.append(service)
    return answer


def search_words(reference: Reference) -> list[str]:
    """The words of the likeliest title. Its main part alone is enough if that's distinctive."""
    title = guess_title(reference)
    main = _searchable(main_title(title))
    words = main if len(content(main)) >= 3 else _searchable(title)
    return words if content(words) else []


def title_fragments(reference: Reference) -> list[list[str]]:
    """The two halves of the title. A misspelt or missing word can only spoil one of them."""
    words = content(_searchable(guess_title(reference), limit=20))[:12]
    if len(words) < 4:
        return []
    middle = (len(words) + 1) // 2
    return [words[: max(middle, 3)], words[min(middle, len(words) - 3) :]]


def _searchable(title: str, limit: int = 12) -> list[str]:
    """Leaves out numbers, symbols and Greek letters, because databases write them in too many ways."""
    title = re.sub("['’ʼ]", " ", plain(title))
    found = [t for t in tokens(title) if not re.search(r"\d|[Ͱ-Ͽ]", title[t.start : t.end])]
    return [t.word for t in found if len(t.word) > 1 and t.word not in _GREEK][:limit]


def _search_text(reference: Reference) -> str:
    text = re.sub(r"(?:https?://|www\.)\S+|\bdoi\s*:?\s*10\.\S+", " ", reference.raw, flags=re.I)
    return " ".join(text.split())[:400]


def _result(case: _Case) -> ReferenceResult:
    best, reference = case.best, case.reference
    result = ReferenceResult(
        reference=reference, status=Status.UNVERIFIED, searched=case.searched, doi_points_to=case.doi_owner
    )
    wrong_doi: list[Difference] = []
    if case.doi_unregistered:
        wrong_doi = [Difference(field="doi", printed=reference.doi or "", found="This DOI isn't registered")]
    elif case.doi_owner:
        owner = f"Belongs to “{case.doi_owner.title}”"
        wrong_doi = [Difference(field="doi", printed=reference.doi or "", found=owner)]

    if best and best.same_work:
        result.match = best.record
        result.differences = best.differences + wrong_doi
        result.notes = best.notes
        result.status = Status.DIFFERS if result.differences else Status.VERIFIED
        if best.record.retracted:
            result.status = Status.RETRACTED
        return result

    result.differences = wrong_doi
    result.closest = case.closest.record if case.closest else None
    result.notes = [f"{service} {reason}." for service, reason in case.silent.items()]
    if OpenAlex.name in case.silent:
        # The other two hold far less, so not being found there says little.
        result.status = Status.NOT_CHECKED
    return result
