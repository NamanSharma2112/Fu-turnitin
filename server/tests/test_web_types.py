"""The web pages are type-checked against the API as it really is."""

from __future__ import annotations

import api_types


def test_the_types_are_up_to_date() -> None:
    assert api_types.FILE.read_text("utf-8") == api_types.types(), "Run: uv run python web/api_types.py"
