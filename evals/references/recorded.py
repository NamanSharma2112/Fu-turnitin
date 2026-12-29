"""Records what the outside services answer, and plays it back, so the scores can be computed without the internet."""

from __future__ import annotations

import asyncio
import gzip
import json
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import urlencode

import httpx
from thesis_checker import pipeline
from thesis_checker.services import base

Answer = dict[str, Any]  # {"status": 200, "body": ...}

_OPENALEX = {
    "id": None,
    "doi": None,
    "title": None,
    "publication_year": None,
    "type": None,
    "is_retracted": None,
    "authorships": {"author": {"display_name": None}, "raw_author_name": None},
    "biblio": {"volume": None, "first_page": None, "last_page": None},
    "primary_location": {"source": {"display_name": None}, "raw_source_name": None},
    "locations": {"landing_page_url": None},
}
_CROSSREF = dict.fromkeys(
    "DOI type title subtitle original-title issued published-print published-online container-title publisher volume "
    "page article-number".split()
) | {
    "author": {"family": None, "given": None, "name": None},
    "editor": {"family": None, "given": None, "name": None},
    "updated-by": {"type": None},
}
_DATACITE = {
    "attributes": {
        "doi": None,
        "titles": {"title": None},
        "creators": {"name": None, "familyName": None, "givenName": None, "nameType": None},
        "publicationYear": None,
        "publisher": None,
        "container": {"title": None, "volume": None, "firstPage": None},
        "types": {"resourceTypeGeneral": None},
    }
}
# For each service: what the engine reads from its answers. The rest, such as affiliations, isn't kept.
_READ: dict[str, Any] = {
    "api.openalex.org": {"results": _OPENALEX},
    "api.crossref.org": {"message": {"items": _CROSSREF} | _CROSSREF},
    "api.datacite.org": {"data": _DATACITE},
    "doi.org": {"responseCode": None},
}
_NOTHING: dict[str, Any] = {
    "api.openalex.org": {"results": []},
    "api.crossref.org": {"message": {"items": []}},
    "api.datacite.org": {"data": []},
}


class NotRecorded(Exception):
    pass


def trim(value: Any, wanted: Any) -> Any:
    if isinstance(value, list):
        return [trim(item, wanted) for item in value]
    if wanted is None or not isinstance(value, dict):
        return value
    return {name: trim(value[name], inner) for name, inner in wanted.items() if value.get(name) not in (None, [], {})}


def question(request: httpx.Request) -> str:
    params = sorted((k, v) for k, v in request.url.params.multi_items() if k != "mailto")
    return f"{request.method} {request.url.host}{request.url.path}?{urlencode(params)}"


@dataclass(frozen=True)
class Lookup:
    """A request for many works at once. Its answer is kept work by work, because other works may share the next one."""

    host: str
    items: list[str]
    place: tuple[str, ...]  # where the works stand in the answer
    name: Callable[[dict[str, Any]], str]  # which of the items a work is

    def split(self, body: Any) -> dict[str, Answer]:
        for name in self.place:
            body = (body or {}).get(name)
        found = {self.name(work): work for work in body or []}
        return {self.key(item): {"status": 200, "body": found.get(item)} for item in self.items}

    def join(self, answers: dict[str, Answer]) -> Answer:
        body: Any = [work for item in self.items if (work := answers[self.key(item)]["body"])]
        for name in reversed(self.place):
            body = {name: body}
        return {"status": 200, "body": body}

    def key(self, item: str) -> str:
        return f"{self.host} {item}"


def lookup(request: httpx.Request) -> Lookup | None:
    host, params = request.url.host, request.url.params
    wanted = params.get("filter", "")
    if host == "api.openalex.org" and wanted.startswith("openalex_id:"):
        items = wanted.removeprefix("openalex_id:").split("|")
        return Lookup(host, items, ("results",), lambda work: str(work["id"]).rsplit("/", 1)[-1])
    if host == "api.openalex.org" and wanted.startswith("doi:"):
        items = wanted.removeprefix("doi:").split("|")
        return Lookup(host, items, ("results",), lambda work: work["doi"].lower().removeprefix("https://doi.org/"))
    if host == "api.crossref.org" and wanted.startswith("doi:"):
        items = [part.removeprefix("doi:") for part in wanted.split(",")]
        return Lookup(host, items, ("message", "items"), lambda work: str(work["DOI"]).lower())
    if host == "api.datacite.org" and "ids" in params:
        return Lookup(host, params["ids"].split(","), ("data",), lambda work: work["attributes"]["doi"].lower())
    return None


class Recorder(httpx.AsyncBaseTransport):
    """Passes everything on to the real services, and remembers their answers."""

    def __init__(self) -> None:
        self.answers: dict[str, Answer] = {}
        self.cost = 0.0
        self._codes: Counter[tuple[str, int]] = Counter()
        self._client = httpx.AsyncClient()  # this one knows about proxies

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._client.send(request)
        host = request.url.host
        self._codes[host, response.status_code] += 1
        self.cost += float(response.headers.get("x-ratelimit-cost-usd") or 0)
        if response.status_code in (200, 400, 404, 410, 414, 422):
            body = trim(response.json(), _READ[host]) if response.is_success else None
            if many := lookup(request):
                self.answers |= many.split(body)
            else:
                self.answers[question(request)] = {"status": response.status_code, "body": body}
        headers = [(k, v) for k, v in response.headers.multi_items() if k not in ("content-encoding", "content-length")]
        return httpx.Response(response.status_code, headers=headers, content=response.content, request=request)

    async def aclose(self) -> None:
        await self._client.aclose()

    def summary(self) -> str:
        calls = ", ".join(f"{host} {code}: {n}" for (host, code), n in sorted(self._codes.items()))
        return f"OpenAlex cost ${self.cost:.4f}. Calls: {calls}"


class Replayer(httpx.AsyncBaseTransport):
    def __init__(self, answers: dict[str, Answer], *, fill_gaps: bool = False) -> None:
        self.answers = dict(answers)
        self.filled = 0
        self._fill_gaps = fill_gaps

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        many = lookup(request)
        for asked in map(many.key, many.items) if many else [question(request)]:
            if asked not in self.answers:
                if not self._fill_gaps:
                    raise NotRecorded(f"No answer is recorded for {asked[:300]}")
                self.answers[asked] = {"status": 200, "body": None if many else _NOTHING[request.url.host]}
                self.filled += 1
        answer = many.join(self.answers) if many else self.answers[question(request)]
        return httpx.Response(answer["status"], json=answer["body"], request=request)


@contextmanager
def no_waiting() -> Iterator[None]:
    """Time that passes only when the engine waits for its turn, so playing back takes seconds, not minutes."""
    now = 0.0

    async def sleep(seconds: float) -> None:
        nonlocal now
        now += seconds
        await asyncio.sleep(0)

    with (
        mock.patch.object(base, "sleep", sleep),
        mock.patch.object(base, "monotonic", lambda: now),
        mock.patch.object(pipeline, "monotonic", lambda: 0.0),  # the last searches never run out of time
    ):
        yield


def save(path: Path, answers: dict[str, Answer]) -> None:
    text = json.dumps(answers, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    path.write_bytes(gzip.compress(text.encode(), 9, mtime=0))


def load(path: Path) -> dict[str, Answer]:
    answers: dict[str, Answer] = json.loads(gzip.decompress(path.read_bytes()))
    return answers
