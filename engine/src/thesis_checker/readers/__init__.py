"""Turns an uploaded file into references and citations."""

from ..models import Document
from .bibtex import read_bibtex
from .docx import read_docx
from .errors import UnreadableFile
from .ris import read_ris

READERS = {".docx": read_docx, ".bib": read_bibtex, ".ris": read_ris}
MOST_REFERENCES = 2000
LONGEST_REFERENCE = 3000  # characters; anything longer is a paragraph that ended up in the list

__all__ = ["READERS", "UnreadableFile", "read"]


def read(data: bytes, suffix: str) -> Document:
    reader = READERS.get(suffix.lower())
    if reader is None:
        raise UnreadableFile("This type of file can’t be read. Use .docx, .bib or .ris.")
    document = reader(data)
    if (count := len(document.references)) > MOST_REFERENCES:
        raise UnreadableFile(
            f"This file lists {count:,} references. At most {MOST_REFERENCES:,} can be checked at once. "
            "If it’s an export of your whole library, export only the works you cite."
        )
    for reference in document.references:
        reference.raw = reference.raw[:LONGEST_REFERENCE]
    return document
