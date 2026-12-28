"""Turns Word's XML into plain paragraphs, keeping track of fields as it goes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from lxml import etree

from . import embedded
from .package import attribute, local

_SKIP = {"del", "moveFrom", "delText", "delInstrText", "pPr", "rPr", "sectPr", "tblPr", "trPr", "tcPr", "sdtPr"}


@dataclass
class Paragraph:
    text: str = ""
    style: str = ""
    level: int | None = None  # heading level, from 1
    auto_number: bool = False  # Word numbers it, so the number isn't in the text
    generated: bool = False  # part of a list made by a reference manager
    note: bool = False  # from a footnote or endnote
    raised: list[tuple[int, int]] = field(default_factory=list)  # superscript text
    linked: list[tuple[int, int]] = field(default_factory=list)  # citations made by a reference manager
    links: list[str] = field(default_factory=list)  # web addresses behind the text


@dataclass
class ManagedCitation:
    paragraph: Paragraph
    start: int
    end: int
    items: embedded.Items


@dataclass
class Style:
    name: str
    level: int | None
    numbered: bool


@dataclass
class _Field:
    code: str = ""
    data: str = ""
    showing: bool = False  # past the code, so what follows is visible text
    bibliography: bool = False
    at: tuple[Paragraph, int] | None = None


class Walker:
    def __init__(self, styles: dict[str, Style], sources: embedded.Items) -> None:
        self.paragraphs: list[Paragraph] = []
        self.citations: list[ManagedCitation] = []
        self.unreadable = 0
        self._styles = styles
        self._sources = sources
        self._targets: dict[str, str] = {}
        self._fields: list[_Field] = []
        self._open: list[tuple[Paragraph, list[str]]] = []
        self._generated = 0
        self._note = False
        self._handlers: dict[str, Callable[[etree._Element], None]] = {
            "p": self._paragraph, "r": self._run, "sdt": self._control, "fldSimple": self._simple_field,
            "hyperlink": self._hyperlink, "AlternateContent": self._alternate,
        }  # fmt: skip

    def read(self, root: etree._Element, targets: dict[str, str], note: bool = False) -> None:
        self._targets, self._note = targets, note
        self._fields.clear()
        self._children(root)

    def _children(self, element: etree._Element) -> None:
        for child in element:
            name = local(child)
            if name and name not in _SKIP:
                self._handlers.get(name, self._children)(child)

    def _paragraph(self, element: etree._Element) -> None:
        paragraph = Paragraph(note=self._note)
        properties = next((e for e in element if local(e) == "pPr"), None)
        for item in properties if properties is not None else ():
            if local(item) == "pStyle" and (style := self._styles.get(attribute(item, "val"))):
                paragraph.style, paragraph.level = style.name, style.level
                paragraph.auto_number = paragraph.auto_number or style.numbered
            elif local(item) == "numPr":
                number = next((attribute(e, "val") for e in item if local(e) == "numId"), "")
                paragraph.auto_number = number not in ("", "0")
            elif local(item) == "outlineLvl" and attribute(item, "val").isdigit():
                paragraph.level = int(attribute(item, "val")) + 1
        self.paragraphs.append(paragraph)
        self._open.append((paragraph, []))
        self._children(element)
        self._settle()
        self._open.pop()

    def _settle(self) -> tuple[Paragraph, int] | None:
        """Move collected text into the current paragraph. Gives the position reached."""
        if not self._open:
            return None
        paragraph, pieces = self._open[-1]
        if pieces:
            paragraph.text += "".join(pieces)
            pieces.clear()
        return paragraph, len(paragraph.text)

    def _add(self, text: str, raised: bool = False) -> None:
        if not self._open or not text or not all(f.showing for f in self._fields):
            return
        paragraph, pieces = self._open[-1]
        if raised:
            self._settle()
            start = len(paragraph.text)
            if paragraph.raised and paragraph.raised[-1][1] == start:
                start = paragraph.raised.pop()[0]
            paragraph.raised.append((start, len(paragraph.text) + len(text)))
        pieces.append(text)
        if self._generated or any(f.bibliography for f in self._fields):
            paragraph.generated = True

    def _run(self, element: etree._Element) -> None:
        raised = False
        properties = next((e for e in element if local(e) == "rPr"), None)
        for item in properties if properties is not None else ():
            value = attribute(item, "val")
            if local(item) == "vertAlign":
                raised = value == "superscript"
            elif local(item) == "vanish" and value not in ("0", "false", "off"):
                return
        for child in element:
            name = local(child)
            if name == "t":
                self._add(child.text or "", raised)
            elif name == "tab":
                self._add("\t")
            elif name in ("br", "cr"):
                self._add("\n")
            elif name == "noBreakHyphen":
                self._add("-")
            elif name == "fldChar":
                self._field_mark(child)
            elif name == "instrText" and self._fields:
                self._fields[-1].code += child.text or ""
            elif name == "AlternateContent":
                self._alternate(child)
            elif name and name not in _SKIP:
                self._children(child)

    def _field_mark(self, element: etree._Element) -> None:
        kind = attribute(element, "fldCharType")
        if kind == "begin":
            data = next((e.text or "" for e in element if local(e) == "fldData"), "")
            self._fields.append(_Field(data=data))
        elif kind == "separate" and self._fields:
            top = self._fields[-1]
            top.showing, top.bibliography = True, embedded.is_bibliography(top.code)
            top.at = self._settle()
        elif kind == "end" and self._fields:
            self._finish(self._fields.pop())

    def _simple_field(self, element: etree._Element) -> None:
        code = attribute(element, "instr")
        self._fields.append(_Field(code, "", True, embedded.is_bibliography(code), self._settle()))
        self._children(element)
        self._finish(self._fields.pop())

    def _finish(self, done: _Field) -> None:
        if self._fields and "EN.CITE" in done.code and "EN.CITE" in self._fields[-1].code:
            # EndNote nests a second field that only carries data.
            self._fields[-1].data = self._fields[-1].data or done.data
            return
        items = embedded.items_in_field(done.code, done.data, self._sources)
        if items is None:
            return
        self._cite(done.at, items)

    def _cite(self, at: tuple[Paragraph, int] | None, items: embedded.Items) -> None:
        here = self._settle()
        if not items:
            self.unreadable += 1
        elif at and here:
            paragraph, start = at
            end = here[1] if here[0] is paragraph else len(paragraph.text)
            paragraph.linked.append((start, end))
            self.citations.append(ManagedCitation(paragraph, start, end, items))

    def _control(self, element: etree._Element) -> None:
        properties = next((e for e in element if local(e) == "sdtPr"), None)
        tag = next((attribute(e, "val") for e in properties if local(e) == "tag"), "") if properties is not None else ""
        listing = tag.startswith("MENDELEY_BIBLIOGRAPHY")
        self._generated += listing
        at = self._settle()
        self._children(element)
        self._generated -= listing
        if tag.startswith(embedded.MENDELEY_TAG):
            self._cite(at, embedded.items_in_tag(tag))

    def _hyperlink(self, element: etree._Element) -> None:
        target = self._targets.get(attribute(element, "id"), "")
        if target and self._open:
            self._open[-1][0].links.append(target)
        self._children(element)

    def _alternate(self, element: etree._Element) -> None:
        """The same content in two forms. Reading both would repeat it."""
        choice = next((e for e in element if local(e) == "Choice"), None)
        fallback = next((e for e in element if local(e) == "Fallback"), None)
        chosen = choice if choice is not None else fallback
        if chosen is not None:
            self._children(chosen)
