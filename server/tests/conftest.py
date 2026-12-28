"""A real database for every test run, with the outside services replaced by stand-ins."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator

import psycopg
import pytest
from backstage import Backstage, temporary_database
from fakes import Clock
from thesis_server.settings import Settings


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    try:
        with temporary_database() as url:
            yield url
    except psycopg.OperationalError as problem:
        pytest.exit(f"The server's tests need Postgres. Set THESIS_TEST_DATABASE_URL.\n{problem}", 1)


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
