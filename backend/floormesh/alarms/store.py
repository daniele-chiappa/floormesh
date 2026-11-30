"""Alarm rules, occurrences and their journal in the database (ADR-0027).

Rules are kept as written, with a revision for optimistic locking.
Occurrences are raised, changed and closed through `raise_occurrence` and
`change`, each change written to the journal in the same transaction: what
happened, who did it, why.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from pydantic import JsonValue
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.alarms.models import (
    AlarmNotification,
    AlarmOccurrence,
    AlarmRuleInfo,
    AlarmRuleSpec,
    JournalAction,
    JournalEntry,
    Subject,
)
from floormesh.auth.directory import normalize_username
from floormesh.storage.tables import (
    AlarmJournalRow,
    AlarmOccurrenceRow,
    AlarmOutboxRow,
    AlarmRule,
    User,
)
from floormesh.views.errors import ConflictError, NotFoundError, StaleRevisionError


def _rule_info(row: AlarmRule) -> AlarmRuleInfo:
    spec = AlarmRuleSpec.model_validate(row.definition)
    return AlarmRuleInfo(
        id=row.id,
        title=row.title,
        priority=spec.priority,
        scope=spec.scope,
        enabled=row.enabled,
        revision=row.revision,
        spec=spec,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@dataclass(frozen=True, slots=True)
class Notification:
    """A notification taken from the outbox to deliver."""

    id: uuid.UUID
    occurrence_id: uuid.UUID
    channel: str
    payload: dict[str, Any]
    attempts: int
    """This one included."""


class AlarmStore:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], *, workspace_id: str = "default"
    ) -> None:
        self._sessions = sessions
        self.sessions = sessions
        """For what goes with the store's changes (the audit log)."""

        self.workspace_id = workspace_id

    # --- rules ---------------------------------------------------------------------------

    async def rules(self) -> list[AlarmRuleInfo]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(AlarmRule)
                .where(AlarmRule.workspace_id == self.workspace_id)
                .order_by(AlarmRule.id)
            )
            return [_rule_info(row) for row in rows]

    async def rule(self, rule_id: str) -> AlarmRuleInfo:
        async with self._sessions() as session:
            row = await session.get(AlarmRule, (self.workspace_id, rule_id))
            if row is None:
                raise NotFoundError(f"unknown alarm rule {rule_id!r}")
            return _rule_info(row)

    async def create_rule(self, spec: AlarmRuleSpec, actor: uuid.UUID | None) -> AlarmRuleInfo:
        row = AlarmRule(
            workspace_id=self.workspace_id,
            id=spec.id,
            title=spec.title,
            definition=spec.model_dump(mode="json"),
            enabled=spec.enabled,
            created_by=actor,
            updated_by=actor,
        )
        try:
            async with self._sessions.begin() as session:
                session.add(row)
        except IntegrityError:
            raise ConflictError(f"an alarm rule {spec.id!r} already exists") from None
        return await self.rule(spec.id)

    async def update_rule(
        self,
        rule_id: str,
        spec: AlarmRuleSpec,
        actor: uuid.UUID | None,
        *,
        revision: int | None = None,
    ) -> AlarmRuleInfo:
        if spec.id != rule_id:
            raise ConflictError(f"the definition's id {spec.id!r} is not the rule's {rule_id!r}")
        async with self._sessions.begin() as session:
            row = await session.get(AlarmRule, (self.workspace_id, rule_id), with_for_update=True)
            if row is None:
                raise NotFoundError(f"unknown alarm rule {rule_id!r}")
            if revision is not None and revision != row.revision:
                raise StaleRevisionError(
                    f"the rule changed (revision {row.revision}, not {revision}): reload it"
                )
            row.title = spec.title
            row.definition = spec.model_dump(mode="json")
            row.enabled = spec.enabled
            row.revision += 1
            row.updated_by = actor
        return await self.rule(rule_id)

    async def delete_rule(self, rule_id: str) -> None:
        async with self._sessions.begin() as session:
            row = await session.get(AlarmRule, (self.workspace_id, rule_id))
            if row is None:
                raise NotFoundError(f"unknown alarm rule {rule_id!r}")
            await session.delete(row)

    # --- occurrences ---------------------------------------------------------------------

    async def open_occurrences(self) -> list[AlarmOccurrence]:
        """Every occurrence not closed yet, oldest first."""
        return await self._occurrences(AlarmOccurrenceRow.closed_at.is_(None))

    async def occurrences_between(
        self, since: datetime, until: datetime, *, limit: int = 1000
    ) -> list[AlarmOccurrence]:
        """Occurrences raised in `[since, until]`, or open then."""
        return await self._occurrences(
            AlarmOccurrenceRow.raised_at <= until,
            (AlarmOccurrenceRow.closed_at.is_(None)) | (AlarmOccurrenceRow.closed_at >= since),
            limit=limit,
        )

    async def occurrence(self, occurrence_id: uuid.UUID) -> AlarmOccurrence:
        found = await self._occurrences(AlarmOccurrenceRow.id == occurrence_id)
        if not found:
            raise NotFoundError(f"unknown alarm {occurrence_id}")
        return found[0]

    async def _occurrences(self, *where: Any, limit: int | None = None) -> list[AlarmOccurrence]:
        async with self._sessions() as session:
            query = (
                select(AlarmOccurrenceRow)
                .where(AlarmOccurrenceRow.workspace_id == self.workspace_id, *where)
                .order_by(AlarmOccurrenceRow.raised_at)
            )
            if limit is not None:
                query = query.limit(limit)
            rows = list(await session.scalars(query))
            names = await self._names(
                session, {u for r in rows for u in (r.acknowledged_by, r.assigned_to) if u}
            )
            return [self._occurrence(row, names) for row in rows]

    @staticmethod
    async def _names(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
        if not ids:
            return {}
        users = await session.execute(
            select(User.id, User.display_name, User.username).where(User.id.in_(ids))
        )
        return {user_id: display or username for user_id, display, username in users}

    @staticmethod
    def _occurrence(row: AlarmOccurrenceRow, names: dict[uuid.UUID, str]) -> AlarmOccurrence:
        return AlarmOccurrence(
            id=row.id,
            rule=row.rule_id,
            title=row.title,
            priority=row.priority,  # type: ignore[arg-type]
            subject=row.subject,
            subject_type=row.subject_type,  # type: ignore[arg-type]
            active=row.active,
            acknowledged=row.acknowledged,
            raised_at=row.raised_at,
            acknowledged_at=row.acknowledged_at,
            acknowledged_by=names.get(row.acknowledged_by) if row.acknowledged_by else None,
            note=row.note,
            returned_at=row.returned_at,
            closed_at=row.closed_at,
            shelved_until=row.shelved_until,
            silenced_at=row.silenced_at,
            assigned_to=names.get(row.assigned_to) if row.assigned_to else None,
            escalation=row.escalation,
            escalated_at=row.escalated_at,
            message=row.message,
            data=row.data,
        )

    async def raise_occurrence(
        self,
        rule: AlarmRuleSpec,
        subject: str,
        subject_type: Subject,
        at: datetime,
        *,
        message: str | None = None,
        data: dict[str, JsonValue] | None = None,
    ) -> AlarmOccurrence:
        """A new occurrence (`ConflictError` if the rule has one open for the subject)."""
        row = AlarmOccurrenceRow(
            workspace_id=self.workspace_id,
            rule_id=rule.id,
            title=rule.title,
            priority=rule.priority,
            subject=subject,
            subject_type=subject_type,
            raised_at=at,
            message=message,
            data=data or {},
        )
        try:
            async with self._sessions.begin() as session:
                session.add(row)
                await session.flush()
                session.add(
                    AlarmJournalRow(
                        occurrence_id=row.id, ts=at, action="raised", data={"message": message}
                    )
                )
        except IntegrityError:
            raise ConflictError(f"{rule.id!r} is already open for {subject!r}") from None
        return await self.occurrence(row.id)

    async def change(
        self,
        occurrence_id: uuid.UUID,
        action: JournalAction,
        at: datetime,
        *,
        actor: uuid.UUID | None = None,
        note: str | None = None,
        data: dict[str, Any] | None = None,
        notify: Sequence[tuple[str, dict[str, Any]]] = (),
        **changes: Any,
    ) -> AlarmOccurrence:
        """Change an occurrence (its columns, by name) and journal why; an acknowledgement's
        note is the occurrence's too. `notify` puts notifications in the outbox, (channel,
        payload) each, in the same transaction: they go out at least once."""
        async with self._sessions.begin() as session:
            row = await session.get(AlarmOccurrenceRow, occurrence_id, with_for_update=True)
            if row is None or row.workspace_id != self.workspace_id:
                raise NotFoundError(f"unknown alarm {occurrence_id}")
            for name, value in changes.items():
                setattr(row, name, value)
            if action == "acknowledged":
                row.note = note
            for channel, payload in notify:
                session.add(
                    AlarmOutboxRow(
                        occurrence_id=occurrence_id,
                        channel=channel,
                        payload=payload,
                        created_at=at,
                        next_attempt_at=at,
                    )
                )
            session.add(
                AlarmJournalRow(
                    occurrence_id=occurrence_id,
                    ts=at,
                    action=action,
                    actor_id=actor,
                    note=note,
                    data=data or {},
                )
            )
        return await self.occurrence(occurrence_id)

    async def user_named(self, username: str) -> tuple[uuid.UUID, str] | None:
        """A user to assign alarms to: their id and name, by username."""
        async with self._sessions() as session:
            found = (
                await session.execute(
                    select(User.id, User.display_name, User.username).where(
                        User.username == normalize_username(username), User.is_active
                    )
                )
            ).first()
        if found is None:
            return None
        user_id, display, name = found
        return user_id, display or name

    async def journal(self, occurrence_id: uuid.UUID) -> list[JournalEntry]:
        async with self._sessions() as session:
            rows: Sequence[AlarmJournalRow] = (
                await session.scalars(
                    select(AlarmJournalRow)
                    .where(AlarmJournalRow.occurrence_id == occurrence_id)
                    .order_by(AlarmJournalRow.ts, AlarmJournalRow.id)
                )
            ).all()
            names = await self._names(session, {r.actor_id for r in rows if r.actor_id})
            return [
                JournalEntry(
                    ts=row.ts,
                    action=row.action,  # type: ignore[arg-type]
                    actor=names.get(row.actor_id) if row.actor_id else None,
                    note=row.note,
                    data=row.data,
                )
                for row in rows
            ]

    # --- the outbox ----------------------------------------------------------------------

    async def claim_notifications(
        self, now: datetime, *, lease: timedelta, limit: int = 20
    ) -> list[Notification]:
        """Notifications due, taken for `lease` (another instance leaves them alone, and
        they come back if this one stops before telling how it went)."""
        async with self._sessions.begin() as session:
            due = (
                select(AlarmOutboxRow.id)
                .join(AlarmOccurrenceRow, AlarmOccurrenceRow.id == AlarmOutboxRow.occurrence_id)
                .where(
                    AlarmOccurrenceRow.workspace_id == self.workspace_id,
                    AlarmOutboxRow.delivered_at.is_(None),
                    AlarmOutboxRow.failed_at.is_(None),
                    AlarmOutboxRow.next_attempt_at <= now,
                )
                .order_by(AlarmOutboxRow.next_attempt_at)
                .limit(limit)
                .with_for_update(of=AlarmOutboxRow, skip_locked=True)
            )
            rows = (
                await session.execute(
                    update(AlarmOutboxRow)
                    .where(AlarmOutboxRow.id.in_(due.scalar_subquery()))
                    .values(next_attempt_at=now + lease, attempts=AlarmOutboxRow.attempts + 1)
                    .returning(AlarmOutboxRow)
                )
            ).scalars()
            return sorted(
                (
                    Notification(r.id, r.occurrence_id, r.channel, r.payload, r.attempts)
                    for r in rows
                ),
                key=lambda n: n.id,
            )

    async def notified(
        self,
        notification: Notification,
        at: datetime,
        *,
        error: str | None = None,
        retry_at: datetime | None = None,
    ) -> None:
        """How a delivery went: delivered (no `error`), to retry at `retry_at`, or given up
        (journaled, like a delivery)."""
        async with self._sessions.begin() as session:
            row = await session.get(AlarmOutboxRow, notification.id, with_for_update=True)
            if row is None:
                return
            row.last_error = error
            if error is not None and retry_at is not None:
                row.next_attempt_at = retry_at
                return
            level = notification.payload.get("level")
            data = {"channel": notification.channel, "level": level, "attempts": row.attempts}
            if error is None:
                row.delivered_at = at
                note = None
            else:
                row.failed_at = at
                note = f"not delivered: {error}"
            session.add(
                AlarmJournalRow(
                    occurrence_id=notification.occurrence_id,
                    ts=at,
                    action="notified",
                    note=note,
                    data={**data, "delivered": error is None},
                )
            )

    async def undelivered(self) -> int:
        """Notifications neither delivered nor given up yet."""
        async with self._sessions() as session:
            count = await session.scalar(
                select(func.count())
                .select_from(AlarmOutboxRow)
                .join(AlarmOccurrenceRow, AlarmOccurrenceRow.id == AlarmOutboxRow.occurrence_id)
                .where(
                    AlarmOccurrenceRow.workspace_id == self.workspace_id,
                    AlarmOutboxRow.delivered_at.is_(None),
                    AlarmOutboxRow.failed_at.is_(None),
                )
            )
        return int(count or 0)

    async def outbox(self, occurrence_id: uuid.UUID) -> list[AlarmNotification]:
        """An occurrence's notifications, oldest first."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(AlarmOutboxRow)
                .where(AlarmOutboxRow.occurrence_id == occurrence_id)
                .order_by(AlarmOutboxRow.created_at, AlarmOutboxRow.id)
            )
            return [
                AlarmNotification(
                    channel=r.channel,
                    level=level if isinstance(level := r.payload.get("level"), int) else None,
                    attempts=r.attempts,
                    delivered_at=r.delivered_at,
                    failed_at=r.failed_at,
                    last_error=r.last_error,
                )
                for r in rows
            ]
