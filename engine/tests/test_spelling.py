"""Slips that don't stop a work from being recognised. The author is told, but the reference isn't called wrong."""

from __future__ import annotations

import pytest
from thesis_checker.compare import Printed, compare
from thesis_checker.models import Person, Record, Reference, RefType

CRASHES = Record(
    service="Test",
    title="Adolescent Sleep, School Start Times, and Teen Motor Vehicle Crashes",
    authors=[Person(family="Danner", given="Fred"), Person(family="Phillips", given="Barbara")],
    years=[2008],
    venue="Journal of Clinical Sleep Medicine",
    volume="4",
    first_page="533",
    last_page="535",
    type=RefType.ARTICLE,
)
TITLE = "Adolescent sleep, school start times, and teen motor vehicle crashes"


def slips(names: str = "Danner, F., & Phillips, B.", title: str = TITLE, record: Record = CRASHES) -> list[str]:
    raw = f"{names} (2008). {title}. Journal of Clinical Sleep Medicine, 4(6), 533–535."
    verdict = compare(Printed(Reference(id="r1", raw=raw)), record)
    assert verdict.agrees
    return verdict.notes


def test_nothing_is_said_about_the_right_spelling() -> None:
    assert slips() == []


@pytest.mark.parametrize(
    ("names", "note"),
    [
        ("Donner, F., & Phillips, B.", "Check the spelling of “Donner”. The database has “Danner”."),
        ("Fred Danner and Barbara Philips", "Check the spelling of “Barbara Philips”. The database has “Barbara Phillips”."),
    ],
)  # fmt: skip
def test_names(names: str, note: str) -> None:
    assert slips(names) == [note]


@pytest.mark.parametrize(
    ("printed", "recorded"),
    [("Mächler", "Maechler"), ("Maechler", "Mächler"), ("Machler", "Mächler"), ("Müller-Lüdenscheidt", "Mueller-Luedenscheidt"),
     ("Pecharsky", "Pecharskii"), ("Kowalski", "Kowalsky")],
)  # fmt: skip
def test_names_that_are_written_in_several_ways(printed: str, recorded: str) -> None:
    record = CRASHES.model_copy(update={"authors": [Person(family=recorded, given="Fred"), CRASHES.authors[1]]})
    assert slips(f"{printed}, F., & Phillips, B.", record=record) == []


def test_a_name_from_a_reference_manager() -> None:
    authors = [Person(family="Donner", given="Fred"), Person(family="Phillips", given="Barbara")]
    reference = Reference(id="r1", raw=f"Donner; Phillips (2008). {TITLE}", title=TITLE, authors=authors, year=2008)
    verdict = compare(Printed(reference), CRASHES)
    assert verdict.agrees
    assert verdict.notes == ["Check the spelling of “Fred Donner”. The database has “Fred Danner”."]


@pytest.mark.parametrize(
    ("right", "slip", "recorded"),
    [("school", "shcool", "School"), ("Adolescent", "Adolecsent", "Adolescent"), ("crashes", "crash", "Crashes")],
)
def test_words_of_the_title(right: str, slip: str, recorded: str) -> None:
    assert slips(title=TITLE.replace(right, slip)) == [
        f"Check the spelling of “{slip}”. The database has “{recorded}”."
    ]


@pytest.mark.parametrize(
    ("printed", "recorded"),
    [
        ("Modelling labour behaviour in urban centres", "Modeling Labor Behavior in Urban Centers"),
        ("Organising and analysing a catalogue of programmes", "Organizing and Analyzing a Catalog of Programs"),
        ("The ageing judgement of anaesthetised patients", "The Aging Judgment of Anesthetized Patients"),
        ("A road map for the café owner", "A Roadmap for the Cafe Owner"),
        ("Gross- und Kleinschreibung in Österreich", "Groß- und Kleinschreibung in Osterreich"),
        ("Präzision und Übung im Unterricht der Grundschule", "Praezision und Uebung im Unterricht der Grundschule"),
    ],
)
def test_other_ways_to_spell_are_right_too(printed: str, recorded: str) -> None:
    assert slips(title=printed, record=CRASHES.model_copy(update={"title": recorded})) == []


def test_the_version_of_the_title_that_is_printed_counts() -> None:
    translated = CRASHES.model_copy(
        update={"title": "Schlaf, Schulbeginn und Unfälle", "other_titles": [CRASHES.title]}
    )
    assert slips(title=TITLE.replace("vehicle", "vehicel"), record=translated) == [
        "Check the spelling of “vehicel”. The database has “Vehicle”."
    ]
