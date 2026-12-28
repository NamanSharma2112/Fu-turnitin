"""The background jobs. Procrastinate is used here and nowhere else, so it can be replaced.

Jobs carry only the ID of a row, never any content.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Protocol
from uuid import UUID

import procrastinate
from procrastinate.jobs import Job, Status
from procrastinate.retry import BaseRetryStrategy, RetryDecision
from pydantic import PostgresDsn
from sqlalchemy.ext.asyncio import AsyncSession

from .database import address, psycopg_connection

log = logging.getLogger(__name__)
AT_ONCE = 4
LOST_AFTER = 30.0  # seconds without a sign of life from the worker that had the job
STOP_WITHIN = 5.0  # seconds. Docker allows 10; what isn't finished by then goes back in the queue


class Work(Protocol):
    """What the jobs do. See work.py."""

    async def read_revision(self, revision_id: UUID) -> None: ...
    async def check_references(self, check_id: UUID) -> None: ...
    async def tidy_up(self) -> None: ...
    async def give_up_on_lost(self, unfinished: set[UUID]) -> None: ...


class _AfterAStop(BaseRetryStrategy):
    """A job cut off because the worker was stopped starts again with the next worker. Nothing else is repeated."""

    def get_retry_decision(self, *, exception: BaseException, job: Job) -> RetryDecision | None:
        return RetryDecision(retry_in={"seconds": 0}) if isinstance(exception, asyncio.CancelledError) else None


class Jobs:
    def __init__(self, url: PostgresDsn) -> None:
        self._app = procrastinate.App(
            connector=procrastinate.PsycopgConnector(conninfo=address(url), min_size=1, max_size=AT_ONCE + 2)
        )
        self._work: Work | None = None

        async def read_revision(id: str) -> None:
            await self._working.read_revision(UUID(id))

        async def check_references(id: str) -> None:
            await self._working.check_references(UUID(id))

        async def tidy_up(timestamp: int) -> None:
            await self._working.tidy_up()
            await self._app.job_manager.delete_old_jobs(nb_hours=24, include_failed=True, include_aborted=True)

        async def rescue(timestamp: int) -> None:
            await self.rescue()

        again = _AfterAStop()
        self._read = self._app.task(name="read_revision", retry=again)(read_revision)
        # Crossref allows one search at a time, so checks wait for each other. Reading a file waits for nothing.
        self._check = self._app.task(name="check_references", retry=again, lock="outside services")(check_references)
        self._app.periodic(cron="17 * * * *")(self._app.task(name="tidy_up", queueing_lock="tidy_up")(tidy_up))
        self._app.periodic(cron="* * * * *")(self._app.task(name="rescue", queueing_lock="rescue")(rescue))

    @property
    def _working(self) -> Work:
        assert self._work, "Only the worker can run jobs"
        return self._work

    async def read_revision(self, session: AsyncSession, revision_id: UUID) -> None:
        """Queued in the caller's transaction: if that is undone, so is this."""
        await self._add(self._read, session, revision_id)

    async def check_references(self, session: AsyncSession, check_id: UUID) -> None:
        await self._add(self._check, session, check_id)

    @staticmethod
    async def _add(task: procrastinate.tasks.Task[Any, Any, Any], session: AsyncSession, id: UUID) -> None:
        await session.flush()
        await task.configure(connection=await psycopg_connection(session)).defer_async(id=str(id))

    async def open(self) -> None:
        await self._app.open_async()

    async def close(self) -> None:
        await self._app.close_async()

    async def rescue(self) -> None:
        """Puts jobs back in the queue whose worker crashed, and gives up on work that has no job any more."""
        manager = self._app.job_manager
        for job in await manager.get_stalled_jobs(seconds_since_heartbeat=LOST_AFTER):
            log.warning("Job %s (%s) was interrupted and starts again", job.id, job.task_name)
            await manager.retry_job(job)
        unfinished = {
            UUID(str(job.task_kwargs["id"]))
            for task in (self._read, self._check)
            for status in (Status.TODO, Status.DOING)
            for job in await manager.list_jobs_async(task=task.name, status=status.value)
        }
        await self._working.give_up_on_lost(unfinished)

    async def run(self, work: Work, *, forever: bool = True) -> None:
        """Works through the queue, and by default keeps waiting for more."""
        self._work = work
        await self.rescue()
        await self._app.run_worker_async(
            concurrency=AT_ONCE,
            wait=forever,
            shutdown_graceful_timeout=STOP_WITHIN,
            fetch_job_polling_interval=2.0,
            install_signal_handlers=forever,
        )
