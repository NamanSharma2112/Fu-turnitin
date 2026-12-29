"""Signing in and out. Accounts are made on the server with `thesis-server add-user`, so there is no sign-up here."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import ColumnElement, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..passwords import hash_password, is_correct, problem_with
from ..tables import FailedLogin, Login, User
from .access import Me, Services, Session, Shared, SignedIn, clear_cookie, end_login, set_cookie, start_login
from .shapes import Credentials, MeOut, NewPassword

router = APIRouter(prefix="/api/auth", tags=["auth"])
_WINDOW = timedelta(minutes=15)
_MOST_FOR_ONE_ACCOUNT = 5  # from one address
_MOST_FROM_ONE_ADDRESS = 30
_MOST_FOR_ONE_ACCOUNT_ANYWHERE = 100


@router.post("/login")
async def login(credentials: Credentials, request: Request, response: Response, shared: Shared) -> MeOut:
    address = request.client.host if request.client else ""
    async with shared.database.session() as session:
        attempt = FailedLogin(email=credentials.email, address=address)
        await _refuse_if_too_many(session, attempt)
        # Written down before the password is checked, so that many attempts at the same moment all count.
        session.add(attempt)
    async with shared.database.session() as session:
        user = await session.scalar(select(User).where(User.email == credentials.email))
    if not await is_correct(credentials.password, user.password_hash if user else None) or user is None:
        raise HTTPException(401, "The email address or password isn’t right.")
    async with shared.database.session() as session:
        await session.execute(
            delete(FailedLogin).where(FailedLogin.email == credentials.email, FailedLogin.address == address)
        )
        me = await start_login(session, user)
    set_cookie(response, shared.settings, me.token)
    return _about(me, shared)


@router.get("/me")
async def who_am_i(me: Me, shared: Shared) -> MeOut:
    return _about(me, shared)


@router.post("/logout", status_code=204)
async def logout(me: Me, session: Session, response: Response, shared: Shared) -> None:
    await end_login(session, me)
    clear_cookie(response, shared.settings)


@router.post("/password")
async def change_password(
    passwords: NewPassword, me: Me, request: Request, session: Session, response: Response, shared: Shared
) -> MeOut:
    """Signs out every other browser as well."""
    attempt = FailedLogin(email=me.user.email, address=request.client.host if request.client else "")
    await _refuse_if_too_many(session, attempt)
    if not await is_correct(passwords.current, me.user.password_hash):
        session.add(attempt)
        await session.commit()
        raise HTTPException(400, "Your current password isn’t right.")
    if problem := problem_with(passwords.new):
        raise HTTPException(400, problem)
    me.user.password_hash = hash_password(passwords.new)
    await session.execute(delete(Login).where(Login.user_id == me.user.id))
    fresh = await start_login(session, me.user)
    set_cookie(response, shared.settings, fresh.token)
    return _about(fresh, shared)


def _about(me: SignedIn, shared: Services) -> MeOut:
    return MeOut(email=me.user.email, csrf_token=me.csrf_token, largest_upload=shared.settings.largest_upload)


async def _refuse_if_too_many(session: AsyncSession, attempt: FailedLogin) -> None:
    async def count(*which: ColumnElement[bool]) -> int:
        recent = FailedLogin.at > datetime.now(UTC) - _WINDOW
        return await session.scalar(select(func.count()).select_from(FailedLogin).where(recent, *which)) or 0

    same_account, same_address = FailedLogin.email == attempt.email, FailedLogin.address == attempt.address
    if (
        await count(same_account, same_address) >= _MOST_FOR_ONE_ACCOUNT
        or await count(same_address) >= _MOST_FROM_ONE_ADDRESS
        or await count(same_account) >= _MOST_FOR_ONE_ACCOUNT_ANYWHERE
    ):
        minutes = int(_WINDOW.total_seconds() // 60)
        raise HTTPException(
            429, f"Too many attempts. Try again in {minutes} minutes.", {"Retry-After": str(minutes * 60)}
        )
