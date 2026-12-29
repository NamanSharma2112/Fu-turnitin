"""Reads Word files: the reference list, embedded citation data, and the citations in the text."""

from __future__ import annotations

from rapidfuzz import fuzz

from ..citations import cross_check, find_citations, text_around
from ..models import Citation, CitationProblem, Document, Reference
from ..text import count, fold
from . import embedded
from .errors import UnreadableFile
from .fields import find_arxiv, find_doi
from .package import Package, attribute, local
from .reference_list import Entry, find_reference_list
from .walk import Style, Walker


def read_docx(data: bytes) -> Document:
    package = Package(data)
    links = package.links(package.main)
    sources: embedded.Items = {}
    for kind, target in links.values():
        if kind == "customXml":
            sources |= embedded.word_sources(package.xml(target))
    walker = Walker(_styles(package), sources)
    main = package.xml(package.main)
    if main is None:
        raise UnreadableFile("This isn’t a Word document.")
    walker.read(main, _targets(package, package.main))
    for kind in ("footnotes", "endnotes"):
        for part in package.related(package.main, kind):
            if (notes_part := package.xml(part)) is not None:
                walker.read(notes_part, _targets(package, part), note=True)

    paragraphs = walker.paragraphs
    listing = find_reference_list(paragraphs)
    items: embedded.Items = {}
    for managed in walker.citations:
        items |= {key: fields for key, fields in managed.items.items() if key not in items}
    references, id_of = _references(listing.entries, items)
    if not references:
        raise UnreadableFile(
            "No reference list was found. Give it a heading such as “References”, or upload a .bib or .ris file."
        )

    body = [p for i, p in enumerate(paragraphs) if i not in listing.paragraphs and not p.generated]
    citations = [
        Citation(
            text=managed.paragraph.text[managed.start : managed.end],
            context=text_around(managed.paragraph.text, managed.start, managed.end),
            reference_ids=[id_of[key] for key in managed.items],
        )
        for managed in walker.citations
    ]
    citations += find_citations(body, references, listing.numbered)
    problems, notes = cross_check(references, citations, body, listing.numbered)
    if listing.entries:
        problems = _unlisted(references, len(listing.entries)) + problems
    else:
        notes.append(
            "No reference list was found, so the works cited through your reference manager are checked instead."
        )
    if walker.unreadable:
        notes.append(f"{count(walker.unreadable, 'citation')} from a reference manager couldn’t be read.")
    return Document(kind="docx", references=references, citations=citations, citation_problems=problems, notes=notes)


def _targets(package: Package, part: str) -> dict[str, str]:
    return {id: target for id, (kind, target) in package.links(part).items() if kind == "hyperlink"}


def _styles(package: Package) -> dict[str, Style]:
    styles: dict[str, Style] = {}
    for part in package.related(package.main, "styles"):
        root = package.xml(part)
        for element in root if root is not None else ():
            if local(element) != "style" or attribute(element, "type") not in ("paragraph", ""):
                continue
            name, level, numbered = "", None, False
            for item in element.iter():
                if local(item) == "name":
                    name = attribute(item, "val").lower()
                elif local(item) == "outlineLvl" and attribute(item, "val").isdigit():
                    level = int(attribute(item, "val")) + 1
                elif local(item) == "numId":
                    numbered = attribute(item, "val") not in ("", "0")
            if level is None and name.startswith("heading ") and name[8:].isdigit():
                level = int(name[8:])
            is_text = level is not None and level > 9  # Word writes "body text" as level 10
            styles[attribute(element, "styleId")] = Style(name, None if is_text else level, numbered and level is None)
    return styles


def _references(entries: list[Entry], items: embedded.Items) -> tuple[list[Reference], dict[str, str]]:
    """One reference per printed entry, using the reference manager's data where the two describe the same work."""
    pairs = _pair(entries, items)
    references: list[Reference] = []
    id_of: dict[str, str] = {}
    for i, entry in enumerate(entries):
        id_ = f"r{len(references) + 1}"
        where = " ".join((entry.text, *entry.links))
        if key := pairs.get(i):
            reference = items[key].reference(id_)
            reference.raw, reference.label = entry.text, entry.label
            reference.doi = reference.doi or find_doi(where)
            reference.arxiv = reference.arxiv or find_arxiv(where)
            id_of[key] = id_
        else:
            reference = Reference(
                id=id_, raw=entry.text, label=entry.label, doi=find_doi(where), arxiv=find_arxiv(where)
            )
        references.append(reference)
    for key, fields in items.items():
        if key not in id_of:
            id_of[key] = f"r{len(references) + 1}"
            references.append(fields.reference(id_of[key]))
    return references, id_of


def _pair(entries: list[Entry], items: embedded.Items) -> dict[int, str]:
    """Which printed entry belongs to which embedded item, by looking for the title in the entry."""
    texts = {i: fold(entry.text) for i, entry in enumerate(entries)}
    pairs: dict[int, str] = {}
    for key, fields in items.items():
        title = fold(fields.title)
        if not title:
            continue
        best, best_score = None, 88.0
        for i, text in texts.items():
            if i in pairs or len(title) > len(text) + 10:
                continue
            score = fuzz.partial_ratio(title, text, score_cutoff=best_score)
            if score and fields.year and str(fields.year) not in text:
                score -= 5
            if score and fields.authors and fold(fields.authors[0].family) not in text:
                score -= 5
            if score > best_score:
                best, best_score = i, score
        if best is not None:
            pairs[best] = key
    return pairs


def _unlisted(references: list[Reference], printed: int) -> list[CitationProblem]:
    return [
        CitationProblem(kind="not_listed", text=reference.raw, reference_ids=[reference.id])
        for reference in references[printed:]
    ]
