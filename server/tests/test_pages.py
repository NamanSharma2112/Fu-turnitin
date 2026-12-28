"""Serving the web pages, and the headers that protect them."""

from __future__ import annotations

from pathlib import Path

import pytest
from backstage import Backstage


@pytest.fixture
async def pages(backstage: Backstage, tmp_path: Path):
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<title>Thesis Checker</title>")
    (web / "assets" / "app-1a2b.js").write_text("start()")
    (web / "icon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("keep out")
    async with Backstage.open(backstage.settings.model_copy(update={"web": web})) as with_pages:
        yield with_pages


async def test_every_address_of_the_web_app_gives_its_page(pages: Backstage) -> None:
    for path in ("/", "/projects/4711", "/account"):
        answer = await pages.browser().get(path)
        assert "Thesis Checker" in answer.text
        assert answer.headers["Cache-Control"] == "no-cache"


async def test_built_files_are_kept_by_the_browser(pages: Backstage) -> None:
    answer = await pages.browser().get("/assets/app-1a2b.js")
    assert answer.text == "start()" and "max-age=31536000" in answer.headers["Cache-Control"]
    assert "javascript" in answer.headers["Content-Type"]
    assert "svg" in (await pages.browser().get("/icon.svg")).headers["Content-Type"]


@pytest.mark.parametrize("path", ["/api/nothing", "/assets/gone.js"])
async def test_what_is_missing_is_missing(pages: Backstage, path: str) -> None:
    assert (await pages.browser().get(path)).status_code == 404


@pytest.mark.parametrize(
    "path", ["/%2e%2e/secret.txt", "/..%2fsecret.txt", "/assets/..%2f..%2fsecret.txt", "//etc/passwd"]
)
async def test_nothing_outside_the_folder_is_served(pages: Backstage, path: str) -> None:
    answer = await pages.browser().get(path)
    assert "keep out" not in answer.text and "root:" not in answer.text


async def test_protective_headers_are_on_everything(pages: Backstage) -> None:
    for path in ("/", "/assets/app-1a2b.js", "/api/auth/me", "/api/nothing"):
        headers = (await pages.browser().get(path)).headers
        policy = headers["Content-Security-Policy"]
        assert "default-src 'none'" in policy and "script-src 'self';" in policy and "unsafe" not in policy
        assert "frame-ancestors 'none'" in policy
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["Referrer-Policy"] == "no-referrer"
        assert headers["Strict-Transport-Security"]
        assert (headers["Cache-Control"] == "no-store") == path.startswith("/api/")


async def test_the_health_check_asks_the_database(backstage: Backstage) -> None:
    assert (await backstage.browser().get("/api/health")).json() == {"status": "ok"}
