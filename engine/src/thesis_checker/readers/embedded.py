"""Reads the citation data that reference managers leave inside Word files.

Zotero and Mendeley Desktop keep JSON in a field code. The newer Mendeley Cite keeps the same JSON, encoded, in the
tag of a content control. EndNote keeps XML in the field code or beside it. Word's own citations point to a list of
sources stored in a separate part of the file.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from typing import Any

from lxml import etree

from ..models import Person, RefType
from ..text import fold
from .fields import Fields, find_year, people
from .package import attribute, local, parse_xml

MENDELEY_TAG = "MENDELEY_CITATION_v3_"
_BIBLIOGRAPHY = re.compile(r"\s*(?:ADDIN\s+(?:ZOTERO_BIBL|EN\.REFLIST|Mendeley Bibliography)|BIBLIOGRAPHY\b)", re.I)
_WORD_CITATION = re.compile(r"\s*CITATION\s+(\S+)", re.I)
_CSL = re.compile(r"\s*ADDIN\s+(?:ZOTERO_ITEM\s+)?CSL_CITATION", re.I)
_ENDNOTE = re.compile(r"\s*ADDIN\s+EN\.CITE", re.I)
_UNUSABLE = re.compile(r"[\x00-\x1f\x7f\ud800-\udfff]+")

_CSL_TYPES = {
    "article-journal": RefType.ARTICLE, "article-magazine": RefType.ARTICLE, "article-newspaper": RefType.ARTICLE,
    "review": RefType.ARTICLE, "book": RefType.BOOK, "chapter": RefType.CHAPTER, "entry-encyclopedia": RefType.CHAPTER,
    "entry-dictionary": RefType.CHAPTER, "paper-conference": RefType.CONFERENCE, "thesis": RefType.THESIS,
    "report": RefType.REPORT, "article": RefType.PREPRINT, "dataset": RefType.DATASET, "webpage": RefType.WEB,
    "post": RefType.WEB, "post-weblog": RefType.WEB, "software": RefType.SOFTWARE,
}  # fmt: skip
_ENDNOTE_TYPES = {
    "journal article": RefType.ARTICLE, "electronic article": RefType.ARTICLE, "newspaper article": RefType.ARTICLE,
    "magazine article": RefType.ARTICLE, "book": RefType.BOOK, "edited book": RefType.BOOK,
    "electronic book": RefType.BOOK, "book section": RefType.CHAPTER, "electronic book section": RefType.CHAPTER,
    "encyclopedia": RefType.CHAPTER, "conference paper": RefType.CONFERENCE,
    "conference proceedings": RefType.CONFERENCE, "thesis": RefType.THESIS, "report": RefType.REPORT,
    "government document": RefType.REPORT, "dataset": RefType.DATASET, "web page": RefType.WEB, "blog": RefType.WEB,
    "computer program": RefType.SOFTWARE,
}  # fmt: skip
_WORD_TYPES = {
    "journalarticle": RefType.ARTICLE, "articleinaperiodical": RefType.ARTICLE, "book": RefType.BOOK,
    "booksection": RefType.CHAPTER, "conferenceproceedings": RefType.CONFERENCE, "report": RefType.REPORT,
    "internetsite": RefType.WEB, "documentfrominternetsite": RefType.WEB, "electronicsource": RefType.WEB,
}  # fmt: skip

Items = dict[str, Fields]


def is_bibliography(code: str) -> bool:
    return bool(_BIBLIOGRAPHY.match(code))


def items_in_field(code: str, data: str, word_sources: Items) -> Items | None:
    """The works cited by one field, or None if it isn't a citation. Unreadable data gives no works."""
    if _CSL.match(code):
        return _csl_items(code[code.find("{") :])
    if _ENDNOTE.match(code):
        return _endnote_items(code, data)
    if match := _WORD_CITATION.match(code):
        tags = [match.group(1), *re.findall(r"\\m\s+(\S+)", code)]
        return {tag: word_sources[tag] for tag in tags if tag in word_sources}
    return None


def items_in_tag(tag: str) -> Items:
    try:
        encoded = tag.removeprefix(MENDELEY_TAG)
        return _csl_items(base64.b64decode(encoded + "=" * (-len(encoded) % 4)).decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return {}


def _csl_items(text: str) -> Items:
    try:
        citation, _ = json.JSONDecoder().raw_decode(text)
    except (json.JSONDecodeError, RecursionError):
        return {}
    items: Items = {}
    for item in citation.get("citationItems") or [] if isinstance(citation, dict) else []:
        data = item.get("itemData") if isinstance(item, dict) else None
        if not isinstance(data, dict):
            continue
        fields = _from_csl(data)
        uris = item.get("uris") or item.get("uri")
        id_ = str(item.get("id", ""))
        # Mendeley Desktop numbers items ITEM-1, ITEM-2 afresh in every citation, so that id identifies nothing.
        key = str(uris[0]) if isinstance(uris, list) and uris else "" if id_.startswith("ITEM-") else id_
        items[key or f"{fold(fields.title)}|{fields.year}"] = fields
    return items


def _text(value: Any) -> str:
    """JSON can spell out characters that can't be saved or sent, such as half of an emoji."""
    return _UNUSABLE.sub(" ", str(value)) if isinstance(value, (str, int, float)) else ""


def _from_csl(data: dict[str, Any]) -> Fields:
    def person(name: dict[str, Any]) -> Person:
        particle = _text(name.get("non-dropping-particle")) or _text(name.get("dropping-particle"))
        family = " ".join(p for p in (particle, _text(name.get("family"))) if p)
        return Person(family=family or _text(name.get("literal")), given=_text(name.get("given")))

    issued = data.get("issued")
    names = data.get("author") or data.get("editor") or []
    return Fields(
        type=_CSL_TYPES.get(_text(data.get("type")), RefType.OTHER),
        title=_text(data.get("title")),
        authors=[p for p in (person(n) for n in names if isinstance(n, dict)) if p.family],
        year=find_year(json.dumps(issued)) if issued else None,
        venue=_text(data.get("container-title")),
        volume=_text(data.get("volume")),
        issue=_text(data.get("issue")),
        pages=_text(data.get("page")),
        publisher=_text(data.get("publisher")),
        doi=_text(data.get("DOI")),
        url=_text(data.get("URL")),
    )


def _endnote_items(code: str, data: str) -> Items:
    xml = code[code.find("<EndNote") :] if "<EndNote" in code else ""
    if not xml and data:
        try:
            xml = base64.b64decode("".join(data.split())).decode("utf-8", errors="ignore").strip("\x00 \r\n")
        except (binascii.Error, ValueError):
            return {}
    end = xml.find("</EndNote>")
    if end < 0:
        return {}
    try:
        root = parse_xml(xml[: end + 10].encode())
    except etree.XMLSyntaxError:
        return {}
    items: Items = {}
    for cite in (e for e in root if local(e) == "Cite"):
        record = next((e for e in cite if local(e) == "record"), None)
        fields = _from_endnote(record if record is not None else cite)
        number = _find(cite, "RecNum") or _find(cite, "rec-number")
        items[number or f"{fold(fields.title)}|{fields.year}"] = fields
    return items


def _all(element: etree._Element, name: str) -> list[str]:
    """The text of every descendant with this name. EndNote wraps text in <style> elements."""
    return ["".join(str(t) for t in e.itertext()).strip() for e in element.iter() if local(e) == name]


def _find(element: etree._Element, *names: str) -> str:
    return next((text for name in names for text in _all(element, name) if text), "")


def _from_endnote(record: etree._Element) -> Fields:
    kind = next((attribute(e, "name").lower() for e in record.iter() if local(e) == "ref-type"), "")
    authors = [e for e in record.iter() if local(e) == "authors"]
    return Fields(
        type=_ENDNOTE_TYPES.get(kind, RefType.OTHER),
        title=_find(record, "title", "Title"),
        authors=people([n.rstrip(",") for n in (_all(authors[0], "author") if authors else _all(record, "Author"))]),
        year=find_year(_find(record, "year", "Year")),
        venue=_find(record, "secondary-title", "full-title"),
        volume=_find(record, "volume"),
        issue=_find(record, "number"),
        pages=_find(record, "pages"),
        publisher=_find(record, "publisher"),
        doi=_find(record, "electronic-resource-num"),
        url=_find(record, "url"),
    )


def word_sources(root: etree._Element | None) -> Items:
    """The sources behind Word's own References tab."""
    items: Items = {}
    if root is None or local(root) != "Sources":
        return items
    for source in root:
        text = {local(e): (e.text or "").strip() for e in source if len(e) == 0}
        authors: list[Person] = []
        role = next((e for e in source.iter() if local(e) == "Author" and len(e) and local(e[0]) == "NameList"), None)
        for person in (e for e in role.iter() if local(e) == "Person") if role is not None else ():
            part = {local(e): (e.text or "").strip() for e in person}
            authors.append(Person(family=part.get("Last", ""), given=part.get("First", "")))
        corporate = _find(source, "Corporate")
        if corporate and not authors:
            authors = [Person(family=corporate)]
        items[text.get("Tag", "")] = Fields(
            type=_WORD_TYPES.get(text.get("SourceType", "").lower(), RefType.OTHER),
            title=text.get("Title", ""),
            authors=[a for a in authors if a.family],
            year=find_year(text.get("Year", "")),
            venue=text.get("JournalName") or text.get("ConferenceName") or text.get("BookTitle") or "",
            volume=text.get("Volume", ""),
            issue=text.get("Issue", ""),
            pages=text.get("Pages", ""),
            publisher=text.get("Publisher") or text.get("Institution") or "",
            doi=text.get("DOI", ""),
            url=text.get("URL", ""),
        )
    items.pop("", None)
    return items
