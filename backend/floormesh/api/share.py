"""Anonymous access through a share link: `/s/<token>` pages use these endpoints."""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Header, Request, Response

from floormesh.api import replay
from floormesh.api.deps import MapsDep, RuntimeDep, SharesDep, csrf_protect
from floormesh.api.energy import By, Format, baseline_csv, baseline_report, baselines, energy
from floormesh.api.oee import Subject, oee, oee_csv
from floormesh.api.places import places
from floormesh.api.replay import (
    AccessDep,
    Cell,
    Floor,
    MetricQuery,
    Since,
    Threshold,
    Types,
    Until,
)
from floormesh.api.scenes import SCENE_RESPONSE, asked, scene_response
from floormesh.api.search import SearchLimit, SearchQuery, search
from floormesh.api.views import published_floor_map
from floormesh.energy.baselines import BaselineInfo, BaselineReport
from floormesh.energy.report import EnergyReport, report_csv
from floormesh.live.analysis import Analysis
from floormesh.live.heatmap import DEAD_BELOW, Heatmap
from floormesh.live.places import ViewPlaces
from floormesh.live.replay import ReplayChunk, ReplayEvents
from floormesh.live.search import DEFAULT_LIMIT, SearchResults
from floormesh.oee.report import OeeReport
from floormesh.views.errors import NotFoundError
from floormesh.views.models import SharedView, ShareOpen

router = APIRouter(prefix="/api/share", tags=["share"], dependencies=[Depends(csrf_protect)])

SharePassword = Annotated[str | None, Header(alias="X-Share-Password")]


@router.post("/{token}")
async def open_share(
    token: str, shares: SharesDep, body: Annotated[ShareOpen | None, Body()] = None
) -> SharedView:
    """What the public page needs to set itself up; 401 asks for the link's password."""
    access = await shares.open(token, body.password if body else None)
    spec = access.spec
    return SharedView(
        title=spec.title,
        maps=spec.maps,
        floors=spec.floors,
        mode=spec.mode,
        camera=spec.camera,
        walls=spec.walls,
        layers=spec.layers,
        embed=access.embed,
        replay=spec.replay,
        layout=spec.layout,
        locations=spec.locations,
        search=spec.search,
    )


@router.get(
    "/{token}/maps/{slug}/floors/{floor}/scene.json",
    response_class=Response,
    responses=SCENE_RESPONSE,
)
async def shared_scene(
    token: str,
    slug: str,
    floor: str,
    request: Request,
    shares: SharesDep,
    maps: MapsDep,
    password: SharePassword = None,
) -> Response:
    """A published floor scene of a map the shared view shows."""
    access = await shares.open(token, password, record=False)
    if slug not in access.spec.maps or (access.spec.floors and floor not in access.spec.floors):
        raise NotFoundError("not part of this view")
    return scene_response(await maps.stored_scene(None, slug, floor, **asked(request)))


@router.get("/{token}/floors/{floor}/scene.json", response_class=Response, responses=SCENE_RESPONSE)
async def shared_floor_scene(
    token: str,
    floor: str,
    request: Request,
    shares: SharesDep,
    maps: MapsDep,
    password: SharePassword = None,
) -> Response:
    """A published floor scene of the shared view; the floor names its map."""
    access = await shares.open(token, password, record=False)
    map_slug = await published_floor_map(maps, access.spec.maps, access.spec.floors, floor)
    return scene_response(await maps.stored_scene(None, map_slug, floor, **asked(request)))


@router.get("/{token}/replay")
async def shared_replay(
    token: str,
    runtime: RuntimeDep,
    access: AccessDep,
    since: Since,
    until: Until = None,
    password: SharePassword = None,
) -> ReplayChunk:
    """The shared view as it was, when it is replayed through its share links (`replay`)."""
    grant = await access.for_share(token, password)
    return await replay.chunk(runtime, grant, f"share:{grant.link_id}", since, until)


@router.get("/{token}/events")
async def shared_events(
    token: str,
    runtime: RuntimeDep,
    access: AccessDep,
    since: Since,
    until: Until = None,
    types: Types = None,
    password: SharePassword = None,
) -> ReplayEvents:
    """Events of the shared view's past, when it is replayed through its share links."""
    grant = await access.for_share(token, password)
    return await replay.events(runtime, grant, f"share:{grant.link_id}", since, until, types)


@router.get("/{token}/analysis")
async def shared_analysis(
    token: str,
    runtime: RuntimeDep,
    access: AccessDep,
    since: Since,
    until: Until = None,
    password: SharePassword = None,
) -> Analysis:
    """Analyses of the shared view's past, when it is replayed through its share links."""
    grant = await access.for_share(token, password)
    return await replay.analysis(runtime, grant, f"share:{grant.link_id}", since, until)


@router.get("/{token}/places")
async def shared_places(
    token: str, runtime: RuntimeDep, access: AccessDep, password: SharePassword = None
) -> ViewPlaces:
    """The places of the shared view, with what it shows in each."""
    return places(runtime, await access.for_share(token, password))


@router.get("/{token}/energy", response_model=EnergyReport)
async def shared_energy(
    token: str,
    runtime: RuntimeDep,
    access: AccessDep,
    since: Since,
    until: Until = None,
    by: By = "day",
    format: Format = "json",
    password: SharePassword = None,
) -> EnergyReport | Response:
    """What the meters the view shows used over `[from, to)` (`to`: now), by hour, day,
    week, month or shift in the site's time zone, with its places' energy and indicators
    through its share link (ADR-0048); `format=csv` for a spreadsheet."""
    report = await energy(runtime, await access.for_share(token, password), since, until, by)
    if format == "csv":
        return Response(
            report_csv(report),
            media_type="text/csv; charset=utf-8",
            headers={"content-disposition": 'attachment; filename="energy.csv"'},
        )
    return report


@router.get("/{token}/oee", response_model=OeeReport)
async def shared_oee(
    token: str,
    runtime: RuntimeDep,
    access: AccessDep,
    since: Since,
    until: Until = None,
    by: By = "day",
    subject: Subject = None,
    format: Format = "json",
    password: SharePassword = None,
) -> OeeReport | Response:
    """The OEE of the entities the view shows that produce, and of its places, over
    `[from, to)` (`to`: now) by hour, day, week, month or shift, with the losses and the
    stops' reasons of `subject` (an entity, a place; the whole view by default)
    through its share link
    (ADR-0055); `format=csv` for a spreadsheet."""
    report = await oee(runtime, await access.for_share(token, password), since, until, by, subject)
    if format == "csv":
        return Response(
            oee_csv(report),
            media_type="text/csv; charset=utf-8",
            headers={"content-disposition": 'attachment; filename="oee.csv"'},
        )
    return report


@router.get("/{token}/energy/baselines")
async def shared_baselines_list(
    token: str, runtime: RuntimeDep, access: AccessDep, password: SharePassword = None
) -> list[BaselineInfo]:
    """The baselines of the indicators of the places the view shows, each fitted on its
    reference period (ADR-0048)."""
    return await baselines(runtime, await access.for_share(token, password))


@router.get("/{token}/energy/baselines/{baseline}", response_model=BaselineReport)
async def shared_baselines_report(
    token: str,
    baseline: str,
    runtime: RuntimeDep,
    access: AccessDep,
    since: Since,
    until: Until = None,
    by: By = "day",
    format: Format = "json",
    password: SharePassword = None,
) -> BaselineReport | Response:
    """What a baseline expects over `[from, to)` for what was made, what was measured, the
    saving and its running sum, by day, week or month; `format=csv` for a spreadsheet."""
    report = await baseline_report(
        runtime, await access.for_share(token, password), baseline, since, until, by
    )
    if format == "csv":
        return Response(
            baseline_csv(report),
            media_type="text/csv; charset=utf-8",
            headers={"content-disposition": f'attachment; filename="{baseline}.csv"'},
        )
    return report


@router.get("/{token}/search")
async def shared_search(
    token: str,
    runtime: RuntimeDep,
    access: AccessDep,
    q: SearchQuery,
    limit: SearchLimit = DEFAULT_LIMIT,
    password: SharePassword = None,
) -> SearchResults:
    """What the shared view lets its visitors look for (ADR-0040)."""
    return await search(runtime, await access.for_share(token, password), q, limit)


@router.get("/{token}/heatmap")
async def shared_heatmap(
    token: str,
    runtime: RuntimeDep,
    access: AccessDep,
    maps: MapsDep,
    floor: Floor,
    since: Since,
    until: Until = None,
    metric: MetricQuery = "occupancy",
    cell: Cell = 1.0,
    threshold: Threshold = DEAD_BELOW,
    password: SharePassword = None,
) -> Heatmap:
    """A heatmap of the shared view's past, when it is replayed through its share links."""
    grant = await access.for_share(token, password)
    key = f"share:{grant.link_id}"
    return await replay.heatmap(
        runtime, grant, key, maps, floor, metric, since, until, cell=cell, threshold=threshold
    )
