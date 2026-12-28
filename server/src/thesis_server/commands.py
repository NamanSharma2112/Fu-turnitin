"""The commands of whoever runs the server: thesis-server COMMAND"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import secrets
import sys
from collections.abc import Sequence
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, select, update

from .app import create_app
from .database import Database, address
from .files import Files
from .jobs import Jobs
from .logs import set_up_logging
from .passwords import hash_password, problem_with
from .settings import Settings, get_settings
from .tables import Login, Project, Revision, User
from .work import Worker


def main(argv: Sequence[str] | None = None) -> int:
    args = _arguments(argv)
    set_up_logging()
    settings = get_settings()
    match args.command:
        case "migrate":
            migrate(settings)
        case "serve":
            uvicorn.run(create_app(settings), host=args.host, port=args.port, log_config=None, server_header=False)
        case "work":
            asyncio.run(work(settings))
        case "add-user":
            return asyncio.run(add_user(settings, args.email, _new_password(args.generate)))
        case "set-password":
            return asyncio.run(set_password(settings, args.email, _new_password(args.generate)))
        case "delete-user":
            return asyncio.run(delete_user(settings, args.email))
    return 0


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="thesis-server", description="Runs and manages the thesis checker's server.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    commands.add_parser("migrate", help="create or update the database tables")
    serve = commands.add_parser("serve", help="run the web server")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    commands.add_parser("work", help="run the background worker, which reads files and checks references")
    for name, what in (("add-user", "make an account"), ("set-password", "give an account another password")):
        account = commands.add_parser(name, help=what)
        account.add_argument("email")
        account.add_argument("--generate", action="store_true", help="make up a password and show it once")
    delete_account = commands.add_parser("delete-user", help="delete an account, with all its projects and files")
    delete_account.add_argument("email")
    return parser.parse_args(argv)


def migrate(settings: Settings) -> None:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    config.attributes["url"] = address(settings.database_url, "+psycopg")
    command.upgrade(config, "head")


async def work(settings: Settings) -> None:
    database, jobs = Database(settings.database_url), Jobs(settings.database_url)
    await jobs.open()
    try:
        await jobs.run(Worker(database, settings))
    finally:
        await jobs.close()
        await database.close()


async def add_user(settings: Settings, email: str, password: str | None) -> int:
    email = email.strip().lower()
    if "@" not in email:
        return _fail("That isn't an email address.")
    if password is None:
        return 1
    database = Database(settings.database_url)
    try:
        async with database.session() as session:
            if await session.scalar(select(User).where(User.email == email)):
                return _fail("There is already an account with this email address.")
            session.add(User(email=email, password_hash=hash_password(password)))
    finally:
        await database.close()
    print(f"{email} can now sign in.")
    return 0


async def set_password(settings: Settings, email: str, password: str | None) -> int:
    if password is None:
        return 1
    database = Database(settings.database_url)
    try:
        async with database.session() as session:
            user_id = await session.scalar(
                update(User)
                .where(User.email == email.strip().lower())
                .values(password_hash=hash_password(password))
                .returning(User.id)
            )
            if user_id is None:
                return _fail("There is no account with this email address.")
            await session.execute(delete(Login).where(Login.user_id == user_id))
    finally:
        await database.close()
    print("The password is changed, and every browser is signed out.")
    return 0


async def delete_user(settings: Settings, email: str) -> int:
    database = Database(settings.database_url)
    try:
        async with database.session() as session:
            user = await session.scalar(select(User).where(User.email == email.strip().lower()))
            if user is None:
                return _fail("There is no account with this email address.")
            files = list(await session.scalars(select(Revision.id).join(Project).where(Project.owner_id == user.id)))
            await session.delete(user)
        Files(settings.files).delete(files)
    finally:
        await database.close()
    print(f"The account is deleted, with {len(files)} uploaded files.")
    return 0


def _new_password(generate: bool) -> str | None:
    if generate:
        password = secrets.token_urlsafe(15)
        print(f"Password: {password}")
        return password
    password = getpass.getpass("Password: ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
    if problem := problem_with(password):
        _fail(problem)
        return None
    return password


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 1
