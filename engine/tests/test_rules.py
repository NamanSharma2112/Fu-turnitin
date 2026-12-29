"""The rules in section 2 of PLAN.md. A change that breaks one of these changes what the product is."""

from __future__ import annotations

import re
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

import word
from fakes import CROSSREF, DATACITE, OPENALEX, REGISTRY
from thesis_checker import CheckReport, read

ENGINE = Path(__file__).parents[1]
SOURCE = "\n".join(path.read_text(encoding="utf-8") for path in (ENGINE / "src").rglob("*.py"))
SERVICES = "\n".join(path.read_text(encoding="utf-8") for path in (ENGINE / "src").rglob("services/*.py"))


def test_rule_1_nothing_here_can_write_text() -> None:
    """A text-generating model would need another library or another service. Adding either has to be a decision."""
    project = tomllib.loads((ENGINE / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    libraries = {re.match(r"[\w-]+", line).group() for line in project["dependencies"]}  # type: ignore[union-attr]
    assert libraries == {"httpx", "lxml", "pydantic", "rapidfuzz"}
    assert "optional-dependencies" not in project
    outside = {
        line.split()[1].split(".")[0] for line in SOURCE.splitlines() if re.match(r"\s*(?:import|from) \w", line)
    }
    assert outside - set(sys.stdlib_module_names) == {"httpx", "lxml", "pydantic", "rapidfuzz"}
    # OpenAlex finds preprints by their address on arXiv, which is never called itself.
    called = SERVICES.replace('_ARXIV_ADDRESS = "http://arxiv.org/abs/"', "")
    assert set(re.findall(r"https?://([\w.-]+)", called)) == {OPENALEX, CROSSREF, DATACITE, REGISTRY}


def test_rules_2_and_4_no_scores_and_no_percentages() -> None:
    """Results are a status and a list of facts. A number would invite people to work on the number."""
    schema = CheckReport.model_json_schema(mode="serialization")
    kinds = {node["type"] for node in _nodes(schema) if isinstance(node.get("type"), str)}
    assert "number" not in kinds
    names = {name for node in _nodes(schema) for name in node.get("properties", {})}
    assert not [name for name in names if re.search(r"score|likel|probab|confid|percent|rating|risk", name)]


def test_rule_5_the_text_of_the_thesis_is_not_kept() -> None:
    file = word.docx(
        word.p("My unpublished finding is that turtles prefer the northern shore."),
        word.p("Nothing in this paragraph mentions anybody else."),
        word.p("Spending matters for growth (Barro, 1990)."),
        word.heading("References"),
        word.p("Barro, R. (1990). Government spending in a simple model. Journal of Political Economy, 98, S103–S125."),
    )
    kept = read(file, ".docx").model_dump_json()
    assert "Barro" in kept and "Spending matters" in kept  # the words around a citation, to help find it again
    assert "turtles" not in kept and "Nothing in this paragraph" not in kept


def _nodes(schema: object) -> Iterator[dict[str, object]]:
    if isinstance(schema, dict):
        yield schema
        for value in schema.values():
            yield from _nodes(value)
    elif isinstance(schema, list):
        for value in schema:
            yield from _nodes(value)
