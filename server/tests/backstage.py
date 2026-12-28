"""Everything the server's tests need: browsers that are signed in, a worker, and documents to upload."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import httpx
import psycopg
import word
from fakes import FakeServices, Work
from fastapi import FastAPI
from sqlalchemy import text
from thesis_server.app import create_app
from thesis_server.commands import migrate
from thesis_server.database import Database
from thesis_server.passwords import hash_password
from thesis_server.settings import Settings
from thesis_server.tables import User
from thesis_server.work import Worker

POSTGRES = os.environ.get("THESIS_TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/postgres")
PASSWORD = "correct horse battery"
_HASH = hash_password(PASSWORD)

WORKS = [
    Work("Optic neuropathy after a bee sting", [("Ann", "Maltz")], 2000, "10.1000/bees", "Eye", "107", "193-195"),
    Work("Turtles of the northern shore", [("Li", "Wei")], 2011, "10.1000/turtles", "Reptile Letters", "4", "1-9"),
    Work("A withdrawn study of cold water", [("Jo", "Frost")], 2015, "10.1000/cold", "Ice", "2", "5-8", retracted=True),
]
BEES = "Maltz, A. (2000). Optic neuropathy after a bee sting. Eye, 107, 193–195."
TURTLES = "Wei, L. (2011). Turtles of the northern shore. Reptile Letters, 4, 1–9."
WRONG_YEAR = "Wei, L. (2004). Turtles of the northern shore. Reptile Letters, 4, 1–9."
COLD = "Frost, J. (2015). A withdrawn study of cold water. Ice, 2, 5–8."
INVENTED = "Fairwell, J. (1994). The ledger and the loom of Pennine memory. Moorland Press."
SECRET = "My unpublished finding is that otters keep diaries."


def thesis(*references: str, body: str = "Stings are dangerous (Maltz, 2000).") -> bytes:
    return word.docx(
        word.heading("Introduction"),
        word.p(SECRET),
        word.p(body),
        word.heading("References"),
        *map(word.p, references),
    )


@contextmanager
def temporary_database() -> Iterator[str]:
    """An empty database, made by the same migrations as the real one."""
    name = f"thesis_test_{uuid4().hex[:8]}"
    with psycopg.connect(POSTGRES, autocommit=True) as server:
        server.execute(f'CREATE DATABASE "{name}"')  # type: ignore[call-overload]
        try:
            url = POSTGRES.rsplit("/", 1)[0] + f"/{name}"
            migrate(Settings(database_url=url))  # type: ignore[arg-type]
            yield url
        finally:
            server.execute(f'DROP DATABASE "{name}" WITH (FORCE)')  # type: ignore[call-overload]


class Browser(httpx.AsyncClient):
    """Keeps its cookie, and sends the CSRF token like the web pages do."""

    async def sign_in(self, email: str, password: str = PASSWORD) -> httpx.Response:
        answer = await self.post("/api/auth/login", json={"email": email, "password": password})
        if answer.is_success:
            self.headers["X-CSRF-Token"] = answer.json()["csrf_token"]
        return answer

    async def make_project(self, title: str = "My thesis") -> str:
        id: str = (await self.post("/api/projects", json={"title": title})).raise_for_status().json()["id"]
        return id

    async def upload(self, project: str, content: Any, name: str = "thesis.docx") -> httpx.Response:
        return await self.post(
            f"/api/projects/{project}/revisions", content=content, headers={"X-File-Name": quote(name)}
        )

    async def start_check(self, project: str, revision: str) -> httpx.Response:
        return await self.post(f"/api/projects/{project}/checks", json={"revision_id": revision})

    async def see(self, path: str) -> Any:
        return (await self.get(path)).raise_for_status().json()


@dataclass
class Backstage:
    settings: Settings
    app: FastAPI
    database: Database
    services: FakeServices = field(default_factory=lambda: FakeServices([replace(work) for work in WORKS]))

    @classmethod
    @asynccontextmanager
    async def open(cls, settings: Settings) -> AsyncIterator[Backstage]:
        app = create_app(settings)
        async with app.router.lifespan_context(app):
            yield cls(settings, app, app.state.services.database)

    def browser(self, address: str = "203.0.113.7") -> Browser:
        transport = httpx.ASGITransport(self.app, client=(address, 50000))
        return Browser(transport=transport, base_url=self.settings.public_url)

    async def add_user(self, email: str) -> None:
        async with self.database.session() as session:
            session.add(User(email=email, password_hash=_HASH))

    async def signed_in(self, email: str = "ann@example.org") -> Browser:
        await self.add_user(email)
        browser = self.browser()
        (await browser.sign_in(email)).raise_for_status()
        return browser

    @property
    def worker(self) -> Worker:
        return Worker(self.database, self.settings, self.services.transport)

    async def work(self, worker: Worker | None = None) -> None:
        """Runs every job that is waiting."""
        waiting = text("SELECT count(*) FROM procrastinate_jobs WHERE status = 'todo'")
        while True:
            await self.app.state.services.jobs.run(worker or self.worker, forever=False)
            async with self.database.session() as session:
                if not await session.scalar(waiting):
                    return

    async def checked(self, browser: Browser, project: str, content: bytes) -> dict[str, Any]:
        """Uploads a draft, checks it, and gives the report."""
        revision = (await browser.upload(project, content)).raise_for_status().json()["id"]
        await self.work()
        check = (await browser.start_check(project, revision)).raise_for_status().json()["id"]
        await self.work()
        report: dict[str, Any] = await browser.see(f"/api/checks/{check}/report")
        return report
