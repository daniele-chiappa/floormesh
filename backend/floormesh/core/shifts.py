"""Shifts and planned stops (ADR-0026): when a place works, and when it stops on purpose.

A site's calendars (`shifts.yaml`) say, for places and the places under them,
on which days which shifts run and which stops are planned in them (breaks,
lunch, cleaning). A shift belongs to the day it starts on: a night shift from
22:00 to 06:00 on Monday runs into Tuesday. A place takes the calendar of its
own, or of the nearest place above it that has one, or the site's default (a
calendar naming no place); a place without any works all the time.

Metrics that count only productive time (`productive: true`) leave out what
happens outside shifts and in planned stops, so a coffee break does not lower
a bench's pieces an hour; `window: shift` starts with the shift.
"""

from bisect import bisect_right
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from pathlib import Path
from typing import Annotated, Final, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BeforeValidator, Field, field_validator, model_validator

from floormesh.core.model import ContractModel
from floormesh.core.types import Identifier
from floormesh.yamlio import load_yaml

type Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
WEEKDAYS: Final[tuple[Weekday, ...]] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MEMO: Final = 256
"""Answers a schedule keeps, of each kind, at most (more than a tick asks)."""


def _time_of_day(value: object) -> object:
    """`"06:00"` (and YAML's sexagesimal 360 for an unquoted 06:00) as a time."""
    if isinstance(value, int) and not isinstance(value, bool):
        return time(value // 60 % 24, value % 60)
    return value


TimeOfDay = Annotated[time, BeforeValidator(_time_of_day)]


class ShiftSpec(ContractModel):
    id: Identifier
    start: TimeOfDay
    end: TimeOfDay
    """Before `start`: the shift ends the next day."""


class StopSpec(ContractModel):
    """A planned stop: a break, lunch, cleaning."""

    id: Identifier
    start: TimeOfDay
    end: TimeOfDay
    shifts: tuple[Identifier, ...] = ()
    """The shifts it is planned in; empty: every shift."""


class CalendarSpec(ContractModel):
    id: Identifier
    places: tuple[Identifier, ...] = ()
    """Places it is for, and those under them; empty: the site's default."""

    days: tuple[Weekday, ...] = WEEKDAYS
    shifts: tuple[ShiftSpec, ...] = Field(min_length=1)
    stops: tuple[StopSpec, ...] = ()

    @model_validator(mode="after")
    def _known_shifts(self) -> Self:
        ids = {shift.id for shift in self.shifts}
        for stop in self.stops:
            if unknown := set(stop.shifts) - ids:
                raise ValueError(
                    f"calendar {self.id!r}, stop {stop.id!r}: unknown shift(s) "
                    f"{', '.join(sorted(unknown))}"
                )
        return self


def known_time_zone(value: str) -> str:
    """`value`, an IANA time zone this system knows (`Europe/Rome`); `ValueError` if not."""
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"unknown time zone {value!r}") from None
    return value


class ShiftsFile(ContractModel):
    """A site's `shifts.yaml`."""

    timezone: str = "UTC"
    calendars: tuple[CalendarSpec, ...] = ()

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        return known_time_zone(value)

    @model_validator(mode="after")
    def _one_calendar_a_place(self) -> Self:
        seen: set[str] = set()
        defaults = 0
        for calendar in self.calendars:
            defaults += not calendar.places
            if twice := seen & set(calendar.places):
                raise ValueError(f"place(s) {', '.join(sorted(twice))} in two calendars")
            seen.update(calendar.places)
        if defaults > 1:
            raise ValueError("one default calendar at most (one naming no place)")
        return self

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls.model_validate(load_yaml(path.read_text(encoding="utf-8")) or {})


@dataclass(frozen=True, slots=True)
class Period:
    """A shift or a stop, as it runs on one day."""

    id: str
    start: datetime
    end: datetime

    def holds(self, at: datetime) -> bool:
        return self.start <= at < self.end


def _start(span: tuple[datetime, datetime]) -> datetime:
    return span[0]


def _span(day: date, start: time, end: time, zone: tzinfo) -> tuple[datetime, datetime]:
    begin = datetime.combine(day, start, zone)
    finish = datetime.combine(day if end > start else day + timedelta(days=1), end, zone)
    return begin.astimezone(UTC), finish.astimezone(UTC)


class Schedule:
    """One calendar, in a time zone: the shifts and stops of any moment or range."""

    def __init__(self, calendar: CalendarSpec, zone: tzinfo) -> None:
        self.calendar = calendar
        self._zone = zone
        # Answers given: every entity of a place asks the same, each tick (ADR-0026).
        self._memo: dict[tuple[object, ...], tuple[Period, ...]] = {}
        self._shift_at: dict[datetime, Period | None] = {}
        self._productive: dict[tuple[datetime, datetime], list[tuple[datetime, datetime]]] = {}
        self._days_around: dict[date, list[tuple[datetime, datetime]]] = {}

    def _remember(
        self, key: tuple[object, ...], work: Callable[[], Iterable[Period]]
    ) -> tuple[Period, ...]:
        if (found := self._memo.get(key)) is None:
            if len(self._memo) >= MEMO:
                self._memo.clear()
            found = self._memo[key] = tuple(work())
        return found

    def _days(self, since: datetime, until: datetime) -> Iterable[date]:
        """Days whose shifts may run in `[since, until)`: from the day before `since`."""
        day = since.astimezone(self._zone).date() - timedelta(days=1)
        last = until.astimezone(self._zone).date()
        while day <= last:
            if WEEKDAYS[day.weekday()] in self.calendar.days:
                yield day
            day += timedelta(days=1)

    def shifts(self, since: datetime, until: datetime) -> list[Period]:
        found = [
            shift
            for day in self._days(since, until)
            for shift in self._shifts_on(day)
            if shift.start < until and shift.end > since
        ]
        return sorted(found, key=lambda p: p.start)

    def shift(self, shift_id: str, day: date) -> Period | None:
        """The shift `shift_id` as it runs on `day` (the day it starts), if it runs then."""
        if WEEKDAYS[day.weekday()] not in self.calendar.days:
            return None
        return next((p for p in self._shifts_on(day) if p.id == shift_id), None)

    def _shifts_on(self, day: date) -> tuple[Period, ...]:
        def work() -> Iterable[Period]:
            for shift in self.calendar.shifts:
                yield Period(shift.id, *_span(day, shift.start, shift.end, self._zone))

        return self._remember(("shifts", day), work)

    def stops(self, shift: Period) -> list[Period]:
        """The stops planned in a shift, within it."""
        return list(self._remember(("stops", shift), lambda: self._stops(shift)))

    def _stops(self, shift: Period) -> list[Period]:
        found = []
        local = shift.start.astimezone(self._zone)
        for stop in self.calendar.stops:
            if stop.shifts and shift.id not in stop.shifts:
                continue
            day = local.date()
            if stop.start < local.time():
                day += timedelta(days=1)  # after midnight, in a night shift
            start, end = _span(day, stop.start, stop.end, self._zone)
            start, end = max(start, shift.start), min(end, shift.end)
            if start < end:
                found.append(Period(stop.id, start, end))
        return sorted(found, key=lambda p: p.start)

    def shift_at(self, at: datetime) -> Period | None:
        if at not in self._shift_at:
            if len(self._shift_at) >= MEMO:
                self._shift_at.clear()
            self._shift_at[at] = next(
                (s for s in self.shifts(at, at + timedelta(seconds=1)) if s.holds(at)), None
            )
        return self._shift_at[at]

    def stop_at(self, at: datetime) -> Period | None:
        shift = self.shift_at(at)
        if shift is None:
            return None
        return next((s for s in self.stops(shift) if s.holds(at)), None)

    def productive(self, since: datetime, until: datetime) -> list[tuple[datetime, datetime]]:
        """The parts of `[since, until)` in a shift and in no planned stop."""
        key = (since, until)
        if key not in self._productive:
            if len(self._productive) >= MEMO:
                self._productive.clear()
            self._productive[key] = self._spans(since, until)
        return list(self._productive[key])

    def productive_at(self, at: datetime) -> bool:
        """Whether `at` is productive time: in a shift and in no planned stop (their ends
        included, as `productive` has them)."""
        spans = self._around(at)
        i = bisect_right(spans, at, key=_start) - 1
        return i >= 0 and at <= spans[i][1]

    def productive_seconds(self, since: datetime, until: datetime) -> float:
        """How much of `[since, until]` is productive time, in seconds."""
        if until <= since:
            return 0.0
        spans = self._around(since)
        if not spans or until > spans[-1][1]:
            spans = self.productive(since, until)  # beyond the days around: rare
        total = 0.0
        for a, b in spans[max(0, bisect_right(spans, since, key=_start) - 1) :]:
            if a >= until:
                break
            total += max(0.0, (min(b, until) - max(a, since)).total_seconds())
        return total

    def _around(self, at: datetime) -> list[tuple[datetime, datetime]]:
        """The productive time from the day before `at`'s to the day after (local days):
        spans in order, apart from each other."""
        day = at.astimezone(self._zone).date()
        if (found := self._days_around.get(day)) is None:
            if len(self._days_around) >= MEMO:
                self._days_around.clear()
            begin = datetime.combine(day - timedelta(days=1), time(0), self._zone)
            end = datetime.combine(day + timedelta(days=2), time(0), self._zone)
            found = []
            for a, b in sorted(self._spans(begin.astimezone(UTC), end.astimezone(UTC))):
                if found and a <= found[-1][1]:
                    found[-1] = (found[-1][0], max(found[-1][1], b))  # overlapping shifts
                else:
                    found.append((a, b))
            self._days_around[day] = found
        return found

    def _spans(self, since: datetime, until: datetime) -> list[tuple[datetime, datetime]]:
        spans: list[tuple[datetime, datetime]] = []
        for shift in self.shifts(since, until):
            at = max(shift.start, since)
            for stop in self.stops(shift):
                if stop.start > at:
                    spans.append((at, min(stop.start, until)))
                at = max(at, stop.end)
            end = min(shift.end, until)
            if at < end:
                spans.append((at, end))
        return [(a, b) for a, b in spans if a < b]


class ShiftCalendar:
    """A site's calendars, and which one each place takes."""

    def __init__(self, file: ShiftsFile | None = None) -> None:
        self.file = file or ShiftsFile()
        zone = ZoneInfo(self.file.timezone)
        self._by_place: dict[str, Schedule] = {}
        self._default: Schedule | None = None
        for calendar in self.file.calendars:
            schedule = Schedule(calendar, zone)
            if not calendar.places:
                self._default = schedule
            for place in calendar.places:
                self._by_place[place] = schedule

    def schedule(self, places: Sequence[str]) -> Schedule | None:
        """The calendar of the first of `places` with one (nearest first), or the default."""
        for place in places:
            if place in self._by_place:
                return self._by_place[place]
        return self._default


def working(schedule: Schedule | None, at: datetime) -> bool:
    """Whether a place works: in a shift and in no planned stop (always, without calendar)."""
    if schedule is None:
        return True
    return schedule.shift_at(at) is not None and schedule.stop_at(at) is None
