"""Stand-ins for the outside databases, so that no test ever goes online.

They answer in the same form as the real services, from a short list of works.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from urllib.parse import unquote

import httpx
import pytest
from thesis_checker import pipeline
from thesis_checker.services import base
from thesis_checker.text import fold

OPENALEX, CROSSREF, DATACITE, REGISTRY = "api.openalex.org", "api.crossref.org", "api.datacite.org", "doi.org"


class Clock:
    """Time that passes only when somebody sleeps, so waiting costs nothing and can be measured."""

    def __init__(self) -> None:
        self.now = 1000.0

    @classmethod
    def replacing(cls, monkeypatch: pytest.MonkeyPatch) -> Clock:
        clock = cls()
        monkeypatch.setattr(base, "monotonic", clock.monotonic)
        monkeypatch.setattr(pipeline, "monotonic", clock.monotonic)
        monkeypatch.setattr(base, "sleep", clock.sleep)
        return clock

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        await asyncio.sleep(0)


@dataclass
class Work:
    title: str
    authors: list[tuple[str, str]]  # (given, family)
    year: int
    doi: str | None = None
    venue: str | None = None
    volume: str | None = None
    pages: str | None = None
    type: str = "article"
    retracted: bool = False
    hidden: bool = False  # OpenAlex only gives these when asked for all it has
    held_by: tuple[str, ...] = (OPENALEX, CROSSREF)
    arxiv: str | None = None  # its number there, which OpenAlex knows by its address

    @property
    def id(self) -> str:
        return f"W{abs(hash((self.title, self.year))) % 10**9}"

    @property
    def addresses(self) -> list[str]:
        return ([f"https://doi.org/{self.doi}"] if self.doi else []) + (
            [f"http://arxiv.org/abs/{self.arxiv}"] if self.arxiv else []
        )

    @property
    def words(self) -> set[str]:
        return set(fold(self.title).split())

    @property
    def printed_words(self) -> set[str]:
        names = " ".join(family for _, family in self.authors)
        return self.words | set(fold(f"{names} {self.venue or ''} {self.year}").split())


@dataclass
class FakeServices:
    works: list[Work] = field(default_factory=list)
    registered: set[str] = field(default_factory=set)  # DOIs that exist, though no database has them
    broken: dict[str, Callable[[], httpx.Response]] = field(
        default_factory=dict
    )  # a host, or an address, to its answer
    requests: list[httpx.Request] = field(default_factory=list)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._answer)

    def asked(self, host: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.host == host]

    def everything_sent(self) -> str:
        return "\n".join(
            f"{unquote(str(r.url)).replace('+', ' ')} {dict(r.headers)} {r.content!r}" for r in self.requests
        )

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host = request.url.host
        for address in (host, host + request.url.path):
            if address in self.broken:
                return self.broken[address]()
        held = [w for w in self.works if host in w.held_by]
        if host == OPENALEX:
            return self._openalex(request, held)
        if host == CROSSREF:
            return self._crossref(request, held)
        if host == DATACITE:
            return self._datacite(request, held)
        if host == REGISTRY:
            doi = unquote(request.url.path.removeprefix("/api/handles/"))
            known = doi in self.registered or any(doi in (w.doi, f"10.48550/arxiv.{w.arxiv}") for w in self.works)
            return httpx.Response(200 if known else 404, json={"responseCode": 1 if known else 100})
        raise AssertionError(f"Nothing should ever be sent to {host}")

    def _openalex(self, request: httpx.Request, held: list[Work]) -> httpx.Response:
        if request.url.path == "/references/check":
            assert request.headers["Authorization"].startswith("Bearer ")
            texts = json.loads(request.content)["references"]
            return httpx.Response(200, json={"results": [_checked(text, held) for text in texts]})
        if request.url.path == "/autocomplete/works":
            return self._suggestions(request, held)
        if request.url.params.get("corpus") != "all":
            held = [w for w in held if not w.hidden]
        tests: dict[str, Callable[[Work, str], bool]] = {
            "openalex_id": lambda w, value: w.id == value,
            "doi": lambda w, value: w.doi == value,
            "locations.landing_page_url": lambda w, value: value in w.addresses,
            "title.search": lambda w, value: set(value.split()) <= w.words,
            "publication_year": lambda w, value: str(w.year) == value,
            "biblio.volume": lambda w, value: w.volume == value,
            "biblio.first_page": lambda w, value: (w.pages or "").split("-")[0] == value,
            "biblio.last_page": lambda w, value: (w.pages or "").split("-")[-1] == value,
        }
        found = held
        for part in request.url.params["filter"].split(","):
            name, _, options = part.partition(":")
            found = [w for w in found if any(tests[name](w, option) for option in options.split("|"))]
        chosen = request.url.params["select"].split(",")
        works = [{name: value for name, value in _as_openalex(w).items() if name in chosen} for w in found]
        return httpx.Response(200, json={"results": works})

    def _suggestions(self, request: httpx.Request, held: list[Work]) -> httpx.Response:
        """Works with this phrase in their title, the newest first, and never more than ten."""
        phrase = f" {fold(request.url.params['q'])}"
        years = request.url.params.get("filter", "").removeprefix("publication_year:").split("|")
        found = [w for w in held if phrase in f" {fold(w.title)}" and (years == [""] or str(w.year) in years)]
        found.sort(key=lambda w: -w.year)
        results = [{"id": f"https://openalex.org/{w.id}", "display_name": w.title} for w in found[:10]]
        return httpx.Response(200, json={"meta": {"count": len(found)}, "results": results})

    def _crossref(self, request: httpx.Request, held: list[Work]) -> httpx.Response:
        params = request.url.params
        if request.url.path != "/works":
            doi = unquote(request.url.path.removeprefix("/works/"))
            work = next((w for w in held if w.doi == doi), None)
            return httpx.Response(200, json={"message": _as_crossref(work)}) if work else httpx.Response(404)
        if "filter" in params:
            wanted = [part.removeprefix("doi:") for part in params["filter"].split(",")]
            found = [w for w in held if w.doi in wanted]
        else:
            found = _nearest(params["query.bibliographic"], held)[: int(params["rows"])]
        return httpx.Response(200, json={"message": {"items": [_as_crossref(w) for w in found]}})

    def _datacite(self, request: httpx.Request, held: list[Work]) -> httpx.Response:
        params = request.url.params
        if "ids" in params:
            found = [w for w in held if w.doi in params["ids"].split(",")]
        else:
            words = re.sub(r"titles\.title:|[()]", "", params["query"])
            found = _nearest(words, held)[:5]
        return httpx.Response(200, json={"data": [{"attributes": _as_datacite(w)} for w in found]})


def _nearest(text: str, works: Iterable[Work]) -> list[Work]:
    """Like the real thing, this always finds something, however unlike the reference it is."""
    words = set(fold(text).split())
    return sorted(works, key=lambda w: -len(words & w.printed_words))


def _as_openalex(work: Work) -> dict[str, object]:
    first, _, last = (work.pages or "").partition("-")
    return {
        "id": f"https://openalex.org/{work.id}",
        "doi": f"https://doi.org/{work.doi}" if work.doi else None,
        "title": work.title,
        "publication_year": work.year,
        "type": work.type,
        "is_retracted": work.retracted,
        "authorships": [{"author": {"display_name": f"{given} {family}".strip()}} for given, family in work.authors],
        "biblio": {"volume": work.volume, "first_page": first or None, "last_page": last or None},
        "primary_location": {"source": {"display_name": work.venue}, "raw_source_name": work.venue},
        "locations": [{"landing_page_url": address} for address in work.addresses],
    }


def _as_crossref(work: Work) -> dict[str, object]:
    types = {"article": "journal-article", "preprint": "posted-content", "conference-paper": "proceedings-article"}
    return {
        "DOI": work.doi,
        "type": types.get(work.type, work.type),
        "title": [work.title],
        "author": [{"given": given, "family": family} for given, family in work.authors],
        "issued": {"date-parts": [[work.year]]},
        "container-title": [work.venue] if work.venue else [],
        "volume": work.volume,
        "page": work.pages,
        "updated-by": [{"type": "retraction"}] if work.retracted else [],
    }


def _as_datacite(work: Work) -> dict[str, object]:
    return {
        "doi": work.doi,
        "titles": [{"title": work.title}],
        "creators": [{"familyName": family, "givenName": given} for given, family in work.authors],
        "publicationYear": work.year,
        "publisher": work.venue,
        "types": {"resourceTypeGeneral": work.type},
    }


def _checked(text: str, held: list[Work]) -> dict[str, object]:
    best = next(iter(_nearest(text, held)), None)
    if best is None or not best.words <= set(fold(text).split()):
        return {"status": "not_found"}
    work = _as_openalex(best)
    names = [f"{given} {family}" for given, family in best.authors]
    return {"status": "found", "work": work | {"authors": names, "source": best.venue}}
