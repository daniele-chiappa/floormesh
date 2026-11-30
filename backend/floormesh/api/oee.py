"""The OEE of a view's entities and places over periods (ADR-0055), for REST."""

import csv
import io
from datetime import UTC, datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Query

from floormesh.core.containment import anchor
from floormesh.core.entity import Position
from floormesh.energy.report import EnergyError, Grouping, periods_between
from floormesh.live.access import Grant
from floormesh.live.heatmap import Heatmap
from floormesh.live.privacy import PERSON_KINDS
from floormesh.live.view import Counted
from floormesh.mapping.scene import Bounds
from floormesh.oee.heatmap import figures_of, oee_heatmap
from floormesh.oee.report import OeeReport, Producer, build_report
from floormesh.runtime import Runtime
from floormesh.views.errors import InvalidError, NotFoundError
from floormesh.widgets.totals import hour_of

Subject = Annotated[
    str | None,
    Query(max_length=128, description="An entity or a place: the losses and reasons of"),
]


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def view_producers(
    runtime: Runtime, grant: Grant
) -> tuple[list[Producer], list[str], dict[str, Position]]:
    """The entities the view shows that produce (their widget has `oee`), with the places
    they are in; the places it shows, root first; where those entities are."""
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
    producers: list[Producer] = []
    positions: dict[str, Position] = {}
    for entity in store.snapshot():
        container = anchor(store, entity) if entity.position is None else None
        zones = membership((container or entity).id)
        outcome = view.evaluate(
            entity, zones, widgets, container.position if container is not None else None
        )
        if outcome is None or isinstance(outcome, Counted) or outcome.kind in PERSON_KINDS:
            continue
        package = widgets.registry.get(outcome.widget.widget)
        oee = package.spec.oee if package is not None else None
        if oee is None:
            continue
        producers.append(
            Producer(
                entity.id,
                entity.kind,
                oee,
                oee.pieces,
                oee.scrap,
                tree.holding(zones) & shown,
            )
        )
        position = entity.position or (container.position if container is not None else None)
        if position is not None:
            positions[entity.id] = position
    producers.sort(key=lambda p: p.id)
    return producers, [place for place, _ in tree.depth_first(shown)], positions


async def oee(
    runtime: Runtime,
    grant: Grant,
    since: datetime,
    until: datetime | None,
    by: Grouping,
    subject: str | None = None,
) -> OeeReport:
    """The OEE of the view's entities that produce, and of its places, over `[from, to)`
    (`to`: now) grouped `by`; the losses and the reasons of `subject` (an entity, a
    place; the whole view by default)."""
    producers, places, _ = view_producers(runtime, grant)
    if subject is not None and subject not in {p.id for p in producers} | set(places):
        raise NotFoundError(f"the view shows no entity or place {subject!r} that produces")
    shifts = runtime.shifts
    zone = ZoneInfo(shifts.file.timezone)
    now = runtime.clock()
    try:
        periods = periods_between(
            _utc(since), _utc(until) if until is not None else now, by, zone, shifts.schedule(())
        )
    except EnergyError as error:
        raise InvalidError(str(error)) from None
    ids = [p.id for p in producers]
    sink = runtime.totals.sink
    if not periods or not ids:
        rows, stops = [], {}
    else:
        if by in ("day", "week", "month"):  # whole days: added up by the database
            rows = await sink.daily(periods[0].start, periods[-1].end, ids, zone.key, by)
        else:
            rows = await sink.between(periods[0].start, periods[-1].end, ids)
        stops = await runtime.stops.counts(periods[0].start, periods[-1].end, ids)
    return build_report(
        rows,
        stops,
        periods,
        producers,
        places,
        by=by,
        timezone=shifts.file.timezone,
        subject=subject,
    )


def oee_csv(report: OeeReport) -> str:
    """A row a subject and a period: hours planned, availability, performance, quality
    and OEE."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        [
            "subject",
            "kind",
            "period",
            "start",
            "planned_h",
            "availability",
            "performance",
            "quality",
            "oee",
        ]
    )
    for series in (*report.places, *report.entities):
        for i, period in enumerate(report.periods):
            writer.writerow(
                [
                    series.id,
                    series.kind or "place",
                    period.label,
                    period.start.isoformat(),
                    *(
                        _cell(values[i])
                        for values in (
                            series.planned,
                            series.availability,
                            series.performance,
                            series.quality,
                            series.oee,
                        )
                    ),
                ]
            )
    return out.getvalue()


def _cell(value: float | None) -> str:
    return "" if value is None else f"{value:g}"


async def oee_map(
    runtime: Runtime,
    grant: Grant,
    floor: str,
    bounds: Bounds,
    start: datetime,
    end: datetime,
    cell: float,
) -> Heatmap:
    """The floor's places, and the entities that produce on it, by their OEE over the hours
    `[start, end)` touches."""
    producers, _, positions = view_producers(runtime, grant)
    ids = [p.id for p in producers]
    rows = await runtime.totals.sink.between(hour_of(start), end, ids) if ids else []
    return oee_heatmap(
        floor,
        bounds,
        start,
        end,
        producers,
        figures_of(rows, producers),
        {id: (at.x, at.y) for id, at in positions.items() if at.floor == floor},
        runtime.places,
        cell=cell,
    )
