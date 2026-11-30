"""The OEE of a view's entities and places over periods (ADR-0055): by hour, day, week,
month or shift, as energy's periods are (ADR-0048).

Each hourly total falls in the period its hour starts in. An entity's OEE in a period is
worked out from its sums; a place's from the sums of the entities in it and in the
places under it. For one subject (an entity, a place, or the whole view) the report
also gives the losses over the whole span, as a cascade from the time planned to the
time of the good pieces, and the Pareto of the stops' reasons: their time, and how many
there were.
"""

from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

from floormesh.core.model import ContractModel
from floormesh.energy.report import Grouping, Period
from floormesh.oee.figures import Figures
from floormesh.oee.names import IDEAL, MICRO, PLANNED, RUN, SETUP, STOP
from floormesh.widgets.metrics import round_metric
from floormesh.widgets.models import LossCategory, OeeSpec
from floormesh.widgets.totals import TotalRow

type LossKind = Literal[
    "planned",
    "stop",
    "setup",
    "unaccounted",
    "run",
    "short_stops",
    "speed",
    "ideal",
    "scrap",
    "good",
]

type Category = LossCategory | Literal["unspecified"]
"""What a stop is lost to (`unspecified`: no reason said)."""


class OeeWhole(ContractModel):
    """An OEE over the whole span."""

    planned: float
    """Hours planned."""

    availability: float | None
    performance: float | None
    quality: float | None
    oee: float | None


class OeePeriods(ContractModel):
    """An OEE period by period, and over the whole span."""

    planned: tuple[float | None, ...]
    """Hours planned each period; `null` with none."""

    availability: tuple[float | None, ...]
    performance: tuple[float | None, ...]
    quality: tuple[float | None, ...]
    oee: tuple[float | None, ...]
    whole: OeeWhole


class OeeSeries(OeePeriods):
    """An entity's or a place's OEE, period by period."""

    id: str
    kind: str | None
    """The entity's kind; `null` for a place."""


class Loss(ContractModel):
    """A step of the cascade, in hours."""

    kind: LossKind
    """`planned`, then what is lost to stops (by category), setups and no state, down to
    `run`; to short stops and speed, down to `ideal`; to scrap, down to `good`."""

    category: Category | None = None
    """For a stop: what it was lost to (`unspecified`: no reason said)."""

    hours: float


class ReasonTotal(ContractModel):
    reason: str | None
    """`null`: no reason said."""

    label: str
    category: Category
    hours: float
    stops: int
    """How many stops began in the span with this reason."""


class OeeReport(ContractModel):
    timezone: str
    by: Grouping
    periods: tuple[Period, ...]
    entities: tuple[OeeSeries, ...]
    places: tuple[OeeSeries, ...]
    subject: str | None
    """What `overall`, the cascade and the Pareto are of: an entity, a place, or the whole
    view."""

    overall: OeePeriods

    losses: tuple[Loss, ...]
    pareto: tuple[ReasonTotal, ...]


@dataclass(frozen=True, slots=True)
class Producer:
    """An entity of the view that produces: its widget's `oee`, its totals' names."""

    id: str
    kind: str
    oee: OeeSpec
    pieces: str
    scrap: str | None
    places: frozenset[str]


def _hours(seconds: float) -> float:
    """To the millisecond first: time moved from a total to another, added up minute by
    minute, leaves the first a float's error rather than nothing."""
    return round_metric(round(seconds, 3) / 3600) or 0.0


def _periods(by_period: Sequence[Figures], whole: Figures) -> dict[str, Any]:
    return {
        "planned": tuple(_hours(f.planned) if f.planned else None for f in by_period),
        "availability": tuple(round_metric(f.availability) for f in by_period),
        "performance": tuple(round_metric(f.performance) for f in by_period),
        "quality": tuple(round_metric(f.quality) for f in by_period),
        "oee": tuple(f.oee for f in by_period),
        "whole": _whole(whole),
    }


def _series(
    subject: str, kind: str | None, by_period: Sequence[Figures], whole: Figures
) -> OeeSeries:
    return OeeSeries(id=subject, kind=kind, **_periods(by_period, whole))


def _whole(found: Figures) -> OeeWhole:
    return OeeWhole(
        planned=_hours(found.planned),
        availability=round_metric(found.availability),
        performance=round_metric(found.performance),
        quality=round_metric(found.quality),
        oee=found.oee,
    )


def categories(producers: Iterable[Producer]) -> dict[tuple[str, str], tuple[str, LossCategory]]:
    """(entity, reason) → the reason's label and category, as its widget lists them."""
    found: dict[tuple[str, str], tuple[str, LossCategory]] = {}
    for producer in producers:
        for reason in producer.oee.reasons:
            found[(producer.id, reason.id)] = (reason.label, reason.category)
    return found


def build_report(
    rows: Iterable[TotalRow],
    stops: Mapping[tuple[str, str | None], int],
    periods: Sequence[Period],
    producers: Sequence[Producer],
    places: Sequence[str],
    *,
    by: Grouping,
    timezone: str,
    subject: str | None,
) -> OeeReport:
    starts = [p.start for p in periods]
    known = {p.id: p for p in producers}
    figures: dict[str, list[Figures]] = {p.id: [Figures() for _ in periods] for p in producers}
    for row in rows:
        producer = known.get(row.entity_id)
        if producer is None or not periods:
            continue
        i = bisect_right(starts, row.ts) - 1
        if i < 0 or row.ts >= periods[i].end:
            continue
        figures[producer.id][i].take(row.total, row.growth, producer.pieces, producer.scrap)
    entities = []
    wholes: dict[str, Figures] = {}
    for producer in producers:
        whole = Figures()
        for each in figures[producer.id]:
            whole.add(each)
        wholes[producer.id] = whole
        entities.append(_series(producer.id, producer.kind, figures[producer.id], whole))
    place_series = []
    for place in places:
        inside = [p for p in producers if place in p.places]
        if not inside:
            continue
        summed = [Figures() for _ in periods]
        whole = Figures()
        for producer in inside:
            for i, each in enumerate(figures[producer.id]):
                summed[i].add(each)
            whole.add(wholes[producer.id])
        place_series.append(_series(place, None, summed, whole))
    chosen = [p for p in producers if subject is None or p.id == subject or subject in p.places]
    trend = [Figures() for _ in periods]
    overall = Figures()
    for producer in chosen:
        for i, each in enumerate(figures[producer.id]):
            trend[i].add(each)
        overall.add(wholes[producer.id])
    labels = categories(producers)
    return OeeReport(
        timezone=timezone,
        by=by,
        periods=tuple(periods),
        entities=tuple(entities),
        places=tuple(place_series),
        subject=subject,
        overall=OeePeriods(**_periods(trend, overall)),
        losses=cascade([(p.id, wholes[p.id]) for p in chosen], labels),
        pareto=pareto([(p.id, wholes[p.id]) for p in chosen], stops, labels),
    )


CATEGORY_ORDER: Final[tuple[Category, ...]] = (
    "breakdown", "material", "tooling", "quality", "organisation", "other", "unspecified"
)  # fmt: skip


def _category(
    labels: Mapping[tuple[str, str], tuple[str, LossCategory]], entity_id: str, reason: str | None
) -> tuple[str, Category]:
    if reason is None:
        return "No reason", "unspecified"
    return labels.get((entity_id, reason), (reason, "other"))


def cascade(
    subjects: Sequence[tuple[str, Figures]],
    labels: Mapping[tuple[str, str], tuple[str, LossCategory]],
) -> tuple[Loss, ...]:
    """From the time planned to the time of the good pieces, what each loss took. The
    scrap's time is each entity's ideal time for the pieces it scrapped."""
    whole = Figures()
    by_category: dict[Category, float] = {}
    scrapped = 0.0
    for entity_id, each in subjects:
        whole.add(each)
        for reason, seconds in each.stops.items():
            category = _category(labels, entity_id, reason)[1]
            by_category[category] = by_category.get(category, 0.0) + seconds
        if each.pieces:
            scrapped += each.ideal * min(each.scrap, each.pieces) / each.pieces
    if not whole.planned:
        return ()
    steps = [Loss(kind="planned", hours=_hours(whole.planned))]
    for category in CATEGORY_ORDER:
        if _hours(by_category.get(category, 0.0)) > 0:
            steps.append(Loss(kind="stop", category=category, hours=_hours(by_category[category])))
    if whole.setup:
        steps.append(Loss(kind="setup", hours=_hours(whole.setup)))
    steps.append(Loss(kind="unaccounted", hours=_hours(whole.unaccounted)))
    steps.append(Loss(kind="run", hours=_hours(whole.run)))
    if whole.micro:
        steps.append(Loss(kind="short_stops", hours=_hours(whole.micro)))
    speed = max(0.0, whole.run - whole.micro - whole.ideal)
    steps.append(Loss(kind="speed", hours=_hours(speed)))
    steps.append(Loss(kind="ideal", hours=_hours(whole.ideal)))
    steps.append(Loss(kind="scrap", hours=_hours(scrapped)))
    steps.append(Loss(kind="good", hours=_hours(whole.ideal - scrapped)))
    return tuple(steps)


def pareto(
    subjects: Sequence[tuple[str, Figures]],
    stops: Mapping[tuple[str, str | None], int],
    labels: Mapping[tuple[str, str], tuple[str, LossCategory]],
) -> tuple[ReasonTotal, ...]:
    """The stops' reasons, the longest first: their time, and how many stops (`stops`: by
    entity and reason)."""
    wanted = {entity_id for entity_id, _ in subjects}
    seconds: dict[str | None, float] = {}
    count: dict[str | None, int] = {}
    named: dict[str | None, tuple[str, Category]] = {}
    for entity_id, each in subjects:
        for reason, value in each.stops.items():
            seconds[reason] = seconds.get(reason, 0.0) + value
            named.setdefault(reason, _category(labels, entity_id, reason))
    for (entity_id, reason), many in stops.items():
        if entity_id in wanted:
            count[reason] = count.get(reason, 0) + many
            named.setdefault(reason, _category(labels, entity_id, reason))
    kept = [r for r in named if _hours(seconds.get(r, 0.0)) > 0 or count.get(r)]
    reasons = sorted(kept, key=lambda r: (-seconds.get(r, 0.0), -count.get(r, 0), r or ""))
    return tuple(
        ReasonTotal(
            reason=reason,
            label=named[reason][0],
            category=named[reason][1],
            hours=_hours(seconds.get(reason, 0.0)),
            stops=count.get(reason, 0),
        )
        for reason in reasons
    )


OEE_TOTALS: Final = (PLANNED, RUN, SETUP, STOP, MICRO, IDEAL)
"""Totals the report reads (with the `oee.stop.<reason>` ones and the pieces' totals)."""
