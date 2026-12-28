"""Puts rows from several tables together for the author."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import ColumnElement, case, func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession
from thesis_checker import Status

from ..tables import Check, CheckState, Result, Revision
from .shapes import CheckOut, RevisionOut


async def check_out(session: AsyncSession, check: Check) -> CheckOut:
    shown = CheckOut.model_validate(check)
    if check.state == CheckState.DONE:
        counts = await session.execute(
            select(Result.status, func.count()).where(Result.check_id == check.id).group_by(Result.status)
        )
        found = {Status(status): count for status, count in counts}
        shown.counts = {status: found.get(status, 0) for status in Status}
    elif check.state == CheckState.WAITING:
        shown.ahead = (
            await session.scalar(
                select(func.count())
                .select_from(Check)
                .where(Check.state.in_((CheckState.WAITING, CheckState.RUNNING)), Check.created_at < check.created_at)
            )
            or 0
        )
    return shown


async def revisions_of(session: AsyncSession, project_id: UUID, only: UUID | None = None) -> list[RevisionOut]:
    """The latest draft first. The documents themselves stay in the database, because they can be large."""

    def length(name: str) -> ColumnElement[int]:
        part = Revision.document[name]
        return case((func.jsonb_typeof(part) == "array", func.jsonb_array_length(part)), else_=0).label(name)

    columns = [c for c in Revision.__table__.c if c.name != "document"]
    query = select(*columns, length("references"), length("citations")).where(Revision.project_id == project_id)
    if only:
        query = query.where(Revision.id == only)
    revisions = [
        RevisionOut.model_validate(row, from_attributes=True)
        for row in await session.execute(query.order_by(Revision.number.desc()))
    ]
    latest = await session.scalars(
        select(Check)
        .where(Check.revision_id.in_([r.id for r in revisions]))
        .ext(distinct_on(Check.revision_id))
        .order_by(Check.revision_id, Check.created_at.desc())
    )
    checks = {check.revision_id: await check_out(session, check) for check in latest}
    for revision in revisions:
        revision.check = checks.get(revision.id)
    return revisions
