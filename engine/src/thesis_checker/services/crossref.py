"""Crossref: most journal articles, conference papers, and many books. Also carries the Retraction Watch data."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from ..models import Person, Record, RefType
from ..text import plain
from .base import Caller, OnSend, batches, doi_link, is_about_another_work, kind, says_retracted

_SELECT = (
    "DOI,type,title,subtitle,original-title,author,editor,issued,published-print,published-online,"
    "container-title,publisher,volume,page,article-number,updated-by"
)
_TYPES = {
    "journal-article": RefType.ARTICLE, "book": RefType.BOOK, "monograph": RefType.BOOK, "edited-book": RefType.BOOK,
    "reference-book": RefType.BOOK, "book-set": RefType.BOOK, "proceedings": RefType.BOOK,
    "book-chapter": RefType.CHAPTER, "book-section": RefType.CHAPTER, "book-part": RefType.CHAPTER,
    "reference-entry": RefType.CHAPTER, "proceedings-article": RefType.CONFERENCE, "dissertation": RefType.THESIS,
    "report": RefType.REPORT, "report-component": RefType.REPORT, "posted-content": RefType.PREPRINT,
    "dataset": RefType.DATASET, "database": RefType.DATASET,  # R and its packages are databases to Crossref
}  # fmt: skip
_NOT_WORKS = {"peer-review", "component", "journal", "journal-issue", "journal-volume", "grant", "book-series"}
_PULLED = {"retraction", "withdrawal", "removal"}


class Crossref:
    name = "Crossref"

    def __init__(self, client: httpx.AsyncClient, contact: str | None = None, on_send: OnSend | None = None) -> None:
        """`contact` is an email address for whoever runs this. Crossref answers faster when it has one."""
        self._contact = {"mailto": contact} if contact else {}
        pace = 3 if contact else 1
        # Without a rest, the next request often arrives before the last one is off the books, and is refused.
        self.caller = Caller(
            self.name, client, per_second=pace, at_once=pace, rest=1.5 / pace, timeout=30, on_send=on_send
        )

    async def by_doi(self, dois: list[str]) -> dict[str, Record]:
        found: dict[str, Record] = {}
        # A comma separates filters, so a DOI that contains one has to be asked for alone.
        for batch in batches([d for d in dois if "," not in d], 40):
            params = {"filter": ",".join(f"doi:{d}" for d in batch), "rows": len(batch), "select": _SELECT}
            found |= {r.doi: r for r in await self._works(params, "DOI lookup", batch) if r.doi}
        for doi in (d for d in dois if "," in d):
            url = f"https://api.crossref.org/works/{quote(doi, safe='')}"
            response = await self.caller.request("GET", url, purpose="DOI lookup", content=[doi], params=self._contact)
            if response and (record := to_record(response.json()["message"])):
                found[doi] = record
        return found

    async def search(self, text: str) -> list[Record]:
        params = {"query.bibliographic": text, "rows": 5, "select": _SELECT}
        return await self._works(params, "Reference search", [text])

    async def _works(self, params: dict[str, Any], purpose: str, content: Any) -> list[Record]:
        response = await self.caller.request(
            "GET", "https://api.crossref.org/works", purpose=purpose, content=content, params=params | self._contact
        )
        items = response.json()["message"]["items"] if response else []
        return [record for item in items if (record := to_record(item))]


def to_record(item: dict[str, Any]) -> Record | None:
    title = plain(next(iter(item.get("title") or []), "") or "")
    if not title or item.get("type") in _NOT_WORKS or is_about_another_work(title):
        return None
    subtitle = plain(next(iter(item.get("subtitle") or []), "") or "")
    years = {
        parts[0]
        for name in ("issued", "published-print", "published-online")
        for parts in (item.get(name) or {}).get("date-parts") or []
        if parts and parts[0]
    }
    first_page, _, last_page = str(item.get("page") or item.get("article-number") or "").partition("-")
    doi = str(item.get("DOI") or "").lower()
    return Record(
        service="Crossref",
        title=f"{title}: {subtitle}" if subtitle and subtitle.lower() not in title.lower() else title,
        other_titles=[plain(t) for t in item.get("original-title") or [] if t],
        authors=[p for p in map(_person, item.get("author") or item.get("editor") or []) if p.family],
        years=sorted(years),
        venue=plain(next(iter(item.get("container-title") or []), "") or item.get("publisher") or "") or None,
        volume=item.get("volume"),
        first_page=first_page or None,
        last_page=last_page or None,
        type=kind(item.get("type"), _TYPES),
        doi=doi or None,
        url=doi_link(doi),
        retracted=says_retracted(title) or any(u.get("type") in _PULLED for u in item.get("updated-by") or []),
    )


def _person(name: dict[str, Any]) -> Person:
    return Person(family=plain(name.get("family") or name.get("name") or ""), given=plain(name.get("given") or ""))
