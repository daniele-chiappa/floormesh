"""Reading the history back (ADR-0023): entities as they were at an instant, and after.

A `HistoryReader` gives the rows around an instant (PostgreSQL, or memory);
`rebuild` turns an entity's rows (its last keyframe and the changes after it)
into the state it had, and `past_entity` into the `Entity` it was.
"""

import copy
from collections.abc import Collection, Iterable
from datetime import datetime, timedelta
from typing import Any, Final, NamedTuple, Protocol

from floormesh.core.entity import Entity, Position
from floormesh.core.history import HistorySample, InMemoryHistorySink
from floormesh.core.recorders import EventRow, InMemoryRecords, StateRow

KEYFRAME_LOOKBACK: Final = timedelta(minutes=10)
"""How far back an entity's keyframe is looked for (they are written every 5 minutes)."""

POSITION_LOOKBACK: Final = timedelta(minutes=10)
"""How far back a position is looked for (things that stand still: every 5 minutes)."""


class FloorSample(NamedTuple):
    entity_id: str
    ts: datetime
    x: float
    y: float


class HistoryReader(Protocol):
    async def states_at(
        self, at: datetime, entity_ids: Collection[str] | None = None
    ) -> list[StateRow]:
        """Of every entity (or of these), its last keyframe at or before `at` (at most
        `KEYFRAME_LOOKBACK` back) and its rows after it up to `at`: by entity, then time."""
        ...

    async def states_between(
        self, since: datetime, until: datetime, entity_ids: Collection[str] | None = None
    ) -> list[StateRow]:
        """Rows in `(since, until]` (of these entities), by time."""
        ...

    async def positions_at(
        self, at: datetime, entity_ids: Collection[str] | None = None
    ) -> list[HistorySample]:
        """Each entity's (or these') last position at or before `at` (at most
        `POSITION_LOOKBACK` back)."""
        ...

    async def positions_between(
        self,
        since: datetime,
        until: datetime,
        *,
        limit: int,
        entity_ids: Collection[str] | None = None,
    ) -> list[HistorySample]:
        """Positions measured in `(since, until]` (of these entities), by time; at most
        `limit`."""
        ...

    async def events_between(
        self, since: datetime, until: datetime, types: Collection[str] | None = None
    ) -> list[EventRow]:
        """Events in `[since, until]` (of these types), by time."""
        ...

    async def events_of(
        self, entity_id: str, event_type: str, limit: int, before: datetime | None = None
    ) -> list[EventRow]:
        """An entity's last `limit` events of a type (before `before`), newest first."""
        ...

    async def floor_samples(
        self,
        floor: str,
        since: datetime,
        until: datetime,
        entity_ids: Collection[str],
        every: timedelta = timedelta(0),
    ) -> list[FloorSample]:
        """Positions of these entities on a floor in `[since, until]`, light, at most one an
        entity each `every` (the first): by entity, then time (heatmaps)."""
        ...


def rebuild(state: dict[str, Any] | None, row: StateRow) -> dict[str, Any] | None:
    """The state after one row: `None` once removed, or while no keyframe was seen."""
    if row.op == "removed":
        return None
    if row.op == "full":
        return copy.deepcopy(row.data)
    if state is None:
        return None
    after = {**state}
    for name in ("source", "status", "tags", "parent"):
        if name in row.data:
            after[name] = row.data[name]
    attributes = dict(state.get("attributes", {}))
    for name, value in row.data.get("attributes", {}).items():
        if value is None:
            attributes.pop(name, None)
        else:
            attributes[name] = value
    after["attributes"] = attributes
    if "metrics" in row.data:
        after["metrics"] = {**state.get("metrics", {}), **row.data["metrics"]}
    return after


def states_of(rows: Iterable[StateRow]) -> dict[str, tuple[str, dict[str, Any]]]:
    """Entity id → (kind, state), from rows by entity then time."""
    states: dict[str, tuple[str, dict[str, Any] | None]] = {}
    for row in rows:
        before = states.get(row.entity_id)
        states[row.entity_id] = (row.kind, rebuild(before[1] if before else None, row))
    return {entity_id: (kind, s) for entity_id, (kind, s) in states.items() if s is not None}


def past_entity(
    entity_id: str, kind: str, state: dict[str, Any], position: Position | None = None
) -> Entity:
    """The entity as it was: its state, where it last was (else where its keyframe says)."""
    where = position
    if where is None and state.get("position") is not None:
        where = Position.model_validate(state["position"])
    return Entity(
        id=entity_id,
        kind=kind,
        source=state.get("source") or "history",
        status=state.get("status"),
        tags=tuple(state.get("tags") or ()),
        parent=state.get("parent"),
        attributes=state.get("attributes") or {},
        metrics=state.get("metrics") or {},
        position=where,
    )


class InMemoryHistory:
    """`HistoryReader` over the in-memory sinks (tests, runs without a database)."""

    def __init__(self, positions: InMemoryHistorySink, records: InMemoryRecords) -> None:
        self._positions = positions
        self._records = records

    async def states_at(
        self, at: datetime, entity_ids: Collection[str] | None = None
    ) -> list[StateRow]:
        rows = sorted(
            (
                r
                for r in self._records.states
                if r.ts <= at and (entity_ids is None or r.entity_id in entity_ids)
            ),
            key=lambda r: (r.entity_id, r.ts),
        )
        keyframes: dict[str, datetime] = {}
        for row in rows:
            if row.op == "full" and row.ts > at - KEYFRAME_LOOKBACK:
                keyframes[row.entity_id] = row.ts
        return [r for r in rows if r.entity_id in keyframes and r.ts >= keyframes[r.entity_id]]

    async def states_between(
        self, since: datetime, until: datetime, entity_ids: Collection[str] | None = None
    ) -> list[StateRow]:
        return sorted(
            (
                r
                for r in self._records.states
                if since < r.ts <= until and (entity_ids is None or r.entity_id in entity_ids)
            ),
            key=lambda r: r.ts,
        )

    async def positions_at(
        self, at: datetime, entity_ids: Collection[str] | None = None
    ) -> list[HistorySample]:
        latest: dict[str, HistorySample] = {}
        for sample in self._positions.samples:
            if entity_ids is not None and sample.entity_id not in entity_ids:
                continue
            ts = sample.position.ts_source
            if at - POSITION_LOOKBACK < ts <= at:
                known = latest.get(sample.entity_id)
                if known is None or known.position.ts_source < ts:
                    latest[sample.entity_id] = sample
        return list(latest.values())

    async def positions_between(
        self,
        since: datetime,
        until: datetime,
        *,
        limit: int,
        entity_ids: Collection[str] | None = None,
    ) -> list[HistorySample]:
        found = [
            s
            for s in self._positions.samples
            if since < s.position.ts_source <= until
            and (entity_ids is None or s.entity_id in entity_ids)
        ]
        return sorted(found, key=lambda s: s.position.ts_source)[:limit]

    async def events_between(
        self, since: datetime, until: datetime, types: Collection[str] | None = None
    ) -> list[EventRow]:
        return sorted(
            (
                e
                for e in self._records.events
                if since <= e.ts <= until and (types is None or e.type in types)
            ),
            key=lambda e: e.ts,
        )

    async def events_of(
        self, entity_id: str, event_type: str, limit: int, before: datetime | None = None
    ) -> list[EventRow]:
        found = [
            e
            for e in self._records.events
            if e.entity_id == entity_id
            and e.type == event_type
            and (before is None or e.ts < before)
        ]
        return sorted(found, key=lambda e: e.ts, reverse=True)[:limit]

    async def floor_samples(
        self,
        floor: str,
        since: datetime,
        until: datetime,
        entity_ids: Collection[str],
        every: timedelta = timedelta(0),
    ) -> list[FloorSample]:
        found = sorted(
            (
                FloorSample(s.entity_id, s.position.ts_source, s.position.x, s.position.y)
                for s in self._positions.samples
                if s.position.floor == floor
                and since <= s.position.ts_source <= until
                and s.entity_id in entity_ids
            ),
            key=lambda s: (s.entity_id, s.ts),
        )
        if every <= timedelta(0):
            return found
        step = every.total_seconds()
        kept: dict[tuple[str, int], FloorSample] = {}
        for sample in found:
            kept.setdefault((sample.entity_id, int(sample.ts.timestamp() // step)), sample)
        return list(kept.values())
