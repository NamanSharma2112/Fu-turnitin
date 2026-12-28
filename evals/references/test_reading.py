"""The test set starts from plain text. This makes sure that a Word file with the same entries gives the same text."""

from __future__ import annotations

import json
from pathlib import Path

import word
from thesis_checker import read

ENTRIES = [
    " ".join(item["text"].split()) for item in json.loads(Path(__file__).with_name("held_out.json").read_text("utf-8"))
]


def test_every_reference_comes_out_of_a_word_file_whole() -> None:
    file = word.docx(
        word.heading("Introduction"), word.p("Some text."), word.heading("References"), *map(word.p, ENTRIES)
    )
    found = [" ".join(reference.raw.split()) for reference in read(file, ".docx").references]
    assert [entry for entry in ENTRIES if entry not in found] == []
    assert len(found) == len(ENTRIES)
