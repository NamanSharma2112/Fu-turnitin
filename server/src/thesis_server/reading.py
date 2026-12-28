"""Reads an uploaded file in a separate process, because it could be made to do harm.

That process has a limit on memory and time, can't write files, and is given no passwords or settings.
"""

from __future__ import annotations

import asyncio
import json
import logging
import resource
import sys
from pathlib import Path
from typing import Any

from thesis_checker import UnreadableFile, read

log = logging.getLogger(__name__)
MEMORY = 1024**3
SECONDS = 60
_FOR_THE_AUTHOR = 3  # the exit code when the output is a message for the author


async def read_safely(path: Path, memory: int = MEMORY, seconds: int = SECONDS) -> dict[str, Any]:
    """The engine's Document as JSON, or UnreadableFile with a reason the author can act on."""
    process = await asyncio.create_subprocess_exec(
        *(sys.executable, "-I", "-m", __name__, str(path), str(memory), str(seconds)),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={},
    )
    try:
        async with asyncio.timeout(seconds + 30):  # the limit below only counts time spent working
            output, _ = await process.communicate()
    except TimeoutError:
        raise UnreadableFile("This file takes too long to read.") from None
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode == _FOR_THE_AUTHOR:
        raise UnreadableFile(output.decode())
    if process.returncode != 0:
        log.error("Reading a file ended with code %s", process.returncode)
        raise UnreadableFile("This file is damaged, or too large to read. Try saving it again under another name.")
    document: dict[str, Any] = json.loads(output)
    return document


def _main(path: Path, memory: int, seconds: int) -> int:
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        document = read(path.read_bytes(), path.suffix)
    except UnreadableFile as problem:
        sys.stdout.buffer.write(str(problem).encode())
        return _FOR_THE_AUTHOR
    sys.stdout.buffer.write(document.model_dump_json().encode())
    return 0


if __name__ == "__main__":
    sys.exit(_main(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])))
