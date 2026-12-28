"""The rules in section 2 of PLAN.md, for the server. engine/tests/test_rules.py has those for the engine.

Rule 3, that rewording never closes an issue, is about the overlap check, which comes in Phase 2.
Rule 5, that theses stay private, is tested in test_access.py and test_checks.py.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from backstage import Backstage

SERVER = Path(__file__).parents[1]


def test_rule_1_nothing_here_can_write_text() -> None:
    """A text-generating model would need another library. Adding one has to be a decision."""
    project = tomllib.loads((SERVER / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    libraries = {re.match(r"[\w-]+", line).group() for line in project["dependencies"]}  # type: ignore[union-attr]
    assert libraries == {
        *("alembic", "argon2-cffi", "fastapi", "procrastinate", "psycopg", "pydantic-settings", "sqlalchemy"),
        *("thesis-checker", "uvicorn"),
    }


def test_only_the_engine_talks_to_the_outside() -> None:
    """So everything that leaves the server goes through the outbound log."""
    for path in (SERVER / "src").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"\b(?:AsyncClient|urlopen|requests\.|aiohttp|smtplib|socket\.)", source), path


def test_rules_2_and_4_no_scores_and_no_percentages(backstage: Backstage) -> None:
    shapes = backstage.app.openapi()["components"]["schemas"]
    names = {name for shape in shapes.values() for name in shape.get("properties", {})}
    assert {"status", "counts", "differences", "checked_by_hand"} <= names
    assert not [name for name in names if re.search(r"score|likel|probab|confid|percent|rating|risk|ai_", name)]
    fractions = [name for name, shape in shapes.items() if "'type': 'number'" in str(shape)]
    assert fractions == []
