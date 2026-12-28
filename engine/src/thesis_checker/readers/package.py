"""Opens the parts of a .docx file safely. An upload is never trusted."""

from __future__ import annotations

import io
import posixpath
import zipfile

from lxml import etree

from .errors import UnreadableFile

MAX_PART = 200_000_000  # bytes of XML after unpacking; an 80,000-word thesis needs about a tenth of this


def local(element: etree._Element) -> str:
    """The tag name without its namespace. Comments and the like give an empty string."""
    return element.tag.rpartition("}")[2] if isinstance(element.tag, str) else ""


def attribute(element: etree._Element, name: str) -> str:
    """An attribute by its local name, because Word has two sets of namespaces."""
    return next((str(v) for k, v in element.attrib.items() if str(k).rpartition("}")[2] == name), "")


def parse_xml(data: bytes) -> etree._Element:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, recover=False)
    root = etree.fromstring(data, parser)
    if root.getroottree().docinfo.internalDTD is not None:
        raise UnreadableFile("This file contains a DTD, which Word files never do.")
    return root


class Package:
    def __init__(self, data: bytes) -> None:
        try:
            self._zip = zipfile.ZipFile(io.BytesIO(data))
        except (zipfile.BadZipFile, ValueError) as error:
            raise UnreadableFile(
                "This isn't a valid .docx file. If it's a .doc file, save it as .docx first."
            ) from error
        self._names = set(self._zip.namelist())
        self.main = next(iter(self.related("", "officeDocument")), "word/document.xml")
        if self.main not in self._names:
            raise UnreadableFile("This isn't a Word document.")

    def xml(self, name: str) -> etree._Element | None:
        """A part of the file, or None if it isn't there."""
        if name not in self._names:
            return None
        try:
            with self._zip.open(name) as part:
                data = part.read(MAX_PART + 1)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, OSError) as error:
            raise UnreadableFile("This .docx file is damaged or password-protected.") from error
        if len(data) > MAX_PART:
            raise UnreadableFile("This document is too large to check.")
        try:
            return parse_xml(data)
        except etree.XMLSyntaxError as error:
            raise UnreadableFile("This .docx file is damaged.") from error

    def links(self, source: str) -> dict[str, tuple[str, str]]:
        """Relationship id to (kind, target) for one part of the file."""
        folder, name = posixpath.split(source)
        root = self.xml(posixpath.join(folder, "_rels", f"{name}.rels"))
        found: dict[str, tuple[str, str]] = {}
        for link in root if root is not None else ():
            target = attribute(link, "Target")
            if attribute(link, "TargetMode") != "External":
                target = posixpath.normpath(posixpath.join(folder, target)) if target[:1] != "/" else target[1:]
            found[attribute(link, "Id")] = (attribute(link, "Type").rpartition("/")[2], target)
        return found

    def related(self, source: str, kind: str) -> list[str]:
        return [target for link, target in self.links(source).values() if link == kind]
