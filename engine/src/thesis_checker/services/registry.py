"""doi.org itself: says whether a DOI was ever registered, whichever agency did it."""

from __future__ import annotations

from urllib.parse import quote

import httpx

from .base import Caller, OnSend


class DoiRegistry:
    name = "doi.org"

    def __init__(self, client: httpx.AsyncClient, on_send: OnSend | None = None) -> None:
        self.caller = Caller(self.name, client, per_second=5, at_once=3, timeout=15, on_send=on_send)

    async def is_registered(self, doi: str) -> bool:
        url = f"https://doi.org/api/handles/{quote(doi, safe='/')}"
        response = await self.caller.request("GET", url, purpose="DOI lookup", content=[doi], params={"type": "URL"})
        return response is not None
