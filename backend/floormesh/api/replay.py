"""Replays over REST (ADR-0023): a view as it was, a chunk at a time, its events, its
heatmaps and analyses.

Signed-in users replay the views they can read; share links only views that
say `replay: true`. Both with the rights of now (privacy included), and at a
bounded pace: a chunk covers at most 15 minutes, a list of events, a heatmap
or an analysis a day.
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Annotated, Final

from fastapi import Depends, HTTPException, Query, status

from floormesh.api.deps import RuntimeDep
from floormesh.api.energy import view_meters
from floormesh.api.oee import oee_map
from floormesh.energy.heatmap import ENERGY_METRICS, energy_heatmap, place_values
from floormesh.energy.meters import MeterTree
from floormesh.live.access import Grant, ViewAccess
from floormesh.live.analysis import Analyses, Analysis, AnalysisError
from floormesh.live.heatmap import DEAD_BELOW, LONGEST_RANGE, Heatmap, HeatmapError, HeatmapMetric
from floormesh.live.replay import (
    ReplayChunk,
    Replayer,
    ReplayError,
    ReplayEvents,
    StatusChange,
)
from floormesh.mapping.scene import Bounds
from floormesh.runtime import Runtime
from floormesh.views.errors import ForbiddenError, InvalidError, NotFoundError
from floormesh.views.maps import MapService
from floormesh.widgets.totals import hour_of

MAX_CHUNK: Final = timedelta(minutes=15)
MAX_EVENTS: Final = timedelta(hours=24)
RANGE_SLACK: Final = timedelta(minutes=1)
"""Ranges ending now are a little longer by the time they arrive."""

MIN_CELL: Final = 0.25
MAX_CELL: Final = 10.0

Since = Annotated[datetime, Query(alias="from", description="ISO 8601; UTC when no zone")]
Until = Annotated[
    datetime | None,
    Query(alias="to", description="ISO 8601; without it, only the view at `from`"),
]
Types = Annotated[
    list[str] | None, Query(alias="type", description="Only these events (repeat the parameter)")
]
Floor = Annotated[str, Query(description="One of the view's floors")]
MetricQuery = Annotated[HeatmapMetric, Query(alias="metric")]
Cell = Annotated[float, Query(ge=MIN_CELL, le=MAX_CELL, description="Side of a cell, in metres")]
Threshold = Annotated[
    float, Query(ge=-120.0, le=0.0, description="`dead_zones`: dead below this signal (dBm)")
]


def get_access(runtime: RuntimeDep) -> ViewAccess:
    if runtime.view_access is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "replays need a database")
    return runtime.view_access


AccessDep = Annotated[ViewAccess, Depends(get_access)]


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _range(
    since: datetime, until: datetime | None, longest: timedelta, now: datetime
) -> tuple[datetime, datetime]:
    start = _utc(since)
    end = _utc(until) if until is not None else start
    if end < start:
        raise InvalidError("`to` is before `from`")
    if end - start > longest + RANGE_SLACK:
        seconds = longest.total_seconds()
        limit = f"{seconds / 3600:g} hours" if seconds >= 3600 else f"{seconds / 60:g} minutes"
        raise InvalidError(f"at most {limit} at a time")
    if start > now:
        raise InvalidError("`from` is in the future")
    end = min(end, now)
    return max(start, end - longest), end  # within the slack: the latest part


def replayer(runtime: Runtime, grant: Grant) -> Replayer:
    if runtime.history_reader is None:
        raise NotFoundError("no history is kept here")
    links = runtime.links
    return Replayer(
        replace(grant.view, can_operate=False),  # the past is looked at, not acted on
        runtime.history_reader,
        runtime.widget_engine,
        locate=runtime.zones.locate,
        cables=links.records if links is not None else list,
        now=runtime.clock,
    )


async def audited(
    runtime: Runtime, grant: Grant, what: str, since: datetime, until: datetime
) -> None:
    """Views showing people as they are: who looked at their past, and when (audit log)."""
    if grant.view.persons == "full" and runtime.replay_audit is not None:
        await runtime.replay_audit.record(
            view_id=grant.view.view_id,
            actor_id=grant.user_id,
            link_id=grant.link_id,
            what=what,
            since=since,
            until=until,
        )


def allowed(grant: Grant) -> None:
    """Share links replay only views that say so."""
    if grant.link_id is not None and not grant.view.spec.replay:
        raise ForbiddenError("this view is not replayed through its share links")


async def chunk(
    runtime: Runtime, grant: Grant, key: str, since: datetime, until: datetime | None
) -> ReplayChunk:
    allowed(grant)
    runtime.replay_rate.check(key)
    start, end = _range(since, until, MAX_CHUNK, runtime.clock())
    await audited(runtime, grant, "replay", start, end)
    try:
        return await replayer(runtime, grant).chunk(start, end)
    except ReplayError as error:
        raise InvalidError(str(error)) from None


async def events(
    runtime: Runtime,
    grant: Grant,
    key: str,
    since: datetime,
    until: datetime | None,
    types: list[str] | None,
) -> ReplayEvents:
    allowed(grant)
    runtime.replay_rate.check(key)
    start, end = _range(since, until or runtime.clock(), MAX_EVENTS, runtime.clock())
    await audited(runtime, grant, "events", start, end)
    try:
        return await replayer(runtime, grant).events(start, end, types)
    except ReplayError as error:
        raise InvalidError(str(error)) from None


async def statuses(
    runtime: Runtime, grant: Grant, key: str, entity_id: str, since: datetime, until: datetime
) -> tuple[list[StatusChange], bool]:
    """How one entity's status changed over `[since, until]` (at most a day), as the view
    showed it."""
    allowed(grant)
    runtime.replay_rate.check(key)
    start, end = _range(since, until, MAX_EVENTS, runtime.clock())
    try:
        return await replayer(runtime, grant).statuses(entity_id, start, end)
    except ReplayError as error:
        raise InvalidError(str(error)) from None


async def analysis(
    runtime: Runtime, grant: Grant, key: str, since: datetime, until: datetime | None
) -> Analysis:
    allowed(grant)
    runtime.replay_rate.check(key)
    reader = runtime.history_reader
    if reader is None:
        raise NotFoundError("no history is kept here")
    start, end = _range(since, until or runtime.clock(), MAX_EVENTS, runtime.clock())
    await audited(runtime, grant, "analysis", start, end)
    try:
        return await Analyses(reader).compute(grant.view, replayer(runtime, grant), start, end)
    except (AnalysisError, ReplayError) as error:
        raise InvalidError(str(error)) from None


async def _energy_heatmap(
    runtime: Runtime,
    grant: Grant,
    floor: str,
    bounds: Bounds,
    metric: HeatmapMetric,
    start: datetime,
    end: datetime,
    cell: float,
) -> Heatmap:
    meters, _, _ = view_meters(runtime, grant)
    tree = MeterTree(m.meter for m in meters)
    rows = None
    if metric == "energy":
        counters = {m.meter.id for m in meters}
        rows = await runtime.totals.sink.between(hour_of(start), end, counters, None)
    else:
        start = end = runtime.clock()  # now
    values = place_values(meters, tree, runtime.places, floor, rows=rows)
    try:
        return energy_heatmap(metric, floor, bounds, start, end, values, runtime.places, cell=cell)
    except HeatmapError as error:
        raise InvalidError(str(error)) from None


async def heatmap(
    runtime: Runtime,
    grant: Grant,
    key: str,
    maps: MapService,
    floor: str,
    metric: HeatmapMetric,
    since: datetime,
    until: datetime | None,
    *,
    cell: float = 1.0,
    threshold: float = DEAD_BELOW,
) -> Heatmap:
    allowed(grant)
    runtime.replay_rate.check(key)
    if not MIN_CELL <= cell <= MAX_CELL:
        raise InvalidError(f"cells are {MIN_CELL:g} to {MAX_CELL:g} m")
    start, end = _range(since, until or runtime.clock(), LONGEST_RANGE, runtime.clock())
    map_slug = (await maps.floor_maps()).get(floor)
    if map_slug is None or floor not in grant.view.floors:
        raise NotFoundError("not part of this view")
    bounds = (await maps.scene(None, map_slug, floor)).bounds
    if metric in ENERGY_METRICS:  # places by their electricity (ADR-0048)
        return await _energy_heatmap(runtime, grant, floor, bounds, metric, start, end, cell)
    if metric == "oee":  # places and machines by their OEE (ADR-0055)
        return await oee_map(runtime, grant, floor, bounds, start, end, cell)
    if runtime.heatmaps is None:
        raise NotFoundError("no history is kept here")
    await audited(runtime, grant, "heatmap", start, end)
    try:
        return await runtime.heatmaps.compute(
            grant.view,
            floor,
            bounds,
            metric,
            start,
            end,
            cell=cell,
            locate=runtime.zones.locate,
            threshold=threshold,
        )
    except HeatmapError as error:
        raise InvalidError(str(error)) from None
