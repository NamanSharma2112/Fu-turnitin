"""A real database for every test run, with the outside services replaced by stand-ins."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator
from uuid import uuid4

import psycopg
import pytest
from backstage import Backstage
from fakes import Clock
from thesis_server.commands import migrate
from thesis_server.settings import Settings

POSTGRES = os.environ.get("THESIS_TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/postgres")


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """An empty database, made by the same migrations as the real one."""
    name = f"thesis_test_{uuid4().hex[:8]}"
    try:
        server = psycopg.connect(POSTGRES, autocommit=True)
    except psycopg.OperationalError as problem:
        pytest.exit(f"The server's tests need Postgres. Set THESIS_TEST_DATABASE_URL.\n{problem}", 1)
    with server:
        server.execute(f'CREATE DATABASE "{name}"')  # type: ignore[call-overload]
        url = POSTGRES.rsplit("/", 1)[0] + f"/{name}"
        migrate(Settings(database_url=url))  # type: ignore[arg-type]
        yield url
        server.execute(f'DROP DATABASE "{name}" WITH (FORCE)')  # type: ignore[call-overload]


@pytest.fixture
async def backstage(database_url: str, tmp_path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Backstage]:
    Clock.replacing(monkeypatch)
    with psycopg.connect(database_url, autocommit=True) as database:
        tables = [
            name
            for [name] in database.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            if name != "alembic_version"
        ]
        database.execute(f"TRUNCATE {', '.join(tables)} CASCADE")  # type: ignore[call-overload]
    settings = Settings(
        database_url=database_url,  # type: ignore[arg-type]
        public_url="https://thesis.example.org",
        files=tmp_path / "files",
        largest_upload=1024 * 1024,
    )
    async with Backstage.open(settings) as backstage:
        yield backstage
