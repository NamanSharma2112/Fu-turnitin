"""Starting a check, following it, and its results."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Path
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from thesis_checker import Document, Reference
from thesis_checker.guess import guess_title
from thesis_checker.models import CitationProblem

from ..tables import Check, CheckedByHand, CheckState, Result, Revision, RevisionState
from .access import OwnCheck, OwnProject, Session, Shared
from .shapes import CheckOut, NoteIn, NoteOut, ReportOut, ResultOut
from .views import check_out, revisions_of

router = APIRouter(prefix="/api", tags=["checks"])
Key = Annotated[str, Path(pattern="^[0-9a-f]{64}$")]


class CheckIn(BaseModel):
    revision_id: UUID


@router.post("/projects/{project_id}/checks", status_code=201)
async def start_check(new: CheckIn, project: OwnProject, session: Session, shared: Shared) -> CheckOut:
    revision = await session.scalar(
        select(Revision).where(Revision.id == new.revision_id, Revision.project_id == project.id)
    )
    if revision is None:
        raise HTTPException(404, "This draft doesn’t exist.")
    if revision.state != RevisionState.READY or revision.document is None:
        raise HTTPException(409, "This file hasn’t been read yet.")
    total = len(revision.document["references"])
    if not total:
        raise HTTPException(409, "There are no references in this file.")
    check = Check(project_id=project.id, revision_id=revision.id, total=total)
    session.add(check)
    try:
        await session.flush()
    except IntegrityError:
        raise HTTPException(409, "A check of this project is already under way.") from None
    await session.refresh(check)
    await shared.jobs.check_references(session, check.id)
    return await check_out(session, check)


@router.get("/checks/{check_id}")
async def get_check(check: OwnCheck, session: Session) -> CheckOut:
    return await check_out(session, check)


@router.get("/checks/{check_id}/report")
async def get_report(check: OwnCheck, session: Session) -> ReportOut:
    if check.state != CheckState.DONE:
        raise HTTPException(409, "This check isn’t finished.")
    [about] = await revisions_of(session, check.project_id, check.revision_id)
    revision = await session.get_one(Revision, check.revision_id)
    document = Document.model_validate(revision.document)
    cited_in: dict[str, list[str]] = {}
    for citation in document.citations:
        for id in citation.reference_ids:
            cited_in.setdefault(id, []).append(citation.context or citation.text)
    by_hand = {
        row.reference_key: NoteOut.model_validate(row)
        for row in await session.scalars(select(CheckedByHand).where(CheckedByHand.project_id == check.project_id))
    }
    rows = await session.scalars(select(Result).where(Result.check_id == check.id).order_by(Result.position))
    results = [
        ResultOut.model_validate(
            row.result
            | {
                "key": row.reference_key,
                "looked_up_at": row.looked_up_at,
                "checked_by_hand": by_hand.get(row.reference_key),
                "cited_in": cited_in.get(row.result["reference"]["id"], []),
                "title": guess_title(Reference.model_validate(row.result["reference"])),
            }
        )
        for row in rows
    ]
    problems = [CitationProblem.model_validate(p) for p in (check.citation_problems or {}).get("problems", [])]
    return ReportOut(
        check=await check_out(session, check),
        revision=about,
        results=results,
        citation_problems=problems,
        notes=document.notes,
    )


@router.put("/projects/{project_id}/checked-by-hand/{key}")
async def check_by_hand(key: Key, note: NoteIn, project: OwnProject, session: Session) -> NoteOut:
    """The author looked this reference up. What they found stays with it until the reference changes."""
    known = select(Result.position).join(Check).where(Check.project_id == project.id, Result.reference_key == key)
    if await session.scalar(known.limit(1)) is None:
        raise HTTPException(404, "This reference doesn’t exist.")
    values = {"project_id": project.id, "reference_key": key, "note": note.note}
    saved = await session.scalars(
        insert(CheckedByHand)
        .values(values)
        .on_conflict_do_update(constraint="pk_checked_by_hand", set_={"note": note.note})
        .returning(CheckedByHand)
    )
    return NoteOut.model_validate(saved.one())


@router.delete("/projects/{project_id}/checked-by-hand/{key}", status_code=204)
async def undo_check_by_hand(key: Key, project: OwnProject, session: Session) -> None:
    if row := await session.get(CheckedByHand, (project.id, key)):
        await session.delete(row)
