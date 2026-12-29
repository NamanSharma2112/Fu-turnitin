"""The command line: what it prints, and the exit codes that scripts rely on."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
import word
from fakes import OPENALEX, FakeServices, Work
from thesis_checker import cli, pipeline

PROSPECT = Work("Prospect Theory: An Analysis of Decision under Risk", [("Daniel", "Kahneman"), ("Amos", "Tversky")], 1979,
                doi="10.2307/1914185", venue="Econometrica", volume="47", pages="263-291")  # fmt: skip
WITHDRAWN = Work(
    "Ileal lymphoid nodular hyperplasia in children",
    [("Andrew", "Wakefield")],
    1998,
    doi="10.1016/x",
    venue="The Lancet",
    retracted=True,
)

GOOD = """@article{prospect, title={Prospect Theory: An Analysis of Decision under Risk}, author={Kahneman, Daniel and Tversky, Amos},
  journal={Econometrica}, volume={47}, pages={263--291}, year={1979}}"""
WRONG_YEAR = GOOD.replace("prospect,", "wrongyear,").replace("1979", "1994")
MADE_UP = "@article{invented, title={Adaptive reference integrity scoring}, author={Okonkwo, S.}, journal={Scholarly Assurance}, year={2021}}"
RETRACTED = (
    "@article{gone, title={Ileal lymphoid nodular hyperplasia in children}, author={Wakefield, Andrew}, year={1998}}"
)

Run = Callable[..., tuple[int, str, str]]


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch) -> FakeServices:
    """Every client that the check opens talks to this instead of the internet."""
    services, real = FakeServices([PROSPECT, WITHDRAWN]), httpx.AsyncClient

    def client(**options: object) -> httpx.AsyncClient:
        return real(**(options | {"transport": services.transport}))  # type: ignore[arg-type]

    monkeypatch.setattr(pipeline.httpx, "AsyncClient", client)
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    monkeypatch.delenv("CONTACT_EMAIL", raising=False)
    return services


@pytest.fixture
def run(services: FakeServices, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Run:
    def run(content: str, *options: str) -> tuple[int, str, str]:
        file = tmp_path / "list.bib"
        file.write_text(content, encoding="utf-8")
        code = cli.main([str(file), *options])
        printed = capsys.readouterr()
        return code, printed.out, printed.err

    return run


def test_all_verified(run: Run) -> None:
    code, out, _ = run(GOOD)
    assert code == cli.ALL_VERIFIED
    assert "1 reference checked" in out and "Verified" in out
    assert "Kahneman" not in out  # nothing to look at


def test_all_lists_the_verified_ones_too(run: Run) -> None:
    assert "Kahneman" in run(GOOD, "--all")[1]


def test_problems_are_explained(run: Run) -> None:
    code, out, _ = run("\n".join([GOOD, WRONG_YEAR, MADE_UP, RETRACTED]))
    assert code == cli.NEEDS_ATTENTION
    assert out.index("RETRACTED") < out.index("DETAILS DIFFER") < out.index("COULDN’T VERIFY")
    assert "Year: yours says “1994”; found “1979”" in out
    assert "That doesn’t mean it’s wrong" in out
    assert "[invented]" in out


def test_the_same_work_under_two_names(run: Run) -> None:
    other = "@misc{again, title={Prospect theory}, author={Kahneman, D. and Tversky, A.}, year={1979}, doi={10.2307/1914185}}"
    code, out, _ = run(f"{GOOD}\n{other}")
    assert code == cli.NEEDS_ATTENTION
    assert "LISTED MORE THAN ONCE" in out and "same as: " in out


def test_a_citation_without_an_entry_is_shown_where_it_stands(
    services: FakeServices, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    long = "As every textbook on the subject repeats by now, people weigh losses more than gains"
    file = tmp_path / "thesis.docx"
    file.write_bytes(
        word.docx(
            word.p(f"{long} (Okafor, 1999), and {long[48:]} (Kahneman & Tversky, 1979)."),
            word.heading("References"),
            word.p("Kahneman, D., & Tversky, A. (1979). Prospect theory: An analysis of decision under risk. "
                   "Econometrica, 47(2), 263–291."),
        )
    )  # fmt: skip
    assert cli.main([str(file)]) == cli.NEEDS_ATTENTION
    out = " ".join(capsys.readouterr().out.split())
    assert "1 reference checked" in out
    assert "“Okafor, 1999” is cited, but isn’t in the list. “… " in out
    assert "gains (Okafor, 1999), and" in out
    assert "… …" not in out


def test_json(run: Run) -> None:
    code, out, _ = run(f"{GOOD}\n{MADE_UP}", "--json")
    report = json.loads(out)
    assert code == cli.NEEDS_ATTENTION
    assert [r["status"] for r in report["results"]] == ["verified", "unverified"]


def test_list_only_sends_nothing(run: Run, services: FakeServices) -> None:
    code, out, _ = run(GOOD, "--list-only")
    assert code == cli.ALL_VERIFIED
    assert "1 reference and 0 citations found" in out and "Kahneman" in out
    assert services.requests == []


def test_show_sent(run: Run, services: FakeServices) -> None:
    out = run(GOOD, "--show-sent")[1]
    assert out.count("  OpenAlex  ") == len(services.asked(OPENALEX)) > 0


def test_a_key_is_only_sent_to_its_own_service(
    run: Run, services: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENALEX_API_KEY", "secret-key")
    out = "".join(map(str, run(f"{GOOD}\n{MADE_UP}", "--all", "--show-sent")))
    assert "secret-key" not in out
    with_key = {r.url.host for r in services.requests if "secret-key" in f"{r.url}{dict(r.headers)}"}
    assert with_key == {OPENALEX}


@pytest.mark.parametrize(
    ("name", "reason"),
    [("missing.bib", "Can’t open"), ("notes.txt", "Use .docx, .bib or .ris"), ("broken.docx", "valid .docx")],
)
def test_files_that_cannot_be_used(tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str, reason: str) -> None:
    if name != "missing.bib":
        (tmp_path / name).write_text("hello")
    assert cli.main([str(tmp_path / name)]) == cli.FAILED
    assert reason in capsys.readouterr().err
