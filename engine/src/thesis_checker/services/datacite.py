"""DataCite: theses, datasets, reports and preprints, including everything on arXiv and Zenodo."""

from __future__ import annotations

from typing import Any

import httpx

from ..models import Person, Record, RefType
from ..text import plain, split_name
from .base import Caller, OnSend, batches, doi_link, is_about_another_work, kind

_TYPES = {
    "journalarticle": RefType.ARTICLE, "text": RefType.OTHER, "book": RefType.BOOK, "bookchapter": RefType.CHAPTER,
    "conferencepaper": RefType.CONFERENCE, "conferenceproceeding": RefType.CONFERENCE, "dissertation": RefType.THESIS,
    "report": RefType.REPORT, "preprint": RefType.PREPRINT, "dataset": RefType.DATASET, "software": RefType.SOFTWARE,
}  # fmt: skip


class DataCite:
    name = "DataCite"

    def __init__(self, client: httpx.AsyncClient, contact: str | None = None, on_send: OnSend | None = None) -> None:
        """`contact` is an email address for whoever runs this. With one, DataCite allows twice as many questions."""
        self._contact = {"mailto": contact} if contact else {}
        pace = (1000 if contact else 500) / 300  # it counts them over five minutes
        self.caller = Caller(self.name, client, per_second=pace, at_once=3, timeout=15, on_send=on_send)

    async def by_doi(self, dois: list[str]) -> dict[str, Record]:
        """One question for them all, and nobody else can answer it, so it's worth a longer wait than a search."""
        found: dict[str, Record] = {}
        for batch in batches([d for d in dois if "," not in d], 40):
            params = {"ids": ",".join(batch), "page[size]": len(batch)}
            found |= {r.doi: r for r in await self._dois(params, "DOI lookup", batch, timeout=35) if r.doi}
        return found

    async def search(self, title: str) -> list[Record]:
        """`title` is folded words, so nothing in it can be mistaken for query syntax."""
        params = {"query": f"titles.title:({title})", "page[size]": 5}
        return await self._dois(params, "Title search", [title])

    async def _dois(
        self,
        params: dict[str, Any],
        purpose: str,
        content: Any,
        timeout: float | None = None,  # noqa: ASYNC109 - passed on to httpx
    ) -> list[Record]:
        response = await self.caller.request(
            "GET",
            "https://api.datacite.org/dois",
            purpose=purpose,
            content=content,
            params=params | self._contact,
            timeout=timeout,
        )
        items = response.json().get("data") or [] if response else []
        return [record for item in items if (record := to_record(item.get("attributes") or {}))]


def to_record(work: dict[str, Any]) -> Record | None:
    titles = [plain(t["title"]) for t in work.get("titles") or [] if t.get("title")]
    if not titles or is_about_another_work(titles[0]):
        return None
    container = work.get("container") or {}
    publisher = work.get("publisher")
    doi = str(work.get("doi") or "").lower()
    return Record(
        service="DataCite",
        title=titles[0],
        other_titles=titles[1:],
        authors=[p for p in map(_person, work.get("creators") or []) if p.family],
        years=[work["publicationYear"]] if work.get("publicationYear") else [],
        venue=container.get("title") or (publisher.get("name") if isinstance(publisher, dict) else publisher),
        volume=container.get("volume"),
        first_page=container.get("firstPage"),
        type=kind((work.get("types") or {}).get("resourceTypeGeneral"), _TYPES),
        doi=doi or None,
        url=doi_link(doi),
    )


def _person(creator: dict[str, Any]) -> Person:
    if creator.get("familyName"):
        return Person(family=creator["familyName"], given=creator.get("givenName") or "")
    name = creator.get("name") or ""
    return Person(family=name) if creator.get("nameType") == "Organizational" else split_name(name)
