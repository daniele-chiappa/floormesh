"""Append entries to the audit log (who changed what, when)."""

import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.types import utc_now
from floormesh.storage.tables import AuditEntry

DEFAULT_WORKSPACE = "default"

_THROUGH: Final[ContextVar[Mapping[str, str] | None]] = ContextVar("audit_through", default=None)


def channel() -> Mapping[str, str]:
    """How the changes made now come (`through`): `{"via": "mcp", "tool": ...}`, or nothing."""
    return _THROUGH.get() or {}


@contextmanager
def through(**details: str) -> Iterator[None]:
    """The changes made inside are recorded with these details too: how they came, such
    as `via="mcp"` and the tool, for an agent's calls (ADR-0060)."""
    reset = _THROUGH.set({**(_THROUGH.get() or {}), **details})
    try:
        yield
    finally:
        _THROUGH.reset(reset)


def record(
    session: AsyncSession,
    *,
    workspace_id: str,
    actor_id: uuid.UUID | None,
    action: str,
    resource_type: str | None = None,
    resource_id: str | uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Add an audit entry to the session's transaction.

    Call it inside the transaction of the change itself, so that the change and
    its trace are committed (or rolled back) together.
    """
    session.add(
        AuditEntry(
            workspace_id=workspace_id,
            actor_id=actor_id,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id is not None else None,
            details={**(details or {}), **(_THROUGH.get() or {})},
        )
    )


class ReplayAudit:
    """Who looked at people's past as they are (ADR-0023): replays, events, heatmaps and
    analyses of views showing people in `full`, as `view.replay` entries.

    One entry per viewer and view every `every` at most (a replay asks a chunk a minute);
    it holds what was asked and the range since the entry before.
    """

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        workspace_id: str = DEFAULT_WORKSPACE,
        every: timedelta = timedelta(minutes=10),
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._sessions = sessions
        self._workspace_id = workspace_id
        self._every = every
        self._clock = clock
        self._last: dict[tuple[str, uuid.UUID], datetime] = {}

    async def record(
        self,
        *,
        view_id: uuid.UUID,
        actor_id: uuid.UUID | None,
        link_id: uuid.UUID | None,
        what: str,
        since: datetime,
        until: datetime,
    ) -> bool:
        """Write an entry unless one was written for this viewer and view lately."""
        now = self._clock()
        who = f"user:{actor_id}" if actor_id is not None else f"share:{link_id}"
        last = self._last.get((who, view_id))
        if last is not None and now - last < self._every:
            return False
        self._last[(who, view_id)] = now
        details: dict[str, Any] = {
            "what": what,
            "since": since.isoformat(),
            "until": until.isoformat(),
            "persons": "full",
        }
        if link_id is not None:
            details["share_link"] = str(link_id)
        async with self._sessions.begin() as session:
            record(
                session,
                workspace_id=self._workspace_id,
                actor_id=actor_id,
                action="view.replay",
                resource_type="view",
                resource_id=view_id,
                details=details,
            )
        return True
