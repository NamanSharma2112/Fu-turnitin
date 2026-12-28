"""What the background worker does: reads uploaded files and checks their references."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Iterable
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import httpx
import thesis_checker
from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from thesis_checker import Document, Reference, ReferenceResult, Status, UnreadableFile, check_references
from thesis_checker.citations import find_repeated_works
from thesis_checker.services import Sent

from .database import Database
from .files import Files
from .reading import read_safely
from .settings import Settings
from .tables import Check, CheckState, FailedLogin, Login, Outbound, Project, Result, Revision, RevisionState

log = logging.getLogger(__name__)
MOST_ATTEMPTS = 3
KEEP_RESULTS = timedelta(days=30)  # after that, look again: details get corrected, and papers get retracted
KEPT = (Status.VERIFIED, Status.DIFFERS, Status.RETRACTED)
_SAVE_EVERY = 1.0  # seconds
_NEVER_FINISHED = "The check was interrupted several times. Start it again, or upload the file again."
_OUR_FAULT = "Something went wrong on the server, so the check couldn't be finished. You can start it again."


class Deleted(Exception):
    """The project was deleted while its check was running."""


def reference_key(reference: Reference) -> str:
    """The same for the same reference in every draft, whatever its number in the list."""
    return hashlib.sha256(reference.model_dump_json(exclude={"id", "label"}).encode()).hexdigest()


class Worker:
    def __init__(
        self, database: Database, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._database = database
        self._files = Files(settings.files)
        self._transport = transport
        key = settings.openalex_key.get_secret_value() if settings.openalex_key else None
        self._engine_settings = thesis_checker.Settings(key, settings.contact_email)

    # Reading a file

    async def read_revision(self, revision_id: UUID) -> None:
        async with self._database.session() as session:
            revision = await session.get(Revision, revision_id)
        if revision is None or revision.state != RevisionState.READING:
            return
        document, problem = None, None
        try:
            document = await read_safely(self._files.path(revision_id, Path(revision.file_name).suffix.lower()))
        except UnreadableFile as error:
            problem = str(error)
        state = RevisionState.UNREADABLE if problem else RevisionState.READY
        async with self._database.session() as session:
            await session.execute(
                update(Revision)
                .where(Revision.id == revision_id)
                .values(state=state, problem=problem, document=document)
            )

    # Checking the references

    async def check_references(self, check_id: UUID) -> None:
        async with self._database.session() as session:
            check = await session.get(Check, check_id, with_for_update=True)
            if check is None or check.state in (CheckState.DONE, CheckState.FAILED):
                return
            if check.attempts >= MOST_ATTEMPTS:
                _fail(check, _NEVER_FINISHED)
                return
            check.attempts += 1
            check.state, check.started_at = CheckState.RUNNING, datetime.now(UTC)
            revision = await session.get_one(Revision, check.revision_id)
            document = Document.model_validate(revision.document)
            known = await _known_results(session, check.project_id, document.references)
            check.done = check.reused = len(known)
        try:
            found = await self._look_up(check, [r for r in document.references if r.id not in known])
            await self._save(check, document, known | found)
        except Deleted:
            log.info("Check %s stopped, because its project was deleted", check_id)
        except Exception:
            log.exception("Check %s failed", check_id)
            async with self._database.session() as session:
                if failed := await session.get(Check, check_id):
                    _fail(failed, _OUR_FAULT)

    async def _look_up(self, check: Check, references: list[Reference]) -> dict[str, Result]:
        if not references:
            return {}
        diary = _Diary(self._database, check)
        saving = asyncio.create_task(diary.keep_saving())
        checking = asyncio.create_task(
            check_references(
                references,
                self._engine_settings,
                on_progress=diary.progress,
                on_send=diary.sent.append,
                transport=self._transport,
            )
        )
        try:
            await asyncio.wait((saving, checking), return_when=asyncio.FIRST_COMPLETED)
            if saving.done():
                saving.result()  # raises whatever stopped it
            results = await checking
        finally:
            for task in (saving, checking):
                task.cancel()
            await asyncio.gather(saving, checking, return_exceptions=True)
            # What was sent stays on record, even when the check fails.
            with suppress(Deleted):
                await diary.save()
        now = datetime.now(UTC)
        return {result.reference.id: _row(result, thesis_checker.__version__, now) for result in results}

    async def _save(self, check: Check, document: Document, found: dict[str, Result]) -> None:
        rows = [found[reference.id] for reference in document.references]
        results = [ReferenceResult.model_validate(row.result) for row in rows]
        repeated = find_repeated_works(results, document.citation_problems)
        problems = [p.model_dump(mode="json") for p in document.citation_problems + repeated]
        async with self._database.session() as session:
            saved = await session.get(Check, check.id, with_for_update=True)
            if saved is None:
                raise Deleted
            for position, row in enumerate(rows):
                row.check_id, row.position = check.id, position
            session.add_all(rows)
            saved.state, saved.finished_at = CheckState.DONE, datetime.now(UTC)
            saved.done, saved.citation_problems = saved.total, {"problems": problems}

    # Housekeeping

    async def give_up_on_lost(self, unfinished: set[UUID]) -> None:
        """Rows that still say "running" although no job is working on them would keep their author waiting forever."""
        a_while_ago = datetime.now(UTC) - timedelta(minutes=2)
        async with self._database.session() as session:
            checks = await session.scalars(
                select(Check).where(
                    Check.state.in_((CheckState.WAITING, CheckState.RUNNING)), Check.created_at < a_while_ago
                )
            )
            for check in checks:
                if check.id not in unfinished:
                    _fail(check, _OUR_FAULT)
            await session.execute(
                update(Revision)
                .where(
                    Revision.state == RevisionState.READING,
                    Revision.uploaded_at < a_while_ago,
                    Revision.id.not_in(unfinished),
                )
                .values(state=RevisionState.UNREADABLE, problem="This file couldn't be read. Upload it again.")
            )

    async def tidy_up(self) -> None:
        now = datetime.now(UTC)
        async with self._database.session() as session:
            await session.execute(delete(Login).where(Login.expires_at < now))
            await session.execute(delete(FailedLogin).where(FailedLogin.at < now - timedelta(days=1)))
            known = set(await session.scalars(select(Revision.id)))
        if count := await asyncio.to_thread(self._files.delete_all_except, known):
            log.info("Removed %s leftover files", count)


class _Diary:
    """Saves the progress of a check and everything it sends, once a second while it runs."""

    def __init__(self, database: Database, check: Check) -> None:
        self.sent: list[Sent] = []
        self._database, self._check, self._done = database, check, check.done

    def progress(self, done: int, total: int) -> None:
        self._done = self._check.reused + done

    async def keep_saving(self) -> None:
        while True:
            await asyncio.sleep(_SAVE_EVERY)
            await self.save()

    async def save(self) -> None:
        entries, self.sent[:] = list(self.sent), []
        async with self._database.session() as session:
            # Deleting a project locks the project and then its checks. In the other order, the two could block
            # each other for good, and Postgres would break one of them off.
            await session.execute(
                select(Project.id)
                .where(Project.id == self._check.project_id)
                .with_for_update(key_share=True, read=True)
            )
            still_there = await session.scalar(
                update(Check).where(Check.id == self._check.id).values(done=self._done).returning(Check.id)
            )
            if still_there is None:
                raise Deleted
            if entries:
                ids = {"project_id": self._check.project_id, "check_id": self._check.id}
                await session.execute(insert(Outbound), [ids | vars(entry) for entry in entries])


def _fail(check: Check, problem: str) -> None:
    check.state, check.problem, check.finished_at = CheckState.FAILED, problem, datetime.now(UTC)


def _row(result: ReferenceResult, engine: str, looked_up_at: datetime) -> Result:
    return Result(
        reference_key=reference_key(result.reference),
        status=result.status.value,
        result=result.model_dump(mode="json"),
        engine=engine,
        looked_up_at=looked_up_at,
    )


async def _known_results(session: AsyncSession, project_id: UUID, references: Iterable[Reference]) -> dict[str, Result]:
    """Results from earlier drafts of the same project, for references that haven't changed since.

    Never from another project: one author's thesis says nothing to another author.
    """
    by_key: dict[str, list[Reference]] = {}
    for reference in references:
        by_key.setdefault(reference_key(reference), []).append(reference)
    rows = await session.scalars(
        select(Result)
        .join(Check, Check.id == Result.check_id)
        .where(
            Check.project_id == project_id,
            Result.reference_key.in_(by_key),
            Result.status.in_([status.value for status in KEPT]),
            Result.engine == thesis_checker.__version__,
            Result.looked_up_at > datetime.now(UTC) - KEEP_RESULTS,
        )
        .order_by(Result.looked_up_at)
    )
    known = {}
    for row in rows:
        for reference in by_key[row.reference_key]:
            result = ReferenceResult.model_validate(row.result).model_copy(update={"reference": reference})
            known[reference.id] = _row(result, row.engine, row.looked_up_at)
    return known
