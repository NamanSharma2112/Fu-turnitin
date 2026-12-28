from __future__ import annotations

import pytest
from fakes import Clock


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    return Clock.replacing(monkeypatch)
