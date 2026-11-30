"""The time an entity spends in each state, kept by the hour (ADR-0055).

For each entity whose widget declares `oee`, the engine knows the state it is in (it
runs, is set up, is stopped by a problem, for a reason, or none of these) and since
when. As time passes, every few seconds and at each change, it gives the time to that
state, by the hour (UTC), and to the time planned: only the time in shifts and out of
planned stops of the entity's place counts. A state lasts until it changes; while the
server is down nothing is given. Short stops (`micro_stop`) are given to run time once
they end, and to `oee.micro`: a loss of performance, not of availability.

It also keeps the time the pieces made should have taken (`oee.ideal`): each growth of
the pieces' counter times the ideal cycle of then, spread over the hours as counters'
growth is (ADR-0048).

A stop's reason counts for all its time: said while it lasts (by its source) or
afterwards (by someone, `move`), the time already given moves to it. Each stop is noted
(`take_notes`): when it began and ended, and its reason, for the stops' journal.

What it gives goes into `hourly_totals` as totals of their own (`oee.planned`,
`oee.run`, `oee.setup`, `oee.stop`, `oee.stop.<reason>`, `oee.micro`, `oee.ideal`):
seconds. It also keeps, in memory, the sums of the current shift and of the last hour,
minute by minute, with the pieces and the scrap: the entity's live OEE (`live`). They
begin when the server does: the shift's, after a restart, is the part since.
"""

import math
import uuid
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final

from floormesh.core.entity import Entity
from floormesh.core.expressions import entity_context
from floormesh.core.shifts import Schedule
from floormesh.oee.figures import Figures, live
from floormesh.oee.names import (
    IDEAL,
    MICRO,
    PIECES,
    PLANNED,
    RUN,
    SCRAP,
    SETUP,
    STOP,
    reason_key,
    stop_total,
    stopped,
)
from floormesh.oee.stops import StopNote
from floormesh.widgets.metrics import counter_growth, glitch
from floormesh.widgets.models import OEE_METRICS, OeeSpec, TotalSpec
from floormesh.widgets.totals import (
    MAX_SPREAD,
    PERSON_KINDS,
    LastReading,
    TotalRow,
    hour_of,
    hours_between,
)

__all__ = [
    "IDEAL",
    "MICRO",
    "PLANNED",
    "RUN",
    "SETUP",
    "LiveMetrics",
    "OeeEngine",
    "Producing",
    "reason_key",
]

MINUTE: Final = timedelta(minutes=1)
HOUR: Final = timedelta(hours=1)

type LiveMetrics = Mapping[str, float | None]


@dataclass(frozen=True, slots=True)
class Producing:
    """An entity's widget, as the engine needs it."""

    widget: str
    oee: OeeSpec
    pieces: TotalSpec
    scrap: TotalSpec | None = None


@dataclass(slots=True)
class _Counter:
    at: datetime | None = None
    value: float | None = None


@dataclass(slots=True)
class _Live:
    """What the current shift and the last hour add up to, minute by minute."""

    shift: datetime | None = None
    """The start of the shift being added up; `None`: out of shifts."""

    in_shift: Figures = field(default_factory=Figures)
    minutes: deque[tuple[datetime, Figures]] = field(default_factory=deque)


@dataclass(slots=True)
class _Tracked:
    widget: str
    kind: str
    since: datetime
    state: str | None
    """The total its time goes to now: `oee.run`, `oee.setup`, `oee.stop[.reason]`."""

    began: datetime | None = None
    """When it was first followed: the time before it is in no state."""

    stopped_at: datetime | None = None
    """When a stop shorter than `micro_stop` so far began: its time waits."""

    stop: uuid.UUID | None = None
    stop_began: datetime | None = None
    """The stop it is in, and when it began."""

    given: str | None = None
    """The reason someone gave the stop it is in, while its source says none."""

    pieces: _Counter = field(default_factory=_Counter)
    scrap: _Counter = field(default_factory=_Counter)
    live: _Live = field(default_factory=_Live)


class OeeEngine:
    def __init__(
        self,
        producing_of: Callable[[Entity], Producing | None],
        schedule_of: Callable[[str], Schedule | None],
    ) -> None:
        """`producing_of` gives an entity's widget's `oee` (or `None`); `schedule_of` the
        calendar of the place it is in (none: it works all the time)."""
        self._producing_of = producing_of
        self._schedule_of = schedule_of
        self._tracked: dict[str, _Tracked] = {}
        self._specs: dict[str, Producing] = {}
        self._pending: dict[tuple[str, str, datetime], tuple[str, float]] = {}
        self._restored: dict[tuple[str, str], tuple[datetime, float]] = {}
        self._notes: list[StopNote] = []

    @property
    def tracked(self) -> int:
        return len(self._tracked)

    def restore(self, readings: Iterable[LastReading]) -> None:
        """The pieces' and scrap's counters' last readings before a restart (as the totals
        keep them): of what was made since, what falls in the time the entity is followed
        again counts; the rest was made while its states were not known, and its ideal time
        would weigh on a run time it is not in (the widget's totals keep the pieces)."""
        for reading in readings:
            self._restored[(reading.entity_id, reading.total)] = (reading.at, reading.value)

    def observe(self, entity: Entity, at: datetime) -> None:
        """An entity was reported at `at`: give the time since to the state it was in, and
        note the state it is in now."""
        found = self._producing_of(entity) if entity.kind not in PERSON_KINDS else None
        tracked = self._tracked.get(entity.id)
        if found is None:
            if tracked is not None:
                self.forget(entity.id, at)
            return
        context = entity_context(entity)
        state = self._state(found.oee, context)
        if tracked is not None and state == STOP and tracked.given is not None:
            state = stop_total(tracked.given)  # its source says none: the one given stays
        if tracked is None or tracked.widget != found.widget:
            if tracked is not None:
                self.forget(entity.id, at)
            tracked = self._tracked[entity.id] = _Tracked(
                found.widget, entity.kind, at, state, began=at
            )
            self._specs[entity.id] = found
            for counter, spec in ((tracked.pieces, found.pieces), (tracked.scrap, found.scrap)):
                if spec is not None and (kept := self._restored.pop((entity.id, spec.id), None)):
                    counter.at, counter.value = kept
            self._shift(entity.id, tracked, at)
            if stopped(state):
                self._began(entity.id, tracked, state, at)
        else:
            if at > tracked.since:
                self._give(entity.id, tracked, at)
                tracked.since = at
            if state != tracked.state:  # (a change told late counts from where time is)
                self._changed(entity.id, tracked, state, tracked.since)
        self._count(entity.id, tracked, found, context, at)

    def forget(self, entity_id: str, at: datetime) -> None:
        """The entity is gone (or no longer produces): its time up to `at` given."""
        tracked = self._tracked.pop(entity_id, None)
        self._specs.pop(entity_id, None)
        if tracked is not None and at > tracked.since:
            self._give(entity_id, tracked, at)
        if tracked is not None and tracked.stop is not None:
            self._notes.append(StopNote("ended", tracked.stop, entity_id, at))

    def tick(self, now: datetime) -> None:
        """Give the time passed since to the states the entities are in."""
        for entity_id, tracked in self._tracked.items():
            if now > tracked.since:
                self._give(entity_id, tracked, now)
                tracked.since = now
            self._shift(entity_id, tracked, now)
            minutes = tracked.live.minutes
            while minutes and minutes[0][0] < now - HOUR:  # the minutes of the last hour
                minutes.popleft()

    def live(self, entity_id: str, now: datetime) -> LiveMetrics:
        """The entity's live OEE: its current shift's (`oee` and its three ratios, `None`
        out of shifts), and its last hour's (`oee_hour`); the seconds the stop it is in has
        gone without a reason (`unexplained`: `None` when not stopped, or with one); nothing
        for an entity without `oee`."""
        tracked = self._tracked.get(entity_id)
        if tracked is None:
            return {}
        shift = live(tracked.live.in_shift) if tracked.live.shift is not None else {}
        hour = Figures()
        for _, minute in tracked.live.minutes:
            hour.add(minute)
        unexplained = None
        if tracked.stop_began is not None and tracked.state == STOP:
            unexplained = float(max(0, round((now - tracked.stop_began).total_seconds())))
        return {name: shift.get(name) for name in OEE_METRICS[:4]} | {
            "oee_hour": hour.oee,
            "unexplained": unexplained,
        }

    def take_notes(self) -> list[StopNote]:
        """What happened to stops since the last time, in order."""
        notes, self._notes = self._notes, []
        return notes

    def pending(self, entity_id: str) -> list[StopNote]:
        """An entity's notes not taken yet, in order: what the stops kept do not say yet."""
        return [note for note in self._notes if note.entity_id == entity_id]

    def give_notes_back(self, notes: list[StopNote]) -> None:
        self._notes[:0] = notes

    def note_reason(
        self, entity_id: str, stop: uuid.UUID, reason: str, by: str, at: datetime
    ) -> None:
        """A stop that ended was given a reason (its time moved with `move`)."""
        self._notes.append(StopNote("reason", stop, entity_id, at, reason, given_by=by))

    def current_stop(self, entity_id: str) -> tuple[uuid.UUID, datetime] | None:
        """The stop an entity is in, and when it began."""
        tracked = self._tracked.get(entity_id)
        if tracked is None or tracked.stop is None or tracked.stop_began is None:
            return None
        return tracked.stop, tracked.stop_began

    def give_reason(
        self, entity_id: str, stop: uuid.UUID, reason: str, by: str, at: datetime
    ) -> bool:
        """Someone gave the stop an entity is in a reason: its time so far moves to it, and
        what follows goes to it while its source says none. `False`: it is not in it."""
        tracked = self._tracked.get(entity_id)
        if tracked is None or tracked.stop != stop:
            return False
        if at > tracked.since:
            self._give(entity_id, tracked, at)
            tracked.since = at
        tracked.given = reason
        self._reasoned(entity_id, tracked, stop_total(reason), at, by)
        return True

    def move(
        self,
        entity_id: str,
        kind: str,
        start: datetime,
        end: datetime,
        old: str,
        new: str,
    ) -> None:
        """The time `[start, end)` of a stop, given to `old`, moves to `new`: by the hour,
        in productive time, as it was given."""
        if old == new or end <= start:
            return
        schedule = self._schedule_of(entity_id)
        spans = schedule.productive(start, end) if schedule is not None else [(start, end)]
        for a, b in spans:
            for hour, seconds in hours_between(a, b):
                for total, value in ((old, -seconds), (new, seconds)):
                    key = (entity_id, total, hour)
                    before = self._pending.get(key)
                    self._pending[key] = (kind, value + (before[1] if before else 0.0))

    def take(self) -> list[TotalRow]:
        """The seconds given since the last time, as increments of hourly totals."""
        rows = [
            TotalRow(entity_id, total, hour, kind, seconds, 0, seconds)
            for (entity_id, total, hour), (kind, seconds) in self._pending.items()
        ]
        self._pending.clear()
        return rows

    def give_back(self, rows: Iterable[TotalRow]) -> None:
        """Increments that could not be written: they wait again."""
        for row in rows:
            key = (row.entity_id, row.total, row.ts)
            before = self._pending.get(key)
            self._pending[key] = (row.kind, row.growth + (before[1] if before else 0.0))

    # --- what happens ----------------------------------------------------------------------

    @staticmethod
    def _state(oee: OeeSpec, context: Mapping[str, Any]) -> str | None:
        if oee.running.evaluate(context) is True:
            return RUN
        if oee.setup is not None and oee.setup.evaluate(context) is True:
            return SETUP
        if oee.stopped is not None and oee.stopped.evaluate(context) is True:
            reason = oee.reason.evaluate(context) if oee.reason is not None else None
            return stop_total(reason_key(reason))
        return None

    def _shift(self, entity_id: str, tracked: _Tracked, now: datetime) -> None:
        """The shift being added up: a new one starts again from nothing."""
        schedule = self._schedule_of(entity_id)
        shift = schedule.shift_at(now) if schedule is not None else None
        start = shift.start if shift is not None else None
        if start != tracked.live.shift:
            tracked.live.shift = start
            tracked.live.in_shift = Figures()

    def _changed(self, entity_id: str, tracked: _Tracked, state: str | None, at: datetime) -> None:
        """A state ends: a short stop's time, kept waiting, goes to run time; a stop that
        was not short, to the stop."""
        micro = self._specs[entity_id].oee.micro_stop
        if state is not None and stopped(tracked.state) and stopped(state):
            # The same stop, its reason said by its source: all its time goes to it.
            self._reasoned(entity_id, tracked, state, at, "source")
            return
        if tracked.stopped_at is not None and stopped(tracked.state):
            waited = tracked.stopped_at
            tracked.stopped_at = None
            if at - waited < micro:
                self._spread(entity_id, tracked, waited, at, RUN, planned=False)
                self._spread(entity_id, tracked, waited, at, MICRO, planned=False)
            else:
                self._spread(entity_id, tracked, waited, at, tracked.state, planned=False)
        if stopped(tracked.state) and tracked.stop is not None:
            self._notes.append(StopNote("ended", tracked.stop, entity_id, at))
            tracked.stop = tracked.stop_began = tracked.given = None
        tracked.state = state
        if stopped(state):
            self._began(entity_id, tracked, state, at)

    def _began(self, entity_id: str, tracked: _Tracked, state: str | None, at: datetime) -> None:
        """A stop begins: noted, and its time kept waiting while it may be short."""
        tracked.stop = uuid.uuid4()
        tracked.stop_began = at
        if self._specs[entity_id].oee.micro_stop > timedelta(0):
            tracked.stopped_at = at
        reason = _reason(state)
        self._notes.append(StopNote("began", tracked.stop, entity_id, at, reason))

    def _reasoned(
        self, entity_id: str, tracked: _Tracked, state: str, at: datetime, by: str
    ) -> None:
        """The stop it is in has a reason now: the time already given moves to it."""
        old = tracked.state
        tracked.state = state
        if tracked.stop is None or tracked.stop_began is None or old is None or old == state:
            return
        if tracked.stopped_at is None:  # (a short stop's time waits: nothing to move)
            self.move(entity_id, tracked.kind, tracked.stop_began, at, old, state)
        self._notes.append(
            StopNote("reason", tracked.stop, entity_id, at, _reason(state), given_by=by)
        )

    def _give(self, entity_id: str, tracked: _Tracked, until: datetime) -> None:
        start = tracked.since
        state = tracked.state
        if tracked.stopped_at is not None and stopped(state):
            micro = self._specs[entity_id].oee.micro_stop
            if until - tracked.stopped_at < micro:
                state = None  # its time waits: a short stop goes to run time when it ends
            else:  # no longer short: what waited, and what follows, go to the stop
                self._spread(entity_id, tracked, tracked.stopped_at, start, state, planned=False)
                tracked.stopped_at = None
        self._spread(entity_id, tracked, start, until, state, planned=True)

    def _spread(
        self,
        entity_id: str,
        tracked: _Tracked,
        start: datetime,
        end: datetime,
        state: str | None,
        *,
        planned: bool,
    ) -> None:
        if end <= start or (state is None and not planned):
            return
        schedule = self._schedule_of(entity_id)
        spans = schedule.productive(start, end) if schedule is not None else [(start, end)]
        for a, b in spans:
            for minute, seconds in minutes_between(a, b):
                if planned:
                    self._add(entity_id, tracked, PLANNED, minute, seconds)
                if state is not None:
                    self._add(entity_id, tracked, state, minute, seconds)

    def _count(
        self,
        entity_id: str,
        tracked: _Tracked,
        found: Producing,
        context: Mapping[str, Any],
        at: datetime,
    ) -> None:
        """The counters read: the pieces' growth since, times the ideal cycle (and the
        pieces and the scrap themselves, for the live sums)."""
        cycle = _number(found.oee.cycle_of.evaluate(context)) if found.oee.cycle_of else None
        if cycle is None or cycle <= 0:
            cycle = found.oee.cycle.total_seconds() if found.oee.cycle is not None else None
        for counter, spec, total in (
            (tracked.pieces, found.pieces, PIECES),
            (tracked.scrap, found.scrap, SCRAP),
        ):
            if spec is None:
                continue
            grown = _grown(counter, _number(spec.of.evaluate(context)), at)
            if grown is None:
                continue
            since, growth = grown
            began = tracked.began or since
            if since < began:  # in part made while not followed: no time in a state then
                if at <= began:
                    continue
                growth *= (at - began) / (at - since)
                since = began
            span = (at - since).total_seconds()
            for minute, seconds in minutes_between(since, at):
                share = growth * seconds / span
                self._live(tracked, total, minute, share)
                if total == PIECES and cycle is not None:
                    self._add(entity_id, tracked, IDEAL, minute, share * cycle)

    def _add(
        self, entity_id: str, tracked: _Tracked, total: str, minute: datetime, value: float
    ) -> None:
        key = (entity_id, total, hour_of(minute))
        before = self._pending.get(key)
        self._pending[key] = (tracked.kind, value + (before[1] if before else 0.0))
        self._live(tracked, total, minute, value)

    @staticmethod
    def _live(tracked: _Tracked, total: str, minute: datetime, value: float) -> None:
        sums = tracked.live
        if sums.shift is not None and minute + MINUTE > sums.shift:
            sums.in_shift.take(total, value)
        if sums.minutes and sums.minutes[-1][0] == minute:
            sums.minutes[-1][1].take(total, value)
        elif not sums.minutes or minute > sums.minutes[-1][0]:
            figures = Figures()
            figures.take(total, value)
            sums.minutes.append((minute, figures))
        else:  # a minute already left behind: rare (a growth spread over the past)
            for at, figures in sums.minutes:
                if at == minute:
                    figures.take(total, value)
                    break


def _reason(state: str | None) -> str | None:
    """A stop's total's reason: `oee.stop.material` → `material`."""
    if state is None or not stopped(state):
        return None
    return state[len(STOP) + 1 :] or None


def minutes_between(start: datetime, end: datetime) -> Iterator[tuple[datetime, float]]:
    """The minutes `[start, end)` overlaps (each by its start), with its seconds in each;
    `hours_between`, a minute at a time."""
    for hour, _ in hours_between(start, end):
        minute = max(start, hour).replace(second=0, microsecond=0)
        last = min(end, hour + HOUR)
        while minute < last:
            following = minute + MINUTE
            seconds = (min(last, following) - max(start, minute)).total_seconds()
            if seconds > 0:
                yield minute, seconds
            minute = following


def _grown(counter: _Counter, value: float | None, at: datetime) -> tuple[datetime, float] | None:
    """A counter's reading: when it was read before, and how much it grew since (`None`:
    no reading before, no growth, or a hole too long)."""
    if value is None or (counter.at is not None and at <= counter.at):
        return None
    before_at, before = counter.at, counter.value
    counter.at = at
    counter.value = before if before is not None and glitch(before, value) else value
    if before is None or before_at is None or at - before_at > MAX_SPREAD:
        return None
    growth = counter_growth(before, value)
    return (before_at, growth) if growth else None


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None
