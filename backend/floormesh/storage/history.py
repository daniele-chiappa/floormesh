"""History in PostgreSQL, in daily partitions (ADR-0023): positions, states and events."""

from collections.abc import Collection, Sequence
from datetime import datetime, timedelta
from typing import Final

import structlog
from sqlalchemy import Select, func, select, text
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.entity import Position
from floormesh.core.history import HistorySample
from floormesh.core.recorders import EventRow, StateRow
from floormesh.core.timeline import KEYFRAME_LOOKBACK, POSITION_LOOKBACK, FloorSample
from floormesh.storage.partitions import HistoryPartitions
from floormesh.storage.tables import EntityHistoryRow, EventHistoryRow, PositionSample

log = structlog.get_logger(__name__)
TABLE = PositionSample.__tablename__

BATCH: Final = 2_000
"""Position samples read at a time. An hour of a fleet is tens of thousands of them: read at
once, they held the server up for seconds, replays and live views waiting; a batch
at a time, it answers others between two."""

SAMPLE: Final = (
    PositionSample.entity_id,
    PositionSample.kind,
    PositionSample.x,
    PositionSample.y,
    PositionSample.z,
    PositionSample.theta,
    PositionSample.floor,
    PositionSample.ts,
    PositionSample.received_at,
)
"""The columns `_sample` takes, in its order."""

type Samples = Select[str, str, float, float, float, float | None, str, datetime, datetime]
"""A statement of `SAMPLE`."""


class PostgresRecords:
    """`StateSink` and `EventSink` backed by PostgreSQL (`entity_history`, `event_history`)."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        partitions: HistoryPartitions | None = None,
    ) -> None:
        self._sessions = sessions
        self._partitions = partitions or HistoryPartitions(sessions)

    async def write_states(self, rows: Sequence[StateRow]) -> None:
        await self._partitions.write(
            EntityHistoryRow,
            [
                {"entity_id": r.entity_id, "ts": r.ts, "kind": r.kind, "op": r.op, "data": r.data}
                for r in rows
            ],
        )

    async def write_events(self, rows: Sequence[EventRow]) -> None:
        await self._partitions.write(
            EventHistoryRow,
            [
                {
                    "ts": r.ts,
                    "type": r.type,
                    "entity_id": r.entity_id,
                    "kind": r.kind,
                    "subject": r.subject,
                    "data": r.data,
                }
                for r in rows
            ],
        )


class PostgresHistorySink:
    """`HistorySink` backed by PostgreSQL.

    Only the planar position and yaw are kept (`theta`); a full `orientation`
    quaternion is not stored.
    """

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        partitions: HistoryPartitions | None = None,
    ) -> None:
        self._sessions = sessions
        self._partitions = partitions or HistoryPartitions(sessions)

    async def write(self, samples: Sequence[HistorySample]) -> None:
        rows = [
            {
                "entity_id": s.entity_id,
                "ts": s.position.ts_source,
                "kind": s.kind,
                "floor": s.position.floor,
                "x": s.position.x,
                "y": s.position.y,
                "z": s.position.z,
                "theta": s.position.theta,
                "received_at": s.position.ts_received,
            }
            for s in samples
        ]
        await self._partitions.write(PositionSample, rows)

    async def prune(self, older_than: datetime) -> int:
        """Drop the days before `older_than`'s, delete the rows before it; how many rows went
        (not counting the days dropped)."""
        return (await self._partitions.prune(TABLE, older_than)).rows

    async def query(self, entity_id: str, start: datetime, end: datetime) -> list[HistorySample]:
        return await self.query_many([entity_id], start, end, limit=None)

    async def query_many(
        self, entity_ids: Collection[str], start: datetime, end: datetime, *, limit: int | None
    ) -> list[HistorySample]:
        if not entity_ids:
            return []
        statement = (
            select(*SAMPLE)
            .where(
                PositionSample.entity_id.in_(list(entity_ids)),
                PositionSample.ts >= start,
                PositionSample.ts <= end,
            )
            .order_by(PositionSample.entity_id, PositionSample.ts)
            .limit(limit)
        )
        return await _samples(self._sessions, statement)


class PostgresHistoryReader:
    """`HistoryReader` over the PostgreSQL history (ADR-0023)."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def states_at(
        self, at: datetime, entity_ids: Collection[str] | None = None
    ) -> list[StateRow]:
        query = text(
            "WITH last AS ("
            " SELECT DISTINCT ON (entity_id) entity_id, ts FROM entity_history"
            " WHERE op = 'full' AND ts <= :at AND ts > :since"
            " AND (CAST(:ids AS text[]) IS NULL OR entity_id = ANY(CAST(:ids AS text[])))"
            " ORDER BY entity_id, ts DESC)"
            " SELECT h.entity_id, h.ts, h.kind, h.op, h.data FROM entity_history h"
            " JOIN last ON h.entity_id = last.entity_id AND h.ts >= last.ts"
            " WHERE h.ts <= :at AND h.ts > :since ORDER BY h.entity_id, h.ts"
        )
        ids = list(entity_ids) if entity_ids is not None else None
        async with self._sessions() as session:
            rows = await session.execute(
                query, {"at": at, "since": at - KEYFRAME_LOOKBACK, "ids": ids}
            )
        return [StateRow(*row) for row in rows]

    async def states_between(
        self, since: datetime, until: datetime, entity_ids: Collection[str] | None = None
    ) -> list[StateRow]:
        statement = (
            select(
                EntityHistoryRow.entity_id,
                EntityHistoryRow.ts,
                EntityHistoryRow.kind,
                EntityHistoryRow.op,
                EntityHistoryRow.data,
            )
            .where(EntityHistoryRow.ts > since, EntityHistoryRow.ts <= until)
            .order_by(EntityHistoryRow.ts, EntityHistoryRow.entity_id)
        )
        if entity_ids is not None:
            statement = statement.where(EntityHistoryRow.entity_id.in_(list(entity_ids)))
        async with self._sessions() as session:
            return [StateRow(*row) for row in await session.execute(statement)]

    async def positions_at(
        self, at: datetime, entity_ids: Collection[str] | None = None
    ) -> list[HistorySample]:
        statement = (
            select(*SAMPLE)
            .where(PositionSample.ts <= at, PositionSample.ts > at - POSITION_LOOKBACK)
            .order_by(PositionSample.entity_id, PositionSample.ts.desc())
            .ext(distinct_on(PositionSample.entity_id))
        )
        if entity_ids is not None:
            statement = statement.where(PositionSample.entity_id.in_(list(entity_ids)))
        return await _samples(self._sessions, statement)

    async def positions_between(
        self,
        since: datetime,
        until: datetime,
        *,
        limit: int,
        entity_ids: Collection[str] | None = None,
    ) -> list[HistorySample]:
        statement = (
            select(*SAMPLE)
            .where(PositionSample.ts > since, PositionSample.ts <= until)
            .order_by(PositionSample.ts, PositionSample.entity_id)
            .limit(limit)
        )
        if entity_ids is not None:
            statement = statement.where(PositionSample.entity_id.in_(list(entity_ids)))
        return await _samples(self._sessions, statement)

    async def events_between(
        self, since: datetime, until: datetime, types: Collection[str] | None = None
    ) -> list[EventRow]:
        statement = select(
            EventHistoryRow.ts,
            EventHistoryRow.type,
            EventHistoryRow.entity_id,
            EventHistoryRow.kind,
            EventHistoryRow.subject,
            EventHistoryRow.data,
        ).where(EventHistoryRow.ts >= since, EventHistoryRow.ts <= until)
        if types is not None:
            statement = statement.where(EventHistoryRow.type.in_(list(types)))
        async with self._sessions() as session:
            rows = await session.execute(statement.order_by(EventHistoryRow.ts, EventHistoryRow.id))
        return [EventRow(*row) for row in rows]

    async def events_of(
        self, entity_id: str, event_type: str, limit: int, before: datetime | None = None
    ) -> list[EventRow]:
        """An entity's last events of one type, newest first (its journal of messages)."""
        statement = select(
            EventHistoryRow.ts,
            EventHistoryRow.type,
            EventHistoryRow.entity_id,
            EventHistoryRow.kind,
            EventHistoryRow.subject,
            EventHistoryRow.data,
        ).where(EventHistoryRow.entity_id == entity_id, EventHistoryRow.type == event_type)
        if before is not None:
            statement = statement.where(EventHistoryRow.ts < before)
        statement = statement.order_by(EventHistoryRow.ts.desc(), EventHistoryRow.id).limit(limit)
        async with self._sessions() as session:
            rows = await session.execute(statement)
        return [EventRow(*row) for row in rows]

    async def floor_samples(
        self,
        floor: str,
        since: datetime,
        until: datetime,
        entity_ids: Collection[str],
        every: timedelta = timedelta(0),
    ) -> list[FloorSample]:
        if not entity_ids:
            return []
        columns = (PositionSample.entity_id, PositionSample.ts, PositionSample.x, PositionSample.y)
        statement = select(*columns).where(
            PositionSample.floor == floor,
            PositionSample.ts >= since,
            PositionSample.ts <= until,
            PositionSample.entity_id.in_(list(entity_ids)),
        )
        if every > timedelta(0):
            # The first sample of each entity in each `every`: done by the database.
            bucket = func.floor(func.extract("epoch", PositionSample.ts) / every.total_seconds())
            statement = statement.ext(distinct_on(PositionSample.entity_id, bucket)).order_by(
                PositionSample.entity_id, bucket, PositionSample.ts
            )
        else:
            statement = statement.order_by(PositionSample.entity_id, PositionSample.ts)
        async with self._sessions() as session:
            return [FloorSample(*row) for row in await session.execute(statement)]


async def history_is_empty(sessions: async_sessionmaker[AsyncSession]) -> bool:
    """No position was ever kept (a fresh database)."""
    async with sessions() as session:
        found = await session.scalar(select(PositionSample.entity_id).limit(1))
    return found is None


async def _samples(
    sessions: async_sessionmaker[AsyncSession], statement: Samples
) -> list[HistorySample]:
    """The samples a statement of `SAMPLE` finds, `BATCH` at a time from the database."""
    samples: list[HistorySample] = []
    async with sessions() as session:
        result = await session.stream(statement.execution_options(yield_per=BATCH))
        async for batch in result.partitions():
            samples.extend(_sample(*row) for row in batch)
    return samples


def _sample(
    entity_id: str,
    kind: str,
    x: float,
    y: float,
    z: float,
    theta: float | None,
    floor: str,
    ts: datetime,
    received_at: datetime,
) -> HistorySample:
    """A sample read back, as written: it was checked then (and its times are UTC, as
    `timestamptz` comes back), so it is not again, tens of thousands of times an hour."""
    position = Position.model_construct(
        x=x, y=y, z=z, theta=theta, floor=floor, ts_source=ts, ts_received=received_at
    )
    return HistorySample.model_construct(entity_id=entity_id, kind=kind, position=position)
