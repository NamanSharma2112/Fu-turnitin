"""The commands of whoever runs the server."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from backstage import BEES, PASSWORD, Backstage, thesis
from pydantic import ValidationError
from sqlalchemy import func, select
from thesis_server import commands, settings
from thesis_server.database import address
from thesis_server.settings import Settings
from thesis_server.tables import Project, User


@pytest.fixture
def run(backstage: Backstage, monkeypatch: pytest.MonkeyPatch):
    """Runs a command in a thread of its own, because each one starts its own event loop."""
    import asyncio

    monkeypatch.setattr(commands, "get_settings", lambda: backstage.settings)
    monkeypatch.setattr(commands, "set_up_logging", lambda: None)

    async def run(*words: str, typed: str = "") -> int:
        monkeypatch.setattr(sys, "stdin", io.StringIO(typed + "\n"))
        return await asyncio.to_thread(commands.main, words)

    return run


async def test_an_account_from_beginning_to_end(backstage: Backstage, run, capsys: pytest.CaptureFixture[str]) -> None:
    assert await run("add-user", " Ann@Example.org", typed=PASSWORD) == 0
    ann = backstage.browser()
    assert (await ann.sign_in("ann@example.org")).is_success
    assert await run("add-user", "ann@example.org", typed=PASSWORD) == 1
    assert "already" in capsys.readouterr().err

    assert await run("set-password", "ann@example.org", "--generate") == 0
    password = capsys.readouterr().out.split("Password: ")[1].split()[0]
    assert (await ann.get("/api/auth/me")).status_code == 401  # signed out everywhere
    assert (await ann.sign_in("ann@example.org", password)).is_success

    await ann.upload(await ann.make_project(), thesis(BEES))
    assert len(list(backstage.settings.files.glob("*"))) == 1
    assert await run("delete-user", "ann@example.org") == 0
    assert list(backstage.settings.files.glob("*")) == []
    async with backstage.database.session() as session:
        assert await session.scalar(select(func.count()).select_from(User)) == 0
        assert await session.scalar(select(func.count()).select_from(Project)) == 0


async def test_mistakes_are_explained(run, capsys: pytest.CaptureFixture[str]) -> None:
    for words, typed, message in (
        (("add-user", "ann@example.org"), "short", "at least 12"),
        (("add-user", "ann"), PASSWORD, "isn't an email address"),
        (("set-password", "nobody@example.org"), PASSWORD, "no account"),
        (("delete-user", "nobody@example.org"), "", "no account"),
    ):
        assert await run(*words, typed=typed) == 1
        assert message in capsys.readouterr().err


async def test_migrating_twice_changes_nothing_and_matches_the_tables(backstage: Backstage, run) -> None:
    assert await run("migrate") == 0
    config = Config()
    config.set_main_option("script_location", str(Path(commands.__file__).parent / "migrations"))
    config.attributes["url"] = address(backstage.settings.database_url, "+psycopg")
    command.check(config)  # raises if tables.py says something else than the migrations


class TestSettings:
    @pytest.mark.parametrize(
        "url", ["http://thesis.example.org", "thesis.example.org", "ftp://example.org", "https://example.org/app"]
    )
    def test_an_unsafe_or_unusable_address_is_refused(self, url: str) -> None:
        with pytest.raises(ValidationError):
            Settings(database_url="postgresql://localhost/x", public_url=url)  # type: ignore[arg-type]

    def test_they_come_from_the_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("THESIS_DATABASE_URL", "postgresql://ann:pw@db:5432/thesis")
        monkeypatch.setenv("THESIS_PUBLIC_URL", "https://Thesis.example.org/")
        monkeypatch.setenv("THESIS_OPENALEX_KEY", "")
        monkeypatch.setenv("THESIS_CONTACT_EMAIL", "")
        settings.get_settings.cache_clear()
        found = settings.get_settings()
        settings.get_settings.cache_clear()
        assert found.public_url == "https://thesis.example.org"
        assert address(found.database_url, "+psycopg") == "postgresql+psycopg://ann:pw@db:5432/thesis"
        assert found.openalex_key is None and found.contact_email is None
