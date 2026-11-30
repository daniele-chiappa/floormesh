"""Views (definitions as JSON or YAML) and their share links."""

import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Header, Query, Request, Response, status

from floormesh.api import replay
from floormesh.api.deps import (
    AuthDep,
    MapsDep,
    RuntimeDep,
    SharesDep,
    UserDep,
    ViewsDep,
    csrf_protect,
)
from floormesh.api.documents import read_document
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
from floormesh.energy.baselines import BaselineInfo, BaselineReport
from floormesh.energy.report import EnergyReport, report_csv
from floormesh.live.analysis import Analysis
from floormesh.live.heatmap import DEAD_BELOW, Heatmap
from floormesh.live.places import ViewPlaces
from floormesh.live.replay import ReplayChunk, ReplayEvents
from floormesh.live.search import DEFAULT_LIMIT, SearchResults
from floormesh.oee.report import OeeReport
from floormesh.views.errors import InvalidError, NotFoundError
from floormesh.views.maps import MapService
from floormesh.views.models import (
    ShareCreate,
    ShareCreated,
    ShareLinkInfo,
    TeamGrant,
    ViewCheck,
    ViewInfo,
    ViewTeams,
)
from floormesh.views.views import parse_spec

router = APIRouter(prefix="/api/views", tags=["views"], dependencies=[Depends(csrf_protect)])

Confirm = Annotated[bool, Query(description="Administrators: allow a public view to show people")]


def _revision(if_match: str | None) -> int | None:
    if if_match is None:
        return None
    value = if_match.strip().strip('"').removeprefix("W/").strip('"')
    if not value.isdigit():
        raise InvalidError("If-Match must be the view's revision number")
    return int(value)


@router.get("")
async def list_views(views: ViewsDep, principal: UserDep) -> list[ViewInfo]:
    return await views.list_views(principal)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_view(
    request: Request, views: ViewsDep, principal: UserDep, confirm_public_persons: Confirm = False
) -> ViewInfo:
    """Create a view from its definition (JSON, or YAML with `Content-Type: application/yaml`)."""
    spec = parse_spec(await read_document(request))
    return await views.create(principal, spec, confirm_public_persons=confirm_public_persons)


@router.post("/check")
async def check_view(
    request: Request, views: ViewsDep, principal: UserDep, confirm_public_persons: Confirm = False
) -> ViewCheck:
    """Validate a definition (JSON or YAML) as saving it would, without saving it."""
    try:
        spec = parse_spec(await read_document(request))
        await views.check(principal, spec, confirm_public_persons=confirm_public_persons)
    except InvalidError as error:
        return ViewCheck(valid=False, problems=tuple(str(error).split("\n")))
    return ViewCheck(valid=True, problems=())


@router.get("/{slug}")
async def get_view(slug: str, views: ViewsDep, principal: UserDep, response: Response) -> ViewInfo:
    info = await views.get(principal, slug)
    response.headers["ETag"] = f'"{info.revision}"'
    return info


@router.get("/{slug}/floors/{floor}/scene.json", response_class=Response, responses=SCENE_RESPONSE)
async def view_floor_scene(
    slug: str, floor: str, request: Request, views: ViewsDep, maps: MapsDep, principal: UserDep
) -> Response:
    """A published floor scene of the view; floor ids are unique, so they name their map."""
    spec = (await views.get(principal, slug)).spec
    map_slug = await published_floor_map(maps, spec.maps, spec.floors, floor)
    return scene_response(await maps.stored_scene(None, map_slug, floor, **asked(request)))


async def published_floor_map(
    maps: MapService, view_maps: Sequence[str], view_floors: Sequence[str], floor: str
) -> str:
    """The published map a view's floor is on (floor ids are unique), or not found."""
    map_slug = (await maps.floor_maps()).get(floor)
    if map_slug is None or map_slug not in view_maps or (view_floors and floor not in view_floors):
        raise NotFoundError("not part of this view")
    return map_slug


@router.get(
    "/{slug}/maps/{map_slug}/floors/{floor}/scene.json",
    response_class=Response,
    responses=SCENE_RESPONSE,
)
async def view_scene(
    slug: str,
    map_slug: str,
    floor: str,
    request: Request,
    views: ViewsDep,
    maps: MapsDep,
    principal: UserDep,
) -> Response:
    """A published floor scene of one of the view's maps.

    Reading a view is enough to see its maps, like with a share link: the view's
    editor could read them when saving it.
    """
    spec = (await views.get(principal, slug)).spec
    if map_slug not in spec.maps or (spec.floors and floor not in spec.floors):
        raise NotFoundError("not part of this view")
    return scene_response(await maps.stored_scene(None, map_slug, floor, **asked(request)))


@router.get("/{slug}/replay")
async def replay_view(
    slug: str,
    runtime: RuntimeDep,
    access: AccessDep,
    principal: UserDep,
    since: Since,
    until: Until = None,
) -> ReplayChunk:
    """The view as it was at `from`, and what changed until `to` (at most 15 minutes),
    with the rights of now (ADR-0023)."""
    grant = await access.for_user(principal, slug)
    return await replay.chunk(runtime, grant, f"user:{principal.user_id}", since, until)


@router.get("/{slug}/events")
async def view_events(
    slug: str,
    runtime: RuntimeDep,
    access: AccessDep,
    principal: UserDep,
    since: Since,
    until: Until = None,
    types: Types = None,
) -> ReplayEvents:
    """Events of `[from, to]` (at most a day; `to` defaults to now) of the entities the view
    showed then: zones, doors, connectors and widget events."""
    grant = await access.for_user(principal, slug)
    return await replay.events(runtime, grant, f"user:{principal.user_id}", since, until, types)


@router.get("/{slug}/analysis")
async def view_analysis(
    slug: str,
    runtime: RuntimeDep,
    access: AccessDep,
    principal: UserDep,
    since: Since,
    until: Until = None,
) -> Analysis:
    """Stays in zones, roaming between access points, doors and gates over `[from, to]`
    (at most a day; `to` defaults to now), through the view (ADR-0023)."""
    grant = await access.for_user(principal, slug)
    return await replay.analysis(runtime, grant, f"user:{principal.user_id}", since, until)


@router.get("/{slug}/places")
async def view_places(
    slug: str, runtime: RuntimeDep, access: AccessDep, principal: UserDep
) -> ViewPlaces:
    """The tree of the places the view shows (zones with a level, ADR-0025), with what it
    shows in each by kind and its head count, summed up the tree."""
    return places(runtime, await access.for_user(principal, slug))


@router.get("/{slug}/energy", response_model=EnergyReport)
async def view_energy(
    slug: str,
    runtime: RuntimeDep,
    access: AccessDep,
    principal: UserDep,
    since: Since,
    until: Until = None,
    by: By = "day",
    format: Format = "json",
) -> EnergyReport | Response:
    """What the meters the view shows used over `[from, to)` (`to`: now), by hour, day,
    week, month or shift in the site's time zone, with its places' energy and indicators
    (ADR-0048); `format=csv` for a spreadsheet."""
    report = await energy(runtime, await access.for_user(principal, slug), since, until, by)
    if format == "csv":
        return Response(
            report_csv(report),
            media_type="text/csv; charset=utf-8",
            headers={"content-disposition": 'attachment; filename="energy.csv"'},
        )
    return report


@router.get("/{slug}/oee", response_model=OeeReport)
async def view_oee(
    slug: str,
    runtime: RuntimeDep,
    access: AccessDep,
    principal: UserDep,
    since: Since,
    until: Until = None,
    by: By = "day",
    subject: Subject = None,
    format: Format = "json",
) -> OeeReport | Response:
    """The OEE of the entities the view shows that produce, and of its places, over
    `[from, to)` (`to`: now) by hour, day, week, month or shift, with the losses and the
    stops' reasons of `subject` (an entity, a place; the whole view by default)
    (ADR-0055); `format=csv` for a spreadsheet."""
    report = await oee(runtime, await access.for_user(principal, slug), since, until, by, subject)
    if format == "csv":
        return Response(
            oee_csv(report),
            media_type="text/csv; charset=utf-8",
            headers={"content-disposition": 'attachment; filename="oee.csv"'},
        )
    return report


@router.get("/{slug}/energy/baselines")
async def view_baselines_list(
    slug: str, runtime: RuntimeDep, access: AccessDep, principal: UserDep
) -> list[BaselineInfo]:
    """The baselines of the indicators of the places the view shows, each fitted on its
    reference period (ADR-0048)."""
    return await baselines(runtime, await access.for_user(principal, slug))


@router.get("/{slug}/energy/baselines/{baseline}", response_model=BaselineReport)
async def view_baselines_report(
    slug: str,
    baseline: str,
    runtime: RuntimeDep,
    access: AccessDep,
    principal: UserDep,
    since: Since,
    until: Until = None,
    by: By = "day",
    format: Format = "json",
) -> BaselineReport | Response:
    """What a baseline expects over `[from, to)` for what was made, what was measured, the
    saving and its running sum, by day, week or month; `format=csv` for a spreadsheet."""
    grant = await access.for_user(principal, slug)
    report = await baseline_report(runtime, grant, baseline, since, until, by)
    if format == "csv":
        return Response(
            baseline_csv(report),
            media_type="text/csv; charset=utf-8",
            headers={"content-disposition": f'attachment; filename="{baseline}.csv"'},
        )
    return report


@router.get("/{slug}/search")
async def search_view(
    slug: str,
    runtime: RuntimeDep,
    access: AccessDep,
    principal: UserDep,
    q: SearchQuery,
    limit: SearchLimit = DEFAULT_LIMIT,
) -> SearchResults:
    """What the view lets its viewers look for (ADR-0040): its locations' codes, the
    entities it shows, the articles its locations hold, as its spec's `search` says."""
    return await search(runtime, await access.for_user(principal, slug), q, limit)


@router.get("/{slug}/heatmap")
async def view_heatmap(
    slug: str,
    runtime: RuntimeDep,
    access: AccessDep,
    maps: MapsDep,
    principal: UserDep,
    floor: Floor,
    since: Since,
    until: Until = None,
    metric: MetricQuery = "occupancy",
    cell: Cell = 1.0,
    threshold: Threshold = DEAD_BELOW,
) -> Heatmap:
    """A heatmap of one of the view's floors over `[from, to]` (at most a day; `to` defaults
    to now): time spent, WiFi signal, dead zones or roaming, per cell (ADR-0023)."""
    grant = await access.for_user(principal, slug)
    key = f"user:{principal.user_id}"
    return await replay.heatmap(
        runtime, grant, key, maps, floor, metric, since, until, cell=cell, threshold=threshold
    )


@router.get("/{slug}/yaml")
async def export_view(slug: str, views: ViewsDep, principal: UserDep) -> Response:
    return Response(await views.export_yaml(principal, slug), media_type="application/yaml")


@router.put("/{slug}")
async def update_view(
    slug: str,
    request: Request,
    views: ViewsDep,
    principal: UserDep,
    confirm_public_persons: Confirm = False,
    if_match: Annotated[str | None, Header()] = None,
) -> ViewInfo:
    """Replace a view's definition. Send `If-Match: <revision>` to refuse overwriting others."""
    spec = parse_spec(await read_document(request))
    return await views.update(
        principal,
        slug,
        spec,
        revision=_revision(if_match),
        confirm_public_persons=confirm_public_persons,
    )


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_view(slug: str, views: ViewsDep, principal: UserDep) -> None:
    await views.delete(principal, slug)


@router.get("/{slug}/teams")
async def view_teams(slug: str, views: ViewsDep, auth: AuthDep, principal: UserDep) -> ViewTeams:
    """The teams that see a view (by name, or having every view), with their level and how
    many they are: for whoever may change it (`view.edit`) to know who sees it. Each
    team's members are not named: who they are is for administrators."""
    view_id = await views.editable(principal, slug)
    grants = [
        TeamGrant(
            name=team.name, access=team.access, every=team.includes_all, members=len(team.members)
        )
        for team in await auth.directory.list_teams()
        if team.includes_all or any(r.type == "view" and r.id == view_id for r in team.resources)
    ]
    return ViewTeams(teams=tuple(grants))


@router.get("/{slug}/shares")
async def list_shares(slug: str, shares: SharesDep, principal: UserDep) -> list[ShareLinkInfo]:
    return await shares.list_links(principal, slug)


@router.post("/{slug}/shares", status_code=status.HTTP_201_CREATED)
async def create_share(
    slug: str, body: Annotated[ShareCreate, Body()], shares: SharesDep, principal: UserDep
) -> ShareCreated:
    """Create a share link. The token is in the response only: store the link now."""
    return await shares.create(principal, slug, body)


@router.delete("/{slug}/shares/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_share(
    slug: str, link_id: uuid.UUID, shares: SharesDep, principal: UserDep
) -> None:
    await shares.revoke(principal, slug, link_id)
