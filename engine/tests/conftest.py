from __future__ import annotations

import asyncio

import pytest
from thesis_checker import pipeline
from thesis_checker.services import base


class Clock:
    """Time that passes only when somebody sleeps, so waiting costs nothing and can be measured."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        await asyncio.sleep(0)


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(base, "monotonic", clock.monotonic)
    monkeypatch.setattr(pipeline, "monotonic", clock.monotonic)
    monkeypatch.setattr(base, "sleep", clock.sleep)
    return clock
