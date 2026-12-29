"""Projects, their drafts, and what was read from each draft."""

from __future__ import annotations

import asyncio
import re
from pathlib import PurePosixPath
from typing import Annotated
from urllib.parse import unquote
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request
from sqlalchemy import func, select
from thesis_checker import Document
from thesis_checker.readers import READERS

from ..files import TooLarge
from ..settings import LARGEST_UPLOAD
from ..tables import Outbound, Project, Revision, RevisionState
from .access import Me, OwnProject, Session, Shared
from .shapes import ExtractedOut, OutboundOut, OutboundPage, ProjectIn, ProjectOut, ProjectSummary, RevisionOut
from .views import revisions_of

router = APIRouter(prefix="/api/projects", tags=["projects"])
_LONGEST_NAME = 200


@router.get("")
async def list_projects(me: Me, session: Session) -> list[ProjectSummary]:
    projects = await session.scalars(
        select(Project).where(Project.owner_id == me.user.id).order_by(Project.created_at.desc())
    )
    found = []
    for project in projects:
        revisions = await revisions_of(session, project.id)
        summary = ProjectSummary.model_validate(project)
        summary.latest = revisions[0] if revisions else None
        found.append(summary)
    return found


@router.post("", status_code=201)
async def create_project(new: ProjectIn, me: Me, session: Session) -> ProjectOut:
    project = Project(owner_id=me.user.id, title=new.title)
    session.add(project)
    await session.flush()
    await session.refresh(project)
    return ProjectOut(id=project.id, title=project.title, created_at=project.created_at, revisions=[])


@router.get("/{project_id}")
async def get_project(project: OwnProject, session: Session) -> ProjectOut:
    revisions = await revisions_of(session, project.id)
    return ProjectOut(id=project.id, title=project.title, created_at=project.created_at, revisions=revisions)


@router.patch("/{project_id}", status_code=204)
async def rename_project(new: ProjectIn, project: OwnProject) -> None:
    project.title = new.title


@router.delete("/{project_id}", status_code=204)
async def delete_project(project: OwnProject, session: Session, shared: Shared) -> None:
    """Deletes its drafts, results and log as well. A check that is running notices and stops."""
    revision_ids = list(await session.scalars(select(Revision.id).where(Revision.project_id == project.id)))
    await session.delete(project)
    await session.commit()
    await asyncio.to_thread(shared.files.delete, revision_ids)


@router.post("/{project_id}/revisions", status_code=201, max_body_size=LARGEST_UPLOAD)
async def upload(
    project: OwnProject,
    request: Request,
    session: Session,
    shared: Shared,
    x_file_name: Annotated[str, Header(description="The file's name, percent-encoded")],
) -> RevisionOut:
    """The request's body is the file itself. Its name travels in a header, because addresses end up in logs."""
    limit = shared.settings.largest_upload
    name = _clean(unquote(x_file_name))
    suffix = PurePosixPath(name).suffix.lower()
    if suffix not in READERS:
        raise HTTPException(
            415, "Upload a Word file (.docx), a BibTeX file (.bib) or a RIS file (.ris). Other files can’t be read yet."
        )
    too_large = HTTPException(413, f"This file is larger than {limit // 1024**2} MB.")
    if int(request.headers.get("content-length") or 0) > limit:
        raise too_large
    await session.commit()  # a slow upload mustn't keep a database connection waiting
    try:
        stored = await shared.files.receive(request.stream(), limit)
    except TooLarge:
        raise too_large from None
    revision = Revision(project_id=project.id, file_name=name, size=stored.size, sha256=stored.sha256)
    try:
        if not stored.size:
            raise HTTPException(400, "This file is empty.")
        # Locks the project, so that two uploads at once don't get the same number.
        if not await session.scalar(select(Project.id).where(Project.id == project.id).with_for_update()):
            raise HTTPException(404, "This project doesn’t exist.")
        last = await session.scalar(select(func.max(Revision.number)).where(Revision.project_id == project.id))
        revision.number = (last or 0) + 1
        session.add(revision)
        await session.flush()
        await session.refresh(revision)
        stored.path.replace(shared.files.path(revision.id, suffix))
        await shared.jobs.read_revision(session, revision.id)
    finally:
        stored.path.unlink(missing_ok=True)
    return RevisionOut.model_validate(revision)


@router.get("/{project_id}/revisions/{revision_id}")
async def get_revision(revision_id: UUID, project: OwnProject, session: Session) -> ExtractedOut:
    revision = await _revision(session, project, revision_id)
    if revision.state != RevisionState.READY:
        raise HTTPException(409, revision.problem or "This file is still being read.")
    [about] = await revisions_of(session, project.id, revision.id)
    return ExtractedOut(revision=about, document=Document.model_validate(revision.document))


@router.delete("/{project_id}/revisions/{revision_id}", status_code=204)
async def delete_revision(revision_id: UUID, project: OwnProject, session: Session, shared: Shared) -> None:
    await session.delete(await _revision(session, project, revision_id))
    await session.commit()
    await asyncio.to_thread(shared.files.delete, [revision_id])


@router.get("/{project_id}/outbound")
async def list_outbound(project: OwnProject, session: Session, offset: int = 0, limit: int = 200) -> OutboundPage:
    """Everything that was sent to outside services for this project, the latest first."""
    mine = Outbound.project_id == project.id
    total = await session.scalar(select(func.count()).select_from(Outbound).where(mine)) or 0
    rows = await session.scalars(
        select(Outbound).where(mine).order_by(Outbound.id.desc()).offset(max(offset, 0)).limit(min(max(limit, 1), 1000))
    )
    return OutboundPage(total=total, entries=[OutboundOut.model_validate(row) for row in rows])


async def _revision(session: Session, project: Project, revision_id: UUID) -> Revision:
    revision = await session.scalar(
        select(Revision).where(Revision.id == revision_id, Revision.project_id == project.id)
    )
    if revision is None:
        raise HTTPException(404, "This draft doesn’t exist.")
    return revision


def _clean(name: str) -> str:
    """Only for showing to the author. The file on disk gets another name."""
    name = re.sub(r"[\x00-\x1f\x7f\ud800-\udfff]", "", name.replace("\\", "/")).rsplit("/", 1)[-1].strip()
    path = PurePosixPath(name)
    return path.stem[: _LONGEST_NAME - len(path.suffix)] + path.suffix[:10]
