"""Logging that never quotes a thesis."""

from __future__ import annotations

import logging
import traceback
from types import TracebackType

type ExcInfo = tuple[type[BaseException], BaseException, TracebackType | None] | tuple[None, None, None]


class WithoutMessages(logging.Formatter):
    """Shows what kind of error happened and where, but not its message, which can hold text from a document."""

    def format(self, record: logging.LogRecord) -> str:
        # Another handler may have written its own version of the error on the record. That one isn't used.
        others, record.exc_text = record.exc_text, None
        try:
            return super().format(record)
        finally:
            record.exc_text = others

    def formatException(self, ei: ExcInfo) -> str:
        lines: list[str] = []
        error = ei[1]
        while error is not None:
            lines.append(f"{type(error).__module__}.{type(error).__qualname__}")
            lines += [f"  {f.filename}:{f.lineno} in {f.name}" for f in traceback.extract_tb(error.__traceback__)]
            error = error.__cause__ or error.__context__
        return "\n".join(lines)


def set_up_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(WithoutMessages("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    # httpx logs every address it calls, and those contain titles from the reference list.
    for name in ("httpx", "httpcore", "procrastinate", "sqlalchemy", "alembic"):
        logging.getLogger(name).setLevel(logging.WARNING)
