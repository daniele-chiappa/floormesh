"""What meters used over periods (ADR-0048): by hour, day, week, month or shift.

Periods are the site's: days, weeks and months start at midnight in its time zone
(a day of a change of hour has 23 or 25 hours), shifts are those of its calendar.
Each hourly total falls in the period its hour starts in. For each period a meter
says what it used, how much of the period its hours measured (`measured`, 0 to 1,
of what has passed), and, with branches, its unmetered share; a place what its
meters used, by carrier, branches counted once; an indicator its energy over its
production.
"""

from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Final, Literal

from floormesh.core.model import ContractModel
from floormesh.core.shifts import Schedule
from floormesh.energy.indicators import Factor, IndicatorSpec, PlacedMeter, counting
from floormesh.energy.meters import MeterTree
from floormesh.widgets.metrics import round_metric
from floormesh.widgets.models import Carrier
from floormesh.widgets.totals import HOUR, TotalRow, hour_of

type Grouping = Literal["hour", "day", "week", "month", "shift"]

MAX_PERIODS: Final = 2000
MAX_SPAN: Final = timedelta(days=3 * 366)


class EnergyError(ValueError):
    """A report that cannot be made as asked."""


class Period(ContractModel):
    start: datetime
    end: datetime
    label: str
    """In the site's time: `2026-10-06`, `2026-W41`, `2026-10`, `2026-10-06 morning`."""


class MeterSeries(ContractModel):
    id: str
    carrier: Carrier
    unit: str
    parent: str | None
    measures: str | None
    values: tuple[float | None, ...]
    """What it used in each period; `null` without a measured hour."""

    measured: tuple[float | None, ...]
    """The share of each period, as far as it has passed, its hours measured (0 to 1)."""

    unmetered: tuple[float | None, ...] | None = None
    """With branches: its value less theirs, each period."""


class PlaceEnergySeries(ContractModel):
    place: str
    carrier: Carrier
    unit: str
    meters: tuple[str, ...]
    """The meters added up: those counting for it, a branch of another one there left out."""

    values: tuple[float | None, ...]
    measured: tuple[float | None, ...]
    """The least measured of its meters, each period."""

    co2e: tuple[float | None, ...] | None = None
    """kg of CO2e each period, by the site's factor for the carrier (none without one)."""

    toe: tuple[float | None, ...] | None = None
    """Tonnes of oil equivalent each period, likewise."""


class FactorInfo(ContractModel):
    carrier: Carrier
    co2e: float | None
    toe: float | None
    source: str


class IndicatorSeries(ContractModel):
    id: str
    name: str | None
    place: str
    unit: str | None
    values: tuple[float | None, ...]
    energy: tuple[float | None, ...]
    per: tuple[float | None, ...]
    measured: tuple[float | None, ...] = ()
    """The least measured of its meters, each period."""


class EnergyReport(ContractModel):
    timezone: str
    by: Grouping
    periods: tuple[Period, ...]
    meters: tuple[MeterSeries, ...]
    places: tuple[PlaceEnergySeries, ...]
    indicators: tuple[IndicatorSeries, ...]
    factors: tuple[FactorInfo, ...] = ()
    """The site's conversion factors, with their source."""


def _local_midnight(day: datetime, zone: tzinfo) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=zone)


def periods_between(
    start: datetime, end: datetime, by: Grouping, zone: tzinfo, schedule: Schedule | None
) -> list[Period]:
    """The periods of `[start, end)` grouped `by`, in the site's time zone."""
    if end <= start:
        raise EnergyError("`to` is not after `from`")
    if end - start > MAX_SPAN:
        raise EnergyError("at most three years at a time")
    found: list[Period] = []

    def add(first: datetime, last: datetime, label: str) -> None:
        # In UTC: two times of one zone subtract as wall clocks (a day of 25 hours, 24).
        found.append(Period(start=first.astimezone(UTC), end=last.astimezone(UTC), label=label))
        if len(found) > MAX_PERIODS:
            raise EnergyError(f"at most {MAX_PERIODS} periods: group by a longer one")

    if by == "shift":
        if schedule is None:
            raise EnergyError("the site has no shifts to group by")
        for shift in schedule.shifts(start, end):
            if shift.end > start and shift.start < end:
                add(shift.start, shift.end, f"{shift.start.astimezone(zone):%Y-%m-%d} {shift.id}")
        return found
    if by == "hour":
        at = hour_of(start)
        while at < end:
            add(at, at + HOUR, f"{at.astimezone(zone):%Y-%m-%d %H:00}")
            at += HOUR
        return found
    local = start.astimezone(zone)
    if by == "day":
        day = local.date()
    elif by == "week":
        day = local.date() - timedelta(days=local.weekday())
    else:
        day = local.date().replace(day=1)
    while True:
        first = _local_midnight(datetime.combine(day, datetime.min.time()), zone)
        if by == "day":
            following = day + timedelta(days=1)
            label = f"{day:%Y-%m-%d}"
        elif by == "week":
            following = day + timedelta(days=7)
            label = f"{day:%G-W%V}"
        else:
            following = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
            label = f"{day:%Y-%m}"
        if first >= end:
            break
        last = _local_midnight(datetime.combine(following, datetime.min.time()), zone)
        add(first, last, label)
        day = following
    return found


def _sum(values: Iterable[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return sum(known) if known else None


def _less(made: float | None, lost: float | None) -> float | None:
    return made - lost if made is not None and lost is not None else made


class _Bins:
    """Hourly totals added up by period."""

    def __init__(self, periods: Sequence[Period], now: datetime) -> None:
        self.periods = periods
        self._starts = [p.start for p in periods]
        self._seconds = [
            max(0.0, (min(p.end, max(p.start, now)) - p.start).total_seconds()) for p in periods
        ]
        self.growth: dict[tuple[str, str], list[float | None]] = {}
        self.covered: dict[tuple[str, str], list[float]] = {}

    def add(self, row: TotalRow) -> None:
        index = bisect_right(self._starts, row.ts) - 1
        if index < 0 or row.ts >= self.periods[index].end:
            return  # out of every period (out of shifts)
        key = (row.entity_id, row.total)
        growth = self.growth.setdefault(key, [None] * len(self.periods))
        covered = self.covered.setdefault(key, [0.0] * len(self.periods))
        growth[index] = (growth[index] or 0.0) + row.growth
        covered[index] += row.covered

    def values(self, key: tuple[str, str]) -> list[float | None]:
        return list(self.growth.get(key, [None] * len(self.periods)))

    def measured(self, key: tuple[str, str]) -> list[float | None]:
        covered = self.covered.get(key, [0.0] * len(self.periods))
        return [
            min(1.0, c / seconds) if seconds > 0 else None
            for c, seconds in zip(covered, self._seconds, strict=True)
        ]


def _least(values: Iterable[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return min(known) if known else None


def _rounded(values: Iterable[float | None]) -> tuple[float | None, ...]:
    return tuple(round_metric(v) for v in values)


def indicator_meters(
    spec: IndicatorSpec, meters: Sequence[PlacedMeter], tree: MeterTree
) -> list[PlacedMeter]:
    """The meters whose energy an indicator counts: those it names, or those of its
    carrier counting for its place."""
    if spec.energy.meters:
        named = set(spec.energy.meters)
        return [m for m in meters if m.meter.id in named]
    return [m for m in counting(meters, tree, spec.place) if m.meter.carrier == spec.energy.carrier]


def build_report(
    rows: Iterable[TotalRow],
    periods: Sequence[Period],
    meters: Sequence[PlacedMeter],
    tree: MeterTree,
    places: Sequence[str],
    production: Mapping[str, Sequence[tuple[str, str]]],
    indicators: Sequence[IndicatorSpec],
    *,
    by: Grouping,
    timezone: str,
    now: datetime,
    factors: Sequence[Factor] = (),
) -> EnergyReport:
    """The report from the hourly totals of `rows`: `production`, each place's entities
    (kind, id) and those of the places under it."""
    bins = _Bins(periods, now)
    for row in rows:
        bins.add(row)
    meter_values = {m.meter.id: bins.values((m.meter.id, m.meter.total)) for m in meters}
    meter_series = []
    for placed in sorted(meters, key=lambda m: m.meter.id):
        meter = placed.meter
        children = tree.children(meter.id)
        parent = tree.parent(meter.id)
        unmetered = None
        if children:
            unmetered = _rounded(
                tree.unmetered(meter.id, {k: v[i] for k, v in meter_values.items()})
                for i in range(len(periods))
            )
        meter_series.append(
            MeterSeries(
                id=meter.id,
                carrier=meter.carrier,
                unit=meter.unit,
                parent=parent.id if parent is not None else None,
                measures=meter.measures,
                values=_rounded(meter_values[meter.id]),
                measured=_rounded(bins.measured((meter.id, meter.total))),
                unmetered=unmetered,
            )
        )
    by_factor = {factor.carrier: factor for factor in factors}
    place_series = []
    for place in places:
        by_carrier: dict[tuple[str, str], list[PlacedMeter]] = {}
        for placed in counting(meters, tree, place):
            by_carrier.setdefault((placed.meter.carrier, placed.meter.unit), []).append(placed)
        for (_, unit), chosen in sorted(by_carrier.items()):
            measured = [bins.measured((m.meter.id, m.meter.total)) for m in chosen]
            values = [
                _sum(meter_values[m.meter.id][i] for m in chosen) for i in range(len(periods))
            ]
            factor = by_factor.get(chosen[0].meter.carrier)
            place_series.append(
                PlaceEnergySeries(
                    place=place,
                    carrier=chosen[0].meter.carrier,
                    unit=unit,
                    meters=tuple(sorted(m.meter.id for m in chosen)),
                    values=_rounded(values),
                    co2e=_converted(values, factor.co2e if factor else None),
                    toe=_converted(values, factor.toe if factor else None),
                    measured=_rounded(_least(m[i] for m in measured) for i in range(len(periods))),
                )
            )
    indicator_series = []
    for spec in indicators:
        if spec.place not in places:
            continue
        chosen = indicator_meters(spec, meters, tree)
        producing = [
            entity_id
            for kind, entity_id in production.get(spec.place, ())
            if kind in spec.per.kinds
        ]
        made = [bins.values((entity_id, spec.per.total)) for entity_id in producing]
        less = spec.per.less
        lost = [bins.values((entity_id, less.total)) for entity_id in producing] if less else []
        energy = [_sum(meter_values[m.meter.id][i] for m in chosen) for i in range(len(periods))]
        per = [
            _less(_sum(m[i] for m in made), _sum(x[i] for x in lost)) for i in range(len(periods))
        ]
        shares = [bins.measured((m.meter.id, m.meter.total)) for m in chosen]
        indicator_series.append(
            IndicatorSeries(
                id=spec.id,
                name=spec.name,
                place=spec.place,
                unit=spec.unit,
                values=_rounded(
                    e / p if e is not None and p else None for e, p in zip(energy, per, strict=True)
                ),
                energy=_rounded(energy),
                per=_rounded(per),
                measured=_rounded(_least(m[i] for m in shares) for i in range(len(periods))),
            )
        )
    return EnergyReport(
        timezone=timezone,
        by=by,
        periods=tuple(periods),
        meters=tuple(meter_series),
        places=tuple(place_series),
        indicators=tuple(indicator_series),
        factors=tuple(
            FactorInfo(carrier=f.carrier, co2e=f.co2e, toe=f.toe, source=f.source) for f in factors
        ),
    )


def _converted(
    values: Sequence[float | None], factor: float | None
) -> tuple[float | None, ...] | None:
    if factor is None:
        return None
    return _rounded(v * factor if v is not None else None for v in values)


def report_csv(report: EnergyReport) -> str:
    """The report as CSV, a line a series and period: what spreadsheets take."""
    import csv
    import io

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        ["period", "start", "end", "series", "id", "carrier", "unit", "value", "measured"]
    )
    for index, period in enumerate(report.periods):
        head = [period.label, period.start.isoformat(), period.end.isoformat()]
        for meter in report.meters:
            writer.writerow([*head, "meter", meter.id, meter.carrier, meter.unit,
                             _cell(meter.values[index]), _cell(meter.measured[index])])  # fmt: skip
            if meter.unmetered is not None:
                writer.writerow([*head, "unmetered", meter.id, meter.carrier, meter.unit,
                                 _cell(meter.unmetered[index]), ""])  # fmt: skip
        for place in report.places:
            writer.writerow([*head, "place", place.place, place.carrier, place.unit,
                             _cell(place.values[index]), _cell(place.measured[index])])  # fmt: skip
            for series, unit, values in (
                ("co2e", "kg CO2e", place.co2e),
                ("toe", "toe", place.toe),
            ):
                if values is not None:
                    writer.writerow([*head, f"place-{series}", place.place, place.carrier, unit,
                                     _cell(values[index]), ""])  # fmt: skip
        for indicator in report.indicators:
            writer.writerow([*head, "indicator", indicator.id, "", indicator.unit or "",
                             _cell(indicator.values[index]), ""])  # fmt: skip
    return out.getvalue()


def _cell(value: float | None) -> str:
    return "" if value is None else f"{value:g}"
