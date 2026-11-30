"""The server's log (DO2): lines as JSON (production) or for people (development), the
id of the request in every line written while it is served, and the last warnings and
errors kept for the System page.
"""

import logging
import sys
from collections import deque
from datetime import UTC, datetime
from typing import Any, Final, Literal

import structlog
from structlog.types import EventDict, Processor, WrappedLogger

from floormesh.core.model import ContractModel
from floormesh.core.types import UtcDatetime

type LogFormat = Literal["console", "json"]

RECENT_LINES: Final = 200


class LogEntry(ContractModel):
    """A warning or an error of the server's log."""

    at: UtcDatetime
    level: Literal["warning", "error", "critical"]
    event: str
    logger: str | None
    request_id: str | None
    details: str
    """The line's other fields, as `key=value`."""


RECENT: deque[LogEntry] = deque(maxlen=RECENT_LINES)
"""The last warnings and errors, oldest first."""

_KEPT: Final = frozenset({"warning", "error", "critical", "exception"})
_OWN: Final = frozenset({"event", "level", "timestamp", "logger", "request_id", "exc_info"})
_configured: tuple[LogFormat, str] | None = None


def keep_recent(_: WrappedLogger, method: str, event: EventDict) -> EventDict:
    """A processor: warnings and errors are kept for the System page too."""
    level = str(event.get("level", method)).lower()
    if level in _KEPT:
        details = ", ".join(f"{k}={v}" for k, v in event.items() if k not in _OWN)
        RECENT.append(
            LogEntry(
                at=datetime.now(UTC),
                level="error" if level == "exception" else level,  # type: ignore[arg-type]
                event=str(event.get("event", "")),
                logger=event.get("logger"),
                request_id=event.get("request_id"),
                details=details[:2000],
            )
        )
    return event


def _shared() -> list[Processor]:
    return [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        keep_recent,
        structlog.processors.StackInfoRenderer(),
    ]


def _renderer(format_: LogFormat) -> Processor:
    if format_ == "json":
        return structlog.processors.JSONRenderer()
    return structlog.dev.ConsoleRenderer()


def configure(format_: LogFormat, level: str = "info", *, stdlib: bool = False) -> None:
    """The server's own lines; with `stdlib`, those of the libraries (uvicorn's access
    log, SQLAlchemy's warnings) too, in the same format."""
    global _configured
    threshold = logging.getLevelNamesMapping().get(level.upper(), logging.INFO)
    shared = _shared()
    tail: list[Processor] = (
        [structlog.processors.format_exc_info, _renderer(format_)]
        if format_ == "json"
        else [_renderer(format_)]
    )
    if _configured != (format_, level):
        structlog.configure(
            processors=[*shared, *tail],
            wrapper_class=structlog.make_filtering_bound_logger(threshold),
            logger_factory=structlog.PrintLoggerFactory(sys.stderr),
            cache_logger_on_first_use=False,
        )
        _configured = (format_, level)
    if stdlib:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(
            structlog.stdlib.ProcessorFormatter(
                foreign_pre_chain=[structlog.stdlib.add_logger_name, *shared],
                processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, *tail],
            )
        )
        root = logging.getLogger()
        root.handlers = [handler]
        root.setLevel(threshold)
        for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
            logging.getLogger(name).handlers = []
            logging.getLogger(name).propagate = True
        # The MCP SDK's lines of every request ("Terminating session"): the server
        # writes its own of each call.
        logging.getLogger("mcp").setLevel(max(threshold, logging.WARNING))


def recent(limit: int = RECENT_LINES) -> list[LogEntry]:
    """The last warnings and errors, newest first."""
    return list(reversed(RECENT))[:limit]


def bound(**values: Any) -> Any:
    """Values in every line written in this context (a request's id)."""
    return structlog.contextvars.bound_contextvars(**values)
