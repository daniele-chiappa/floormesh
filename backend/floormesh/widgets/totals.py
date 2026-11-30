"""Hourly totals (ADR-0048): counters' growth by the hour, kept for years.

A widget declares counters (`totals:`, energy from a meter, pieces from a
workbench); the engine reads them from its entities as they change and spreads
each growth over the hours between two readings, in proportion to time, so that
an hour's total does not depend on where readings fall. A counter that goes back to
less than half was reset (or replaced) and grows again from zero; going back less, a
reading was off: it did not grow, and carries on from the higher reading.

Each hour also says how much of it was covered: the time between readings at
most `gap` apart. A growth spread over a longer hole keeps the sums right without
claiming the hole was measured; a hole longer than `max_spread` starts the counter
again. An entity its source reports without a change counts as read then: a
counter that stands still is not a silent one.

The engine keeps each counter's last reading, and the increments of the hours
until they are written: added to the rows already there (`TotalsSink.add`), with
the last reading in its hour's row, so that a restart carries on from it. People's
entities have none.
"""

import math
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from typing import Final, Literal, Protocol
from zoneinfo import ZoneInfo

import structlog

from floormesh.core.entity import Entity
from floormesh.core.expressions import entity_context
from floormesh.core.types import utc_now
from floormesh.widgets.metrics import counter_growth, glitch
from floormesh.widgets.models import TotalSpec

log = structlog.get_logger(__name__)

HOUR: Final = timedelta(hours=1)
GAP: Final = timedelta(minutes=15)
"""Readings further apart than this leave a hole in the hours between them."""

MAX_SPREAD: Final = timedelta(days=7)
"""A hole longer than this is not spread: the counter starts again."""

PERSON_KINDS: Final = frozenset({"person"})

type Span = Literal["day", "week", "month"]
"""What `TotalsSink.daily` adds days up into: a day, a week from Monday, a month."""


def hour_of(at: datetime) -> datetime:
    """The start of the UTC hour `at` falls in."""
    return at.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def hours_between(start: datetime, end: datetime) -> Iterator[tuple[datetime, float]]:
    """The hours `[start, end)` overlaps, with how many of its seconds fall in each."""
    hour = hour_of(start)
    while hour < end:
        following = hour + HOUR
        seconds = (min(end, following) - max(start, hour)).total_seconds()
        if seconds > 0:
            yield hour, seconds
        hour = following


@dataclass(frozen=True, slots=True)
class TotalRow:
    """A counter's growth in one hour, or an increment of it."""

    entity_id: str
    total: str
    ts: datetime
    """The hour's start (UTC)."""

    kind: str
    growth: float
    readings: int
    covered: float
    """Seconds of the hour between readings at most `gap` apart."""

    last_at: datetime | None = None
    last_value: float | None = None
    """The counter's last reading, on the row of the hour it falls in."""


@dataclass(frozen=True, slots=True)
class LastReading:
    entity_id: str
    total: str
    kind: str
    at: datetime
    value: float


class TotalsSink(Protocol):
    async def add(self, rows: Sequence[TotalRow]) -> None:
        """Add increments to the hours' rows, made when missing; a row keeps the later of
        its last reading and the increment's."""
        ...

    async def last_readings(self, since: datetime) -> list[LastReading]:
        """Each counter's last reading, of those read since `since`."""
        ...

    async def between(
        self,
        start: datetime,
        end: datetime,
        entity_ids: Collection[str] | None = None,
        totals: Collection[str] | None = None,
    ) -> list[TotalRow]:
        """The rows of the hours in `[start, end)`, by entity, total and hour."""
        ...

    async def firsts(self) -> dict[tuple[str, str], datetime]:
        """Each counter's first hour kept: (entity, total) → hour."""
        ...

    async def first(self, entity_ids: Collection[str], total: str) -> datetime | None:
        """The first hour kept of any of these entities' `total`."""
        ...

    async def daily(
        self,
        start: datetime,
        end: datetime,
        entity_ids: Collection[str],
        zone: str,
        by: Span = "day",
    ) -> list[TotalRow]:
        """The rows of `[start, end)` added up by day in time zone `zone`, or by week or
        month (a period may come in more than one row: the parts of days at the edges on
        their own): each row's `ts` the midnight there (in UTC) of its first day, no last
        reading."""
        ...


def _add_up(row: TotalRow, other: TotalRow) -> TotalRow:
    """Two hours of a counter as one span: growth, readings and covered added up."""
    return replace(
        row,
        growth=row.growth + other.growth,
        readings=row.readings + other.readings,
        covered=row.covered + other.covered,
    )


def merge(row: TotalRow, increment: TotalRow) -> TotalRow:
    """A row with an increment added, as `TotalsSink.add` does."""
    later = increment.last_at is not None and (
        row.last_at is None or increment.last_at > row.last_at
    )
    return replace(
        row,
        kind=increment.kind,
        growth=row.growth + increment.growth,
        readings=row.readings + increment.readings,
        covered=min(HOUR.total_seconds(), row.covered + increment.covered),
        last_at=increment.last_at if later else row.last_at,
        last_value=increment.last_value if later else row.last_value,
    )


class InMemoryTotals:
    """Hourly totals in memory: for tests, and a server without a database."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str, datetime], TotalRow] = {}

    async def add(self, rows: Sequence[TotalRow]) -> None:
        for row in rows:
            key = (row.entity_id, row.total, row.ts)
            before = self.rows.get(key)
            self.rows[key] = row if before is None else merge(before, row)

    async def last_readings(self, since: datetime) -> list[LastReading]:
        last: dict[tuple[str, str], TotalRow] = {}
        for (entity_id, total, _), row in sorted(self.rows.items(), key=lambda item: item[0][2]):
            if row.ts >= hour_of(since) and row.last_at is not None and row.last_value is not None:
                last[(entity_id, total)] = row
        return [
            LastReading(r.entity_id, r.total, r.kind, r.last_at, r.last_value)
            for r in last.values()
            if r.last_at is not None and r.last_value is not None
        ]

    async def between(
        self,
        start: datetime,
        end: datetime,
        entity_ids: Collection[str] | None = None,
        totals: Collection[str] | None = None,
    ) -> list[TotalRow]:
        return [
            row
            for key, row in sorted(self.rows.items())
            if start <= key[2] < end
            and (entity_ids is None or key[0] in entity_ids)
            and (totals is None or key[1] in totals)
        ]

    async def daily(
        self,
        start: datetime,
        end: datetime,
        entity_ids: Collection[str],
        zone: str,
        by: Span = "day",
    ) -> list[TotalRow]:
        site = ZoneInfo(zone)
        days: dict[tuple[str, str, date], TotalRow] = {}
        for row in await self.between(start, end, entity_ids):
            day = row.ts.astimezone(site).date()
            midnight = datetime.combine(day, time(), tzinfo=site).astimezone(UTC)
            added = TotalRow(row.entity_id, row.total, midnight, row.kind, row.growth,
                             row.readings, row.covered)  # fmt: skip
            span = (
                day
                if by == "day"
                else day - timedelta(days=day.weekday())
                if by == "week"
                else day.replace(day=1)
            )
            key = (row.entity_id, row.total, span)  # its first day's `ts`: rows come in order
            days[key] = added if key not in days else _add_up(days[key], added)
        return sorted(days.values(), key=lambda r: (r.entity_id, r.total, r.ts))

    async def firsts(self) -> dict[tuple[str, str], datetime]:
        found: dict[tuple[str, str], datetime] = {}
        for entity_id, total, ts in self.rows:
            if (entity_id, total) not in found or ts < found[(entity_id, total)]:
                found[(entity_id, total)] = ts
        return found

    async def first(self, entity_ids: Collection[str], total: str) -> datetime | None:
        wanted = set(entity_ids)
        return min(
            (ts for entity_id, kept, ts in self.rows if entity_id in wanted and kept == total),
            default=None,
        )


@dataclass(slots=True)
class _Counter:
    kind: str
    at: datetime
    value: float


@dataclass(slots=True)
class _Pending:
    kind: str
    growth: float = 0.0
    readings: int = 0
    covered: float = 0.0


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


class TotalsEngine:
    def __init__(
        self,
        totals_of: Callable[[Entity], Sequence[TotalSpec]],
        sink: TotalsSink,
        *,
        seen: Callable[[str], datetime | None] | None = None,
        current: Callable[[str], Entity | None] | None = None,
        gap: timedelta = GAP,
        max_spread: timedelta = MAX_SPREAD,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        """`totals_of` gives an entity's counters (its widget's `totals`); `seen` when its
        source last reported it, changed or not, and `current` what it is now."""
        self._totals_of = totals_of
        self.sink = sink
        self._seen = seen
        self._current = current
        self.gap = gap
        self.max_spread = max_spread
        self._clock = clock
        self._counters: dict[tuple[str, str], _Counter] = {}
        self._pending: dict[tuple[str, str, datetime], _Pending] = {}
        self._read_since_taken: set[tuple[str, str]] = set()

    @property
    def counters(self) -> int:
        return len(self._counters)

    @property
    def pending(self) -> int:
        return len(self._pending)

    def restore(self, readings: Iterable[LastReading]) -> None:
        """Carry on from the counters' last readings (written before a restart)."""
        for reading in readings:
            key = (reading.entity_id, reading.total)
            known = self._counters.get(key)
            if known is None or reading.at > known.at:
                self._counters[key] = _Counter(reading.kind, reading.at, reading.value)

    def observe(self, entity: Entity, at: datetime) -> None:
        """An entity was reported at `at`: read its counters."""
        if entity.kind in PERSON_KINDS:
            return
        specs = self._totals_of(entity)
        if not specs:
            return
        context = entity_context(entity)
        for spec in specs:
            value = _number(spec.of.evaluate(context))
            if value is not None:
                self._read(entity.id, entity.kind, spec.id, at, value)

    def _read(self, entity_id: str, kind: str, total: str, at: datetime, value: float) -> None:
        key = (entity_id, total)
        before = self._counters.get(key)
        if before is not None and at <= before.at:
            return  # out of order, or the same moment
        kept = before.value if before is not None and glitch(before.value, value) else value
        self._counters[key] = _Counter(kind, at, kept)
        self._read_since_taken.add(key)
        self._at(entity_id, kind, total, hour_of(at)).readings += 1
        if before is None:
            return
        span = (at - before.at).total_seconds()
        if at - before.at > self.max_spread:
            log.info("totals: a hole too long to spread", entity=entity_id, total=total)
            return
        grown = counter_growth(before.value, value)
        measured = at - before.at <= self.gap
        for hour, seconds in hours_between(before.at, at):
            pending = self._at(entity_id, kind, total, hour)
            pending.growth += grown * seconds / span
            if measured:
                pending.covered += seconds

    def _at(self, entity_id: str, kind: str, total: str, hour: datetime) -> _Pending:
        pending = self._pending.get((entity_id, total, hour))
        if pending is None:
            pending = self._pending[(entity_id, total, hour)] = _Pending(kind)
        return pending

    def tick(self, now: datetime) -> None:
        """Read again the entities their source reported since without a change; forget the
        counters silent past `max_spread`."""
        done: set[str] = set()
        for (entity_id, _), counter in list(self._counters.items()):
            if entity_id in done:
                continue
            seen = self._seen(entity_id) if self._seen is not None else None
            if seen is not None and seen > counter.at and self._current is not None:
                entity = self._current(entity_id)
                if entity is not None:
                    self.observe(entity, seen)
                    done.add(entity_id)
        for key, counter in list(self._counters.items()):
            if now - counter.at > self.max_spread and key not in self._read_since_taken:
                del self._counters[key]

    def take(self) -> list[TotalRow]:
        """The increments to write since the last time, with each counter read since
        then's last reading on the row of its hour."""
        rows = []
        for (entity_id, total, hour), pending in self._pending.items():
            counter = self._counters.get((entity_id, total))
            last = (
                counter
                if counter is not None
                and (entity_id, total) in self._read_since_taken
                and hour_of(counter.at) == hour
                else None
            )
            rows.append(
                TotalRow(
                    entity_id,
                    total,
                    hour,
                    pending.kind,
                    pending.growth,
                    pending.readings,
                    pending.covered,
                    last.at if last is not None else None,
                    last.value if last is not None else None,
                )
            )
        self._pending.clear()
        self._read_since_taken.clear()
        return rows

    def give_back(self, rows: Iterable[TotalRow]) -> None:
        """Increments that could not be written: add them to those waiting."""
        for row in rows:
            pending = self._at(row.entity_id, row.kind, row.total, row.ts)
            pending.growth += row.growth
            pending.readings += row.readings
            pending.covered += row.covered
            if row.last_at is not None:
                self._read_since_taken.add((row.entity_id, row.total))

    async def flush(self) -> int:
        """Write what waits; on failure it waits again. How many rows."""
        rows = self.take()
        if not rows:
            return 0
        try:
            await self.sink.add(rows)
        except BaseException:
            self.give_back(rows)
            raise
        return len(rows)
