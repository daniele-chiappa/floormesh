"""The way derived metrics were first worked out (ADR-0026), going over every reading in
the window each time: the reference the running totals of `floormesh.widgets.metrics`
are checked against."""

from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any

from floormesh.core.shifts import Schedule
from floormesh.widgets.metrics import MIN_COVERED, counter_growth
from floormesh.widgets.models import MetricSpec


def reference(
    metric: MetricSpec,
    series: Any,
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
    if series is None or series.first is None or not series.points:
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

    def productive_at(at: datetime) -> bool:
        return any(a <= at <= b for a, b in spans)

    def overlap(first: datetime, last: datetime) -> float:
        return sum(max(0.0, (min(last, b) - max(first, a)).total_seconds()) for a, b in spans)

    # The value in force at each moment of [start, now]: a step function.
    steps: list[tuple[datetime, float | bool | None]] = []
    for at, value in series.points:
        if at <= start:
            steps = [(start, value)]
        elif at <= now:
            steps.append((at, value))
    if not steps:
        return None
    if metric.kind in ("rate", "sum"):
        grown = 0.0
        last: float | None = None
        for at, value in steps:
            if not isinstance(value, float):
                continue
            if last is not None and productive_at(at):
                grown += counter_growth(last, value)  # a reset grows from zero
            last = value
        if metric.kind == "sum":
            return grown
        return grown / covered * metric.per.total_seconds()
    if metric.kind == "count":
        return float(
            sum(1 for (_, a), (at, b) in pairwise(steps) if b and not a and productive_at(at))
        )
    # mean and time_in: weighted by how long each value held (in productive time).
    total = weight = 0.0
    for (at, value), (until, _) in zip(steps, [*steps[1:], (now, None)], strict=True):
        held = overlap(at, until)
        if metric.kind == "time_in":
            total += held if value else 0.0
            weight += held
        elif isinstance(value, float):
            total += value * held
            weight += held
    return total / weight if weight > 0 else None
