"""The stops of entities that produce, one by one (ADR-0055): when each began and ended,
and why, as their source said it or as someone gave it afterwards.

The OEE engine notes them as their entities' states change (`StopsLog`): a stop begins
when the entity enters `stopped`, and ends when it leaves it; its reason is the one its
source says, the latest. The notes are written by the totals' loop (`StopsSink`), with
ids made here, so that nothing waits for the database. Someone who may operate the view
gives a stop its reason afterwards (`OeeService`): the stop's time moves, hour by hour,
from the reason it had to the one given.
"""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Final, Literal, Protocol

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.storage.tables import OeeStopRow

BATCH: Final = 2_000
"""Stops a statement, when many are kept at once."""

type Given = Literal["source"] | str
"""Who said the reason: its `source`, or `user:<username>` afterwards."""


@dataclass(frozen=True, slots=True)
class StopNote:
    """What happened to a stop: it began, its reason was said, or it ended."""

    what: Literal["began", "reason", "ended"]
    stop: uuid.UUID
    entity_id: str
    at: datetime
    reason: str | None = None
    given_by: str | None = None


@dataclass(frozen=True, slots=True)
class Stop:
    id: uuid.UUID
    entity_id: str
    started_at: datetime
    ended_at: datetime | None
    reason: str | None
    given_by: str | None
    given_at: datetime | None


class StopsSink(Protocol):
    async def apply(self, notes: Sequence[StopNote]) -> None:
        """Write the notes, in their order."""
        ...

    async def close_open(self, at: datetime) -> int:
        """End at `at` the stops that have not ended: those of a server that stopped without
        saying so. How many."""
        ...

    async def counts(
        self, start: datetime, end: datetime, entity_ids: Collection[str]
    ) -> dict[tuple[str, str | None], int]:
        """How many stops of these entities began in `[start, end)`, by entity and reason."""
        ...

    async def add(self, stops: Sequence[Stop]) -> None:
        """Keep stops as they are (a demo's past); those already kept stay."""
        ...

    async def prune(self, before: datetime) -> int:
        """Forget the stops that ended before `before` (the hourly totals' retention): how
        many."""
        ...

    async def of(self, entity_id: str, since: datetime, limit: int) -> list[Stop]:
        """An entity's stops that ended since `since` (or have not ended), the latest
        first."""
        ...

    async def get(self, stop: uuid.UUID) -> Stop | None: ...

    async def between(
        self, start: datetime, end: datetime, entity_ids: Collection[str]
    ) -> list[Stop]:
        """The stops of these entities that began in `[start, end)`."""
        ...


class InMemoryStops:
    """Stops in memory: for tests, and a server without a database."""

    def __init__(self) -> None:
        self.stops: dict[uuid.UUID, Stop] = {}

    async def apply(self, notes: Sequence[StopNote]) -> None:
        for note in notes:
            if note.what == "began":
                self.stops[note.stop] = Stop(
                    note.stop, note.entity_id, note.at, None, note.reason,
                    "source" if note.reason else None, note.at if note.reason else None,
                )  # fmt: skip
                continue
            stop = self.stops.get(note.stop)
            if stop is None:
                continue
            if note.what == "ended":
                self.stops[note.stop] = replace(stop, ended_at=note.at)
            else:
                self.stops[note.stop] = replace(
                    stop, reason=note.reason, given_by=note.given_by, given_at=note.at
                )

    async def counts(
        self, start: datetime, end: datetime, entity_ids: Collection[str]
    ) -> dict[tuple[str, str | None], int]:
        found: dict[tuple[str, str | None], int] = {}
        for stop in await self.between(start, end, entity_ids):
            key = (stop.entity_id, stop.reason)
            found[key] = found.get(key, 0) + 1
        return found

    async def add(self, stops: Sequence[Stop]) -> None:
        for stop in stops:
            self.stops.setdefault(stop.id, stop)

    async def prune(self, before: datetime) -> int:
        old = [k for k, s in self.stops.items() if s.ended_at is not None and s.ended_at < before]
        for key in old:
            del self.stops[key]
        return len(old)

    async def close_open(self, at: datetime) -> int:
        open_ = [k for k, s in self.stops.items() if s.ended_at is None]
        for key in open_:
            self.stops[key] = replace(self.stops[key], ended_at=at)
        return len(open_)

    async def of(self, entity_id: str, since: datetime, limit: int) -> list[Stop]:
        found = [
            s
            for s in self.stops.values()
            if s.entity_id == entity_id and (s.ended_at is None or s.ended_at >= since)
        ]
        return sorted(found, key=lambda s: s.started_at, reverse=True)[:limit]

    async def get(self, stop: uuid.UUID) -> Stop | None:
        return self.stops.get(stop)

    async def between(
        self, start: datetime, end: datetime, entity_ids: Collection[str]
    ) -> list[Stop]:
        wanted = set(entity_ids)
        return sorted(
            (
                s
                for s in self.stops.values()
                if s.entity_id in wanted and start <= s.started_at < end
            ),
            key=lambda s: s.started_at,
        )


class PostgresStops:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def apply(self, notes: Sequence[StopNote]) -> None:
        if not notes:
            return
        async with self._sessions.begin() as session:
            for note in notes:
                if note.what == "began":
                    given = "source" if note.reason else None
                    await session.execute(
                        insert(OeeStopRow)
                        .values(
                            id=note.stop,
                            entity_id=note.entity_id,
                            started_at=note.at,
                            reason=note.reason,
                            given_by=given,
                            given_at=note.at if note.reason else None,
                        )
                        .on_conflict_do_nothing(index_elements=["id"])
                    )
                elif note.what == "ended":
                    await session.execute(
                        update(OeeStopRow)
                        .where(OeeStopRow.id == note.stop)
                        .values(ended_at=note.at)
                    )
                else:
                    await session.execute(
                        update(OeeStopRow)
                        .where(OeeStopRow.id == note.stop)
                        .values(reason=note.reason, given_by=note.given_by, given_at=note.at)
                    )

    async def add(self, stops: Sequence[Stop]) -> None:
        rows = [
            {
                "id": stop.id,
                "entity_id": stop.entity_id,
                "started_at": stop.started_at,
                "ended_at": stop.ended_at,
                "reason": stop.reason,
                "given_by": stop.given_by,
                "given_at": stop.given_at,
            }
            for stop in stops
        ]
        async with self._sessions.begin() as session:
            for start in range(0, len(rows), BATCH):
                await session.execute(
                    insert(OeeStopRow)
                    .values(rows[start : start + BATCH])
                    .on_conflict_do_nothing(index_elements=["id"])
                )

    async def counts(
        self, start: datetime, end: datetime, entity_ids: Collection[str]
    ) -> dict[tuple[str, str | None], int]:
        if not entity_ids:
            return {}
        query = (
            select(OeeStopRow.entity_id, OeeStopRow.reason, func.count())
            .where(
                OeeStopRow.entity_id.in_(list(entity_ids)),
                OeeStopRow.started_at >= start,
                OeeStopRow.started_at < end,
            )
            .group_by(OeeStopRow.entity_id, OeeStopRow.reason)
        )
        async with self._sessions() as session:
            return {(e, r): int(n) for e, r, n in (await session.execute(query)).all()}

    async def prune(self, before: datetime) -> int:
        async with self._sessions.begin() as session:
            result = await session.execute(delete(OeeStopRow).where(OeeStopRow.ended_at < before))
            return int(getattr(result, "rowcount", 0) or 0)

    async def close_open(self, at: datetime) -> int:
        async with self._sessions.begin() as session:
            result = await session.execute(
                update(OeeStopRow).where(OeeStopRow.ended_at.is_(None)).values(ended_at=at)
            )
            return int(getattr(result, "rowcount", 0) or 0)

    async def of(self, entity_id: str, since: datetime, limit: int) -> list[Stop]:
        query = (
            select(OeeStopRow)
            .where(
                OeeStopRow.entity_id == entity_id,
                (OeeStopRow.ended_at.is_(None)) | (OeeStopRow.ended_at >= since),
            )
            .order_by(OeeStopRow.started_at.desc())
            .limit(limit)
        )
        async with self._sessions() as session:
            return [_stop(row) for row in (await session.scalars(query)).all()]

    async def get(self, stop: uuid.UUID) -> Stop | None:
        async with self._sessions() as session:
            row = await session.get(OeeStopRow, stop)
            return _stop(row) if row is not None else None

    async def between(
        self, start: datetime, end: datetime, entity_ids: Collection[str]
    ) -> list[Stop]:
        if not entity_ids:
            return []
        query = (
            select(OeeStopRow)
            .where(
                OeeStopRow.entity_id.in_(list(entity_ids)),
                OeeStopRow.started_at >= start,
                OeeStopRow.started_at < end,
            )
            .order_by(OeeStopRow.started_at)
        )
        async with self._sessions() as session:
            return [_stop(row) for row in (await session.scalars(query)).all()]


def _stop(row: OeeStopRow) -> Stop:
    return Stop(
        row.id, row.entity_id, row.started_at, row.ended_at, row.reason, row.given_by, row.given_at
    )
