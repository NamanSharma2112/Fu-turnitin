"""Hashing passwords with Argon2id."""

from __future__ import annotations

import asyncio
import secrets
from concurrent.futures import ThreadPoolExecutor

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

SHORTEST, LONGEST = 12, 200
_hasher = PasswordHasher()  # Argon2id with 64 MB of memory
_threads = ThreadPoolExecutor(4)  # each needs that memory, so many logins at once mustn't use it all up
_NOBODY = _hasher.hash(secrets.token_hex())


def problem_with(password: str) -> str | None:
    if len(password) < SHORTEST:
        return f"Use at least {SHORTEST} characters."
    if len(password) > LONGEST:
        return f"Use at most {LONGEST} characters."
    if len(set(password)) < 5:
        return "That password is too easy to guess."
    return None


def hash_password(password: str) -> str:
    return _hasher.hash(password)


async def is_correct(password: str, password_hash: str | None) -> bool:
    """Takes equally long when there is no such account, so that nobody can find out who has one."""
    run = asyncio.get_running_loop().run_in_executor
    return await run(_threads, _verify, password, password_hash or _NOBODY) and password_hash is not None


def _verify(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False
