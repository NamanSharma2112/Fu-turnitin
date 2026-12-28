"""Signing in, staying out of other people's projects, and requests that other websites try to make."""

from __future__ import annotations

import re
from collections.abc import Iterator
from uuid import uuid4

import pytest
from backstage import BEES, PASSWORD, WRONG_YEAR, Backstage, thesis
from sqlalchemy import select, text
from thesis_server.tables import FailedLogin, Login

OPEN_TO_ALL = {("POST", "/api/auth/login")}


def routes(backstage: Backstage) -> Iterator[tuple[str, str]]:
    """Every route there is, so that a new one is tested without anybody having to think of it."""
    for path, methods in backstage.app.openapi()["paths"].items():
        for method in methods:
            yield method.upper(), path


async def test_nothing_works_without_signing_in(backstage: Backstage) -> None:
    found = [route for route in routes(backstage) if route not in OPEN_TO_ALL]
    assert len(found) >= 15
    for method, path in found:
        path = re.sub(r"{key}", "0" * 64, path)
        path = re.sub(r"{\w+}", str(uuid4()), path)
        answer = await backstage.browser().request(method, path, json={"title": "x"}, headers={"X-File-Name": "a.bib"})
        assert answer.status_code == 401, (method, path)


async def test_nobody_reaches_somebody_elses_project(backstage: Backstage) -> None:
    ann = await backstage.signed_in("ann@example.org")
    project = await ann.make_project()
    report = await backstage.checked(ann, project, thesis(BEES, WRONG_YEAR))
    ids = {
        "project_id": project,
        "revision_id": report["revision"]["id"],
        "check_id": report["check"]["id"],
        "key": report["results"][0]["key"],
    }
    body = {"title": "Mine now", "revision_id": ids["revision_id"], "note": "I looked it up"}

    bob = await backstage.signed_in("bob@example.org")
    tried = 0
    for method, path in routes(backstage):
        if "{" in path:
            address = path.format(**ids)
            answer = await bob.request(method, address, json=body, headers={"X-File-Name": "a.bib"})
            assert answer.status_code == 404, (method, path)
            assert "bee sting" not in answer.text
            tried += 1
    assert tried >= 11
    assert await bob.see("/api/projects") == []

    # Ann's work is untouched. The same requests do work for her, so the addresses above were real.
    assert await ann.see(f"/api/checks/{ids['check_id']}/report") == report
    assert (await ann.see(f"/api/projects/{project}"))["title"] == "My thesis"


async def test_a_draft_of_another_project_cannot_be_checked(backstage: Backstage) -> None:
    ann = await backstage.signed_in("ann@example.org")
    revision = (await ann.upload(await ann.make_project(), thesis(BEES))).json()["id"]
    await backstage.work()
    bob = await backstage.signed_in("bob@example.org")
    mine = await bob.make_project()
    assert (await bob.start_check(mine, revision)).status_code == 404
    assert (await bob.get(f"/api/projects/{mine}/revisions/{revision}")).status_code == 404
    assert (await bob.delete(f"/api/projects/{mine}/revisions/{revision}")).status_code == 404


class TestOtherWebsites:
    async def test_a_request_without_the_token_is_refused(self, backstage: Backstage) -> None:
        ann = await backstage.signed_in()
        for token in ("", "wrong"):
            answer = await ann.post("/api/projects", json={"title": "Forged"}, headers={"X-CSRF-Token": token})
            assert answer.status_code == 403
        assert await ann.see("/api/projects") == []

    async def test_a_request_from_another_origin_is_refused(self, backstage: Backstage) -> None:
        ann = await backstage.signed_in()
        for origin, status in (
            ("https://evil.example.org", 403),
            ("null", 403),
            ("http://thesis.example.org", 403),
            ("https://thesis.example.org", 201),
        ):
            answer = await ann.post("/api/projects", json={"title": "x"}, headers={"Origin": origin})
            assert answer.status_code == status, origin
        signing_in = {"email": "ann@example.org", "password": PASSWORD}
        answer = await backstage.browser().post(
            "/api/auth/login", json=signing_in, headers={"Origin": "https://evil.example.org"}
        )
        assert answer.status_code == 403

    async def test_the_cookie_is_locked_down(self, backstage: Backstage) -> None:
        await backstage.add_user("ann@example.org")
        cookie = (await backstage.browser().sign_in("ann@example.org")).headers["set-cookie"].lower()
        assert cookie.startswith("__host-login=")
        for rule in ("httponly", "secure", "samesite=strict", "path=/"):
            assert rule in cookie
        assert "domain" not in cookie

    async def test_an_unknown_host_name_is_refused(self, backstage: Backstage) -> None:
        answer = await backstage.browser().get("/api/auth/me", headers={"Host": "evil.example.org"})
        assert answer.status_code == 400


class TestSigningIn:
    async def test_signing_out_ends_it_on_the_server_too(self, backstage: Backstage) -> None:
        ann = await backstage.signed_in()
        stolen = dict(ann.cookies)
        assert (await ann.see("/api/auth/me"))["email"] == "ann@example.org"
        assert (await ann.post("/api/auth/logout")).status_code == 204
        thief = backstage.browser()
        thief.cookies.update(stolen)
        assert (await thief.get("/api/auth/me")).status_code == 401

    async def test_it_ends_after_two_weeks(self, backstage: Backstage) -> None:
        ann = await backstage.signed_in()
        async with backstage.database.session() as session:
            await session.execute(text("UPDATE logins SET expires_at = now() - interval '1 second'"))
        assert (await ann.get("/api/auth/me")).status_code == 401

    async def test_the_database_holds_nothing_to_sign_in_with(self, backstage: Backstage) -> None:
        ann = await backstage.signed_in()
        [token] = ann.cookies.values()
        async with backstage.database.session() as session:
            login = (await session.scalars(select(Login))).one()
            [stored] = await session.scalars(text("SELECT password_hash FROM users"))
        assert token.encode() not in login.token_hash and len(token) >= 43
        assert stored.startswith("$argon2id$") and PASSWORD not in stored

    async def test_capitals_in_the_address_do_not_matter(self, backstage: Backstage) -> None:
        await backstage.add_user("ann@example.org")
        assert (await backstage.browser().sign_in(" Ann@Example.ORG ")).is_success

    async def test_the_answer_does_not_say_whether_an_account_exists(self, backstage: Backstage) -> None:
        await backstage.add_user("ann@example.org")
        wrong = await backstage.browser().sign_in("ann@example.org", "wrong password 1")
        unknown = await backstage.browser().sign_in("nobody@example.org", "wrong password 1")
        assert wrong.status_code == unknown.status_code == 401
        assert wrong.json() == unknown.json()

    async def test_guessing_is_stopped(self, backstage: Backstage) -> None:
        await backstage.add_user("ann@example.org")
        guesser = backstage.browser("198.51.100.1")
        for _ in range(5):
            assert (await guesser.sign_in("ann@example.org", "wrong password 1")).status_code == 401
        blocked = await guesser.sign_in("ann@example.org")  # even with the right password
        assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0
        # Ann herself isn't locked out by somebody else's guessing.
        assert (await backstage.browser("203.0.113.7").sign_in("ann@example.org")).is_success

    async def test_guessing_many_accounts_from_one_address_is_stopped(self, backstage: Backstage) -> None:
        async with backstage.database.session() as session:
            session.add_all(FailedLogin(email=f"{n}@example.org", address="198.51.100.1") for n in range(30))
        await backstage.add_user("ann@example.org")
        assert (await backstage.browser("198.51.100.1").sign_in("ann@example.org")).status_code == 429

    async def test_a_few_typing_mistakes_are_forgotten_afterwards(self, backstage: Backstage) -> None:
        await backstage.add_user("ann@example.org")
        browser = backstage.browser()
        for _ in range(3):
            for _ in range(4):
                await browser.sign_in("ann@example.org", "wrong password 1")
            assert (await browser.sign_in("ann@example.org")).is_success

    async def test_a_refused_request_does_not_repeat_the_password(self, backstage: Backstage) -> None:
        answer = await backstage.browser().post("/api/auth/login", json={"password": "hunter2hunter2"})
        assert answer.status_code == 422
        assert "hunter2" not in answer.text and "email" in answer.text


class TestChangingThePassword:
    async def change(self, browser, current: str, new: str):
        return await browser.post("/api/auth/password", json={"current": current, "new": new})

    async def test_it_signs_out_every_other_browser(self, backstage: Backstage) -> None:
        here = await backstage.signed_in()
        there = backstage.browser()
        await there.sign_in("ann@example.org")
        answer = await self.change(here, PASSWORD, "a new and longer one")
        assert answer.is_success
        assert (await there.get("/api/auth/me")).status_code == 401
        assert (await here.get("/api/auth/me")).is_success
        assert (await backstage.browser().sign_in("ann@example.org")).status_code == 401
        assert (await backstage.browser().sign_in("ann@example.org", "a new and longer one")).is_success

    @pytest.mark.parametrize("new", ["short", "aaaaaaaaaaaaaaa", "x" * 201])
    async def test_weak_ones_are_refused(self, backstage: Backstage, new: str) -> None:
        assert (await self.change(await backstage.signed_in(), PASSWORD, new)).status_code == 400

    async def test_the_current_one_is_needed_and_cannot_be_guessed(self, backstage: Backstage) -> None:
        ann = await backstage.signed_in()
        for _ in range(5):
            assert (await self.change(ann, "wrong password 1", "a new and longer one")).status_code == 400
        assert (await self.change(ann, PASSWORD, "a new and longer one")).status_code == 429
