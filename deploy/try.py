#!/usr/bin/env python3
"""Builds the containers and walks through the app once: first reachable from this computer only, then behind Caddy.

Removes everything it started. Needs only Docker and Python, with ports 8765 to 8767 free. Asks no outside service.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import ssl
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any

HERE = "http://localhost:8765"
PLAIN, PUBLIC = "http://localhost:8766", "https://localhost:8767"  # as in trial.yaml
EMAIL = "trial@example.org"
LIBRARY = b"@article{barro1990, author={Barro, Robert J.}, title={Government Spending in a Simple Model}, year={1990}}"
SETTINGS = os.environ | {
    "COMPOSE_FILE": os.environ.get("COMPOSE_FILE", "compose.yaml") + os.pathsep + "deploy/trial.yaml",
    "COMPOSE_PROJECT_NAME": "thesis-trial",
    "DATABASE_PASSWORD": secrets.token_hex(16),
    "THESIS_PORT": "8765",
}


def compose(*arguments: str, quiet: bool = True) -> str:
    command = ["docker", "compose", "--profile", "public", *arguments]
    output = subprocess.PIPE if quiet else None
    folder = Path(__file__).resolve().parent.parent
    return subprocess.run(command, cwd=folder, env=SETTINGS, check=True, text=True, stdout=output).stdout or ""


def ask_until(finished: Callable[[Any], object], question: Callable[[], Any]) -> Any:
    for _ in range(100):
        if finished(answer := question()):
            break
        time.sleep(0.2)
    return answer


def start(address: str, *services: str) -> None:
    SETTINGS["THESIS_PUBLIC_URL"] = address
    compose("up", "--detach", "--wait", *services, quiet=False)


class Visitor:
    def __init__(self, address: str, trusts: str | None = None) -> None:
        self.address, self.token = address, ""
        https = urllib.request.HTTPSHandler(context=ssl.create_default_context(cadata=trusts))
        nothing_between = urllib.request.ProxyHandler({})
        cookies = urllib.request.HTTPCookieProcessor(CookieJar())
        self.browser = urllib.request.build_opener(nothing_between, https, cookies)

    def ask(self, method: str, path: str, body: Any = None, **headers: str) -> Any:
        content = body if body is None or isinstance(body, bytes) else json.dumps(body).encode()
        headers = {"Origin": self.address, "X-CSRF-Token": self.token, "Content-Type": "application/json"} | headers
        request = urllib.request.Request(self.address + path, content, headers, method=method)
        with self.browser.open(request, timeout=20) as answer:
            return json.loads(answer.read() or b"null")

    def sign_in(self, password: str) -> None:
        self.token = self.ask("POST", "/api/auth/login", {"email": EMAIL, "password": password})["csrf_token"]


def walk_through() -> None:
    start(HERE, "server", "worker")
    made = compose("exec", "-T", "server", "thesis-server", "add-user", EMAIL, "--generate")
    password = made.partition("Password: ")[2].split()[0]

    ann = Visitor(HERE)
    ann.sign_in(password)
    project = "/api/projects/" + ann.ask("POST", "/api/projects", {"title": "Trial"})["id"]
    ann.ask("POST", project + "/revisions", LIBRARY, **{"X-File-Name": "library.bib"})
    [draft] = ask_until(lambda drafts: drafts[0]["state"] != "reading", lambda: ann.ask("GET", project)["revisions"])
    assert draft["state"] == "ready", draft
    print("Read an upload")

    start(PUBLIC)
    # For "localhost", Caddy signs the certificate itself.
    find = 'cat "$(find /data -path "*/authorities/local/root.crt")" || true'
    certificate = ask_until(bool, lambda: compose("exec", "-T", "caddy", "sh", "-c", find))
    ann = Visitor(PUBLIC, trusts=certificate)
    with ann.browser.open(PLAIN + "/") as page:
        assert page.url == PUBLIC + "/", page.url
        assert "script-src 'self'" in page.headers["Content-Security-Policy"]
        html = page.read().decode()
    scripts = re.findall(r'src="(/assets/[^"]+\.js)"', html)
    assert scripts, html
    with ann.browser.open(PUBLIC + scripts[0]) as script:
        assert script.status == 200
    ann.sign_in(password)
    assert [found["id"] for found in ann.ask("GET", project)["revisions"]] == [draft["id"]], "The upload is gone"
    print("Everything is still there after a restart, now over HTTPS")

    assert compose("exec", "-T", "server", "ls", "/data/files").split()
    ann.ask("DELETE", project)
    assert not compose("exec", "-T", "server", "ls", "/data/files").split(), "Files were left behind"
    print("Deleting the project removed its file")


def main() -> int:
    compose("build", quiet=False)
    try:
        walk_through()
    except BaseException:
        compose("logs", "--no-color", "--tail", "40", quiet=False)
        raise
    finally:
        compose("down", "--volumes", "--remove-orphans", quiet=False)
    print("All good")
    return 0


if __name__ == "__main__":
    sys.exit(main())
