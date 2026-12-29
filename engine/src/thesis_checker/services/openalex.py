"""OpenAlex: the broadest of the three. With an API key it also checks whole reference lists in one call."""

from __future__ import annotations

from typing import Any

import httpx

from ..models import Record, Reference, RefType
from ..place import Place
from ..text import plain, split_name
from .base import Caller, OnSend, batches, doi_link, is_about_another_work, kind, says_retracted

_SELECT = "id,doi,title,publication_year,type,is_retracted,authorships,biblio,primary_location"
_ARXIV_DOI = "10.48550/arxiv."
_ARXIV_ADDRESS = "http://arxiv.org/abs/"
_TYPES = {
    "article": RefType.ARTICLE, "review": RefType.ARTICLE, "letter": RefType.ARTICLE, "book": RefType.BOOK,
    "book-chapter": RefType.CHAPTER, "reference-entry": RefType.CHAPTER, "conference-paper": RefType.CONFERENCE,
    "dissertation": RefType.THESIS, "report": RefType.REPORT, "preprint": RefType.PREPRINT, "dataset": RefType.DATASET,
    "software": RefType.SOFTWARE,
}  # fmt: skip
_MOST_SUGGESTED = 10  # works in one answer
_NOT_WORKS = {"book-review", "peer-review", "paratext", "erratum", "retraction", "supplementary-materials", "grant"}


class OpenAlex:
    name = "OpenAlex"

    def __init__(self, client: httpx.AsyncClient, key: str | None = None, on_send: OnSend | None = None) -> None:
        self.has_key = bool(key)
        self._headers = {"Authorization": f"Bearer {key}"} if key else {}
        self.caller = Caller(self.name, client, per_second=8, at_once=5, timeout=20, on_send=on_send)
        self._suggestions = Caller(self.name, client, per_second=10, at_once=5, timeout=10, on_send=on_send)
        self._lists = Caller(self.name, client, per_second=1, at_once=1, timeout=100, on_send=on_send)

    async def by_doi(self, dois: list[str]) -> dict[str, Record]:
        """Preprints that have since appeared are listed under the journal's DOI, so those are found by address."""
        found: dict[str, Record] = {}
        for batch in batches([d for d in dois if "," not in d and "|" not in d], 50):
            params = {"filter": f"doi:{'|'.join(batch)}", "per_page": len(batch)}
            found |= {r.doi: r for _, r in await self._works(params, "DOI lookup", batch) if r.doi}
        preprints = [d.removeprefix(_ARXIV_DOI) for d in dois if d.startswith(_ARXIV_DOI) and d not in found]
        for batch in batches(preprints, 50):
            addresses = "|".join(_ARXIV_ADDRESS + number for number in batch)
            params = {"filter": f"locations.landing_page_url:{addresses}", "per_page": 100}
            for _, record in await self._works(params, "arXiv lookup", batch, select=f"{_SELECT},locations"):
                found |= dict.fromkeys(record.other_dois, record)
        return found

    async def suggest(self, phrase: str, years: list[int] | None = None) -> tuple[list[str], bool]:
        """Up to ten works with this phrase in their title, by ID, and whether there are more. Costs nothing."""
        params = {"q": phrase} | ({"filter": f"publication_year:{_around(years)}"} if years else {})
        response = await self._suggestions.request(
            "GET",
            "https://api.openalex.org/autocomplete/works",
            purpose="Title lookup",
            content=[phrase + (f" ({', '.join(map(str, years))})" if years else "")],
            params=params,
            headers=self._headers,
        )
        works = response.json().get("results") or [] if response else []
        return [_id(work["id"]) for work in works if work.get("id")], len(works) >= _MOST_SUGGESTED

    async def by_id(self, ids: list[str]) -> dict[str, Record]:
        found: dict[str, Record] = {}
        for batch in batches(ids, 100):
            params = {"filter": f"openalex_id:{'|'.join(batch)}", "per_page": len(batch)}
            found |= dict(await self._works(params, "Record lookup", [", ".join(batch)]))
        return found

    async def search(self, titles: list[list[str]]) -> list[Record]:
        """Works whose title has all the words of any one of these titles. Many titles cost no more than one."""
        shown = [" ".join(words) for words in titles]
        params = {"filter": f"title.search:{'|'.join(shown)}", "per_page": 100}
        return [record for _, record in await self._works(params, "Title search", shown)]

    async def by_place(self, years: list[int], place: Place) -> list[Record]:
        """Works from about that time with the same volume and first page, or the same first and last page."""
        filters = {
            "publication_year": _around(years),
            "biblio.volume": place.volume,
            "biblio.first_page": place.first_page,
            "biblio.last_page": place.last_page,
        }
        params = {"filter": ",".join(f"{k}:{v}" for k, v in filters.items() if v), "per_page": 100}
        volume = f"volume {place.volume}, " if place.volume else ""
        pages = place.first_page + (f"-{place.last_page}" if place.last_page else "")
        shown = f"{', '.join(map(str, years))}, {volume}page {pages}"
        return [record for _, record in await self._works(params, "Volume and page lookup", [shown])]

    async def check(self, references: list[Reference]) -> dict[str, list[Record]]:
        """The best match for each reference. Works listed only under a printed DOI are looked up separately."""
        found: dict[str, list[Record]] = {}
        for batch in batches([r for r in references if len(r.raw) >= 3], 100):
            texts = [r.raw[:1000] for r in batch]
            response = await self._lists.request(
                "POST",
                "https://api.openalex.org/references/check",
                purpose="Reference check",
                content=texts,
                headers=self._headers,
                json={"references": texts},
            )
            results = response.json().get("results") or [] if response else []
            for reference, result in zip(batch, results, strict=False):
                if result.get("status") != "error":
                    record = _from_check(result.get("work") or {})
                    found[reference.id] = [record] if record else []
        return found

    async def _works(
        self, params: dict[str, Any], purpose: str, content: Any, select: str = _SELECT
    ) -> list[tuple[str, Record]]:
        """Works with their IDs. Without `corpus` OpenAlex leaves out most repositories and many older books."""
        response = await self.caller.request(
            "GET",
            "https://api.openalex.org/works",
            purpose=purpose,
            content=content,
            params=params | {"corpus": "all", "select": select},
            headers=self._headers,
        )
        works = response.json().get("results") or [] if response else []
        return [(_id(work.get("id")), record) for work in works if (record := to_record(work))]


def _around(years: list[int]) -> str:
    """The years and their neighbours, because online and print dates are often one apart."""
    return "|".join(map(str, sorted({near for year in years for near in (year - 1, year, year + 1)})))


def _id(address: str | None) -> str:
    return (address or "").rsplit("/", 1)[-1]


def _doi(value: str | None) -> str | None:
    return value.lower().removeprefix("https://doi.org/") if value else None


def to_record(work: dict[str, Any]) -> Record | None:
    title = plain(work.get("title") or "")
    if not title or work.get("type") in _NOT_WORKS or is_about_another_work(title):
        return None
    names = [
        (a.get("author") or {}).get("display_name") or a.get("raw_author_name") or ""
        for a in work.get("authorships") or []
    ]
    biblio = work.get("biblio") or {}
    place = work.get("primary_location") or {}
    source = ((place.get("source") or {}).get("display_name") or "").removesuffix(" eBooks")
    as_deposited = place.get("raw_source_name") or ""  # often clearer for conferences, as in "... (CVPR)"
    doi = _doi(work.get("doi"))
    return Record(
        service="OpenAlex",
        title=title,
        authors=[split_name(n) for n in names if n],
        years=[work["publication_year"]] if work.get("publication_year") else [],
        venue=source or as_deposited or None,
        other_venues=[as_deposited] if source and as_deposited and as_deposited != source else [],
        volume=biblio.get("volume"),
        first_page=biblio.get("first_page"),
        last_page=biblio.get("last_page"),
        type=kind(work.get("type"), _TYPES),
        doi=doi,
        other_dois=[
            _ARXIV_DOI + address.removeprefix(_ARXIV_ADDRESS).lower()
            for where in work.get("locations") or []
            if (address := where.get("landing_page_url") or "").startswith(_ARXIV_ADDRESS)
        ],
        url=doi_link(doi) or work.get("id"),
        retracted=bool(work.get("is_retracted") or work.get("is_pulled")) or says_retracted(title),
    )


def _from_check(work: dict[str, Any]) -> Record | None:
    """The reference check gives a shorter form of a work. Names can be plain strings or objects."""
    title = plain(work.get("title") or "")
    if not title:
        return None
    names = [
        a if isinstance(a, str) else str(a.get("display_name") or a.get("name") or "")
        for a in work.get("authors") or []
    ]
    source = work.get("source")
    doi = _doi(work.get("doi"))
    return Record(
        service="OpenAlex",
        title=title,
        authors=[split_name(n) for n in names if n],
        years=[work["publication_year"]] if work.get("publication_year") else [],
        venue=source.get("display_name") if isinstance(source, dict) else source,
        doi=doi,
        url=doi_link(doi) or work.get("id"),
        retracted=bool(work.get("is_retracted") or work.get("is_pulled")) or says_retracted(title),
    )
