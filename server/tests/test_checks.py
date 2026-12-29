"""The reference check as the author meets it: start, wait, read the report, fix, upload again."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import pytest
from backstage import BEES, COLD, INVENTED, TURTLES, WRONG_YEAR, Backstage, Browser, thesis
from fakes import CROSSREF, DATACITE, OPENALEX, REGISTRY
from sqlalchemy import select, text, update
from thesis_checker.services import Sent
from thesis_server import jobs, work
from thesis_server.logs import WithoutMessages, set_up_logging
from thesis_server.tables import Check, Outbound


def statuses(report: dict) -> list[str]:
    return [result["status"] for result in report["results"]]


async def test_a_whole_check(backstage: Backstage) -> None:
    ann = await backstage.signed_in()
    project = await ann.make_project()
    body = "Stings are dangerous (Maltz, 2000). Turtles walk (Wei, 2004). Water is cold (Frost, 2015)."
    revision = (await ann.upload(project, thesis(BEES, WRONG_YEAR, COLD, INVENTED, body=body))).json()["id"]
    await backstage.work()
    check = (await ann.start_check(project, revision)).json()
    assert (check["state"], check["total"], check["done"], check["ahead"]) == ("waiting", 4, 0, 0)
    assert (await ann.get(f"/api/checks/{check['id']}/report")).status_code == 409

    await backstage.work()
    done = await ann.see(f"/api/checks/{check['id']}")
    assert (done["state"], done["done"], done["reused"]) == ("done", 4, 0)
    assert done["counts"] == {"verified": 1, "differs": 1, "unverified": 1, "retracted": 1, "not_checked": 0}
    report = await ann.see(f"/api/checks/{check['id']}/report")
    assert statuses(report) == ["verified", "differs", "retracted", "unverified"]
    bees, turtles, *_ = report["results"]
    assert bees["match"]["url"] == "https://doi.org/10.1000/bees"
    assert bees["title"] == "Optic neuropathy after a bee sting"
    assert len(bees["cited_in"]) == 1 and "Stings are dangerous (Maltz, 2000)" in bees["cited_in"][0]
    assert turtles["differences"] == [{"field": "year", "printed": "2004", "found": "2011", "belongs_to": None}]
    assert {problem["kind"] for problem in report["citation_problems"]} == {"never_cited"}
    [draft] = (await ann.see(f"/api/projects/{project}"))["revisions"]
    assert draft["check"] == done
    assert (await ann.see("/api/projects"))[0]["latest"] == draft


async def test_only_references_leave_the_server_and_the_log_shows_all_of_it(backstage: Backstage) -> None:
    ann = await backstage.signed_in("ann.private@example.org")
    project = await ann.make_project("A secret title")
    await backstage.checked(ann, project, thesis(BEES, INVENTED))
    sent = backstage.services.everything_sent()
    assert "bee sting" in sent
    for private in ("otters", "Stings are dangerous", "ann.private", "A secret title", "thesis.docx"):
        assert private not in sent
    assert {r.url.host for r in backstage.services.requests} <= {OPENALEX, CROSSREF, DATACITE, REGISTRY}

    log = await ann.see(f"/api/projects/{project}/outbound")
    assert log["total"] == len(log["entries"]) == len(backstage.services.requests)
    assert {entry["service"] for entry in log["entries"]} == {"OpenAlex", "Crossref", "DataCite"}
    assert log["entries"][0]["at"] >= log["entries"][-1]["at"]
    page = await ann.see(f"/api/projects/{project}/outbound?offset=1&limit=2")
    assert page["entries"] == log["entries"][1:3]


class TestTheNextDraft:
    async def test_only_what_changed_is_looked_up_again(self, backstage: Backstage) -> None:
        ann = await backstage.signed_in()
        project = await ann.make_project()
        first = await backstage.checked(ann, project, thesis(WRONG_YEAR, BEES, INVENTED))
        assert statuses(first) == ["differs", "verified", "unverified"]
        backstage.services.requests.clear()

        # The year is corrected, and a new first entry moves all the others down.
        second = await backstage.checked(ann, project, thesis(COLD, TURTLES, BEES, INVENTED))
        assert statuses(second) == ["retracted", "verified", "verified", "unverified"]
        assert second["check"]["reused"] == 1
        assert "bee sting" not in backstage.services.everything_sent()
        assert second["results"][2]["looked_up_at"] == first["results"][1]["looked_up_at"]
        assert second["results"][2]["reference"]["id"] != first["results"][1]["reference"]["id"]

    async def test_old_results_are_looked_up_again(self, backstage: Backstage) -> None:
        """A paper can be retracted at any time."""
        ann = await backstage.signed_in()
        project = await ann.make_project()
        await backstage.checked(ann, project, thesis(BEES))
        async with backstage.database.session() as session:
            await session.execute(text("UPDATE results SET looked_up_at = now() - interval '31 days'"))
        backstage.services.works[0].retracted = True
        assert statuses(await backstage.checked(ann, project, thesis(BEES))) == ["retracted"]

    async def test_nothing_is_taken_from_another_project(self, backstage: Backstage) -> None:
        """Rule 5: one author's thesis is never a source for another."""
        ann, bob = await backstage.signed_in("ann@example.org"), await backstage.signed_in("bob@example.org")
        await backstage.checked(ann, await ann.make_project(), thesis(BEES))
        for browser in (ann, bob):
            backstage.services.requests.clear()
            report = await backstage.checked(browser, await browser.make_project(), thesis(BEES))
            assert report["check"]["reused"] == 0
            assert "bee sting" in backstage.services.everything_sent()

    async def test_the_same_draft_can_be_checked_again(self, backstage: Backstage) -> None:
        backstage.services.broken[OPENALEX] = lambda: httpx.Response(503)
        backstage.services.broken[CROSSREF] = lambda: httpx.Response(503)
        backstage.services.broken[DATACITE] = lambda: httpx.Response(503)
        ann = await backstage.signed_in()
        project = await ann.make_project()
        report = await backstage.checked(ann, project, thesis(BEES))
        assert statuses(report) == ["not_checked"]
        backstage.services.broken.clear()
        again = (await ann.start_check(project, report["revision"]["id"])).json()["id"]
        await backstage.work()
        assert statuses(await ann.see(f"/api/checks/{again}/report")) == ["verified"]


class TestCheckedByHand:
    async def mark(self, browser: Browser, project: str, key: str, note: str) -> httpx.Response:
        return await browser.put(f"/api/projects/{project}/checked-by-hand/{key}", json={"note": note})

    async def test_the_note_stays_until_the_reference_changes(self, backstage: Backstage) -> None:
        ann = await backstage.signed_in()
        project = await ann.make_project()
        [found] = (await backstage.checked(ann, project, thesis(INVENTED)))["results"]
        assert found["checked_by_hand"] is None
        for note in ("Library copy", "I own the 1994 edition"):
            assert (await self.mark(ann, project, found["key"], note)).json()["note"] == note

        [found] = (await backstage.checked(ann, project, thesis(INVENTED)))["results"]
        assert found["checked_by_hand"]["note"] == "I own the 1994 edition"
        assert found["status"] == "unverified"  # what the databases say stays visible
        [changed] = (await backstage.checked(ann, project, thesis(INVENTED.replace("1994", "1995"))))["results"]
        assert changed["checked_by_hand"] is None

    async def test_it_can_be_taken_back(self, backstage: Backstage) -> None:
        ann = await backstage.signed_in()
        project = await ann.make_project()
        report = await backstage.checked(ann, project, thesis(INVENTED))
        key = report["results"][0]["key"]
        await self.mark(ann, project, key, "Seen it")
        assert (await ann.delete(f"/api/projects/{project}/checked-by-hand/{key}")).status_code == 204
        again = await ann.see(f"/api/checks/{report['check']['id']}/report")
        assert again["results"][0]["checked_by_hand"] is None

    async def test_it_needs_a_reason_and_a_real_reference(self, backstage: Backstage) -> None:
        ann = await backstage.signed_in()
        project = await ann.make_project()
        key = (await backstage.checked(ann, project, thesis(INVENTED)))["results"][0]["key"]
        for note in ("", "   ", "ok"):
            assert (await self.mark(ann, project, key, note)).status_code == 422
        assert (await self.mark(ann, project, "0" * 64, "Seen it")).status_code == 404


async def test_one_check_at_a_time(backstage: Backstage) -> None:
    ann = await backstage.signed_in()
    project = await ann.make_project()
    revision = (await ann.upload(project, thesis(BEES))).json()["id"]
    other = await ann.make_project("Another")
    behind = (await ann.upload(other, thesis(TURTLES))).json()["id"]
    await backstage.work()
    presses = await asyncio.gather(*(ann.start_check(project, revision) for _ in range(5)))
    assert sorted(p.status_code for p in presses) == [201, 409, 409, 409, 409]
    waiting = (await ann.start_check(other, behind)).json()
    assert waiting["ahead"] == 1

    running, most = 0, 0

    class Counting(work.Worker):
        async def _look_up(self, *args):
            nonlocal running, most
            running += 1
            most = max(most, running)
            await asyncio.sleep(0.05)
            running -= 1
            return await super()._look_up(*args)

    await backstage.work(Counting(backstage.database, backstage.settings, backstage.services.transport))
    assert most == 1
    assert (await ann.see(f"/api/checks/{waiting['id']}"))["state"] == "done"


async def test_a_file_without_references_cannot_be_checked(backstage: Backstage) -> None:
    ann = await backstage.signed_in()
    project = await ann.make_project()
    revision = (await ann.upload(project, thesis())).json()["id"]
    await backstage.work()
    assert (await ann.start_check(project, revision)).status_code == 409


class TestWhenThingsGoWrong:
    async def waiting_check(self, backstage: Backstage) -> tuple[Browser, str, str]:
        ann = await backstage.signed_in()
        project = await ann.make_project()
        revision = (await ann.upload(project, thesis(BEES, INVENTED))).json()["id"]
        await backstage.work()
        return ann, project, (await ann.start_check(project, revision)).json()["id"]

    async def test_deleting_the_project_stops_its_check(
        self, backstage: Backstage, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ann, project, _ = await self.waiting_check(backstage)
        monkeypatch.setattr(work, "_SAVE_EVERY", 0.01)
        started, sent = asyncio.Event(), 0

        async def slow(request: httpx.Request) -> httpx.Response:
            nonlocal sent
            sent += 1
            started.set()
            await asyncio.sleep(0.2)
            return httpx.Response(200, json={"results": []})

        worker = work.Worker(backstage.database, backstage.settings, httpx.MockTransport(slow))
        working = asyncio.create_task(backstage.work(worker))
        await started.wait()
        assert (await ann.delete(f"/api/projects/{project}")).status_code == 204
        await asyncio.sleep(0.1)
        so_far = sent
        await working
        assert sent == so_far  # nothing more left the server
        async with backstage.database.session() as session:
            assert (await session.scalars(select(Outbound))).all() == []

    async def test_deleting_and_saving_at_the_same_moment(self, backstage: Backstage) -> None:
        ann, project, check = await self.waiting_check(backstage)
        async with backstage.database.session() as session:
            diary = work._Diary(backstage.database, await session.get_one(Check, check))
            # Makes saving slow enough for the deletion to come in halfway.
            for command in (
                "CREATE FUNCTION dawdle() RETURNS trigger LANGUAGE plpgsql AS "
                "'BEGIN PERFORM pg_sleep(0.3); RETURN NEW; END'",
                "CREATE TRIGGER dawdle AFTER UPDATE ON checks FOR EACH ROW EXECUTE FUNCTION dawdle()",
            ):
                await session.execute(text(command))
        try:
            diary.sent.append(Sent("Crossref", "Reference search", "Bees"))
            saving = asyncio.create_task(diary.save())
            await asyncio.sleep(0.1)
            assert (await ann.delete(f"/api/projects/{project}")).status_code == 204
            await saving
        finally:
            async with backstage.database.session() as session:
                await session.execute(text("DROP FUNCTION dawdle CASCADE"))
        with pytest.raises(work.Deleted):
            await diary.save()

    async def test_an_error_is_reported_without_quoting_the_thesis(
        self, backstage: Backstage, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        ann, project, check = await self.waiting_check(backstage)

        async def fail(references, *args, **options):
            raise ValueError(f"cannot handle {references[0].raw}")

        with monkeypatch.context() as patch:
            patch.setattr(work, "check_references", fail)
            await backstage.work()
        shown = await ann.see(f"/api/checks/{check}")
        assert shown["state"] == "failed" and "start it again" in shown["problem"]
        written = "\n".join(WithoutMessages("%(message)s").format(record) for record in caplog.records)
        assert "builtins.ValueError" in written and "test_checks.py" in written
        assert "bee sting" not in written

        revision = shown["revision_id"]
        again = (await ann.start_check(project, revision)).json()["id"]
        await backstage.work()
        assert (await ann.see(f"/api/checks/{again}"))["state"] == "done"

    async def test_addresses_with_titles_are_not_logged(
        self, backstage: Backstage, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(logging, "basicConfig", lambda **_: None)  # keep pytest's own handler
        logging.getLogger().setLevel(logging.INFO)
        set_up_logging()
        await self.waiting_check(backstage)
        await backstage.work()
        assert backstage.services.requests
        assert "bee sting" not in caplog.text.replace("%20", " ").replace("+", " ")

    async def test_a_worker_that_is_stopped_hands_the_check_on(
        self, backstage: Backstage, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ann, _, check = await self.waiting_check(backstage)
        monkeypatch.setattr(jobs, "STOP_WITHIN", 0.1)
        started = asyncio.Event()

        async def never(request: httpx.Request) -> httpx.Response:
            started.set()
            await asyncio.sleep(3600)
            raise AssertionError

        stopped = work.Worker(backstage.database, backstage.settings, httpx.MockTransport(never))
        working = asyncio.create_task(backstage.app.state.services.jobs.run(stopped))
        await started.wait()
        os.kill(os.getpid(), signal.SIGTERM)  # what Docker does
        await working
        assert (await ann.see(f"/api/checks/{check}"))["state"] == "running"

        await backstage.work()
        assert (await ann.see(f"/api/checks/{check}"))["state"] == "done"

    async def test_a_worker_that_crashed_is_noticed(self, backstage: Backstage) -> None:
        ann, _, check = await self.waiting_check(backstage)
        async with backstage.database.session() as session:
            await session.execute(update(Check).values(state="running", attempts=1))
            worker = await session.scalar(
                text(
                    "INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now() - interval '1 hour') RETURNING id"
                )
            )
            await session.execute(
                text("UPDATE procrastinate_jobs SET status = 'doing', worker_id = :id WHERE status = 'todo'"),
                {"id": worker},
            )
        await backstage.work()
        assert (await ann.see(f"/api/checks/{check}"))["state"] == "done"

    async def test_a_check_that_keeps_crashing_the_worker_is_given_up(self, backstage: Backstage) -> None:
        ann, _, check = await self.waiting_check(backstage)
        async with backstage.database.session() as session:
            await session.execute(update(Check).values(state="running", attempts=3))
        await backstage.work()
        shown = await ann.see(f"/api/checks/{check}")
        assert shown["state"] == "failed" and "interrupted" in shown["problem"]
        assert backstage.services.requests == []

    async def test_nobody_waits_forever_for_a_job_that_is_gone(self, backstage: Backstage) -> None:
        ann, project, check = await self.waiting_check(backstage)
        reading = (await ann.upload(project, thesis(BEES))).json()["id"]
        async with backstage.database.session() as session:
            await session.execute(text("DELETE FROM procrastinate_jobs"))
        await backstage.work()
        assert (await ann.see(f"/api/checks/{check}"))["state"] == "waiting"  # it may only just have been made

        async with backstage.database.session() as session:
            long_ago = datetime.now(UTC) - timedelta(minutes=5)
            await session.execute(update(Check).where(Check.id == UUID(check)).values(created_at=long_ago))
            await session.execute(text("UPDATE revisions SET uploaded_at = now() - interval '5 minutes'"))
        await backstage.work()
        assert (await ann.see(f"/api/checks/{check}"))["state"] == "failed"
        drafts = {d["id"]: d["state"] for d in (await ann.see(f"/api/projects/{project}"))["revisions"]}
        assert drafts.pop(reading) == "unreadable" and set(drafts.values()) == {"ready"}


async def test_progress_is_saved_while_it_runs(backstage: Backstage, monkeypatch: pytest.MonkeyPatch) -> None:
    ann = await backstage.signed_in()
    project = await ann.make_project()
    revision = (await ann.upload(project, thesis(BEES, INVENTED))).json()["id"]
    await backstage.work()
    check = (await ann.start_check(project, revision)).json()["id"]
    monkeypatch.setattr(work, "_SAVE_EVERY", 0.01)
    go_on = asyncio.Event()

    async def wait_at_datacite(request: httpx.Request) -> httpx.Response:
        if request.url.host == DATACITE:
            await go_on.wait()
        return backstage.services._answer(request)

    worker = work.Worker(backstage.database, backstage.settings, httpx.MockTransport(wait_at_datacite))
    working = asyncio.create_task(backstage.work(worker))
    async with asyncio.timeout(5):
        while (seen := await ann.see(f"/api/checks/{check}"))["done"] == 0:
            await asyncio.sleep(0.02)
    assert (seen["state"], seen["done"], seen["total"]) == ("running", 1, 2)
    assert (await ann.see(f"/api/projects/{project}/outbound"))["total"] > 0
    go_on.set()
    await working
    assert (await ann.see(f"/api/checks/{check}"))["done"] == 2
