"""The command-line version: thesis-checker FILE"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import textwrap
from collections.abc import Iterator, Sequence
from pathlib import Path

from . import __version__
from .citations import find_repeated_works
from .models import STATUS_LABELS, CheckReport, CitationProblem, Document, Record, ReferenceResult, Status
from .pipeline import Settings, check_references
from .readers import READERS, UnreadableFile, read
from .services import Sent
from .text import count

ALL_VERIFIED, NEEDS_ATTENTION, FAILED = 0, 1, 2

_ORDER = (Status.RETRACTED, Status.DIFFERS, Status.UNVERIFIED, Status.NOT_CHECKED, Status.VERIFIED)
_MEANING = {
    Status.RETRACTED: "The work exists, but it was retracted or withdrawn. Don’t rely on it without saying so.",
    Status.DIFFERS: "The work exists, but some details don’t match. Check them against the work itself.",
    Status.UNVERIFIED: "No database has it. That doesn’t mean it’s wrong: books, theses, web pages, and older or "
    "non-English works are often missing. Open the source yourself and make sure it says what you cite it for.",
    Status.NOT_CHECKED: "A database didn’t answer, so these aren’t finished. Run the check again later.",
    Status.VERIFIED: "",
}
_FIELDS = {"title": "Title", "authors": "Authors", "year": "Year", "doi": "DOI", "arxiv": "arXiv number"}
_PROBLEMS = {
    "not_listed": "Cited in the text but not in the reference list",
    "never_cited": "In the reference list but never cited in the text",
    "duplicate": "Listed more than once",
}


def main(argv: Sequence[str] | None = None) -> int:
    args = _arguments(argv)
    try:
        document = read(args.file.read_bytes(), args.file.suffix)
    except OSError as error:
        return _fail(f"Can’t open {args.file}: {error.strerror}")
    except UnreadableFile as error:
        return _fail(f"Can’t read {args.file}: {error}")

    if args.list_only:
        print(document.model_dump_json(indent=2) if args.json else _listing(document))
        return ALL_VERIFIED

    sent: list[Sent] = []
    settings = Settings(os.environ.get("OPENALEX_API_KEY") or None, os.environ.get("CONTACT_EMAIL") or None)
    results = asyncio.run(
        check_references(document.references, settings, on_progress=_show_progress, on_send=sent.append)
    )
    problems = document.citation_problems + find_repeated_works(results, document.citation_problems)
    report = CheckReport(results=results, citation_problems=problems, notes=document.notes)
    print(report.model_dump_json(indent=2) if args.json else _readable(report, everything=args.all))
    if args.show_sent:
        print(_sent_log(sent), file=sys.stderr if args.json else sys.stdout)
    return NEEDS_ATTENTION if report.has_problems else ALL_VERIFIED


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="thesis-checker",
        description="Checks that the references in a thesis exist and are described correctly.",
        epilog="Only the references are sent to the databases, never the text of the thesis.",
    )
    parser.add_argument("file", type=Path, help=f"your draft or reference list ({', '.join(sorted(READERS))})")
    parser.add_argument("--all", action="store_true", help="also list the references that were verified")
    parser.add_argument("--list-only", action="store_true", help="show what was read from the file and send nothing")
    parser.add_argument("--show-sent", action="store_true", help="show everything that was sent, and to whom")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument("--version", action="version", version=__version__)
    return parser.parse_args(argv)


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return FAILED


def _show_progress(done: int, total: int) -> None:
    if sys.stderr.isatty():
        print(
            f"\rChecking references: {done} of {total}", end="\n" if done == total else "", file=sys.stderr, flush=True
        )


def _readable(report: CheckReport, *, everything: bool) -> str:
    counts = report.counts()
    lines = [f"{count(len(report.results), 'reference')} checked", ""]
    lines += [f"  {STATUS_LABELS[status]:<24}{counts[status]:>4}" for status in _ORDER if counts[status]]
    for status in _ORDER:
        chosen = [r for r in report.results if r.status is status]
        if chosen and (everything or status is not Status.VERIFIED or any(r.notes for r in chosen)):
            shown = chosen if everything or status is not Status.VERIFIED else [r for r in chosen if r.notes]
            heading = STATUS_LABELS[status] if shown == chosen else f"{STATUS_LABELS[status]}, with a remark"
            lines += ["", heading.upper()]
            lines += _wrap(_MEANING[status], "") if _MEANING[status] else []
            for result in shown:
                lines += ["", *_one_result(result)]
    printed = {r.reference.id: r.reference.raw for r in report.results}
    for kind, title in _PROBLEMS.items():
        problems = [p for p in report.citation_problems if p.kind == kind]
        if problems:
            lines += ["", title.upper(), *(line for p in problems for line in _one_problem(p, printed))]
    for note in report.notes:
        lines += ["", *_wrap(note, "")]
    return "\n".join(lines)


def _one_result(result: ReferenceResult) -> Iterator[str]:
    label = f"[{result.reference.label}] " if result.reference.label else ""
    yield from _wrap(label + result.reference.raw, "  ")
    for difference in result.differences:
        own = f"yours says “{difference.printed}”; " if difference.printed else ""
        yield from _wrap(f"- {_FIELDS[difference.field]}: {own}found “{difference.found}”", "    ")
    for note in result.notes:
        yield from _wrap(f"- {note}", "    ")
    if result.match and (result.differences or result.status is Status.RETRACTED):
        yield from _wrap(f"= {_describe(result.match)}", "    ")
    if result.closest:
        yield from _wrap(f"? The closest work found: {_describe(result.closest)}", "    ")


def _describe(record: Record) -> str:
    names = ", ".join(str(a) for a in record.authors[:3]) + (" et al." if len(record.authors) > 3 else "")
    parts = [names, str(record.years[0]) if record.years else "", record.title, record.venue or "", record.url or ""]
    return ". ".join(p.rstrip(".") for p in parts if p) + f" ({record.service})"


def _one_problem(problem: CitationProblem, printed: dict[str, str]) -> Iterator[str]:
    yield from _wrap(f"- {problem.text}", "  ")
    if problem.kind == "duplicate":
        yield from _wrap(f"same as: {printed[problem.reference_ids[0]]}", "    ")
    if problem.context:
        yield from _wrap(f"“{problem.context}”", "    ")


def _listing(document: Document) -> str:
    references, citations = count(len(document.references), "reference"), count(len(document.citations), "citation")
    lines = [f"{references} and {citations} found", ""]
    for reference in document.references:
        lines += _wrap(f"[{reference.label or reference.id}] {reference.raw}", "  ")
    return "\n".join(lines + [line for note in document.notes for line in ("", *_wrap(note, ""))])


def _sent_log(sent: Sequence[Sent]) -> str:
    lines = ["", "SENT TO OTHER SERVICES"]
    return "\n".join(lines + [f"  {s.at:%H:%M:%S}  {s.service}  {s.purpose}: {s.content}" for s in sent])


def _wrap(text: str, indent: str) -> list[str]:
    return textwrap.wrap(
        " ".join(text.split()), 100, initial_indent=indent, subsequent_indent=indent + "  ", break_long_words=False
    )


if __name__ == "__main__":
    sys.exit(main())
