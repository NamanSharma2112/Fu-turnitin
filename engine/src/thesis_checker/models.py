"""The data passed between the readers, the services and the report."""

from __future__ import annotations

from collections import Counter
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class RefType(StrEnum):
    ARTICLE = "article"
    BOOK = "book"
    CHAPTER = "chapter"
    CONFERENCE = "conference"
    THESIS = "thesis"
    REPORT = "report"
    PREPRINT = "preprint"
    DATASET = "dataset"
    SOFTWARE = "software"
    WEB = "web"
    OTHER = "other"


class Person(BaseModel):
    """An author. Organisations and unparsed names use `family` alone."""

    family: str
    given: str = ""

    def __str__(self) -> str:
        return f"{self.given} {self.family}".strip()


class Reference(BaseModel):
    """One entry from the author's reference list."""

    id: str
    raw: str = Field(description="The entry as printed, or put together from its fields")
    label: str = Field(default="", description="How the author refers to it, such as 12 or smith2020")
    type: RefType = RefType.OTHER
    title: str | None = Field(default=None, description="Set only when the source file had separate fields")
    authors: list[Person] = []
    more_authors: bool = False
    year: int | None = None
    venue: str | None = None
    doi: str | None = None
    arxiv: str | None = None

    @property
    def has_fields(self) -> bool:
        """True when a citation manager supplied the title, so nothing has to be guessed."""
        return bool(self.title)


class Record(BaseModel):
    """What a database holds about one work."""

    service: str
    title: str
    other_titles: list[str] = []
    authors: list[Person] = []
    years: list[int] = []
    venue: str | None = None
    other_venues: list[str] = []
    volume: str | None = None
    first_page: str | None = None
    last_page: str | None = None
    type: RefType = RefType.OTHER
    doi: str | None = None
    other_dois: list[str] = Field(default=[], description="Such as the preprint's, for an article that has appeared")
    url: str | None = None
    retracted: bool = False


class Status(StrEnum):
    VERIFIED = "verified"
    DIFFERS = "differs"
    UNVERIFIED = "unverified"
    RETRACTED = "retracted"
    NOT_CHECKED = "not_checked"


STATUS_LABELS = {
    Status.VERIFIED: "Verified",
    Status.DIFFERS: "Details differ",
    Status.UNVERIFIED: "Couldn’t verify",
    Status.RETRACTED: "Retracted or withdrawn",
    Status.NOT_CHECKED: "Not checked",
}


class Difference(BaseModel):
    """One detail where the reference and the database disagree."""

    field: Literal["title", "authors", "year", "doi", "arxiv"]
    printed: str
    found: str
    belongs_to: Record | None = Field(
        default=None, description="The other work that the printed DOI or arXiv number leads to"
    )


class ReferenceResult(BaseModel):
    reference: Reference
    status: Status
    match: Record | None = None
    closest: Record | None = Field(
        default=None, description="When nothing matched: a record with the same title, for the author to look at"
    )
    differences: list[Difference] = []
    notes: list[str] = []
    searched: list[str] = Field(default=[], description="The databases that were asked about it and answered")


class Citation(BaseModel):
    """A citation in the text, such as (Smith & Jones, 2019) or [3, 5-7]."""

    text: str
    context: str = Field(default="", description="The words around it, so the author can find it")
    names: list[str] = []
    year: str | None = None
    numbers: list[int] = []
    reference_ids: list[str] = []


class CitationProblem(BaseModel):
    """A mismatch between the citations in the text and the reference list."""

    kind: Literal["not_listed", "never_cited", "duplicate"]
    text: str
    context: str = ""
    reference_ids: list[str] = []


class Document(BaseModel):
    """What was read from an uploaded file. The document's own text isn't kept."""

    kind: Literal["docx", "bib", "ris"]
    references: list[Reference]
    citations: list[Citation] = []
    citation_problems: list[CitationProblem] = []
    notes: list[str] = []


class CheckReport(BaseModel):
    results: list[ReferenceResult]
    citation_problems: list[CitationProblem] = []
    notes: list[str] = []

    def counts(self) -> dict[Status, int]:
        found = Counter(result.status for result in self.results)
        return {status: found.get(status, 0) for status in Status}

    @property
    def has_problems(self) -> bool:
        return bool(self.citation_problems) or any(r.status != Status.VERIFIED for r in self.results)
