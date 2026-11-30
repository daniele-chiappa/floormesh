"""Recording entities' states and the bus's events (ADR-0023).

`StateRecorder` keeps what an entity is apart from where it is (positions
have `floormesh.core.history`): its source, status, tags, parent and the
attributes its widget declares. The ingestor offers every change, cheaply;
every second the recorder turns them into rows:

- `full` (a keyframe): the whole state and where the entity is, when it is
  first seen and every `keyframe_every` (5 minutes), changed or not, so that
  the state at any instant is a keyframe and the changes after it (and things
  that never move, placed by hand long ago, still have a position);
- `change`: only what changed since the entity's row before. Status, tags,
  parent and attributes that change otherwise than in their numbers are
  written at once; numbers (a battery, a signal, a list of signals with the
  same items, in any order when they have ids) at most every `numbers_every`
  (10 s), with their latest values;
- `removed`.

A row holds at most `max_row_bytes`: larger attributes are left out of it,
named in its `omitted`.

`EventRecorder` keeps the bus's events that tell what happened (zones, links,
doors, connectors) and widget events as they start. Both write in batches to
sinks (PostgreSQL, or memory), inside `finish()` so that shutting down never
cuts a write in half.
"""

import asyncio
import json
from collections import deque
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol

import structlog

from floormesh.core.aio import finish
from floormesh.core.bus import EventBus, Subscription
from floormesh.core.entity import ASSIGNED, Entity
from floormesh.core.events import (
    ALARM_EVENTS,
    AlarmEvent,
    AttendanceCleared,
    AttendanceClockIn,
    AttendanceClockOut,
    AttendanceEvent,
    AttendanceRejected,
    BaseEvent,
    ConnectorLost,
    ConnectorRestored,
    DoorClosed,
    DoorEvent,
    DoorFault,
    DoorForced,
    DoorOpened,
    EntityMessage,
    EvacuationEnded,
    EvacuationStarted,
    LinkRemoved,
    LinkUpdated,
    LocationStates,
    SirenFault,
    ZoneEntered,
    ZoneExited,
)
from floormesh.core.types import utc_now

log = structlog.get_logger(__name__)

type StateOp = Literal["full", "change", "removed"]

TICK: Final = timedelta(microseconds=1)
"""Rows of one entity never share a time: the later one is moved on by this much."""

RECORDED_EVENTS: Final[tuple[type[BaseEvent], ...]] = (
    ZoneEntered,
    ZoneExited,
    AttendanceClockIn,
    AttendanceClockOut,
    AttendanceRejected,
    AttendanceCleared,
    *ALARM_EVENTS,
    SirenFault,
    EvacuationStarted,
    EvacuationEnded,
    LinkUpdated,
    LinkRemoved,
    DoorOpened,
    DoorClosed,
    DoorForced,
    DoorFault,
    ConnectorLost,
    ConnectorRestored,
    EntityMessage,
    LocationStates,
)
"""Events kept in the history; `entity.updated` and `.removed` are the states themselves."""

WIDGET_EVENT: Final = "widget.event"
WIDGET_EVENT_ENDED: Final = "widget.event.ended"


@dataclass(frozen=True, slots=True)
class StatePolicy:
    numbers_every: timedelta = timedelta(seconds=10)
    keyframe_every: timedelta = timedelta(minutes=5)
    max_row_bytes: int = 4096


@dataclass(frozen=True, slots=True)
class StateRow:
    entity_id: str
    ts: datetime
    kind: str
    op: StateOp
    data: dict[str, Any]


@dataclass(frozen=True, slots=True)
class EventRow:
    ts: datetime
    type: str
    entity_id: str | None
    kind: str | None
    subject: str | None
    data: dict[str, Any]


@dataclass(frozen=True, slots=True)
class WidgetEventStarted:
    """A widget's event rule started for an entity (or for a source's entities)."""

    ts: datetime
    widget: str
    rule: str
    on: str
    """The bus event that started it."""

    entity_id: str | None
    source: str | None
    expires: datetime | None
    """When it ends by itself; `None`: when an event clears it (or it is ended otherwise)."""

    instance: str = ""
    """This occurrence, for its end."""

    index: int = 0
    """The rule's position in the widget's `events`."""


@dataclass(frozen=True, slots=True)
class WidgetEventEnded:
    """An occurrence ended before it expired: cleared by an event, its entity gone, its
    rule changed, or started again."""

    ts: datetime
    widget: str
    rule: str
    instance: str
    entity_id: str | None
    source: str | None


class StateSink(Protocol):
    async def write_states(self, rows: Sequence[StateRow]) -> None: ...


class EventSink(Protocol):
    async def write_events(self, rows: Sequence[EventRow]) -> None: ...


class RecordSink(StateSink, EventSink, Protocol):
    """Where both states and events go."""


class InMemoryRecords:
    """States and events kept in lists: for tests and runs without a database."""

    def __init__(self, max_rows: int = 100_000) -> None:
        self.states: list[StateRow] = []
        self.events: list[EventRow] = []
        self.max_rows = max_rows

    async def write_states(self, rows: Sequence[StateRow]) -> None:
        self.states.extend(rows)
        del self.states[: max(0, len(self.states) - self.max_rows)]

    async def write_events(self, rows: Sequence[EventRow]) -> None:
        self.events.extend(rows)
        del self.events[: max(0, len(self.events) - self.max_rows)]


def numbers_only(before: Any, after: Any) -> bool:
    """Whether two values have the same shape and differ, if at all, only in numbers."""
    number = (int, float)
    if isinstance(before, bool) or isinstance(after, bool):
        return bool(before == after)
    if isinstance(before, number) and isinstance(after, number):
        return True
    if isinstance(before, list) and isinstance(after, list):
        if len(before) != len(after):
            return False
        ids = _by_id(before), _by_id(after)
        if ids[0] is not None and ids[1] is not None:
            # Items with ids (an AGV's candidate access points) in another order are the same.
            return ids[0].keys() == ids[1].keys() and all(
                numbers_only(ids[0][k], ids[1][k]) for k in ids[0]
            )
        return all(map(numbers_only, before, after))
    if isinstance(before, dict) and isinstance(after, dict):
        return before.keys() == after.keys() and all(
            numbers_only(before[k], after[k]) for k in before
        )
    return bool(before == after)


def _by_id(items: list[Any]) -> dict[Any, Any] | None:
    """A list of objects with distinct `id`s, by id; `None` for any other list."""
    if not all(isinstance(item, dict) and "id" in item for item in items):
        return None
    found = {item["id"]: item for item in items}
    return found if len(found) == len(items) else None


def record_all(entity: Entity) -> Collection[str] | None:
    """Every attribute (`None`); the runtime asks the entity's widget instead."""
    return None


@dataclass(slots=True)
class _Recorded:
    kind: str
    state: dict[str, Any]
    row_at: datetime
    keyframe_at: datetime


@dataclass(slots=True)
class _Latest:
    entity: Entity
    at: datetime


def _state(entity: Entity, recorded: Collection[str] | None) -> dict[str, Any]:
    """A keyframe's content (`_diff` compares all of it but the position)."""
    attributes = {
        name: value
        for name, value in entity.attributes.items()
        if (recorded is None or name in recorded) and name != ASSIGNED
    }
    position = entity.position.model_dump(mode="json") if entity.position is not None else None
    return {
        "source": entity.source,
        "status": entity.status,
        "tags": list(entity.tags),
        "parent": entity.parent,
        "attributes": attributes,
        "metrics": dict(entity.metrics),
        "position": position,
    }


def _diff(before: dict[str, Any], after: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """What changed, and whether it is more than numbers."""
    changes: dict[str, Any] = {}
    more = False
    for name in ("source", "status", "tags", "parent"):
        if before[name] != after[name]:
            changes[name] = after[name]
            more = True
    old, new = before["attributes"], after["attributes"]
    attributes: dict[str, Any] = {}
    for name in old.keys() | new.keys():
        if name not in new or name not in old:
            attributes[name] = new.get(name)
            more = True
        elif old[name] != new[name]:
            attributes[name] = new[name]
            more = more or not numbers_only(old[name], new[name])
    if attributes:
        changes["attributes"] = dict(sorted(attributes.items()))
    # Metrics are numbers: they change often, and are kept as numbers are (ADR-0026).
    old_metrics, new_metrics = before.get("metrics", {}), after.get("metrics", {})
    metrics = {
        name: new_metrics.get(name)
        for name in old_metrics.keys() | new_metrics.keys()
        if old_metrics.get(name) != new_metrics.get(name)
    }
    if metrics:
        changes["metrics"] = dict(sorted(metrics.items()))
        more = more or old_metrics.keys() != new_metrics.keys()
    return changes, more


def _fit(data: dict[str, Any], max_bytes: int) -> dict[str, Any]:
    """Leave the largest attributes out until the row fits."""

    def size(value: Any) -> int:
        return len(json.dumps(value, separators=(",", ":"), default=str))

    if size(data) <= max_bytes:
        return data
    attributes = dict(data.get("attributes", {}))
    omitted: list[str] = []
    for name in sorted(attributes, key=lambda n: size(attributes[n]), reverse=True):
        del attributes[name]
        omitted.append(name)
        if size({**data, "attributes": attributes, "omitted": omitted}) <= max_bytes:
            break
    return {**data, "attributes": attributes, "omitted": sorted(omitted)}


class StateRecorder:
    """Turns entities' changes into history rows, and writes them in batches."""

    def __init__(
        self,
        sink: StateSink,
        policy: StatePolicy | None = None,
        *,
        attributes: Callable[[Entity], Collection[str] | None] = record_all,
        numbers_every: Callable[[Entity], timedelta | None] | None = None,
        current: Callable[[str], Entity | None] | None = None,
        max_buffer: int = 50_000,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        """`current` gives an entity as it is now (for keyframes: where it is now);
        `numbers_every`, how often its numbers are kept when not as the policy says."""
        self._sink = sink
        self.policy = policy or StatePolicy()
        self._attributes = attributes
        self._numbers_every = numbers_every
        self._current = current
        self._clock = clock
        self._latest: dict[str, _Latest] = {}
        self._pending: set[str] = set()
        self._recorded: dict[str, _Recorded] = {}
        self._buffer: deque[StateRow] = deque(maxlen=max_buffer)

    @property
    def pending(self) -> int:
        """Rows waiting to be written."""
        return len(self._buffer)

    def offer(self, entity: Entity, at: datetime) -> None:
        """An entity changed at `at` (cheap: the rows are made by `collect`)."""
        self._latest[entity.id] = _Latest(entity, at)
        self._pending.add(entity.id)

    def remove(self, entity: Entity, at: datetime) -> None:
        """An entity went: what it was last is written first, however short its life."""
        latest = self._latest.pop(entity.id, None)
        if latest is not None and entity.id in self._pending:
            self._row(latest.entity, latest.at, at, force=True)
        self._pending.discard(entity.id)
        recorded = self._recorded.pop(entity.id, None)
        if recorded is not None:
            ts = max(at, recorded.row_at + TICK)
            self._buffer.append(StateRow(entity.id, ts, entity.kind, "removed", {}))

    def collect(self) -> int:
        """Make the rows due now; how many."""
        now = self._clock()
        made = 0
        for entity_id in sorted(self._pending):
            latest = self._latest[entity_id]
            if self._row(latest.entity, latest.at, now):
                made += 1
        for entity_id, recorded in list(self._recorded.items()):
            if now - recorded.keyframe_at >= self.policy.keyframe_every:
                latest = self._latest[entity_id]
                if self._current is not None and (entity := self._current(entity_id)):
                    latest = _Latest(entity, latest.at)
                self._write(
                    latest.entity,
                    "full",
                    _state(latest.entity, self._attributes(latest.entity)),
                    now,
                )
                made += 1
        return made

    def _row(self, entity: Entity, at: datetime, now: datetime, *, force: bool = False) -> bool:
        state = _state(entity, self._attributes(entity))
        recorded = self._recorded.get(entity.id)
        if recorded is None or now - recorded.keyframe_at >= self.policy.keyframe_every:
            self._write(entity, "full", state, at)
            self._pending.discard(entity.id)
            return True
        changes, more = _diff(recorded.state, state)
        if not changes:
            self._pending.discard(entity.id)
            return False
        every = (self._numbers_every(entity) if self._numbers_every else None) or (
            self.policy.numbers_every
        )
        if not (more or force) and now - recorded.row_at < every:
            return False  # numbers only, too soon: they wait, with their latest values
        self._write(entity, "change", changes, at, state)
        self._pending.discard(entity.id)
        return True

    def _write(
        self,
        entity: Entity,
        op: StateOp,
        data: dict[str, Any],
        at: datetime,
        state: dict[str, Any] | None = None,
    ) -> None:
        recorded = self._recorded.get(entity.id)
        ts = at if recorded is None else max(at, recorded.row_at + TICK)
        self._buffer.append(
            StateRow(entity.id, ts, entity.kind, op, _fit(data, self.policy.max_row_bytes))
        )
        full = op == "full"
        self._recorded[entity.id] = _Recorded(
            kind=entity.kind,
            state=data if full else state or data,
            row_at=ts,
            keyframe_at=ts if full or recorded is None else recorded.keyframe_at,
        )

    async def flush(self) -> int:
        """Write the rows made; how many (kept for the next time if the sink fails)."""
        if not self._buffer:
            return 0
        batch = list(self._buffer)
        self._buffer.clear()
        try:
            await self._sink.write_states(batch)
        except Exception:
            log.exception("state history write failed, will retry", rows=len(batch))
            self._buffer = deque([*batch, *self._buffer], maxlen=self._buffer.maxlen)
            return 0
        return len(batch)

    async def run(self, every: float = 1.0) -> None:
        """Make and write rows every `every` seconds until cancelled, once more on the way out."""
        try:
            while True:
                self.collect()
                await finish(self.flush())
                await asyncio.sleep(every)
        finally:
            self.collect()
            await self.flush()


class EventRecorder:
    """Keeps the bus's events of `RECORDED_EVENTS`, and widget events as they start."""

    def __init__(
        self,
        sink: EventSink,
        *,
        kind_of: Callable[[str], str | None] = lambda entity_id: None,
        max_buffer: int = 50_000,
    ) -> None:
        self._sink = sink
        self._kind_of = kind_of
        self._buffer: deque[EventRow] = deque(maxlen=max_buffer)
        self._subscription: Subscription | None = None

    @property
    def pending(self) -> int:
        return len(self._buffer)

    def offer(self, event: BaseEvent) -> None:
        if not isinstance(event, RECORDED_EVENTS):
            return
        if isinstance(event, LocationStates):
            # A row per location (ADR-0040): its history reads by its code (the subject),
            # its map in the row's data. Each row is the event of that one change.
            for change in event.changes:
                one = event.model_copy(update={"changes": (change,)})
                self._buffer.append(
                    EventRow(
                        event.ts, event.type, None, None, change.code, one.model_dump(mode="json")
                    )
                )
            return
        entity_id: str | None = None
        kind: str | None = None
        subject: str | None = None
        if isinstance(event, ZoneEntered | ZoneExited):
            entity_id, subject = event.entity_id, event.zone.id
        elif isinstance(event, DoorEvent):
            entity_id, kind = event.entity_id, event.kind
        elif isinstance(event, LinkUpdated | LinkRemoved):
            subject = event.link.id
        elif isinstance(event, ConnectorLost | ConnectorRestored):
            subject = event.source
        elif isinstance(event, AlarmEvent):
            entity_id, subject = event.entity_id, str(event.occurrence)
        elif isinstance(event, AttendanceEvent):
            # People's own events: kept as long as people are (ADR-0023), whose clock it was.
            entity_id, kind = event.entity_id, "person"
        elif isinstance(event, SirenFault):
            entity_id = event.entity_id
        elif isinstance(event, EntityMessage):
            entity_id, subject = event.entity_id, event.severity
        if entity_id is not None and kind is None:
            kind = self._kind_of(entity_id)
        self._buffer.append(
            EventRow(event.ts, event.type, entity_id, kind, subject, event.model_dump(mode="json"))
        )

    def widget_event(self, change: WidgetEventStarted | WidgetEventEnded) -> None:
        """A widget event started, or ended before it expired."""
        kind = self._kind_of(change.entity_id) if change.entity_id is not None else None
        data: dict[str, Any] = {
            "ts": change.ts.isoformat(),
            "widget": change.widget,
            "rule": change.rule,
            "instance": change.instance,
            "entity_id": change.entity_id,
            "source": change.source,
        }
        if isinstance(change, WidgetEventStarted):
            data |= {
                "type": WIDGET_EVENT,
                "index": change.index,
                "on": change.on,
                "expires": change.expires.isoformat() if change.expires else None,
            }
        else:
            data["type"] = WIDGET_EVENT_ENDED
        self._buffer.append(
            EventRow(change.ts, data["type"], change.entity_id, kind, change.rule, data)
        )

    def listen(self, bus: EventBus) -> None:
        """Receive the bus's events from now on (drained by `run`)."""
        self._subscription = bus.subscribe(*RECORDED_EVENTS, maxsize=16_384, name="event-history")

    def drain(self) -> int:
        events = self._subscription.drain() if self._subscription is not None else []
        for event in events:
            self.offer(event)
        return len(events)

    async def flush(self) -> int:
        if not self._buffer:
            return 0
        batch = list(self._buffer)
        self._buffer.clear()
        try:
            await self._sink.write_events(batch)
        except Exception:
            log.exception("event history write failed, will retry", rows=len(batch))
            self._buffer = deque([*batch, *self._buffer], maxlen=self._buffer.maxlen)
            return 0
        return len(batch)

    async def run(self, every: float = 1.0) -> None:
        try:
            while True:
                self.drain()
                await finish(self.flush())
                await asyncio.sleep(every)
        finally:
            self.drain()
            await self.flush()
            if self._subscription is not None:
                self._subscription.close()
