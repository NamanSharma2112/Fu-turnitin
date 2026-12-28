"""The scorer itself, on made-up results. None of this touches the test set or its scores."""

from __future__ import annotations

import httpx
import pytest
from fakes import FakeServices, Work
from recorded import NotRecorded, Recorder, Replayer, load, save, trim
from score import GENUINE, INVENTED, WRONG, check, play_back, problems, references, scores
from thesis_checker import Reference, ReferenceResult, Status
from thesis_checker.models import Difference

BEES = Work("Optic neuropathy after a bee sting", [("Ann", "Maltz")], 2000, "10.1/bees", "Eye", "107", "193-195")
SET = [
    {"id": "a", "label": GENUINE, "text": "Maltz A. Optic neuropathy after a bee sting. Eye 2000; 107: 193-195."},
    {"id": "b", "label": WRONG, "wrong": "year", "text": "Maltz A. Optic neuropathy after a bee sting. Eye 2006; 107: 193."},
    {"id": "c", "label": INVENTED, "text": "Fairwell J. The ledger and the loom. Pennine Press, 1994."},
]  # fmt: skip


def result(status: Status, *fields: str) -> ReferenceResult:
    differences = [Difference.model_validate({"field": f, "printed": "", "found": ""}) for f in fields]
    return ReferenceResult(reference=Reference(id="x", raw="x"), status=status, differences=differences)


def test_every_score_is_a_share_of_its_own_label() -> None:
    right = [result(Status.VERIFIED), result(Status.DIFFERS, "year"), result(Status.UNVERIFIED)]
    assert set(scores(SET, right).values()) == {100.0}
    wrong = [result(Status.DIFFERS, "title"), result(Status.VERIFIED), result(Status.VERIFIED)]
    assert scores(SET, wrong) == {
        "genuine: verified": 0.0,
        "genuine: not told that details differ": 0.0,
        "genuine: not told that it was retracted": 100.0,
        "wrong details: not verified": 0.0,
        "wrong details: the mistake is named": 0.0,
        "invented: not verified": 0.0,
    }


def test_the_mistake_has_to_be_the_one_that_is_named() -> None:
    found = scores(SET, [result(Status.VERIFIED), result(Status.DIFFERS, "title"), result(Status.UNVERIFIED)])
    assert found["wrong details: not verified"] == 100.0
    assert found["wrong details: the mistake is named"] == 0.0


def test_a_missed_target_and_a_fall_of_more_than_two_points_both_fail() -> None:
    good = {"invented: not verified": 100.0, "genuine: not told that details differ": 97.0, "genuine: verified": 80.0}
    assert problems(good, {}) == []
    assert problems(good, good | {"genuine: verified": 82.0}) == []
    assert problems(good, good | {"genuine: verified": 83.0}) == ["genuine: verified: 80.0%. It was 83.0%"]
    assert problems(good | {"invented: not verified": 95.0}, {}) == [
        "invented: not verified: 95.0%. The target is 100.0%"
    ]
    assert problems(good | {"genuine: not told that details differ": 94.0}, {}) != []


async def test_recorded_answers_give_the_same_results_again(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    services = FakeServices([BEES])
    recorder = Recorder()
    monkeypatch.setattr(recorder, "_client", httpx.AsyncClient(transport=services.transport))
    first = await check(SET, recorder)
    save(tmp_path / "answers", recorder.answers)

    replayer = Replayer(load(tmp_path / "answers"))
    asked = len(services.requests)
    again = await play_back(SET, replayer)
    assert [r.status for r in again] == [r.status for r in first]
    assert [r.status for r in again] == [Status.VERIFIED, Status.DIFFERS, Status.UNVERIFIED]
    assert len(services.requests) == asked
    # The works looked up together can be looked up apart, so a small change to the engine needs no new recording.
    assert [r.status for r in await play_back(SET[:1], Replayer(recorder.answers))] == [Status.VERIFIED]


async def test_a_search_that_was_never_recorded_is_an_error_not_an_empty_answer() -> None:
    with pytest.raises(NotRecorded):
        await play_back(SET, Replayer({}))
    filled = Replayer({}, fill_gaps=True)
    assert {r.status for r in await play_back(SET, filled)} == {Status.UNVERIFIED}
    assert filled.filled > 0


def test_only_what_the_engine_reads_is_kept() -> None:
    answer = {
        "results": [
            {
                "title": "A",
                "abstract": "long",
                "authorships": [{"author": {"id": 1, "display_name": "B"}, "raw_affiliation_strings": ["C"]}],
            }
        ]
    }
    wanted = {"results": {"title": None, "authorships": {"author": {"display_name": None}}}}
    assert trim(answer, wanted) == {"results": [{"title": "A", "authorships": [{"author": {"display_name": "B"}}]}]}


def test_references_are_read_as_from_a_word_file() -> None:
    typed = {"id": "d", "text": "Smith J. Bees. Eye 2000. doi:10.1000/ABC.5. arXiv:1706.03762"}
    reference = references([typed])[0]
    assert (reference.doi, reference.arxiv, reference.title) == ("10.1000/abc.5", "1706.03762", None)
