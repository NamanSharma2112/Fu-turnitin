"""Uploading a draft, what is read from it, and deleting it again."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncIterator
from urllib.parse import quote
from uuid import uuid4

import pytest
import word
from backstage import BEES, SECRET, TURTLES, Backstage, Browser, thesis
from sqlalchemy import text
from thesis_checker import UnreadableFile
from thesis_server.reading import read_safely

BIB = b"@article{maltz2000, title={Optic neuropathy after a bee sting}, author={Maltz, Ann}, year={2000}}"


async def drafts(browser: Browser, project: str) -> list[dict]:
    return (await browser.see(f"/api/projects/{project}"))["revisions"]


async def test_the_author_sees_what_was_read_before_anything_is_sent(backstage: Backstage) -> None:
    ann = await backstage.signed_in()
    project = await ann.make_project()
    uploaded = (await ann.upload(project, thesis(BEES, TURTLES), "Final draft (2).docx")).json()
    assert (uploaded["state"], uploaded["number"], uploaded["file_name"]) == ("reading", 1, "Final draft (2).docx")
    address = f"/api/projects/{project}/revisions/{uploaded['id']}"
    assert (await ann.get(address)).status_code == 409

    await backstage.work()
    [draft] = await drafts(ann, project)
    assert (draft["state"], draft["references"], draft["citations"], draft["check"]) == ("ready", 2, 1, None)
    seen = await ann.see(address)
    assert [r["raw"] for r in seen["document"]["references"]] == [BEES, TURTLES]
    assert seen["document"]["citation_problems"][0]["kind"] == "never_cited"
    assert backstage.services.requests == []
    assert SECRET not in str(seen)


@pytest.mark.parametrize("name", ["library.bib", "LIBRARY.BIB"])
async def test_a_reference_list_can_be_uploaded_instead(backstage: Backstage, name: str) -> None:
    ann = await backstage.signed_in()
    project = await ann.make_project()
    assert (await ann.upload(project, BIB, name)).status_code == 201
    await backstage.work()
    assert (await drafts(ann, project))[0]["references"] == 1


async def test_a_file_that_cannot_be_read_says_why(backstage: Backstage) -> None:
    ann = await backstage.signed_in()
    project = await ann.make_project()
    revision = (await ann.upload(project, b"%PDF-1.7 not a Word file", "thesis.docx")).json()["id"]
    await backstage.work()
    [draft] = await drafts(ann, project)
    assert draft["state"] == "unreadable" and "valid .docx" in draft["problem"]
    answer = await ann.get(f"/api/projects/{project}/revisions/{revision}")
    assert answer.status_code == 409 and answer.json()["detail"] == draft["problem"]
    assert (await ann.start_check(project, revision)).status_code == 409


class TestRefused:
    @pytest.mark.parametrize("name", ["thesis.pdf", "thesis", "thesis.docx.exe", ".docx", ""])
    async def test_other_kinds_of_files(self, backstage: Backstage, name: str) -> None:
        ann = await backstage.signed_in()
        answer = await ann.upload(await ann.make_project(), b"x", name)
        assert answer.status_code == 415 and ".docx" in answer.json()["detail"]

    async def test_too_large_or_empty(self, backstage: Backstage) -> None:
        ann = await backstage.signed_in()
        project = await ann.make_project()
        limit = backstage.settings.largest_upload

        async def without_saying_how_long(size: int) -> AsyncIterator[bytes]:
            for _ in range(size // 1024):
                yield b"x" * 1024

        assert (await ann.upload(project, b"x" * (limit + 1))).json()["detail"] == "This file is larger than 1 MB."
        assert (await ann.upload(project, without_saying_how_long(limit + 1024))).status_code == 413
        assert (await ann.upload(project, b"")).status_code == 400
        assert await drafts(ann, project) == []
        assert list(backstage.settings.files.glob("*")) == []

    async def test_ordinary_requests_have_to_be_small(self, backstage: Backstage) -> None:
        answer = await backstage.browser().post("/api/auth/login", content=b"x" * 100_000)
        assert answer.status_code == 413


async def test_the_name_is_only_for_showing(backstage: Backstage) -> None:
    ann = await backstage.signed_in()
    project = await ann.make_project()
    names = {
        "../../etc/cron.d/evil.bib": "evil.bib",
        "C:\\Users\\ann\\thesis.bib": "thesis.bib",
        "a\x00b\r\nSet-Cookie: x.bib": "abSet-Cookie: x.bib",
        "Diplomarbeit über Bienen 蜂.bib": "Diplomarbeit über Bienen 蜂.bib",
        "x" * 400 + ".bib": "x" * 196 + ".bib",
    }
    for name, shown in names.items():
        assert (await ann.upload(project, BIB, name)).json()["file_name"] == shown
    ids = {draft["id"] for draft in await drafts(ann, project)}
    assert {path.name for path in backstage.settings.files.glob("**/*")} == {f"{id}.bib" for id in ids}


async def test_two_uploads_at_once_get_different_numbers(backstage: Backstage) -> None:
    ann = await backstage.signed_in()
    project = await ann.make_project()
    answers = await asyncio.gather(*(ann.upload(project, BIB, "a.bib") for _ in range(6)))
    assert [a.status_code for a in answers] == [201] * 6
    assert [draft["number"] for draft in await drafts(ann, project)] == [6, 5, 4, 3, 2, 1]


async def test_an_upload_that_is_cut_off_leaves_nothing(backstage: Backstage) -> None:
    ann = await backstage.signed_in()
    project = await ann.make_project()

    async def cut_off() -> AsyncIterator[bytes]:
        yield b"@article{"
        raise ConnectionResetError

    with pytest.raises(ConnectionResetError):
        await ann.upload(project, cut_off(), "a.bib")
    assert await drafts(ann, project) == []
    assert list(backstage.settings.files.glob("*")) == []


class TestDeleting:
    async def test_a_project_takes_everything_with_it(self, backstage: Backstage) -> None:
        ann = await backstage.signed_in()
        project = await ann.make_project()
        report = await backstage.checked(ann, project, thesis(BEES, TURTLES))
        key = report["results"][0]["key"]
        await ann.put(f"/api/projects/{project}/checked-by-hand/{key}", json={"note": "Seen it"})
        assert list(backstage.settings.files.glob("*"))

        assert (await ann.delete(f"/api/projects/{project}")).status_code == 204
        assert list(backstage.settings.files.glob("*")) == []
        async with backstage.database.session() as session:
            tables = set(await session.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")))
            left = {
                name
                for name in tables
                if await session.scalar(text(f'SELECT count(*) FROM "{name}"')) and not name.startswith("procrastinate")
            }
            jobs = str((await session.execute(text("SELECT * FROM procrastinate_jobs"))).all())
        assert left == {"alembic_version", "users", "logins"}
        assert "bee" not in jobs.lower()

    async def test_one_draft(self, backstage: Backstage) -> None:
        ann = await backstage.signed_in()
        project = await ann.make_project()
        first = (await ann.upload(project, BIB, "a.bib")).json()["id"]
        second = (await ann.upload(project, BIB, "b.bib")).json()["id"]
        assert (await ann.delete(f"/api/projects/{project}/revisions/{first}")).status_code == 204
        assert [draft["id"] for draft in await drafts(ann, project)] == [second]
        assert [path.stem for path in backstage.settings.files.glob("*")] == [second]

    async def test_leftovers_are_cleared_away_later(self, backstage: Backstage) -> None:
        ann = await backstage.signed_in()
        project = await ann.make_project()
        kept = (await ann.upload(project, BIB, "a.bib")).json()["id"]
        old, recent = (backstage.settings.files / f"{uuid4()}{end}" for end in (".docx", ".part"))
        for path in (old, recent, backstage.settings.files / f"{kept}.bib"):
            path.write_bytes(BIB)
            if path != recent:
                os.utime(path, (time.time() - 7200,) * 2)
        await backstage.worker.tidy_up()
        assert {path.stem for path in backstage.settings.files.glob("*")} == {kept, recent.stem}


class TestReadingSafely:
    """A file is read in a process of its own, with limits."""

    async def test_it_gives_the_document(self, tmp_path) -> None:
        path = tmp_path / "a.docx"
        path.write_bytes(thesis(BEES))
        assert (await read_safely(path))["references"][0]["raw"] == BEES

    async def test_it_gives_the_reason(self, tmp_path) -> None:
        path = tmp_path / "a.bib"
        path.write_bytes(b"\x00\x01")
        with pytest.raises(UnreadableFile, match="doesn’t look like a text file"):
            await read_safely(path)

    async def test_running_out_of_memory_or_time_only_ends_that_process(self, tmp_path) -> None:
        path = tmp_path / "a.docx"
        path.write_bytes(word.docx(*(word.p(BEES) for _ in range(40_000))))
        for limits in ({"memory": 150 * 1024**2}, {"seconds": 1}):
            with pytest.raises(UnreadableFile, match="too large"):
                await read_safely(path, **limits)

    async def test_it_knows_no_secrets(self, tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
        start, seen = asyncio.create_subprocess_exec, {}

        async def spy(*args: str, **options: object):
            seen.update(options)
            return await start(*args, **options)

        monkeypatch.setattr(asyncio, "create_subprocess_exec", spy)
        path = tmp_path / "a.bib"
        path.write_bytes(BIB)
        await read_safely(path)
        assert seen["env"] == {}


async def test_file_names_stay_out_of_addresses(backstage: Backstage) -> None:
    """Addresses are written to the server's log."""
    ann = await backstage.signed_in()
    answer = await ann.upload(await ann.make_project(), BIB, "Why my supervisor is wrong.bib")
    assert "supervisor" not in str(answer.request.url)
    assert quote("Why my supervisor is wrong.bib") == answer.request.headers["X-File-Name"]
