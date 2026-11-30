"""The outbox of outbound connectors (ADR-0042): what an instance delivers at least once.

An instance with `delivery: at-least-once` writes each message an event produces here,
rendered as the event left it, and delivers it from here: it takes the messages due, a
few at a time and in order, for a while (another taker leaves them alone, and they come
back if it stops before telling how it went). One not delivered is tried again later
and later, and given up after `MAX_ATTEMPTS`. Each message's id is its delivery's, for
receivers to tell a repeat. Delivered and given-up messages are kept `KEPT` for the log.
"""

import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Any, Final, Literal

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.connectors.base import Outgoing
from floormesh.core.model import ContractModel
from floormesh.core.types import UtcDatetime
from floormesh.storage.tables import ConnectorOutboxRow

MAX_ATTEMPTS: Final = 12
FIRST_RETRY: Final = timedelta(seconds=5)
LONGEST_RETRY: Final = timedelta(minutes=15)
LEASE: Final = timedelta(minutes=2)
"""How long a delivery may take before it is taken again."""

KEPT: Final = timedelta(days=7)
LISTED: Final = 100

type DeliveryState = Literal["pending", "delivered", "failed"]


def retry_after(attempts: int) -> timedelta:
    """5 s, 10 s, 20 s… at most 15 minutes, as alarms' notifications."""
    wait: timedelta = FIRST_RETRY * (2 ** max(attempts - 1, 0))
    return min(wait, LONGEST_RETRY)


class ConnectorDelivery(ContractModel):
    """A message of an instance's outbox, as its log shows it."""

    id: uuid.UUID
    """The delivery's id, which the receiver gets."""

    event: str
    summary: str
    """Where it goes: a method and a URL, a topic."""

    state: DeliveryState
    created_at: UtcDatetime
    attempts: int
    next_attempt_at: UtcDatetime | None
    """When it is tried again, while pending."""

    delivered_at: UtcDatetime | None
    failed_at: UtcDatetime | None
    last_error: str | None


class ConnectorDeliveries(ContractModel):
    deliveries: tuple[ConnectorDelivery, ...]
    """The latest first."""

    pending: int
    failed: int
    """Given up, in the last 7 days."""


def summary_of(message: dict[str, Any]) -> str:
    if "url" in message:
        return f"{message.get('method', 'POST')} {message['url']}"
    if "topic" in message:
        return f"topic {message['topic']}"
    return ""


class ConnectorOutbox:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        workspace_id: str = "default",
        clock: Callable[[], datetime],
    ) -> None:
        self._sessions = sessions
        self.workspace_id = workspace_id
        self._clock = clock

    async def put(self, connector: str, messages: Sequence[tuple[str, dict[str, Any]]]) -> None:
        """Messages to deliver, each with its event's type, in order."""
        if not messages:
            return
        now = self._clock()
        async with self._sessions.begin() as session:
            session.add_all(
                ConnectorOutboxRow(
                    workspace_id=self.workspace_id,
                    connector_id=connector,
                    event_type=event_type,
                    message=message,
                    created_at=now,
                    next_attempt_at=now,
                )
                for event_type, message in messages
            )

    async def claim(self, connector: str, *, limit: int = 20) -> list[Outgoing]:
        """The messages due, oldest first, taken for `LEASE`."""
        now = self._clock()
        async with self._sessions.begin() as session:
            due = (
                select(ConnectorOutboxRow.id)
                .where(
                    ConnectorOutboxRow.workspace_id == self.workspace_id,
                    ConnectorOutboxRow.connector_id == connector,
                    ConnectorOutboxRow.delivered_at.is_(None),
                    ConnectorOutboxRow.failed_at.is_(None),
                    ConnectorOutboxRow.next_attempt_at <= now,
                )
                .order_by(ConnectorOutboxRow.created_at, ConnectorOutboxRow.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
            rows = (
                await session.execute(
                    update(ConnectorOutboxRow)
                    .where(ConnectorOutboxRow.id.in_(due.scalar_subquery()))
                    .values(next_attempt_at=now + LEASE, attempts=ConnectorOutboxRow.attempts + 1)
                    .returning(ConnectorOutboxRow)
                )
            ).scalars()
            taken = [Outgoing(r.id, r.event_type, r.message, r.attempts) for r in rows]
        return sorted(taken, key=lambda m: m.id)  # uuidv7: in the order they were written

    async def delivered(self, outgoing: Outgoing) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                update(ConnectorOutboxRow)
                .where(ConnectorOutboxRow.id == outgoing.id)
                .values(delivered_at=self._clock(), last_error=None)
            )

    async def failed(self, outgoing: Outgoing, error: str) -> datetime | None:
        """Not delivered: when it is tried again, or `None` when it is given up."""
        now = self._clock()
        last = outgoing.attempts >= MAX_ATTEMPTS
        retry_at = None if last else now + retry_after(outgoing.attempts)
        values: dict[str, Any] = {"last_error": error[:2000]}
        if retry_at is None:
            values["failed_at"] = now
        else:
            values["next_attempt_at"] = retry_at
        async with self._sessions.begin() as session:
            await session.execute(
                update(ConnectorOutboxRow)
                .where(ConnectorOutboxRow.id == outgoing.id)
                .values(**values)
            )
        return retry_at

    async def next_due(self, connector: str) -> datetime | None:
        """When the next pending message is due."""
        async with self._sessions() as session:
            found: datetime | None = await session.scalar(
                select(func.min(ConnectorOutboxRow.next_attempt_at)).where(
                    ConnectorOutboxRow.workspace_id == self.workspace_id,
                    ConnectorOutboxRow.connector_id == connector,
                    ConnectorOutboxRow.delivered_at.is_(None),
                    ConnectorOutboxRow.failed_at.is_(None),
                )
            )
        return found

    async def recent(self, connector: str, limit: int = LISTED) -> ConnectorDeliveries:
        """An instance's latest deliveries, and how many are pending or given up."""
        mine = (
            ConnectorOutboxRow.workspace_id == self.workspace_id,
            ConnectorOutboxRow.connector_id == connector,
        )
        pending = (
            ConnectorOutboxRow.delivered_at.is_(None),
            ConnectorOutboxRow.failed_at.is_(None),
        )
        async with self._sessions() as session:
            rows = list(
                await session.scalars(
                    select(ConnectorOutboxRow)
                    .where(*mine)
                    .order_by(ConnectorOutboxRow.created_at.desc(), ConnectorOutboxRow.id.desc())
                    .limit(limit)
                )
            )
            waiting = await session.scalar(select(func.count()).where(*mine, *pending))
            given_up = await session.scalar(
                select(func.count()).where(*mine, ConnectorOutboxRow.failed_at.is_not(None))
            )
        return ConnectorDeliveries(
            deliveries=tuple(_delivery(row) for row in rows),
            pending=int(waiting or 0),
            failed=int(given_up or 0),
        )

    async def prune(self) -> int:
        """Forget what was delivered or given up more than `KEPT` ago."""
        before = self._clock() - KEPT
        async with self._sessions.begin() as session:
            result = await session.execute(
                delete(ConnectorOutboxRow).where(
                    ConnectorOutboxRow.workspace_id == self.workspace_id,
                    or_(
                        ConnectorOutboxRow.delivered_at < before,
                        ConnectorOutboxRow.failed_at < before,
                    ),
                )
            )
        return int(getattr(result, "rowcount", 0) or 0)


def _delivery(row: ConnectorOutboxRow) -> ConnectorDelivery:
    state: DeliveryState = (
        "delivered"
        if row.delivered_at is not None
        else "failed"
        if row.failed_at is not None
        else "pending"
    )
    return ConnectorDelivery(
        id=row.id,
        event=row.event_type,
        summary=summary_of(row.message),
        state=state,
        created_at=row.created_at,
        attempts=row.attempts,
        next_attempt_at=row.next_attempt_at if state == "pending" else None,
        delivered_at=row.delivered_at,
        failed_at=row.failed_at,
        last_error=row.last_error,
    )
