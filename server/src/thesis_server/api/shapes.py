"""What the API sends and accepts. The web pages get their types from these."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints
from thesis_checker import Document, ReferenceResult, Status
from thesis_checker.models import CitationProblem

from ..tables import CheckState, RevisionState

Line = StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^\x00-\x1f\x7f]*$")
Title = Annotated[str, Line, StringConstraints(max_length=300)]
Password = Annotated[str, StringConstraints(max_length=1000)]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Credentials(BaseModel):
    email: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=320)]
    password: Password


class NewPassword(BaseModel):
    current: Password
    new: Password


class MeOut(Out):
    email: str
    csrf_token: str
    largest_upload: int  # bytes


class ProjectIn(BaseModel):
    title: Title


class CheckOut(Out):
    id: UUID
    project_id: UUID
    revision_id: UUID
    state: CheckState
    problem: str | None
    done: int
    total: int
    reused: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    ahead: int = 0  # other checks that go first
    counts: dict[Status, int] = {}  # once it's done


class RevisionOut(Out):
    id: UUID
    number: int
    file_name: str
    size: int
    uploaded_at: datetime
    state: RevisionState
    problem: str | None
    references: int = 0
    citations: int = 0
    check: CheckOut | None = None  # the latest one


class ProjectSummary(Out):
    id: UUID
    title: str
    created_at: datetime
    latest: RevisionOut | None = None


class ProjectOut(Out):
    id: UUID
    title: str
    created_at: datetime
    revisions: list[RevisionOut]


class ExtractedOut(Out):
    """What was read from a file, for the author to look over before anything is sent."""

    revision: RevisionOut
    document: Document


class NoteIn(BaseModel):
    note: Annotated[str, Line, StringConstraints(min_length=3, max_length=500)]


class NoteOut(Out):
    note: str
    at: datetime


class ResultOut(ReferenceResult):
    key: str  # stays the same in later drafts, until the reference changes
    looked_up_at: datetime
    checked_by_hand: NoteOut | None = None
    cited_in: list[str] = []  # the words around each citation of it
    title: str = ""  # as far as it can be told from the entry, for looking it up by hand


class ReportOut(Out):
    check: CheckOut
    revision: RevisionOut
    results: list[ResultOut]
    citation_problems: list[CitationProblem]
    notes: list[str]


class OutboundOut(Out):
    at: datetime
    service: str
    purpose: str
    content: str


class OutboundPage(Out):
    total: int
    entries: list[OutboundOut]
