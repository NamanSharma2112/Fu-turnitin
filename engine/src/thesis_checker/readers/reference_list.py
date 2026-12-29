"""Finds the printed reference list in a document and splits it into entries."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from ..text import fold
from ..uncapitalised import starts_with_a_name
from ..wordlists import PARTICLES
from .walk import Paragraph

_HEADINGS = {
    # English
    "references", "reference", "reference list", "list of references", "references cited", "references and notes",
    "bibliography", "selected bibliography", "references and bibliography", "bibliography and references",
    "works cited", "literature cited", "literature", "sources", "cited literature", "cited works",
    # German, French, Spanish, Portuguese, Italian, Dutch
    "literaturverzeichnis", "literatur", "quellenverzeichnis", "quellen und literaturverzeichnis", "referenzen",
    "bibliographie", "references bibliographiques", "liste des references", "bibliografia", "referencias",
    "referencias bibliograficas", "literatura citada", "obras citadas", "riferimenti bibliografici", "riferimenti",
    "literatuurlijst", "literatuur", "bibliografie", "referenties", "literatura",
    # Turkish, Indonesian, Polish, Russian, Chinese
    "kaynakca", "kaynaklar", "daftar pustaka", "spis literatury", "литература", "список литературы", "参考文献",
}  # fmt: skip
_ENDINGS = {
    "acknowledgements", "acknowledgments", "acknowledgement", "curriculum vitae", "vita", "cv", "biography",
    "about the author", "about the authors", "biographical sketch", "index", "glossary", "abbreviations",
    "list of publications", "publications", "declaration", "supplementary material", "supplementary materials",
    "supporting information", "author contributions", "funding", "conflict of interest", "conflicts of interest",
    "figure legends", "tables", "figures", "notes", "endnotes", "danksagung", "lebenslauf", "eidesstattliche erklarung",
    "remerciements", "agradecimientos", "agradecimentos", "resumen", "abstract", "summary",
}  # fmt: skip
_APPENDIX = re.compile(r"^(?:appendix|appendices|annex|annexes|annexe|anhang|anexo|anexos|apendice|ek|lampiran)\b")
_NUMBERING = re.compile(
    r"^\s*(?:(?:chapter|section|kapitel|chapitre|cap[ií]tulo)\s+)?"
    r"(?:(?:\d+(?:\.\d+)*|[IVXLC]+|[A-Z])(?:[.:)–—-]|\s)+\s*)?",
    re.I,
)
_CONTENTS_LINE = re.compile(r"(?:\t|\.{3,}|…)\s*[\divxlc]+\s*$", re.I)
_LABEL = re.compile(
    r"^\s*(?:\[(\d{1,4}[a-z]?|[A-Za-z][\w+*-]{0,14}\d{2}[a-z]?)\]|\((\d{1,4})\)|(\d{1,3})\s*[.)](?=\s|[^\W\d])|(\d{1,3})\t)\s*"
)
_REPEATED_AUTHOR = re.compile(r"^\s*(?:[—–―‒_]+|-{2,})\s*[.,:;]?\s*(?=[(\d“\"‘'\w])")
_DATED = re.compile(
    r"(?<!\d)(?:1[5-9]\d\d|20\d\d)(?!\d)|\b(?:n\.\s?d\.|s\.\s?f\.|o\.\s?J\.|in press|forthcoming)", re.I
)
_AUTHOR_PART = re.compile(r"[.,;:]?\s*[(\[]?(?<!\d)(?:1[5-9]\d\d|20\d\d)(?!\d)|[“\"„«]")
_CONTINUES = re.compile(
    r"^(?:https?:|www\.|doi\b|available\b|retrieved\b|accessed\b|pp?\.\s*\d|\d+\s*[-–:(]\s*\d)", re.I
)
_FINISHED = re.compile(r"[.)\]\d\"”]$|(?://|www\.)\S+$")  # how a whole reference ends
_CITES = re.compile(  # "(Barro, 1990)" and the like, which running text has and a reference hasn't
    r"\((?:e\.g\.,?\s|see\s)?[^\W\d_a-z][\w'’-]+(?:(?:,|\sand|\s&|\set\sal\.?)[^()]{0,60})?,?\s(?:1[5-9]|20)\d\d[a-z]?\)"
)


@dataclass
class Entry:
    text: str
    label: str = ""
    links: list[str] = field(default_factory=list)


@dataclass
class ReferenceList:
    entries: list[Entry]
    paragraphs: set[int]  # which of the document's paragraphs the list takes up
    numbered: bool


def looks_like_reference(text: str) -> bool:
    return 25 <= len(text) <= 2500 and bool(_DATED.search(text)) and len(re.findall(r"[.,:;]", text)) >= 2


def find_reference_list(paragraphs: Sequence[Paragraph]) -> ReferenceList:
    """Uses headings first, then lists made by a reference manager, then the look of the last pages."""
    sections = _sections(paragraphs)
    covered = {i for section in sections for i in section}
    generated = [i for i, p in enumerate(paragraphs) if p.generated and i not in covered and p.text.strip()]
    if generated:
        sections.append(generated)
    if not sections:
        sections = _closing_run(paragraphs)
    entries: list[Entry] = []
    numbered = False
    for section in sections:
        found, has_numbers = _entries([paragraphs[i] for i in section])
        entries += found
        numbered = numbered or has_numbers
    return ReferenceList(entries, {i for section in sections for i in section}, numbered)


def _heading_text(paragraph: Paragraph) -> str:
    text = paragraph.text.strip()
    if len(text) > 80 or paragraph.style.startswith("toc") or _CONTENTS_LINE.search(paragraph.text):
        return ""
    whole = fold(text)
    return whole if whole in _HEADINGS else fold(_NUMBERING.sub("", text, count=1))


def _sections(paragraphs: Sequence[Paragraph]) -> list[list[int]]:
    sections: list[list[int]] = []
    i = 0
    while i < len(paragraphs):
        if _heading_text(paragraphs[i]) not in _HEADINGS:
            i += 1
            continue
        level = paragraphs[i].level
        end = i + 1
        while end < len(paragraphs) and not _ends(paragraphs[end], level):
            end += 1
        inside = [k for k in range(i + 1, end) if paragraphs[k].text.strip()]
        # A heading in the contents page, or a chapter called "Literature", isn't followed by references.
        if any(looks_like_reference(paragraphs[k].text) for k in inside[:4]):
            sections.append(inside)
        i = max(end, i + 1)
    return sections


def _ends(paragraph: Paragraph, level: int | None) -> bool:
    if paragraph.note:
        return True
    text = _heading_text(paragraph)
    if text in _HEADINGS:
        return True
    if paragraph.level is not None and text:
        return level is None or paragraph.level <= level
    return text in _ENDINGS or bool(_APPENDIX.match(text))


def _closing_run(paragraphs: Sequence[Paragraph]) -> list[list[int]]:
    """With no heading to go by, take the longest unbroken run of reference-like paragraphs."""
    best: list[int] = []
    run: list[int] = []
    for i, paragraph in enumerate(paragraphs):
        if paragraph.note or not paragraph.text.strip():
            continue
        if looks_like_reference(paragraph.text) and _starts_entry(paragraph.text):
            run.append(i)
            best = run if len(run) > len(best) else best
        else:
            run = []
    while best and _CITES.search(paragraphs[best[0]].text):
        best = best[1:]  # the end of the text before the list
    return [best] if len(best) >= 5 else []


def _starts_entry(text: str) -> bool:
    text = _LABEL.sub("", text, count=1).lstrip("“\"'‘[(")
    first = text.split(None, 1)[0] if text.split() else ""
    return first[:1].isupper() or first.lower() in PARTICLES or bool(_REPEATED_AUTHOR.match(text))


def _entries(paragraphs: list[Paragraph]) -> tuple[list[Entry], bool]:
    lines: list[tuple[str, Paragraph]] = []
    for paragraph in paragraphs:
        parts = [part for part in paragraph.text.split("\n") if part.strip()]
        # Some lists are one long paragraph with line breaks between the entries.
        separate = len(parts) > 1 and sum(looks_like_reference(part) for part in parts) == len(parts)
        lines += [(part, paragraph) for part in parts] if separate else [(" ".join(parts), paragraph)]

    labelled = [bool(_LABEL.match(text)) for text, _ in lines]
    numbered_by_word = sum(p.auto_number for _, p in lines) > 0.6 * len(lines)
    by_label = not numbered_by_word and sum(labelled) >= 0.6 * len(lines)
    entries: list[Entry] = []
    pending = ""
    for text, paragraph in lines:
        text = " ".join(text.split())
        label = pending
        if by_label and (match := _LABEL.match(text)):
            label = next(g for g in match.groups() if g)
            text = text[match.end() :]
            if not text:  # the number sits in its own table cell
                pending = label
                continue
        pending = ""
        if numbered_by_word and paragraph.auto_number:
            label = str(len(entries) + 1)
        if entries and _continues(entries[-1].text, text, bool(label), by_label or numbered_by_word):
            entries[-1].text += " " + text
            entries[-1].links += paragraph.links
        elif _is_subheading(text, paragraph):
            continue
        else:
            if entries and (dash := _REPEATED_AUTHOR.match(text)):
                author = _AUTHOR_PART.split(entries[-1].text, maxsplit=1)[0].rstrip(" .,")
                text = f"{author}. {text[dash.end() :]}"
            entries.append(Entry(text, label, list(paragraph.links)))
    return [e for e in entries if sum(c.isalpha() for c in e.text) >= 12], by_label or numbered_by_word


def _continues(previous: str, text: str, has_label: bool, list_has_labels: bool) -> bool:
    if has_label:
        return False
    if list_has_labels:
        return True
    if _CONTINUES.match(text):
        return True
    first = text.split(None, 1)[0] if text.split() else ""
    if not first[:1].islower():
        return False
    is_name = first in PARTICLES or starts_with_a_name(text, surely=not _FINISHED.search(previous))
    return not (is_name and looks_like_reference(text))


def _is_subheading(text: str, paragraph: Paragraph) -> bool:
    if paragraph.level is not None:
        return True
    return len(text.split()) <= 6 and not re.search(r"\d", text) and not re.search(r"[.,;]", text.rstrip(".:"))
