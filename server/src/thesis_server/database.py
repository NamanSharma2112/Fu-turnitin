"""Connections to Postgres."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from pydantic import PostgresDsn
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine


def address(url: PostgresDsn, driver: str = "") -> str:
    """The address for SQLAlchemy ("+psycopg") or for psycopg itself."""
    return str(url).replace(f"{url.scheme}://", f"postgresql{driver}://", 1)


class Database:
    def __init__(self, url: PostgresDsn) -> None:
        # Without hide_parameters, a failed query would write parts of a thesis into the server's log.
        self.engine: AsyncEngine = create_async_engine(
            address(url, "+psycopg"), hide_parameters=True, pool_pre_ping=True
        )
        self._sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Everything done inside is saved together at the end, or not at all if something goes wrong."""
        async with self._sessions() as session:
            yield session
            await session.commit()

    async def close(self) -> None:
        await self.engine.dispose()


async def psycopg_connection(session: AsyncSession) -> Any:
    """The connection underneath, so that another library can take part in the same transaction."""
    connection = await session.connection()
    return (await connection.get_raw_connection()).driver_connection
