"""Replays as it was (ADR-0023): a view at an instant, and what changed after it.

The entities of then are rebuilt from the history (each one's last keyframe
before the instant and the changes after it; where it was) and go through
the view as live entities do:

- the subject is made with today's privacy: people hidden now are hidden in
  the past, pseudonyms are the live ones;
- the view's filters are evaluated on the data of then, so an entity appears
  only while it matched them;
- the look is today's widget with the states and the widget events of then.

Relations come from the attributes of then, cables are as their last
`link.updated` before the instant (today's when they never changed), and
doors are as open as their `openness` of then (they are entities).

It runs on the event loop, and lets the live views' ticks run every few
hundred steps: a replay slows them a little, never stops them.

A `ReplayChunk` is the view at `since` and, in order, what changed until
`until`: entities appearing, changing or leaving the view, head counts,
links; positions come apart, as tracks. Its events (zones, doors,
connectors, widget events) are those of entities the view showed then.
"""

import asyncio
import heapq
from collections import deque
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final

from floormesh.alarms.models import PRIORITIES
from floormesh.core.entity import Entity, EntityAlarm, Position
from floormesh.core.events import ALARM_EVENTS
from floormesh.core.history import HistorySample
from floormesh.core.links import LinkSegment, LinkSpec
from floormesh.core.model import ContractModel
from floormesh.core.recorders import WIDGET_EVENT, WIDGET_EVENT_ENDED, EventRow, StateRow
from floormesh.core.state import EntityStore
from floormesh.core.timeline import HistoryReader, past_entity, rebuild, states_of
from floormesh.core.types import EntityId, FloorId, Identifier, UtcDatetime
from floormesh.links.routing import Route
from floormesh.links.service import LinkRecord
from floormesh.live.links import CableLinks, RelationLinks
from floormesh.live.privacy import count_people, is_person
from floormesh.live.protocol import LiveEntity, LiveLink, PersonCount
from floormesh.live.view import Counted, LiveView
from floormesh.widgets.engine import WidgetEngine

WIDGET_LOOKBACK: Final = timedelta(hours=24)
ALARM_LOOKBACK: Final = timedelta(hours=24)
"""How far back a replay reads alarms' events for the alarms open at its start (ADR-0027):
one open longer, with nothing happening to it, is not seen."""

ALARM_TYPES: Final = tuple(cls.model_fields["type"].default for cls in ALARM_EVENTS)
"""How far back widget events still under way at an instant are looked for."""

MAX_SAMPLES: Final = 200_000
YIELD_EVERY: Final = 500
"""A replay is computed on the event loop, between the live views' ticks: it lets them run
this often (steps)."""
MAX_EVENTS: Final = 5_000
MAX_STATUSES: Final = 1_000
"""Changes of one entity's status an answer holds at most."""
MAX_ROWS: Final = 100_000
"""Rows of events read for a timeline, of all the entities: its own are picked out of them."""
LINK_EVENTS: Final = ("link.updated", "link.removed")
TIMELINE_EVENTS: Final = (
    "zone.entered",
    "zone.exited",
    "door.opened",
    "door.closed",
    "door.forced",
    "door.fault",
    "connector.lost",
    "connector.restored",
    "attendance.clock_in",
    "attendance.clock_out",
    "attendance.rejected",
    "attendance.cleared",
    *ALARM_TYPES,
    "siren.fault",
    WIDGET_EVENT,
)
PRIVATE: Final = frozenset({"entity_id", "instance", "entity"})
"""Fields of an event never sent in a replay: the original ids (the event carries the id the
view shows)."""


class ReplayError(ValueError):
    pass


class Track(ContractModel):
    """Where one entity went while the view showed it, as columns: `t` in seconds after the
    chunk's `since`, metres to the centimetre."""

    t: tuple[float, ...]
    x: tuple[float, ...]
    y: tuple[float, ...]
    z: tuple[float, ...]
    theta: tuple[float | None, ...]
    floor: tuple[FloorId, ...]


class ReplayFrame(ContractModel):
    """What a view showed at an instant."""

    at: UtcDatetime
    entities: tuple[LiveEntity, ...]
    persons: tuple[PersonCount, ...] | None
    links: tuple[LiveLink, ...]


class ReplayChange(ContractModel):
    """One change after a frame: an entity shown (appearing, or changed), gone from the view,
    head counts, links."""

    ts: UtcDatetime
    entity: LiveEntity | None = None
    removed: EntityId | None = None
    """An entity the view no longer shows (by the id it showed)."""

    persons: tuple[PersonCount, ...] | None = None
    links: tuple[LiveLink, ...] = ()
    removed_links: tuple[Identifier, ...] = ()


class ReplayEvent(ContractModel):
    """An event of an entity the view showed then, for the timeline."""

    ts: UtcDatetime
    type: str
    entity_id: EntityId | None
    """As the view showed it."""

    subject: str | None
    """The zone, the widget event's rule, the source."""

    data: dict[str, Any]


class ReplayEvents(ContractModel):
    """The events of a range, for a timeline: those of entities the view showed then."""

    since: UtcDatetime
    until: UtcDatetime
    events: tuple[ReplayEvent, ...]
    truncated: bool
    """More events than one answer holds: ask for a shorter range."""


class StatusChange(ContractModel):
    """An entity's status as the view showed it, from an instant on."""

    ts: UtcDatetime
    status: str | None
    shown: bool
    """Whether the view showed the entity then: `false` from when it left the view."""


class ReplayChunk(ContractModel):
    since: UtcDatetime
    until: UtcDatetime
    start: ReplayFrame
    changes: tuple[ReplayChange, ...]
    tracks: dict[EntityId, Track]
    """Where each entity shown went (by the id shown), while shown."""

    events: tuple[ReplayEvent, ...]
    truncated: bool
    """Too many positions: ask for a shorter range."""


@dataclass(slots=True)
class _Occurrence:
    """A widget event under way in the past (it satisfies `WidgetOccurrence`)."""

    widget: str
    rule: int
    instance: str
    started: datetime
    ends: datetime | None
    entity_id: str | None
    source: str | None


class PastEvents:
    """Widget events of the past: which were under way at an instant, and when that changed."""

    def __init__(self, rows: Iterable[EventRow], since: datetime | None = None) -> None:
        """`since`: asked only from then on, so occurrences over by then are left out (a
        day of them, a vehicle's danger zones every few seconds, would be gone through at
        each sample)."""
        by_instance: dict[str, _Occurrence] = {}
        for row in rows:
            data = row.data
            instance = str(data.get("instance") or "")
            if row.type == WIDGET_EVENT:
                expires = data.get("expires")
                by_instance[instance] = _Occurrence(
                    widget=str(data.get("widget")),
                    rule=int(data.get("index") or 0),
                    instance=instance,
                    started=row.ts,
                    ends=datetime.fromisoformat(expires) if expires else None,
                    entity_id=data.get("entity_id"),
                    source=data.get("source"),
                )
            elif row.type == WIDGET_EVENT_ENDED and instance in by_instance:
                known = by_instance[instance]
                known.ends = row.ts if known.ends is None else min(known.ends, row.ts)
        self._all = [
            o for o in by_instance.values() if since is None or o.ends is None or o.ends > since
        ]
        self._by_entity: dict[str, list[_Occurrence]] = {}
        self._by_source: dict[str, list[_Occurrence]] = {}
        for occurrence in self._all:
            if occurrence.entity_id is not None:
                self._by_entity.setdefault(occurrence.entity_id, []).append(occurrence)
            if occurrence.source is not None:
                self._by_source.setdefault(occurrence.source, []).append(occurrence)

    def active(self, entity: Entity, original_id: str, at: datetime) -> list[_Occurrence]:
        mine = self._by_entity.get(original_id, [])
        of_source = self._by_source.get(entity.source, [])
        candidates = mine + [o for o in of_source if o.entity_id != original_id]
        return [o for o in candidates if o.started <= at and (o.ends is None or o.ends > at)]

    def boundaries(self, since: datetime, until: datetime) -> list[tuple[datetime, _Occurrence]]:
        """When occurrences start or end in `(since, until]`."""
        found = [(o.started, o) for o in self._all if since < o.started <= until]
        found += [(o.ends, o) for o in self._all if o.ends is not None and since < o.ends <= until]
        return sorted(found, key=lambda pair: pair[0])


def _cables(
    current: Iterable[LinkRecord], rows: Iterable[EventRow], at: datetime
) -> dict[str, LinkRecord]:
    """The cables at an instant: today's, as their last change before it left them."""
    records = {record.spec.id: record for record in current}
    first_after: dict[str, EventRow] = {}
    for row in rows:
        link_id = str(row.subject)
        if row.ts > at:
            first_after.setdefault(link_id, row)
            continue
        if row.type == "link.removed":
            records.pop(link_id, None)
        else:
            records[link_id] = _record(row)
    for link_id, row in first_after.items():
        before_any = all(r.ts > at for r in rows if r.subject == link_id)
        if before_any and row.type == "link.updated" and row.data.get("previous") is None:
            records.pop(link_id, None)  # made after the instant
    return records


def _record(row: EventRow) -> LinkRecord:
    segments = tuple(LinkSegment.model_validate(s) for s in row.data.get("segments", ()))
    return LinkRecord(
        spec=LinkSpec.model_validate(row.data["link"]),
        revision=0,
        route=Route(segments=segments, length=float(row.data.get("length") or 0.0)),
    )


class _AlarmMarks:
    """Entities' open alarms as they were (`Entity.alarm`), from the alarms' own events:
    each carries its occurrence as it was after the change."""

    def __init__(self) -> None:
        self._open: dict[str, tuple[str, dict[str, Any]]] = {}

    def apply(self, row: EventRow) -> str | None:
        """Take an alarm's event in: the entity whose alarms it changed, if any."""
        occurrence = str(row.data.get("occurrence"))
        if row.type == "alarm.closed":
            gone = self._open.pop(occurrence, None)
            return gone[0] if gone is not None else row.entity_id
        if row.entity_id is None:
            return None
        self._open[occurrence] = (row.entity_id, row.data)
        return row.entity_id

    def of(self, entity_id: str) -> EntityAlarm | None:
        alarms = [d for e, d in self._open.values() if e == entity_id and not d.get("shelved")]
        if not alarms:
            return None
        return EntityAlarm(
            priority=min((d["priority"] for d in alarms), key=PRIORITIES.index),
            active=any(d.get("active") for d in alarms),
            acknowledged=all(d.get("acknowledged") for d in alarms),
            count=len(alarms),
        )


@dataclass(slots=True)
class _World:
    """The entities as they were, and what the view made of them."""

    view: LiveView
    widgets: WidgetEngine
    locate: Callable[[Position], frozenset[str]]
    events: PastEvents
    store: EntityStore = field(default_factory=EntityStore)
    shown: dict[str, LiveEntity] = field(default_factory=dict)
    counted: dict[str, Counted] = field(default_factory=dict)
    relations: RelationLinks = field(init=False)
    cable_links: CableLinks = field(init=False)
    cables: dict[str, LinkRecord] = field(default_factory=dict)
    moves: dict[str, Position] = field(default_factory=dict)
    """Positions not applied to the stored entity yet (only when it is evaluated again)."""

    alarms: _AlarmMarks = field(default_factory=_AlarmMarks)

    def __post_init__(self) -> None:
        self.relations = RelationLinks(self.view)
        self.cable_links = CableLinks(self.view)

    def put(self, entity: Entity | None, entity_id: str) -> None:
        if entity is None:
            self.store.remove(entity_id)
        else:
            self.store.put(entity)

    def get(self, entity_id: str) -> Entity | None:
        """The entity as it is now in the replay, where it last moved."""
        entity = self.store.get(entity_id)
        moved = self.moves.pop(entity_id, None)
        if entity is not None and moved is not None:
            entity = entity.model_copy(update={"position": moved})
            self.store.put(entity)
        return entity

    def evaluate(self, entity_id: str, at: datetime) -> LiveEntity | Counted | None:
        entity = self.get(entity_id)
        if entity is None:
            return None
        if (mark := self.alarms.of(entity_id)) != entity.alarm:
            entity = entity.model_copy(update={"alarm": mark})
        container = (
            self.get(entity.parent)
            if entity.position is None and entity.parent is not None
            else None
        )
        inherited = container.position if container is not None else None
        subject = self.view.subject(entity, inherited, self.widgets)
        if subject is None or subject.position is None:
            return None
        zones = self.locate(subject.position) if self.view.spec.filters.zones else frozenset()
        if not self.view.admits(subject, zones):
            return None
        if self.view.aggregates_people and is_person(subject):
            return Counted(subject.position.floor, self.locate(subject.position))
        return self.view.present(
            subject, entity_id, self.widgets, events=self.events.active(entity, entity_id, at)
        )

    def links(self) -> list[LiveLink]:
        return [*self.relations.shown, *self.cable_links.shown]

    def relink(
        self, sources: Iterable[str], cables: Iterable[str]
    ) -> tuple[list[LiveLink], list[str]]:
        """Evaluate again the relations of these entities (and those naming them), and cables."""
        upserts, removed = self.relations.update(
            self.relations.affected(sources), self.shown, self.store, self.widgets
        )
        more, gone = self.cable_links.update(
            cables, self.shown, self.cables, self.store, self.widgets
        )
        return upserts + more, removed + gone

    def persons(self) -> tuple[PersonCount, ...] | None:
        if not self.view.aggregates_people:
            return None
        return count_people(self.counted.values(), self.view.min_count)

    def cables_of(self, entity_ids: Iterable[str]) -> set[str]:
        ids = set(entity_ids)
        return {
            link_id
            for link_id, record in self.cables.items()
            if {record.spec.a.entity, record.spec.b.entity} & ids
        }


class Replayer:
    """Replays one view, with its subscriber's rights of now, from the history."""

    def __init__(
        self,
        view: LiveView,
        history: HistoryReader,
        widgets: WidgetEngine,
        *,
        locate: Callable[[Position], frozenset[str]],
        cables: Callable[[], Iterable[LinkRecord]] = list,
        now: Callable[[], datetime],
        max_samples: int = MAX_SAMPLES,
        yield_every: int = YIELD_EVERY,
    ) -> None:
        self.view = view
        self._history = history
        self._widgets = widgets
        self._locate = locate
        self._current_cables = cables
        self._now = now
        self.max_samples = max_samples
        self.yield_every = yield_every

    async def frame(self, at: datetime) -> ReplayFrame:
        return (await self.chunk(at, at)).start

    async def chunk(self, since: datetime, until: datetime) -> ReplayChunk:
        if until < since:
            raise ReplayError("until is before since")
        history = self._history
        states = states_of(await history.states_at(since))
        positions = {s.entity_id: s.position for s in await history.positions_at(since)}
        widget_rows = await history.events_between(
            since - WIDGET_LOOKBACK, until, (WIDGET_EVENT, WIDGET_EVENT_ENDED)
        )
        link_rows = await history.events_between(
            since - WIDGET_LOOKBACK, max(until, self._now()), LINK_EVENTS
        )
        world = _World(self.view, self._widgets, self._locate, PastEvents(widget_rows, since))
        world.cables = _cables(self._current_cables(), link_rows, since)
        for row in await history.events_between(since - ALARM_LOOKBACK, since, ALARM_TYPES):
            world.alarms.apply(row)
        for entity_id, (kind, state) in states.items():
            world.put(past_entity(entity_id, kind, state, positions.get(entity_id)), entity_id)
        for count, entity_id in enumerate(sorted(states)):
            self._set(world, entity_id, world.evaluate(entity_id, since))
            if count % self.yield_every == self.yield_every - 1:
                await asyncio.sleep(0)
        world.relink(world.shown, world.cables)
        start = ReplayFrame(
            at=since,
            entities=tuple(world.shown[i] for i in sorted(world.shown)),
            persons=world.persons(),
            links=tuple(sorted(world.links(), key=lambda link: link.id)),
        )
        if until == since:
            return ReplayChunk(
                since=since,
                until=until,
                start=start,
                changes=(),
                tracks={},
                events=(),
                truncated=False,
            )
        samples = await history.positions_between(since, until, limit=self.max_samples + 1)
        truncated = len(samples) > self.max_samples
        rows = await history.states_between(since, until)
        timeline = await history.events_between(since, until, TIMELINE_EVENTS)
        replay = _Run(world, self, since)
        await replay.run(
            rows,
            samples[: self.max_samples],
            world.events.boundaries(since, until),
            [r for r in link_rows if since < r.ts <= until],
            timeline,
        )
        return ReplayChunk(
            since=since,
            until=until,
            start=start,
            changes=tuple(replay.changes),
            tracks={i: columns.track() for i, columns in replay.tracks.items()},
            events=tuple(replay.events),
            truncated=truncated,
        )

    async def events(
        self,
        since: datetime,
        until: datetime,
        types: Collection[str] | None = None,
        *,
        limit: int = MAX_EVENTS,
        positions: bool = True,
    ) -> ReplayEvents:
        """The events of `[since, until]` whose entities the view showed then: each entity
        is rebuilt as it was at the time of its events, and goes through the view. Without
        `positions`, where its keyframes put it (lighter over long ranges)."""
        if until < since:
            raise ReplayError("until is before since")
        history = self._history
        kinds = [t for t in types if t in TIMELINE_EVENTS] if types else TIMELINE_EVENTS
        rows = await history.events_between(since, until, kinds)
        # The view's own come out of all of them: the limit is on what it shows (a busy site
        # must not crowd a small view's timeline out), the rows read are bounded too.
        truncated = len(rows) > MAX_ROWS
        rows = rows[:MAX_ROWS]
        ids = {r.entity_id for r in rows if r.entity_id is not None}
        states = _Replay(await history.states_at(since, ids))
        states.add(await history.states_between(since, until, ids))
        places = _Places(await history.positions_at(since, ids) if positions else [])
        if positions:
            places.add(
                await history.positions_between(
                    since, until, limit=self.max_samples, entity_ids=ids
                )
            )
        events: list[ReplayEvent] = []
        for count, row in enumerate(rows):
            if count % self.yield_every == self.yield_every - 1:
                await asyncio.sleep(0)
            shown_id: str | None = None
            if _alarm_not_shown(row, self.view):
                continue
            if row.entity_id is not None:
                shown_id = self._shown_then(row.entity_id, row.ts, states, places)
                if shown_id is None:
                    continue
            if len(events) == limit:
                truncated = True
                break
            events.append(_timeline_event(row, shown_id, self.view))
        return ReplayEvents(since=since, until=until, events=tuple(events), truncated=truncated)

    async def statuses(
        self, entity_id: str, since: datetime, until: datetime, *, limit: int = MAX_STATUSES
    ) -> tuple[list[StatusChange], bool]:
        """How one entity's status changed over `[since, until]`, as the view showed it
        under the id `entity_id`: its status at `since`, then each change, and whether the
        list was cut at `limit`. None for an entity the view never showed under that id:
        people, whom it shows under pseudonyms or as counts, have none."""
        history, ids = self._history, [entity_id]
        rows = await history.states_between(since, until, ids)
        states = _Replay(await history.states_at(since, ids))
        states.add(rows)
        places = _Places(await history.positions_at(since, ids))
        places.add(
            await history.positions_between(since, until, limit=self.max_samples, entity_ids=ids)
        )
        changes: list[StatusChange] = []
        last: tuple[bool, str | None] | None = None
        cut = False
        for at in [since, *sorted({row.ts for row in rows if row.ts > since})]:
            seen = self._status_then(entity_id, at, states, places)
            if seen == last:
                continue
            if len(changes) == limit:
                cut = True
                break
            changes.append(StatusChange(ts=at, shown=seen[0], status=seen[1]))
            last = seen
        if not any(change.shown for change in changes):
            return [], False
        return changes, cut

    def _status_then(
        self, entity_id: str, at: datetime, states: "_Replay", places: "_Places"
    ) -> tuple[bool, str | None]:
        found = states.at(entity_id, at)
        if found is None:
            return False, None
        kind, state = found
        entity = past_entity(entity_id, kind, state, places.at(entity_id, at))
        subject = self.view.subject(entity, widgets=self._widgets)
        if subject is None or subject.position is None or subject.id != entity_id:
            return False, None  # not shown, or under a pseudonym
        zones = self._locate(subject.position) if self.view.spec.filters.zones else frozenset()
        if not self.view.admits(subject, zones) or is_person(subject):
            return False, None
        return True, subject.status

    def _shown_then(
        self, entity_id: str, at: datetime, states: "_Replay", places: "_Places"
    ) -> str | None:
        """The id the view showed the entity with at that time, or `None` (not shown)."""
        found = states.at(entity_id, at)
        if found is None:
            return None
        kind, state = found
        entity = past_entity(entity_id, kind, state, places.at(entity_id, at))
        subject = self.view.subject(entity, widgets=self._widgets)
        if subject is None or subject.position is None:
            return None
        zones = self._locate(subject.position) if self.view.spec.filters.zones else frozenset()
        if not self.view.admits(subject, zones):
            return None
        if self.view.aggregates_people and is_person(subject):
            return None  # counted, never shown
        return subject.id

    @staticmethod
    def _set(world: _World, entity_id: str, outcome: LiveEntity | Counted | None) -> None:
        world.shown.pop(entity_id, None)
        world.counted.pop(entity_id, None)
        if isinstance(outcome, Counted):
            world.counted[entity_id] = outcome
        elif outcome is not None:
            world.shown[entity_id] = outcome


class _Run:
    """Goes through what happened in a chunk, in order, keeping the world up to date."""

    def __init__(self, world: _World, replayer: Replayer, since: datetime) -> None:
        self.world = world
        self.replayer = replayer
        self.changes: list[ReplayChange] = []
        self.tracks: dict[str, _Columns] = {}
        self.events: list[ReplayEvent] = []
        self._persons = world.persons()
        self._states = {e.id: (e.kind, _state_of(e)) for e in world.store.snapshot()}
        self._since = since

    async def run(
        self,
        rows: list[StateRow],
        samples: list[HistorySample],
        boundaries: list[tuple[datetime, _Occurrence]],
        link_rows: list[EventRow],
        timeline: list[EventRow],
    ) -> None:
        steps: Iterator[tuple[datetime, int, Any]] = heapq.merge(
            ((r.ts, 0, r) for r in rows),
            ((s.position.ts_source, 1, s) for s in samples),
            ((t, 2, o) for t, o in boundaries),
            ((r.ts, 3, r) for r in link_rows),
            ((e.ts, 4, e) for e in timeline),
            key=lambda step: (step[0], step[1]),
        )
        for count, (ts, kind, item) in enumerate(steps):
            if count % self.replayer.yield_every == self.replayer.yield_every - 1:
                await asyncio.sleep(0)  # the live views go on meanwhile
            if kind == 0:
                self._state(item)
            elif kind == 1:
                self._position(item)
            elif kind == 2:
                occurrence: _Occurrence = item
                ids = (
                    [occurrence.entity_id]
                    if occurrence.entity_id is not None
                    else [e.id for e in self.world.store.by_source(str(occurrence.source))]
                )
                for entity_id in ids:
                    self._evaluate(entity_id, ts)
            elif kind == 3:
                self._link(item)
            else:
                self._event(item)

    def _state(self, row: StateRow) -> None:
        before = self._states.get(row.entity_id)
        state = rebuild(before[1] if before else None, row)
        entity = self.world.get(row.entity_id)
        if state is None:
            self._states.pop(row.entity_id, None)
            self.world.put(None, row.entity_id)
        else:
            self._states[row.entity_id] = (row.kind, state)
            where = entity.position if entity is not None else None
            self.world.put(past_entity(row.entity_id, row.kind, state, where), row.entity_id)
        self._evaluate(row.entity_id, row.ts, children=True)

    def _position(self, sample: HistorySample) -> None:
        if sample.entity_id not in self.world.store:
            return  # nothing known of it yet: its keyframe will say
        self.world.moves[sample.entity_id] = sample.position
        shown = self.world.shown.get(sample.entity_id)
        view = self.world.view
        steady = (
            shown is not None
            and shown.position.floor == sample.position.floor
            and not view.spec.filters.zones
            and view.spec.filters.where is None
            and not self.world.store.children(sample.entity_id)
        )
        if steady and shown is not None:
            # Moving on its floor: a track point (the entity shown keeps its first position;
            # it is presented again, where it is then, when it changes otherwise).
            self._track(shown.id, sample.position)
            return
        counted = self.world.counted.get(sample.entity_id)
        if (
            shown is None
            and counted is None
            and sample.position.floor not in view.floors
            and not self.world.store.children(sample.entity_id)
        ):
            return  # neither shown nor counted, and still where the view does not look
        if counted is not None and not self.world.store.children(sample.entity_id):
            place = Counted(sample.position.floor, self.world.locate(sample.position))
            if place == counted and not view.spec.filters.where and not view.spec.filters.zones:
                return  # a person counted in the same places
        self._evaluate(sample.entity_id, sample.position.ts_source, children=True, moved=True)

    def _evaluate(
        self, entity_id: str, at: datetime, *, children: bool = False, moved: bool = False
    ) -> None:
        world = self.world
        ids = [entity_id, *(world.store.children(entity_id) if children else ())]
        touched: list[str] = []
        for each in ids:
            before = world.shown.get(each)
            before_count = world.counted.get(each)
            outcome = world.evaluate(each, at)
            Replayer._set(world, each, outcome)
            after = world.shown.get(each)
            if after is not None and (before is None or _differs(before, after, moved)):
                self.changes.append(ReplayChange(ts=at, entity=after))
                touched.append(each)
            elif after is not None and moved:
                self._track(after.id, after.position)
            elif before is not None:
                self.changes.append(ReplayChange(ts=at, removed=before.id))
                touched.append(each)
            if world.counted.get(each) != before_count:
                self._counts(at)
        if touched:
            self._relink(at, touched)

    def _track(self, shown_id: str, position: Position) -> None:
        columns = self.tracks.get(shown_id)
        if columns is None:
            columns = self.tracks[shown_id] = _Columns()
        columns.add((position.ts_source - self._since).total_seconds(), position)

    def _relink(self, at: datetime, touched: list[str]) -> None:
        upserts, removed = self.world.relink(touched, self.world.cables_of(touched))
        if upserts or removed:
            self.changes.append(
                ReplayChange(ts=at, links=tuple(upserts), removed_links=tuple(removed))
            )

    def _counts(self, at: datetime) -> None:
        persons = self.world.persons()
        if persons != self._persons:
            self._persons = persons
            self.changes.append(ReplayChange(ts=at, persons=persons))

    def _link(self, row: EventRow) -> None:
        link_id = str(row.subject)
        if row.type == "link.removed":
            self.world.cables.pop(link_id, None)
        else:
            self.world.cables[link_id] = _record(row)
        upserts, removed = self.world.relink((), [link_id])
        if upserts or removed:
            self.changes.append(
                ReplayChange(ts=row.ts, links=tuple(upserts), removed_links=tuple(removed))
            )

    def _event(self, row: EventRow) -> None:
        if row.type in ALARM_TYPES and (marked := self.world.alarms.apply(row)) is not None:
            self._evaluate(marked, row.ts)  # its widget may show its alarms
        shown = self.world.shown.get(row.entity_id) if row.entity_id is not None else None
        if row.entity_id is not None and shown is None:
            return  # of an entity the view did not show then
        if _alarm_not_shown(row, self.replayer.view):
            return
        self.events.append(
            _timeline_event(row, shown.id if shown is not None else None, self.replayer.view)
        )


def _alarm_not_shown(row: EventRow, view: LiveView) -> bool:
    """An alarm's event the view does not show: never to share links (as live); a place's
    alarm off the view's floors or out of its `zones` filter. An entity's alarm goes with
    its entity, shown then or not."""
    if not row.type.startswith("alarm."):
        return False
    if view.anonymous:
        return True
    if row.entity_id is not None:
        return False
    place, floor = row.data.get("subject"), row.data.get("floor")
    if floor not in view.floors:
        return True
    zones = view.zone_filter or frozenset(view.spec.filters.zones)
    return bool(view.spec.filters.zones) and place not in zones


def _timeline_event(row: EventRow, shown_id: str | None, view: LiveView) -> ReplayEvent:
    data = {k: v for k, v in row.data.items() if k not in PRIVATE}
    return ReplayEvent(
        ts=row.ts,
        type=row.type,
        entity_id=shown_id,
        subject=row.subject,
        data=view.event_data(row.type, data),  # people as the view shows them
    )


class _Replay:
    """Entities' states over a range, asked for in time order."""

    def __init__(self, rows: Iterable[StateRow]) -> None:
        self._rows: dict[str, deque[StateRow]] = {}
        self._states: dict[str, tuple[str, dict[str, Any] | None]] = {}
        self.add(rows)

    def add(self, rows: Iterable[StateRow]) -> None:
        for row in rows:
            self._rows.setdefault(row.entity_id, deque()).append(row)

    def at(self, entity_id: str, at: datetime) -> tuple[str, dict[str, Any]] | None:
        rows = self._rows.get(entity_id, deque())
        kind, state = self._states.get(entity_id, ("", None))
        while rows and rows[0].ts <= at:
            row = rows.popleft()
            kind, state = row.kind, rebuild(state, row)
        self._states[entity_id] = (kind, state)
        return (kind, state) if state is not None else None


class _Places:
    """Entities' positions over a range, asked for in time order."""

    def __init__(self, samples: Iterable[HistorySample]) -> None:
        self._samples: dict[str, deque[HistorySample]] = {}
        self._last: dict[str, Position] = {}
        self.add(samples)

    def add(self, samples: Iterable[HistorySample]) -> None:
        for sample in samples:
            self._samples.setdefault(sample.entity_id, deque()).append(sample)

    def at(self, entity_id: str, at: datetime) -> Position | None:
        samples = self._samples.get(entity_id, deque())
        while samples and samples[0].position.ts_source <= at:
            self._last[entity_id] = samples.popleft().position
        return self._last.get(entity_id)


@dataclass(slots=True)
class _Columns:
    t: list[float] = field(default_factory=list)
    x: list[float] = field(default_factory=list)
    y: list[float] = field(default_factory=list)
    z: list[float] = field(default_factory=list)
    theta: list[float | None] = field(default_factory=list)
    floor: list[str] = field(default_factory=list)

    def add(self, t: float, p: Position) -> None:
        self.t.append(round(t, 3))
        self.x.append(round(p.x, 2))
        self.y.append(round(p.y, 2))
        self.z.append(round(p.z, 2))
        self.theta.append(round(p.theta, 3) if p.theta is not None else None)
        self.floor.append(p.floor)

    def track(self) -> Track:
        # From positions already checked: no need to validate them again.
        return Track.model_construct(
            t=tuple(self.t),
            x=tuple(self.x),
            y=tuple(self.y),
            z=tuple(self.z),
            theta=tuple(self.theta),
            floor=tuple(self.floor),
        )


def _state_of(entity: Entity) -> dict[str, Any]:
    return {
        "source": entity.source,
        "status": entity.status,
        "tags": list(entity.tags),
        "parent": entity.parent,
        "attributes": dict(entity.attributes),
        "position": entity.position.model_dump(mode="json") if entity.position else None,
    }


def _differs(before: LiveEntity, after: LiveEntity, moved: bool) -> bool:
    """Whether a shown entity changed otherwise than by moving on its floor."""
    if not moved or before.position.floor != after.position.floor:
        return before != after
    return before.model_copy(update={"position": after.position}) != after
