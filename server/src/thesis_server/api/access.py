"""Who is signed in, and what they may see.

Every route that handles a project gets it through `owned_project` or `owned_check`. Someone else's project is
reported as missing, so that nobody learns it exists.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import Database
from ..files import Files
from ..jobs import Jobs
from ..settings import Settings
from ..tables import Check, Login, Project, User

STAY_SIGNED_IN = timedelta(days=14)
CSRF_HEADER = "X-CSRF-Token"
_READING = ("GET", "HEAD", "OPTIONS")


@dataclass(frozen=True)
class Services:
    """What the routes work with, put together in app.py."""

    settings: Settings
    database: Database
    jobs: Jobs
    files: Files


@dataclass(frozen=True)
class SignedIn:
    user: User
    token: str

    @property
    def csrf_token(self) -> str:
        return hmac.new(self.token.encode(), b"csrf", hashlib.sha256).hexdigest()


def services(request: Request) -> Services:
    found: Services = request.app.state.services
    return found


Shared = Annotated[Services, Depends(services)]


async def _session(shared: Shared) -> AsyncIterator[AsyncSession]:
    async with shared.database.session() as session:
        yield session


# Saved before the answer is sent, so that nobody is told about something that then fails to be stored.
Session = Annotated[AsyncSession, Depends(_session, scope="function")]


def same_site(request: Request, shared: Shared) -> None:
    """Refuses requests that another website makes the browser send."""
    origin = request.headers.get("origin")
    if request.method not in _READING and origin is not None and origin.lower() != shared.settings.public_url:
        raise HTTPException(403, "This request came from another website.")


async def signed_in(request: Request, shared: Shared, session: Session) -> SignedIn:
    token = request.cookies.get(cookie_name(shared.settings), "")
    user = await session.scalar(
        select(User).join(Login).where(Login.token_hash == _hash(token), Login.expires_at > datetime.now(UTC))
    )
    if user is None:
        raise HTTPException(401, "Sign in first.")
    found = SignedIn(user, token)
    if request.method not in _READING and not hmac.compare_digest(
        request.headers.get(CSRF_HEADER, "").encode(), found.csrf_token.encode()
    ):
        raise HTTPException(403, "Reload the page and try again.")
    return found


Me = Annotated[SignedIn, Depends(signed_in)]


async def owned_project(project_id: UUID, me: Me, session: Session) -> Project:
    project = await session.scalar(select(Project).where(Project.id == project_id, Project.owner_id == me.user.id))
    if project is None:
        raise HTTPException(404, "This project doesn’t exist.")
    return project


async def owned_check(check_id: UUID, me: Me, session: Session) -> Check:
    check = await session.scalar(
        select(Check).join(Project).where(Check.id == check_id, Project.owner_id == me.user.id)
    )
    if check is None:
        raise HTTPException(404, "This check doesn’t exist.")
    return check


OwnProject = Annotated[Project, Depends(owned_project)]
OwnCheck = Annotated[Check, Depends(owned_check)]


async def start_login(session: AsyncSession, user: User) -> SignedIn:
    token = secrets.token_urlsafe(32)
    session.add(Login(token_hash=_hash(token), user_id=user.id, expires_at=datetime.now(UTC) + STAY_SIGNED_IN))
    return SignedIn(user, token)


async def end_login(session: AsyncSession, me: SignedIn) -> None:
    if login := await session.get(Login, _hash(me.token)):
        await session.delete(login)


def set_cookie(response: Response, settings: Settings, token: str) -> None:
    seconds = int(STAY_SIGNED_IN.total_seconds())
    response.set_cookie(cookie_name(settings), token, max_age=seconds, **_cookie_rules(settings))


def clear_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(cookie_name(settings), **_cookie_rules(settings))


def cookie_name(settings: Settings) -> str:
    # Browsers accept a __Host- cookie only over HTTPS and from this very host.
    return "__Host-login" if settings.is_https else "login"


def _cookie_rules(settings: Settings) -> dict[str, Any]:
    return {"path": "/", "secure": settings.is_https, "httponly": True, "samesite": "strict"}


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()
