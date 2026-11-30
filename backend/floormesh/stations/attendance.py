"""Attendance at time clocks (ADR-0025): badges in and out, and who is in, by place.

A time clock is a station of kind `time_clock`. Its reader reports each badge
it reads (`last_person`, `last_direction` `in` or `out`, `last_result` `ok` or
`rejected`, and `last_at`, when); every new reading publishes
`attendance.clock_in`, `attendance.clock_out` or `attendance.rejected`, for the
clock's entity, naming the person. From these the service keeps who is in,
and at which clock: a place counts as present the people who clocked in at
its clocks, and those of the places under it. Only counts leave it, as the
views' privacy allows: FloorMesh is not the attendance system, and who clocked
in is shown only as views show people.

At start, the service reads back the last day of clock-ins and clock-outs from
the history (or `max_presence`, if longer).

A clock-in with no clock-out counts for `max_presence` (16 h by default: a shift and
then some), then expires, as `attendance.cleared`: a clock-out forgotten or
a badge changed would otherwise be missing from every roll call for good. Whoever
runs an evacuation checks someone out by hand the same way.
"""

from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from typing import Final, Literal

import structlog

from floormesh.core.bus import EventBus, Subscription
from floormesh.core.entity import Entity
from floormesh.core.events import (
    AttendanceCleared,
    AttendanceClockIn,
    AttendanceClockOut,
    AttendanceEvent,
    AttendanceRejected,
    EntityUpdated,
)
from floormesh.core.places import PlaceTree

log = structlog.get_logger(__name__)

CLOCK_KINDS: Final = frozenset({"time_clock"})

MAX_PRESENCE: Final = timedelta(hours=16)
"""How long a clock-in counts with no clock-out, by default."""


def reading(clock: Entity) -> tuple[str, str, str, str] | None:
    """What the clock read last: (person, direction, result, when), if it read anything."""
    attributes = clock.attributes
    person, when = attributes.get("last_person"), attributes.get("last_at")
    if not isinstance(person, str) or not person or when in (None, ""):
        return None
    direction = str(attributes.get("last_direction") or "in")
    result = str(attributes.get("last_result") or "ok")
    return person, direction, result, str(when)


def event_of(clock: Entity, at: datetime) -> AttendanceEvent | None:
    """The event of the clock's last reading."""
    read = reading(clock)
    if read is None:
        return None
    person, direction, result, when = read
    way: Literal["in", "out"] = "out" if direction == "out" else "in"
    if result != "ok":
        reason = clock.attributes.get("last_reason")
        return AttendanceRejected(
            ts=at,
            entity_id=clock.id,
            person=person,
            direction=way,
            read_at=when,
            reason=str(reason) if reason else None,
        )
    kind = AttendanceClockOut if way == "out" else AttendanceClockIn
    return kind(ts=at, entity_id=clock.id, person=person, direction=way, read_at=when)


class AttendanceService:
    def __init__(
        self,
        bus: EventBus,
        *,
        clock: Callable[[], datetime],
        max_presence: timedelta = MAX_PRESENCE,
    ) -> None:
        self._bus = bus
        self._clock = clock
        self.max_presence = max_presence
        self._present: dict[str, tuple[str, datetime]] = {}
        """Who is in: person → the clock they clocked in at, and when."""
        self._seen: dict[str, tuple[str, str, str, str]] = {}
        self._events: Subscription | None = None

    def start(self) -> None:
        self._events = self._bus.subscribe(EntityUpdated, name="attendance")

    def restore(self, events: Iterable[AttendanceEvent]) -> None:
        """Clock-ins and clock-outs from the history, oldest first: who is in, and what each
        clock read last (a clock telling it again after a restart is not a new badge)."""
        for event in events:
            self._apply(event)
            if isinstance(event, AttendanceCleared):
                continue  # not a clock's reading
            result = "rejected" if isinstance(event, AttendanceRejected) else "ok"
            self._seen[event.entity_id] = (
                event.person,
                event.direction,
                result,
                event.read_at or "",
            )

    def _apply(self, event: AttendanceEvent) -> None:
        if isinstance(event, AttendanceClockIn):
            self._present[event.person] = (event.entity_id, event.ts)
        elif isinstance(event, AttendanceClockOut | AttendanceCleared):
            self._present.pop(event.person, None)

    def step(self) -> list[AttendanceEvent]:
        """Readings new since the last step: published, and who is in kept up to date."""
        published = []
        events = self._events.drain() if self._events is not None else []
        for update in events:
            if not isinstance(update, EntityUpdated) or update.entity.kind not in CLOCK_KINDS:
                continue
            clock = update.entity
            read = reading(clock)
            if read is None or self._seen.get(clock.id) == read:
                continue
            self._seen[clock.id] = read
            event = event_of(clock, update.ts)
            if event is None:
                continue
            self._apply(event)
            self._bus.publish(event)
            published.append(event)
        return published + self._expire()

    def _expire(self) -> list[AttendanceEvent]:
        """Those in for longer than `max_presence`: no longer counted."""
        now = self._clock()
        expired: list[AttendanceEvent] = []
        for person, (clock_id, since) in list(self._present.items()):
            if now - since < self.max_presence:
                continue
            del self._present[person]
            event = AttendanceCleared(
                ts=now, entity_id=clock_id, person=person, reason="expired", since=since
            )
            self._bus.publish(event)
            expired.append(event)
        return expired

    def check_out(self, person: str, by: str | None) -> AttendanceCleared | None:
        """No longer counted, as someone says (`None`: they were not in)."""
        found = self._present.pop(person, None)
        if found is None:
            return None
        clock_id, since = found
        event = AttendanceCleared(
            ts=self._clock(),
            entity_id=clock_id,
            person=person,
            reason="by_hand",
            since=since,
            by=by,
        )
        self._bus.publish(event)
        return event

    @property
    def present(self) -> dict[str, str]:
        """Who is in: person → the clock they clocked in at."""
        return {person: clock_id for person, (clock_id, _) in self._present.items()}

    def since(self, person: str) -> datetime | None:
        """When they clocked in, if they are in."""
        found = self._present.get(person)
        return found[1] if found is not None else None

    def by_place(
        self,
        tree: PlaceTree,
        membership: Callable[[str], frozenset[str]],
        clock_ids: Iterable[str] = (),
    ) -> dict[str, int]:
        """How many people are in, by place: those who clocked in at its clocks, or at the
        clocks of the places under it; 0 for the places of `clock_ids` nobody is in at."""
        clocks: dict[str, frozenset[str]] = {c: tree.holding(membership(c)) for c in clock_ids}
        counts: dict[str, int] = dict.fromkeys(set().union(*clocks.values()), 0)
        for clock_id, _ in self._present.values():
            if clock_id not in clocks:
                clocks[clock_id] = tree.holding(membership(clock_id))
            for place in clocks[clock_id]:
                counts[place] = counts.get(place, 0) + 1
        return counts
