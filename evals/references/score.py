"""Scores the reference check on 150 references whose answers are known.

    uv run python evals/references/score.py            recorded answers: no internet, a few seconds
    uv run python evals/references/score.py --live     asks the real services, and records what they say
    uv run python evals/references/score.py --save     also saves the scores, as the ones to compare with

It fails when a target from PLAN.md is missed, or when a score falls more than 2 points below the saved one.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import httpx
from recorded import NotRecorded, Recorder, Replayer, load, no_waiting, save
from thesis_checker import Reference, ReferenceResult, Settings, Status, check_references
from thesis_checker.readers.fields import find_arxiv, find_doi

HERE = Path(__file__).parent
SCORES = HERE / "scores.json"
ANSWERS = HERE / "answers.json.gz"
MOST_LOST = 2.0  # points

GENUINE, WRONG, INVENTED = "genuine", "wrong details", "invented"

Labelled = dict[str, Any]


def references(labelled: list[Labelled]) -> list[Reference]:
    """The same as for an entry typed into a Word file."""
    return [
        Reference(id=item["id"], raw=item["text"], doi=find_doi(item["text"]), arxiv=find_arxiv(item["text"]))
        for item in labelled
    ]


def names_the_mistake(item: Labelled, result: ReferenceResult) -> bool:
    return any(d.field == item["wrong"] for d in result.differences)


def scores(labelled: list[Labelled], results: list[ReferenceResult]) -> dict[str, float]:
    """Percentages, all of them better when higher."""
    pairs = {label: [p for p in zip(labelled, results, strict=True) if p[0]["label"] == label] for label in _LABELS}

    def share(label: str, good: Any) -> float:
        return round(100 * sum(bool(good(item, result)) for item, result in pairs[label]) / len(pairs[label]), 1)

    return {
        "genuine: verified": share(GENUINE, lambda _, r: r.status is Status.VERIFIED),
        "genuine: not told that details differ": share(GENUINE, lambda _, r: r.status is not Status.DIFFERS),
        "genuine: not told that it was retracted": share(GENUINE, lambda _, r: r.status is not Status.RETRACTED),
        "wrong details: not verified": share(WRONG, lambda _, r: r.status is not Status.VERIFIED),
        "wrong details: the mistake is named": share(WRONG, names_the_mistake),
        "invented: not verified": share(INVENTED, lambda _, r: r.status is not Status.VERIFIED),
    }


_LABELS = (GENUINE, WRONG, INVENTED)
TARGETS = {"invented: not verified": 100.0, "genuine: not told that details differ": 95.0}


def problems(now: dict[str, float], saved: dict[str, float]) -> list[str]:
    missed = [
        f"{name}: {now[name]}%. The target is {target}%" for name, target in TARGETS.items() if now[name] < target
    ]
    fallen = [
        f"{name}: {now[name]}%. It was {before}%"
        for name, before in saved.items()
        if name in now and before - now[name] > MOST_LOST
    ]
    return missed + fallen


def as_expected(item: Labelled, result: ReferenceResult) -> bool:
    if item["label"] == GENUINE:
        return result.status is Status.VERIFIED
    if item["label"] == WRONG:
        return names_the_mistake(item, result)
    return result.status is not Status.VERIFIED


def describe(item: Labelled, result: ReferenceResult) -> str:
    lines = [f"{item['id']} [{item['label']}] {result.status.value}: {item['text']}"]
    if item.get("note"):
        lines.append(f"      label: {item['note']}")
    lines += [f"      {d.field}: “{d.printed}” / “{d.found}”" for d in result.differences]
    lines += [f"      note: {note}" for note in result.notes]
    for name, record in (("match", result.match), ("closest", result.closest)):
        if record:
            authors = ", ".join(str(a) for a in record.authors[:3])
            lines.append(f"      {name}: {record.title} | {authors} | {record.years} | {record.service} {record.url}")
    return "\n".join(lines)


def table(labelled: list[Labelled], results: list[ReferenceResult]) -> str:
    found = Counter((item["label"], result.status) for item, result in zip(labelled, results, strict=True))
    rows = [["", *(status.value for status in Status)]]
    rows += [[label, *(str(found[label, status]) for status in Status)] for label in _LABELS]
    return "\n".join(f"{row[0]:<15}" + "".join(f"{cell:>13}" for cell in row[1:]) for row in rows)


async def check(labelled: list[Labelled], transport: httpx.AsyncBaseTransport) -> list[ReferenceResult]:
    return await check_references(references(labelled), Settings(), transport=transport)


async def play_back(labelled: list[Labelled], replayer: Replayer) -> list[ReferenceResult]:
    with no_waiting():
        return await check(labelled, replayer)


async def check_live(labelled: list[Labelled]) -> list[ReferenceResult]:
    """Asks the real services, and saves their answers after making sure that they give the same results again."""
    recorder, start = Recorder(), time.monotonic()
    results = await check(labelled, recorder)
    print(f"{len(labelled)} references in {time.monotonic() - start:.0f} seconds. {recorder.summary()}")
    # Searches that were skipped because time ran out are saved as having found nothing.
    replayer = Replayer(recorder.answers, fill_gaps=True)
    again = await play_back(labelled, replayer)
    changed = [a.reference.id for a, b in zip(results, again, strict=True) if a.status != b.status]
    if changed:
        print(f"The recorded answers give another result for {', '.join(changed)}.")
    print(f"{replayer.filled} searches were skipped because time ran out.")
    save(ANSWERS, replayer.answers)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Scores the reference check on references whose answers are known.")
    parser.add_argument("--live", action="store_true", help="ask the real services, and record their answers")
    parser.add_argument("--save", action="store_true", help="save these scores as the ones to compare with")
    parser.add_argument("--show", action="store_true", help="list every reference with an unexpected result")
    options = parser.parse_args()

    labelled = json.loads((HERE / "held_out.json").read_text("utf-8"))
    try:
        run = check_live(labelled) if options.live else play_back(labelled, Replayer(load(ANSWERS)))
        results = asyncio.run(run)
    except NotRecorded as problem:
        print(f"{problem}\nThe engine now asks something new. Run this again with --live.")
        return 2

    now = scores(labelled, results)
    saved = json.loads(SCORES.read_text("utf-8"))["scores"] if SCORES.exists() else {}
    if options.show:
        unexpected = [pair for pair in zip(labelled, results, strict=True) if not as_expected(*pair)]
        print("\n\n".join(describe(*pair) for pair in unexpected), end="\n\n")
    print(table(labelled, results), end="\n\n")
    for name, value in now.items():
        print(f"{name:<42}{value:>6}%" + (f"   was {saved[name]}%" if name in saved and saved[name] != value else ""))
    found = problems(now, saved)
    print("", *(f"FAILED  {problem}" for problem in found), sep="\n" if found else "")
    if options.save:
        statuses = {item["id"]: result.status.value for item, result in zip(labelled, results, strict=True)}
        SCORES.write_text(json.dumps({"scores": now, "results": statuses}, indent=1) + "\n", "utf-8")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
