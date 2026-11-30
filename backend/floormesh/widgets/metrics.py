"""Derived metrics (ADR-0026): numbers the server works out from an entity's data over time.

A widget declares them (`metrics:`); the engine watches the entities of such
widgets, keeps what each metric reads over its window (a counter's readings,
whether a condition held) and, every few seconds, works the metrics out and
sets them on the entity (`Entity.metrics`). From there they go where the rest
of the entity goes: to views, into expressions (`metrics.rate < 30`), into the
history and back in replays. People's entities have none: work is measured
by workplace, not by person.

- `rate`: how much a counter grew in the window, `per` a unit of time (pieces
  an hour); a counter that goes back to less than half (reset) grows again from zero,
  going back less (a reading off) it did not grow;
- `sum`: how much it grew;
- `mean`: a number's mean over the window, weighted by time;
- `count`: how many times a condition became true;
- `time_in`: the share of the window it held (0 to 1);
- `ratio`: a metric over another (the last 15 minutes against the shift).

With `productive: true` only the time in shifts and out of planned stops of the
place's calendar counts (`floormesh.core.shifts`); `window: shift` looks back
to the start of the current shift.

Until the window has seen a minute of data, and while nothing was read, a
metric is `None`. Values are rounded to 4 significant digits, and set only
when they change.
"""

import math
from bisect import bisect_right
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final

from floormesh.core.entity import Entity
from floormesh.core.expressions import entity_context
from floormesh.core.shifts import Schedule
from floormesh.core.state import EntityStore
from floormesh.widgets.models import MetricSpec
from floormesh.widgets.registry import WidgetRegistry

PERSON_KINDS: Final = frozenset({"person"})
MIN_COVERED: Final = timedelta(minutes=1)
"""A window that has seen less than this gives no number yet."""

DIGITS: Final = 4


type Reading = float | bool | None

RESET_BELOW: Final = 0.5
"""A counter that goes back to less than this share of what it read was reset."""


def glitch(last: float, value: float) -> bool:
    """A counter that went back a little: a reading off (a device restarted, a hiccup)."""
    return last * RESET_BELOW <= value < last


def counter_growth(last: float, value: float) -> float:
    """How much a counter grew from `last` to `value`. Going back to less than half of what
    it read, it was reset (or the device replaced) and grew again from zero; going back
    less, a reading was off and it did not grow."""
    if value >= last:
        return value - last
    return 0.0 if glitch(last, value) else value


COMPACT: Final = 1024
"""Readings left behind by the window before they are dropped from memory."""


@dataclass(slots=True)
class _Series:
    """What a metric reads, over its window: (time, value) as it changed, and running
    totals from which any window is worked out without going over its readings again:
    what each reading adds (a counter's growth, a condition becoming true, a value held
    until the next one), summed from the first. The totals weigh productive time with a
    calendar, the one they were last worked out with: another calendar (the place's
    changed, the shifts file too) works them out again."""

    points: list[tuple[datetime, Reading]] = field(default_factory=list)
    head: int = 0
    """The first reading the window may still need (those before it are left behind)."""

    first: datetime | None = None
    """When it first read a value: how much of the window it covers. An entity whose
    attribute has no value yet (a bench before its counter reports) covers nothing."""

    grown: list[float] = field(default_factory=list)
    """Each reading's growth from the number before it (`rate`, `sum`); 1 when a
    condition became true (`count`)."""

    last_number: float | None = None
    own: list[float] = field(default_factory=list)
    """What each reading adds, in productive time (a segment: from the reading before)."""

    totals: list[float] = field(default_factory=list)
    weights: list[float] = field(default_factory=list)
    """`mean`, `time_in`: the time counted, up to each reading."""

    own_weights: list[float] = field(default_factory=list)
    filled: int = 0
    """Readings with their totals worked out."""

    calendar: Schedule | None = None

    def add(self, at: datetime, value: Reading, kind: str) -> None:
        if self.first is None and value is not None:
            self.first = at
        if self.points and self.points[-1][0] > at:
            return  # out of order: a replay's past, or a clock gone back
        if self.points and self.points[-1][1] == value:
            return
        if kind == "count":
            before = self.points[-1][1] if self.points else True
            self.grown.append(1.0 if value and not before else 0.0)
        elif isinstance(value, float):
            last, self.last_number = self.last_number, value
            self.grown.append(0.0 if last is None else counter_growth(last, value))
        else:
            self.grown.append(0.0)
        self.points.append((at, value))

    def trim(self, since: datetime) -> None:
        """Keep one point before `since`: the value the window starts with."""
        points = self.points
        while self.head + 1 < len(points) and points[self.head + 1][0] <= since:
            self.head += 1
        if self.head >= COMPACT and self.head * 2 >= len(points):
            cut, self.head = self.head, 0
            del points[:cut], self.grown[:cut]
            if self.filled:
                done = min(cut, self.filled)
                del self.own[:done], self.totals[:done]
                del self.weights[:done], self.own_weights[:done]
                self.filled -= done

    def fill(self, metric: MetricSpec, calendar: Schedule | None) -> None:
        """The totals up to the last reading, with this calendar."""
        calendar = calendar if metric.productive else None
        if calendar is not self.calendar:
            # Worked out again from the window's start (or from as far as they went).
            self.calendar, self.filled = calendar, min(self.filled, self.head)
            del self.own[self.filled :], self.totals[self.filled :]
            del self.weights[self.filled :], self.own_weights[self.filled :]
        points = self.points
        for i in range(self.filled, len(points)):
            at, _ = points[i]
            own = weight = 0.0
            if metric.kind in ("rate", "sum", "count"):
                if self.grown[i] and _productive_at(calendar, at):
                    own = self.grown[i]
            elif i > self.head:
                before, value = points[i - 1]
                weight = _overlap(calendar, before, at)
                if metric.kind == "time_in":
                    own = weight if value else 0.0
                elif isinstance(value, float):
                    own = value * weight
                else:
                    weight = 0.0
            total = self.totals[i - 1] if i > self.head else 0.0
            counted = self.weights[i - 1] if i > self.head else 0.0
            self.own.append(own)
            self.totals.append(total + own)
            self.own_weights.append(weight)
            self.weights.append(counted + weight)
        self.filled = len(points)


def _productive_at(calendar: Schedule | None, at: datetime) -> bool:
    return calendar is None or calendar.productive_at(at)


def _overlap(calendar: Schedule | None, first: datetime, last: datetime) -> float:
    """The productive seconds from `first` to `last`."""
    if calendar is None:
        return (last - first).total_seconds()
    return calendar.productive_seconds(first, last)


@dataclass(slots=True)
class _Tracked:
    widget: str
    series: dict[str, _Series] = field(default_factory=dict)
    values: dict[str, float | None] = field(default_factory=dict)


def _read(metric: MetricSpec, context: Mapping[str, object]) -> float | bool | None:
    if metric.kind in ("count", "time_in"):
        return metric.when.matches(context) if metric.when is not None else None
    if metric.of is None:
        return None
    value = metric.of.evaluate(context)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def round_metric(value: float | None) -> float | None:
    """A metric as the server sets it: 4 significant digits; `None` when not finite."""
    if value is None or not math.isfinite(value):
        return None
    if value == 0:
        return 0.0
    return round(value, DIGITS - 1 - math.floor(math.log10(abs(value))))


def compute(
    metric: MetricSpec,
    series: _Series | None,
    now: datetime,
    done: dict[str, float | None],
    schedule: Schedule | None = None,
) -> float | None:
    """One metric at `now`, from what it read (and, for a ratio, the metrics before it),
    counting only productive time when it says so and the entity's place has a calendar."""
    if metric.kind == "ratio":
        if metric.ratio is None:
            return None
        top, bottom = (done.get(name) for name in metric.ratio)
        return top / bottom if top is not None and bottom else None
    if series is None or series.first is None or len(series.points) <= series.head:
        return None
    if isinstance(metric.window, timedelta):
        since = now - metric.window
    else:
        shift = schedule.shift_at(now) if schedule is not None else None
        if shift is None:
            return None
        since = shift.start
    start = max(since, series.first)
    spans = (
        schedule.productive(start, now)
        if metric.productive and schedule is not None
        else [(start, now)]
    )
    covered = sum((b - a).total_seconds() for a, b in spans)
    if covered < min(MIN_COVERED, now - since).total_seconds():
        return None
    series.fill(metric, schedule)
    points, head = series.points, series.head
    # The value in force at each moment of [start, now]: the one read last at `start`
    # (if any), then those read since. `after` is the first read after `start`.
    last = bisect_right(points, now, lo=head, key=_time) - 1
    before = bisect_right(points, start, lo=head, hi=last + 1, key=_time) - 1
    if last < head:
        return None
    after = before + 1 if before >= head else head
    at_start = points[before][1] if before >= head else None
    if metric.kind in ("rate", "sum", "count"):
        grown = 0.0
        if after <= last:
            grown = series.totals[last] - series.totals[after] + series.own[after]
            if metric.kind == "count" and before < head:
                grown -= series.own[after]  # the first value: it became nothing
            elif metric.kind != "count" and not isinstance(at_start, float):
                # Nothing to grow from at the start: the first number grows from nothing.
                first = next((i for i in range(after, last + 1)
                              if isinstance(points[i][1], float)), None)  # fmt: skip
                if first is not None:
                    grown -= series.own[first]
        if metric.kind == "rate":
            return grown / covered * metric.per.total_seconds()
        return grown

    def overlap(first: datetime, until: datetime) -> float:
        return sum(max(0.0, (min(until, b) - max(first, a)).total_seconds()) for a, b in spans)

    # mean and time_in: weighted by how long each value held (in productive time).
    total = weight = 0.0
    if after <= last:
        total = series.totals[last] - series.totals[after]
        weight = series.weights[last] - series.weights[after]
    ends = [(before, start, points[after][0] if after <= last else now)] if before >= head else []
    if after <= last:
        ends.append((last, points[last][0], now))
    for index, begin, until in ends:
        value = points[index][1]
        held = overlap(begin, until)
        if metric.kind == "time_in":
            total += held if value else 0.0
            weight += held
        elif isinstance(value, float):
            total += value * held
            weight += held
    return total / weight if weight > 0 else None


def _time(point: tuple[datetime, Reading]) -> datetime:
    return point[0]


SUMMED: Final = frozenset({"rate", "sum", "count"})
"""Kinds a place adds up over its entities; a ratio of two of them is the ratio of their
sums; the others (means, shares, other ratios) it averages (ADR-0048)."""


@dataclass(frozen=True, slots=True)
class PlaceValue:
    """One entity's metric, as a place adds it up: its kind, its value, and for a ratio of
    summed metrics the two terms."""

    kind: str
    value: float | None
    terms: tuple[float | None, float | None] | None = None


def place_values(
    specs: Iterable[MetricSpec], metrics: Mapping[str, float | None]
) -> dict[str, PlaceValue]:
    """An entity's metrics, as a place adds them up (those its widget declares)."""
    declared = {metric.id: metric for metric in specs}
    found = {}
    for name, value in metrics.items():
        metric = declared.get(name)
        if metric is None:
            continue
        terms = None
        if metric.ratio is not None and all(
            (term := declared.get(t)) is not None and term.kind in SUMMED for t in metric.ratio
        ):
            terms = (metrics.get(metric.ratio[0]), metrics.get(metric.ratio[1]))
        found[name] = PlaceValue(metric.kind, value, terms)
    return found


def aggregate(values: Iterable[PlaceValue]) -> float | None:
    """One metric of many entities, as a place has it: rates, sums and counts added up,
    a ratio of two of them the ratio of their sums, the others averaged."""
    entries = list(values)
    if entries and all(e.terms is not None for e in entries):
        pairs = [e.terms for e in entries if e.terms is not None]
        both = [(top, bottom) for top, bottom in pairs if top is not None and bottom is not None]
        under = sum(b for _, b in both)
        return round_metric(sum(t for t, _ in both) / under) if both and under else None
    known = [e for e in entries if e.value is not None]
    if not known:
        return None
    if all(e.kind in SUMMED for e in known):
        return round_metric(sum(e.value for e in known if e.value is not None))
    return round_metric(sum(e.value for e in known if e.value is not None) / len(known))


class MetricsEngine:
    def __init__(
        self,
        registry: WidgetRegistry,
        store: EntityStore,
        publish: Callable[[str, dict[str, float | None]], object],
        schedule_of: Callable[[str], Schedule | None] | None = None,
        extra: Callable[[str, datetime], Mapping[str, float | None]] | None = None,
    ) -> None:
        """`publish` sets an entity's metrics (through the ingestor, for the views to know);
        `schedule_of` gives the calendar of the place an entity is in (ADR-0026); `extra`
        what another engine works out for an entity, set with them (its live OEE,
        ADR-0055)."""
        self.registry = registry
        self._store = store
        self._publish = publish
        self._schedule_of = schedule_of
        self._extra = extra
        self._tracked: dict[str, _Tracked] = {}

    def set_registry(self, registry: WidgetRegistry) -> None:
        self.registry = registry
        self._tracked.clear()  # metrics may have changed: read afresh

    def _metrics_of(self, entity: Entity) -> tuple[str, tuple[MetricSpec, ...]]:
        if entity.kind in PERSON_KINDS:
            return "", ()
        package = self.registry.match(entity)
        return package.id, package.spec.metrics

    def _produces(self, entity: Entity) -> bool:
        """An entity whose widget has `oee` gets its live OEE as metrics (ADR-0055)."""
        return (
            self._extra is not None
            and entity.kind not in PERSON_KINDS
            and self.registry.match(entity).spec.oee is not None
        )

    def observe(self, entity: Entity, at: datetime) -> None:
        """An entity changed at `at` (its data, not its metrics)."""
        widget, metrics = self._metrics_of(entity)
        tracked = self._tracked.get(entity.id)
        if not metrics and not self._produces(entity):
            if tracked is not None:
                del self._tracked[entity.id]
            return
        if tracked is None or tracked.widget != widget:
            tracked = self._tracked[entity.id] = _Tracked(widget)
        context = entity_context(entity)
        for metric in metrics:
            if metric.kind == "ratio":
                continue
            tracked.series.setdefault(metric.id, _Series()).add(
                at, _read(metric, context), metric.kind
            )

    def forget(self, entity_id: str) -> None:
        self._tracked.pop(entity_id, None)

    def warm(self, entities: Iterable[tuple[Entity, datetime]]) -> None:
        """Read the past (from the history, oldest first) as if it were happening."""
        for entity, at in entities:
            self.observe(entity, at)

    @property
    def kinds(self) -> frozenset[str] | None:
        """The kinds of entity some widget with metrics matches; `None`: any may have some."""
        kinds: set[str] = set()
        for package in self.registry.packages():
            if package.spec.metrics:
                if package.spec.match.kind is None:
                    return None
                kinds.add(package.spec.match.kind)
        return frozenset(kinds - PERSON_KINDS)

    @property
    def longest_window(self) -> timedelta:
        windows = [m.span for p in self.registry.packages() for m in p.spec.metrics]
        return max(windows, default=timedelta(0))

    def tick(self, now: datetime) -> int:
        """Work every metric out at `now`; set those that changed. How many entities."""
        changed = 0
        for entity_id, tracked in list(self._tracked.items()):
            entity = self._store.get(entity_id)
            package = self.registry.get(tracked.widget)
            if package is None:
                del self._tracked[entity_id]
                continue
            if entity is None:
                continue  # read from the history, not reported yet: it will be
            done: dict[str, float | None] = {}
            calendar = any(m.productive or m.window == "shift" for m in package.spec.metrics)
            schedule = (
                self._schedule_of(entity_id) if calendar and self._schedule_of is not None else None
            )
            for metric in package.spec.metrics:
                series = tracked.series.get(metric.id)
                done[metric.id] = round_metric(compute(metric, series, now, done, schedule))
                if series is not None:
                    series.trim(now - metric.span)
            if self._extra is not None:
                done.update(self._extra(entity_id, now))
            tracked.values = done
            if done != entity.metrics:
                self._publish(entity_id, done)
                changed += 1
        return changed
