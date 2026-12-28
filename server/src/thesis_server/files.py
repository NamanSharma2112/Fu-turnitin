"""Uploaded files on disk. Their names are chosen here, never by whoever uploads them."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import AsyncIterable, Iterable
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

_HOUR = 3600


class TooLarge(Exception):
    pass


@dataclass(frozen=True)
class Stored:
    path: Path
    size: int
    sha256: str


class Files:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def path(self, revision_id: UUID, suffix: str) -> Path:
        return self._folder / f"{revision_id}{suffix}"

    async def receive(self, content: AsyncIterable[bytes], limit: int) -> Stored:
        """Saves an upload under a temporary name, and stops as soon as it's larger than allowed."""
        self._folder.mkdir(parents=True, exist_ok=True)
        path = self._folder / f"{uuid4()}.part"
        size, digest = 0, hashlib.sha256()
        try:
            with path.open("wb") as file:
                async for chunk in content:
                    size += len(chunk)
                    if size > limit:
                        raise TooLarge
                    digest.update(chunk)
                    await asyncio.to_thread(file.write, chunk)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return Stored(path, size, digest.hexdigest())

    def delete(self, revision_ids: Iterable[UUID]) -> None:
        for id in revision_ids:
            for path in self._folder.glob(f"{id}.*"):
                path.unlink(missing_ok=True)

    def delete_all_except(self, revision_ids: set[UUID]) -> int:
        """Removes leftovers, such as an upload that was cut off. Recent files may still be on their way in."""
        known, old, count = {str(id) for id in revision_ids}, time.time() - _HOUR, 0
        for path in self._folder.glob("*"):
            if path.stem not in known and path.stat().st_mtime < old:
                path.unlink(missing_ok=True)
                count += 1
        return count
