"""Baselines and savings (ADR-0048; ISO 50006, ISO 50015, IPMVP).

A baseline is an indicator's energy over a reference period, as a model of its
production: day by day, either a plain ratio (energy = k · production) or a linear
regression (energy = a + b · production: a share that does not depend on what is
made, lighting, heating, machines idling, and one that does). Days its meters did
not measure whole are left out of the fit, and so are days with no production: a
plant shut (August, a holiday) is another regime, which a line through the working
days does not describe (ADR-0050).

Against it, a later period is told day by day: the energy the model expects for
what was made, the energy measured, their difference (the saving, negative when
more was used) and its running sum (CUSUM), whose slope shows when things changed.
Days with no production are not compared: their energy is told apart (`idle`),
what a plant shut still used. Periods longer than a day add up their days.
FloorMesh measures and documents a saving; it does not certify one.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Final

from floormesh.core.model import ContractModel
from floormesh.energy.indicators import BaselineModel as Model
from floormesh.energy.report import Grouping, Period

MIN_DAYS: Final = 14
"""Fewer days in the fit, and there is no baseline."""

FULL_YEAR: Final = 365
MEASURED: Final = 0.95
"""A day counts in the fit when its meters measured at least this share of it."""


@dataclass(frozen=True, slots=True)
class Fit:
    model: Model
    intercept: float
    """Energy a day whatever is made (0 for a ratio)."""

    slope: float
    """Energy a unit of production."""

    days: int
    r2: float | None
    """For a regression: the share of the energy's variation production explains."""

    cv_rmse: float | None
    """The root mean square error over the mean energy: how far days stray from it."""

    def expected(self, production: float) -> float:
        return self.intercept + self.slope * production


class BaselineError(ValueError):
    pass


def fit(
    model: Model,
    energy: Sequence[float | None],
    production: Sequence[float | None],
    measured: Sequence[float | None] | None = None,
) -> Fit:
    """The model of a reference period's days: each one's energy and production."""
    points = [
        (e, p)
        for i, (e, p) in enumerate(zip(energy, production, strict=True))
        if e is not None
        and p is not None
        and (measured is None or (measured[i] or 0.0) >= MEASURED)
        and p > 0
    ]
    if len(points) < MIN_DAYS:
        raise BaselineError(f"{len(points)} days measured whole: a baseline needs {MIN_DAYS}")
    xs = [p for _, p in points]
    ys = [e for e, _ in points]
    n = len(points)
    mean_y = sum(ys) / n
    if model == "ratio":
        slope, intercept = sum(ys) / sum(xs), 0.0
    else:
        mean_x = sum(xs) / n
        sxx = sum((x - mean_x) ** 2 for x in xs)
        if sxx == 0:
            raise BaselineError("production did not change in the reference period: use a ratio")
        slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True)) / sxx
        intercept = mean_y - slope * mean_x
    residuals = [y - (intercept + slope * x) for x, y in zip(xs, ys, strict=True)]
    sse = sum(r * r for r in residuals)
    sst = sum((y - mean_y) ** 2 for y in ys)
    parameters = 1 if model == "ratio" else 2
    rmse = math.sqrt(sse / max(1, n - parameters))
    return Fit(
        model=model,
        intercept=intercept,
        slope=slope,
        days=n,
        r2=1 - sse / sst if model == "regression" and sst > 0 else None,
        cv_rmse=rmse / mean_y if mean_y else None,
    )


class FitInfo(ContractModel):
    model: Model
    intercept: float
    slope: float
    days: int
    """Days in the fit: measured whole, with production."""

    r2: float | None
    cv_rmse: float | None


class BaselineInfo(ContractModel):
    id: str
    name: str | None
    indicator: str
    place: str
    unit: str | None
    """The energy's (kWh): the indicator's meters'."""

    production: str
    """What it is per: the indicator's total (`pieces`)."""

    since: date
    until: date
    full_year: bool
    """Whether the reference period covers a year: without, seasons are not in it."""

    fit: FitInfo | None
    problem: str | None = None
    """Why there is no fit."""


class BaselineReport(ContractModel):
    baseline: BaselineInfo
    timezone: str
    by: Grouping
    periods: tuple[Period, ...]
    expected: tuple[float | None, ...]
    """What the model expects for what was made."""

    measured: tuple[float | None, ...]
    production: tuple[float | None, ...]
    saving: tuple[float | None, ...]
    """Expected less measured: more than zero, energy was saved."""

    cusum: tuple[float | None, ...]
    """The savings' running sum."""

    idle: tuple[float | None, ...]
    """Energy measured on the days nothing was made, which no model expects: not in the
    savings, told apart."""

    expected_total: float | None
    measured_total: float | None
    saving_total: float | None
    saving_share: float | None
    """The saving over what was expected."""

    idle_total: float | None


@dataclass(frozen=True, slots=True)
class Savings:
    expected: list[float | None]
    measured: list[float | None]
    production: list[float | None]
    saving: list[float | None]
    cusum: list[float | None]
    idle: list[float | None]


def savings(
    model: Fit,
    energy: Sequence[float | None],
    production: Sequence[float | None],
    groups: Sequence[int],
    periods: int,
) -> Savings:
    """Day by day what the model expects and what was measured, added up by period:
    `groups`, each day's period. A day without energy or production counts in neither;
    a day nothing was made on, in `idle` alone."""
    expected: list[float | None] = [None] * periods
    measured: list[float | None] = [None] * periods
    made: list[float | None] = [None] * periods
    idle: list[float | None] = [None] * periods
    for e, p, period in zip(energy, production, groups, strict=True):
        if e is None or p is None or not 0 <= period < periods:
            continue
        if p <= 0:  # made nothing, which is known: 0, not unknown
            made[period] = made[period] or 0.0
            idle[period] = (idle[period] or 0.0) + e
            continue
        expected[period] = (expected[period] or 0.0) + model.expected(p)
        measured[period] = (measured[period] or 0.0) + e
        made[period] = (made[period] or 0.0) + p
    saving: list[float | None] = []
    cusum: list[float | None] = []
    running: float | None = None
    for x, m in zip(expected, measured, strict=True):
        if x is None or m is None:
            saving.append(None)
        else:
            saving.append(x - m)
            running = (running or 0.0) + x - m
        cusum.append(running)
    return Savings(expected, measured, made, saving, cusum, idle)
