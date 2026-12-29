"""Reads .ris files, as exported by Zotero, EndNote, Mendeley and most databases."""

from __future__ import annotations

import re

from ..models import Document, Reference, RefType
from .decode import decode
from .errors import UnreadableFile
from .fields import Fields, find_year, people

_TYPES = {
    "JOUR": RefType.ARTICLE, "JFULL": RefType.ARTICLE, "MGZN": RefType.ARTICLE, "NEWS": RefType.ARTICLE,
    "EJOUR": RefType.ARTICLE, "BOOK": RefType.BOOK, "EBOOK": RefType.BOOK, "EDBOOK": RefType.BOOK,
    "CHAP": RefType.CHAPTER, "ECHAP": RefType.CHAPTER, "CONF": RefType.CONFERENCE, "CPAPER": RefType.CONFERENCE,
    "THES": RefType.THESIS, "RPRT": RefType.REPORT, "GOVDOC": RefType.REPORT, "DATA": RefType.DATASET,
    "ELEC": RefType.WEB, "WEB": RefType.WEB, "BLOG": RefType.WEB, "UNPB": RefType.PREPRINT, "INPR": RefType.PREPRINT,
    "COMP": RefType.SOFTWARE,
}  # fmt: skip
_LINE = re.compile(r"^([A-Z][A-Z0-9])  ?-(?: (.*))?$")


def read_ris(data: bytes) -> Document:
    references: list[Reference] = []
    notes: list[str] = []
    entry: dict[str, list[str]] = {}
    last = ""

    def finish() -> None:
        if not entry:
            return
        fields = _convert(entry)
        if fields.title or fields.authors:
            references.append(fields.reference(f"r{len(references) + 1}"))
        elif set(entry) - {"TY"}:
            notes.append("An entry with no title or author was skipped.")
        entry.clear()

    for line in decode(data).split("\n"):
        match = _LINE.match(line.rstrip())
        if not match:
            if entry and last and line.strip():  # a long value carried over to the next line
                entry[last][-1] += " " + line.strip()
            continue
        tag, value = match.group(1), (match.group(2) or "").strip()
        if tag in ("TY", "ER"):
            finish()
        if tag != "ER":
            entry.setdefault(tag, []).append(value)
            last = tag
    finish()
    if not references:
        raise UnreadableFile("No references were found in this .ris file.")
    return Document(kind="ris", references=references, notes=notes)


def _convert(entry: dict[str, list[str]]) -> Fields:
    def first(*tags: str) -> str:
        return next((v for tag in tags for v in entry.get(tag, []) if v), "")

    start, end = first("SP"), first("EP")
    authors = next((entry[tag] for tag in ("AU", "A1", "A2", "ED") if any(entry.get(tag, []))), [])
    return Fields(
        label=first("ID", "LB"),
        type=_TYPES.get(first("TY").upper(), RefType.OTHER),
        title=first("TI", "T1", "CT", "BT"),
        authors=people([a for a in authors if a.lower().strip(" .") != "et al"]),
        more_authors=any(a.lower().strip(" .") == "et al" for a in authors),
        year=find_year(first("PY", "Y1", "DA")),
        venue=first("T2", "JF", "JO", "JA", "BT") if first("TI", "T1", "CT") else "",
        volume=first("VL"),
        issue=first("IS"),
        pages=f"{start}-{end}" if start and end and "-" not in start else start,
        publisher=first("PB"),
        doi=first("DO") or next((v for v in entry.get("M3", []) if v.startswith("10.")), ""),
        url=first("UR", "L2"),
    )
