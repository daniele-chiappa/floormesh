"""What a view's meters used over periods (ADR-0048), for REST."""

import csv
import io
from bisect import bisect_right
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Final, Literal
from zoneinfo import ZoneInfo

from fastapi import Query

from floormesh.core.containment import anchor
from floormesh.energy.baselines import (
    FULL_YEAR,
    BaselineError,
    BaselineInfo,
    BaselineReport,
    Fit,
    FitInfo,
    fit,
    savings,
)
from floormesh.energy.indicators import BaselineSpec, IndicatorSpec, PlacedMeter, counts_for
from floormesh.energy.meters import MeterTree, meter_of
from floormesh.energy.report import (
    EnergyError,
    EnergyReport,
    Grouping,
    IndicatorSeries,
    Period,
    build_report,
    indicator_meters,
    periods_between,
)
from floormesh.live.access import Grant
from floormesh.live.privacy import PERSON_KINDS
from floormesh.live.view import Counted
from floormesh.runtime import Runtime
from floormesh.views.errors import InvalidError, NotFoundError
from floormesh.widgets.metrics import round_metric

By = Annotated[Grouping, Query(description="hour, day, week, month or shift")]
Format = Annotated[Literal["json", "csv"], Query()]


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def view_meters(
    runtime: Runtime, grant: Grant
) -> tuple[list[PlacedMeter], dict[str, list[tuple[str, str]]], list[str]]:
    """The meters the view shows, where they count, with their metrics; each shown
    place's other entities (kind, id); the places it shows, root first."""
    view = grant.view
    store = runtime.store
    tree = runtime.places
    membership = runtime.zones.membership
    widgets = runtime.widget_engine
    shown = frozenset(
        p
        for p in tree.places
        if tree.zone(p).floor in view.floors
        and (not view.spec.filters.zones or p in view.zone_filter)
    )
    shown_places = [place for place, _ in tree.depth_first(shown)]  # root first
    meters: list[PlacedMeter] = []
    production: dict[str, list[tuple[str, str]]] = {p: [] for p in shown_places}
    for entity in store.snapshot():
        container = anchor(store, entity) if entity.position is None else None
        zones = membership((container or entity).id)
        outcome = view.evaluate(
            entity, zones, widgets, container.position if container is not None else None
        )
        if outcome is None or isinstance(outcome, Counted) or outcome.kind in PERSON_KINDS:
            continue
        package = widgets.registry.get(outcome.widget.widget)
        meter = meter_of(entity, package.spec) if package is not None else None
        if meter is not None:
            where = counts_for(meter, zones, tree, membership)
            meters.append(PlacedMeter(meter, outcome.metrics, where))
            continue
        for place in tree.holding(zones) & shown:
            production[place].append((entity.kind, entity.id))
    return meters, production, shown_places


async def energy(
    runtime: Runtime, grant: Grant, since: datetime, until: datetime | None, by: Grouping
) -> EnergyReport:
    """What the meters the view shows used over `[from, to)` (`to`: now), grouped `by`,
    with its places' energy and their indicators."""
    meters, production, shown_places = view_meters(runtime, grant)
    shifts = runtime.shifts
    zone = ZoneInfo(shifts.file.timezone)
    now = runtime.clock()
    try:
        periods = periods_between(
            _utc(since), _utc(until) if until is not None else now, by, zone, shifts.schedule(())
        )
    except EnergyError as error:
        raise InvalidError(str(error)) from None
    counters = {m.meter.id for m in meters} | {
        entity_id for entities in production.values() for _, entity_id in entities
    }
    sink = runtime.totals.sink
    if not periods:
        rows = []
    elif by in ("day", "week", "month"):  # whole days: added up by the database
        rows = await sink.daily(periods[0].start, periods[-1].end, counters, zone.key, by)
    else:
        rows = await sink.between(periods[0].start, periods[-1].end, counters)
    return build_report(
        rows,
        periods,
        meters,
        MeterTree(m.meter for m in meters),
        shown_places,
        production,
        runtime.energy.indicators,
        by=by,
        timezone=shifts.file.timezone,
        now=now,
        factors=runtime.energy.factors,
    )


# --- baselines (ADR-0048) ---------------------------------------------------------------

FITS_KEPT: Final = timedelta(hours=1)
"""A reference period is over: its fit is kept a while rather than worked out each time."""

_fits: dict[tuple[str, str, date, date, str], tuple[datetime, FitInfo | str]] = {}

_firsts: dict[tuple[str, frozenset[tuple[str, str]]], tuple[datetime, date | None]] = {}
"""The first day of an indicator's meters' totals, kept as long as a fit (`first+365d`)."""


def _site(runtime: Runtime) -> tuple[ZoneInfo, date]:
    zone = ZoneInfo(runtime.shifts.file.timezone)
    return zone, runtime.clock().astimezone(zone).date()


async def _daily(
    runtime: Runtime, grant: Grant, spec: IndicatorSpec, first: date, end: date
) -> tuple[list[Period], IndicatorSeries | None, str | None]:
    """An indicator's energy and production day by day over `[first, end)` (site days),
    and the energy's unit."""
    meters, production, shown_places = view_meters(runtime, grant)
    zone, _ = _site(runtime)
    periods = periods_between(
        datetime.combine(first, time(), tzinfo=zone),
        datetime.combine(end, time(), tzinfo=zone),
        "day",
        zone,
        None,
    )
    counters = {m.meter.id for m in meters} | {
        entity_id for entities in production.values() for _, entity_id in entities
    }
    rows = await runtime.totals.sink.daily(periods[0].start, periods[-1].end, counters, zone.key)
    report = build_report(
        rows,
        periods,
        meters,
        MeterTree(m.meter for m in meters),
        shown_places,
        production,
        [spec],
        by="day",
        timezone=runtime.shifts.file.timezone,
        now=runtime.clock(),
    )
    named = set(spec.energy.meters)
    unit = next(
        (
            m.meter.unit
            for m in meters
            if m.meter.id in named or (not named and m.meter.carrier == spec.energy.carrier)
        ),
        None,
    )
    return periods, (report.indicators[0] if report.indicators else None), unit


async def _first_day(runtime: Runtime, grant: Grant, spec: IndicatorSpec) -> date | None:
    """The first site day the meters of an indicator have hourly totals, as the view
    counts them (ADR-0051)."""
    meters, _, _ = view_meters(runtime, grant)
    chosen = indicator_meters(spec, meters, MeterTree(m.meter for m in meters))
    counters = frozenset((m.meter.id, m.meter.total) for m in chosen)
    key = (str(grant.view.view_id), counters)
    now = runtime.clock()
    kept = _firsts.get(key)
    if kept is not None and now - kept[0] < FITS_KEPT:
        return kept[1]
    firsts = [
        await runtime.totals.sink.first([e for e, t in counters if t == total], total)
        for total in {t for _, t in counters}
    ]
    known = [f for f in firsts if f is not None]
    zone, _ = _site(runtime)
    found = min(known).astimezone(zone).date() if known else None
    _firsts[key] = (now, found)
    return found


async def _info(runtime: Runtime, grant: Grant, baseline: BaselineSpec) -> BaselineInfo:
    spec = next(i for i in runtime.energy.indicators if i.id == baseline.indicator)
    _, today = _site(runtime)
    first = await _first_day(runtime, grant, spec) if baseline.from_first else None
    try:
        since, until = baseline.period(today, first)
    except ValueError as error:  # given two ways that do not meet: said, not a 500
        return _unfitted(runtime, baseline, spec, today, str(error))
    key = (str(grant.view.view_id), baseline.id, since, until, baseline.model)
    kept = _fits.get(key)
    now = runtime.clock()
    unit: str | None = None
    if kept is not None and now - kept[0] < FITS_KEPT:
        found = kept[1]
        _, _, unit = await _daily(runtime, grant, spec, until - timedelta(days=1), until)
    else:
        _, series, unit = await _daily(runtime, grant, spec, since, until)
        try:
            if series is None:
                raise BaselineError(f"the view does not show {spec.place!r}")
            fitted = fit(baseline.model, series.energy, series.per, series.measured)
            found = FitInfo(
                model=fitted.model,
                intercept=fitted.intercept,
                slope=fitted.slope,
                days=fitted.days,
                r2=fitted.r2,
                cv_rmse=fitted.cv_rmse,
            )
        except BaselineError as error:
            found = str(error)
        _fits[key] = (now, found)
    return BaselineInfo(
        id=baseline.id,
        name=baseline.name,
        indicator=spec.id,
        place=spec.place,
        unit=unit,
        production=spec.per.total,
        since=since,
        until=until,
        full_year=(until - since).days >= FULL_YEAR,
        fit=found if isinstance(found, FitInfo) else None,
        problem=found if isinstance(found, str) else None,
    )


def _unfitted(
    runtime: Runtime, baseline: BaselineSpec, spec: IndicatorSpec, today: date, problem: str
) -> BaselineInfo:
    return BaselineInfo(
        id=baseline.id,
        name=baseline.name,
        indicator=spec.id,
        place=spec.place,
        unit=None,
        production=spec.per.total,
        since=today,
        until=today,
        full_year=False,
        fit=None,
        problem=problem,
    )


def _shown(runtime: Runtime, grant: Grant) -> list[BaselineSpec]:
    """The baselines of the indicators of the places the view shows."""
    _, _, places = view_meters(runtime, grant)
    indicators = {i.id: i for i in runtime.energy.indicators if i.place in places}
    return [b for b in runtime.energy.baselines if b.indicator in indicators]


async def baselines(runtime: Runtime, grant: Grant) -> list[BaselineInfo]:
    """The view's baselines, each fitted on its reference period."""
    return [await _info(runtime, grant, baseline) for baseline in _shown(runtime, grant)]


async def baseline_report(
    runtime: Runtime,
    grant: Grant,
    baseline_id: str,
    since: datetime,
    until: datetime | None,
    by: Grouping,
) -> BaselineReport:
    """What a baseline expected over `[from, to)` (`to`: now) for what was made, what was
    measured, the saving and its running sum, by day, week or month; apart, the energy
    of the days nothing was made."""
    baseline = next((b for b in _shown(runtime, grant) if b.id == baseline_id), None)
    if baseline is None:
        raise NotFoundError(f"no baseline {baseline_id!r} in this view")
    if by not in ("day", "week", "month"):
        raise InvalidError("a baseline is told by day, week or month")
    info = await _info(runtime, grant, baseline)
    if info.fit is None:
        raise InvalidError(info.problem or "no baseline")
    zone, _ = _site(runtime)
    try:
        periods = periods_between(
            _utc(since), _utc(until) if until is not None else runtime.clock(), by, zone, None
        )
    except EnergyError as error:
        raise InvalidError(str(error)) from None
    first = periods[0].start.astimezone(zone).date()
    end = periods[-1].end.astimezone(zone).date()
    spec = next(i for i in runtime.energy.indicators if i.id == baseline.indicator)
    days, series, _ = await _daily(runtime, grant, spec, first, end)
    starts = [p.start for p in periods]
    groups = [bisect_right(starts, day.start) - 1 for day in days]
    model = Fit(
        info.fit.model,
        info.fit.intercept,
        info.fit.slope,
        info.fit.days,
        info.fit.r2,
        info.fit.cv_rmse,
    )
    energy = series.energy if series is not None else [None] * len(days)
    made = series.per if series is not None else [None] * len(days)
    found = savings(model, energy, made, groups, len(periods))
    expected = _sum(found.expected)
    measured = _sum(found.measured)
    saving = expected - measured if expected is not None and measured is not None else None
    return BaselineReport(
        baseline=info,
        timezone=runtime.shifts.file.timezone,
        by=by,
        periods=tuple(periods),
        expected=_rounded(found.expected),
        measured=_rounded(found.measured),
        production=_rounded(found.production),
        saving=_rounded(found.saving),
        cusum=_rounded(found.cusum),
        idle=_rounded(found.idle),
        expected_total=round_metric(expected),
        measured_total=round_metric(measured),
        saving_total=round_metric(saving),
        saving_share=round_metric(saving / expected if saving is not None and expected else None),
        idle_total=round_metric(_sum(found.idle)),
    )


def baseline_csv(report: BaselineReport) -> str:
    """A baseline's report as CSV, a line a period."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["period", "start", "end", "production", "expected", "measured", "saving",
                     "cusum", "idle"])  # fmt: skip
    for i, period in enumerate(report.periods):
        writer.writerow(
            [
                period.label,
                period.start.isoformat(),
                period.end.isoformat(),
                *(
                    "" if v is None else f"{v:g}"
                    for v in (
                        report.production[i],
                        report.expected[i],
                        report.measured[i],
                        report.saving[i],
                        report.cusum[i],
                        report.idle[i],
                    )
                ),
            ]
        )
    return out.getvalue()


def _sum(values: list[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return sum(known) if known else None


def _rounded(values: list[float | None]) -> tuple[float | None, ...]:
    return tuple(round_metric(v) for v in values)
