"""Careful HTTP: paced, retried, and logged. If a service stays down, the check goes on without it."""

from __future__ import annotations

import asyncio
import re
from asyncio import sleep
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import monotonic
from typing import Any, NoReturn
from urllib.parse import quote

import httpx

from ..models import RefType

USER_AGENT = "reference-checker/0.1"
TRIES = 8  # about a minute of waiting, because a limit is often shared with others on the same network
FAILURES = 2  # a service that times out or breaks this often for one request is taken to be down
LONGEST_WAIT = 30.0  # seconds; if a service asks for more, go on without it

# Notices about a work, and reviews of it, repeat its title. They are never the work a reference means.
_ABOUT_ANOTHER_WORK = re.compile(
    r"^\W*(?:retraction(?:\s+notice)?\s*(?:to|of|for|:)|correction\s*(?:to|:)|erratum\b|corrigendum\b|"
    r"expression of concern|faculty opinions recommendation of|(?:book\s+)?review(?:s)?\s*(?:of\b|:))",
    re.I,
)
_RETRACTED_TITLE = re.compile(r"^\W*(?:retracted|withdrawn)\b", re.I)


class ServiceDown(Exception):
    """The service can't be used for the rest of this check."""

    def __init__(self, service: str, reason: str) -> None:
        super().__init__(f"{service}: {reason}")
        self.service = service
        self.reason = reason


@dataclass(frozen=True)
class Sent:
    """One thing that left this machine, for the log shown to the author."""

    service: str
    purpose: str
    content: str
    at: datetime = field(default_factory=lambda: datetime.now(UTC))


OnSend = Callable[[Sent], None]


class Caller:
    """Calls one service at the pace it allows."""

    def __init__(
        self,
        service: str,
        client: httpx.AsyncClient,
        *,
        per_second: float,
        at_once: int,
        rest: float = 0.0,
        timeout: float = 20.0,
        on_send: OnSend | None = None,
    ) -> None:
        self.service = service
        self.at_once = at_once
        self.down: str | None = None
        self._client = client
        self._gap = 1 / per_second
        self._rest = rest  # seconds to wait after an answer
        self._slots = asyncio.Semaphore(at_once)
        self._next_start = 0.0
        self._timeout = timeout
        self._on_send = on_send

    async def request(  # noqa: RET503 - giving up raises
        self,
        method: str,
        url: str,
        *,
        purpose: str,
        content: Iterable[str],
        timeout: float | None = None,  # noqa: ASYNC109 - passed on to httpx
        **options: Any,
    ) -> httpx.Response | None:
        """The answer, or None if the service has nothing under this address. Raises ServiceDown if it gives up."""
        async with self._slots:
            self._stop_if_down()
            if self._on_send:
                for item in content:
                    self._on_send(Sent(self.service, purpose, item))
            reason, failures = "didn't answer", 0
            for attempt in range(TRIES):
                await self._wait_for_turn()
                self._stop_if_down()
                try:
                    response = await self._client.request(method, url, timeout=timeout or self._timeout, **options)
                except httpx.TransportError as error:
                    reason = (
                        "took too long to answer" if isinstance(error, httpx.TimeoutException) else "can't be reached"
                    )
                    failures += 1
                else:
                    self._keep_to_limits(response)
                    if response.is_success:
                        return response
                    if response.status_code in (400, 404, 410, 414, 422):
                        return None
                    if response.status_code in (401, 403):
                        self._give_up("refused the request. Check the API key")
                    if response.status_code == 429:
                        reason = "is limiting requests"
                        wait = self._wait_asked_for(response) or min(10.0, 1.5 * 1.6**attempt)
                        if wait > LONGEST_WAIT or _budget_spent(response):
                            self._give_up("has reached its usage limit for now")
                        self._pause(wait)
                        continue
                    reason = "is having problems"
                    failures += 1
                finally:
                    self._pause(self._rest)
                if failures >= FAILURES:
                    break
                self._pause(2.0)
        self._give_up(reason)

    def _stop_if_down(self) -> None:
        if self.down:
            raise ServiceDown(self.service, self.down)

    def _give_up(self, reason: str) -> NoReturn:
        self.down = reason
        raise ServiceDown(self.service, reason)

    async def _wait_for_turn(self) -> None:
        while (early := self._next_start - monotonic()) > 0:  # noqa: ASYNC110 - it can move while we wait
            await sleep(early)
        self._next_start = monotonic() + self._gap

    def _pause(self, seconds: float) -> None:
        """No new request before this many seconds from now."""
        self._next_start = max(self._next_start, monotonic() + seconds)

    def _keep_to_limits(self, response: httpx.Response) -> None:
        """Slow down if the service says its limit is lower than ours. Never speed up."""
        limit, interval = (
            response.headers.get("x-rate-limit-limit", ""),
            response.headers.get("x-rate-limit-interval", ""),
        )
        if limit.isdigit() and int(limit) and (seconds := re.fullmatch(r"(\d+)s", interval)):
            self._gap = max(self._gap, int(seconds.group(1)) / int(limit))

    @staticmethod
    def _wait_asked_for(response: httpx.Response) -> float | None:
        value = response.headers.get("retry-after", "")
        return float(value) if value.isdigit() else None


def _budget_spent(response: httpx.Response) -> bool:
    try:
        return response.json().get("reason") in ("daily_budget", "insufficient_credits")
    except (ValueError, AttributeError):
        return False


def batches[T](items: Sequence[T], size: int) -> Iterator[Sequence[T]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def doi_link(doi: str | None) -> str | None:
    """Older DOIs hold characters that mean something else in an address, such as 10.1002/(SICI)…15/16<1661::AID…"""
    return f"https://doi.org/{quote(doi, safe='/:;()')}" if doi else None


def is_about_another_work(title: str) -> bool:
    return bool(_ABOUT_ANOTHER_WORK.match(title))


def says_retracted(title: str) -> bool:
    return bool(_RETRACTED_TITLE.match(title))


def kind(value: str | None, table: dict[str, RefType]) -> RefType:
    return table.get((value or "").lower(), RefType.OTHER)
