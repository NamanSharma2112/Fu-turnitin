"""Puts the web server together: the API, the web pages, and the headers that protect both."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from starlette.datastructures import MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .api import auth, checks, projects
from .api.access import Services, Session, same_site
from .database import Database
from .files import Files
from .jobs import Jobs
from .settings import Settings

_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
    "Referrer-Policy": "no-referrer",  # the results link to publishers, who don't need to know where from
    "X-Content-Type-Options": "nosniff",
}


def create_app(settings: Settings) -> FastAPI:
    database, jobs = Database(settings.database_url), Jobs(settings.database_url)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await jobs.open()
        yield
        await jobs.close()
        await database.close()

    # The interactive documentation loads scripts from another website, so it's off.
    app = FastAPI(
        title="Thesis Checker",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        max_body_size=64 * 1024,  # the upload has its own limit
    )
    app.state.services = Services(settings, database, jobs, Files(settings.files))
    for router in (auth.router, projects.router, checks.router):
        app.include_router(router, dependencies=[Depends(same_site)])
    app.add_api_route("/api/health", _health, include_in_schema=False)
    app.add_exception_handler(RequestValidationError, _explain)
    if settings.web:
        _serve_pages(app, settings.web)

    app.add_middleware(GZipMiddleware, minimum_size=2000)
    app.add_middleware(_ProtectiveHeaders, https=settings.is_https and not settings.is_local)
    host = urlsplit(settings.public_url).hostname or ""
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[host, "localhost", "127.0.0.1"])
    return app


async def _health(session: Session) -> dict[str, str]:
    await session.execute(text("select 1"))
    return {"status": "ok"}


async def _explain(_: Request, problem: Exception) -> JSONResponse:
    """Without the values that were sent, because one of them can be a password."""
    assert isinstance(problem, RequestValidationError)
    fields = ", ".join(sorted({str(error["loc"][-1]) for error in problem.errors()}))
    return JSONResponse({"detail": f"Something is missing or not valid: {fields}."}, status_code=422)


def _serve_pages(app: FastAPI, folder: Path) -> None:
    folder = folder.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    async def page(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(404, "There is nothing here.")
        file = (folder / path).resolve()
        if path and file.is_file() and file.is_relative_to(folder):
            # Built files have a hash of their content in their name, so they never change.
            forever = path.startswith("assets/")
            return FileResponse(file, headers={"Cache-Control": f"max-age={31536000 if forever else 3600}"})
        if path.startswith("assets/"):
            raise HTTPException(404, "There is nothing here.")
        # Every other address belongs to the web app, which finds the right page itself.
        return FileResponse(folder / "index.html", headers={"Cache-Control": "no-cache"})


class _ProtectiveHeaders:
    def __init__(self, app: ASGIApp, https: bool) -> None:
        self._app = app
        self._headers = _HEADERS | ({"Strict-Transport-Security": "max-age=31536000"} if https else {})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self._headers.items():
                    headers.setdefault(name, value)
                if scope["path"].startswith("/api/"):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self._app(scope, receive, with_headers if scope["type"] == "http" else send)
