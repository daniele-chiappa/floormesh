"""Walking routes (ADR-0028): a floor's walkable area in short, and the way between two points.

For a map's floor (read access; `?version=draft` for the draft, with write access,
worked out on the spot) and for a view's floor (the published one). Points are
`x,y` in metres. Between floors (ADR-0065), on a map's floors or a view's, points
are `floor:x,y`, and the way is a journey: walks, and the stairs, ramps or
elevators between them. Routes and journeys are someone's or something's
(`profile`, ADR-0066): `person` unless they say, or another profile of the map's.
"""

import contextlib
from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from floormesh.api.deps import MapsDep, RuntimeDep, UserDep, ViewsDep, csrf_protect
from floormesh.api.views import published_floor_map
from floormesh.auth.access import Principal
from floormesh.core.geometry import Vec2
from floormesh.mapping.journeys import Avoid, FloorPoint, Journey
from floormesh.mapping.manifest import Profile, SiteManifest
from floormesh.mapping.navigation import NavGrid, VerticalEnd, vertical_ends
from floormesh.runtime import Runtime
from floormesh.views.errors import ForbiddenError, InvalidError, NotFoundError
from floormesh.views.maps import MapService
from floormesh.views.navigation import (
    NavigationInfo,
    Route,
    UnknownProfileError,
    grid_of,
    info_of,
    journeys_of,
    manifest_profiles,
    profile_in,
    route_of,
)

router = APIRouter(tags=["navigation"], dependencies=[Depends(csrf_protect)])


AvoidQuery = Annotated[
    list[Literal["stairs", "elevators"]],
    Query(description="What not to take: `stairs` (and ramps too steep for a wheelchair), "
          "`elevators`"),
]  # fmt: skip


ProfileQuery = Annotated[
    str | None,
    Query(description="Whose way it is: `person` (the default), `wheelchair` (as avoiding "
          "stairs), or another of the map's profiles, a vehicle's"),
]  # fmt: skip


@contextmanager
def _profiles_told() -> Iterator[None]:
    """A profile the map does not have: 404, saying which it has."""
    try:
        yield
    except UnknownProfileError as error:
        raise NotFoundError(str(error)) from None


async def _published_profile(
    runtime: Runtime, maps: MapService, slug: str, floor: str, name: str | None
) -> Profile:
    """The profile of this name on a published map: as the service knows it, else (a map
    just published) as its manifest says."""
    try:
        return runtime.navigation.profile(floor, name)
    except UnknownProfileError:
        manifest = (await maps.published_manifests()).get(slug)
        return profile_in(manifest_profiles(manifest), name, f"map {slug!r}")


async def _draft_profile(
    maps: MapService, principal: Principal, slug: str, name: str | None
) -> Profile:
    manifest = (await maps.draft(principal, slug)).manifest
    return profile_in(manifest_profiles(manifest), name, f"the draft of {slug!r}")


def _floor_ids(manifest: Mapping[str, object] | SiteManifest | None) -> list[str]:
    """A manifest's floors, a draft's (as saved) or a published one's."""
    if isinstance(manifest, SiteManifest):
        return [f.id for f in manifest.floors]
    floors = manifest.get("floors") if manifest is not None else None
    if not isinstance(floors, list):
        return []
    return [str(f["id"]) for f in floors if isinstance(f, dict) and "id" in f]


def _point(text: str) -> Vec2:
    try:
        x, y = (float(v) for v in text.split(","))
    except ValueError:
        raise InvalidError(f"not a point: {text!r} (x,y in metres)") from None
    return x, y


def _floor_point(text: str) -> FloorPoint:
    floor, colon, point = text.rpartition(":")
    if not colon or not floor:
        raise InvalidError(f"not a point of a floor: {text!r} (floor:x,y, x and y in metres)")
    x, y = _point(point)
    return FloorPoint(floor=floor, x=x, y=y)


async def _published(
    runtime: RuntimeDep, maps: MapService, slug: str, floor: str, profile: Profile | None = None
) -> NavGrid:
    if (await maps.floor_maps()).get(floor) != slug:
        raise NotFoundError(f"no published floor {floor!r} in {slug!r}")
    grid = runtime.navigation.grid(floor, profile)
    if grid is None:  # not built yet (just published): now
        grid = await grid_of(await maps.scene(None, slug, floor), profile)
    return grid


async def _map_grid(
    runtime: RuntimeDep,
    maps: MapsDep,
    principal: UserDep,
    slug: str,
    floor: str,
    draft: bool,
    profile: str | None = None,
) -> NavGrid:
    if draft:
        who = await _draft_profile(maps, principal, slug, profile)
        return await grid_of(await maps.scene(principal, slug, floor, draft=True), who)
    await maps.get(principal, slug)  # readable, or not found
    who = await _published_profile(runtime, maps, slug, floor, profile)
    return await _published(runtime, maps, slug, floor, who)


def _route(grid: NavGrid, start: str, goal: str) -> Route:
    return _walk(grid, _point(start), _point(goal))


def _walk(grid: NavGrid, start: Vec2, goal: Vec2) -> Route:
    found = route_of(grid, start, goal)
    if found is None:
        raise NotFoundError("no walking route between these points")
    return found


async def _journey(
    runtime: Runtime,
    maps: MapService,
    floors: Collection[str],
    start: FloorPoint,
    goal: FloorPoint,
    avoid: Collection[Avoid],
    profile: str | None = None,
    *,
    draft: tuple[Principal, str] | None = None,
) -> Journey:
    """On these floors, published (built now those that are just published), or a map's
    draft's (`draft`: who asks, and the map), all built now; for a profile of the map the
    start is on (`person` unless it says)."""
    for end in (start, goal):
        if end.floor not in floors:
            raise NotFoundError(f"no floor {end.floor!r} here: the floors are "
                                f"{', '.join(sorted(floors)) or 'none'}")  # fmt: skip
    if draft is not None:
        principal, slug = draft
        who = await _draft_profile(maps, principal, slug, profile)
        grids = [
            await grid_of(await maps.scene(principal, slug, floor, draft=True), who)
            for floor in sorted(floors)
        ]
        found = (await journeys_of(grids)).journey(start, goal, avoid=avoid, profile=who)
    elif runtime.navigation.serves(floors, profile):
        found = runtime.navigation.journey(start, goal, avoid, floors, profile)
    else:  # just published
        floor_maps = await maps.floor_maps()
        who = await _published_profile(
            runtime, maps, floor_maps.get(start.floor, ""), start.floor, profile
        )
        grids = [
            runtime.navigation.grid(floor, who)
            or await grid_of(await maps.scene(None, floor_maps[floor], floor), who)
            for floor in sorted(floors)
        ]
        found = (await journeys_of(grids)).journey(start, goal, avoid=avoid, profile=who)
    if found is None:
        raise NotFoundError("no way between these points")
    return found


async def _map_floors(
    maps: MapService, principal: Principal, slug: str, draft: bool
) -> Collection[str]:
    info = await maps.get(principal, slug)  # readable, or not found
    if draft:
        if info.access not in ("write", "admin"):
            raise ForbiddenError(f"the draft of map {slug!r} needs more access")
        if info.draft is None:
            raise NotFoundError(f"map {slug!r} has no draft")
        return info.draft.floors
    return {floor for floor, of in (await maps.floor_maps()).items() if of == slug}


async def journey_on_map(
    runtime: Runtime,
    maps: MapService,
    principal: Principal,
    slug: str,
    start: FloorPoint,
    goal: FloorPoint,
    avoid: Collection[Avoid] = (),
    *,
    draft: bool = False,
    profile: str | None = None,
) -> Journey:
    """The quickest way between two points of a map's floors, as `GET .../route` has it
    (for the MCP server)."""
    floors = await _map_floors(maps, principal, slug, draft)
    by = (principal, slug) if draft else None
    with _profiles_told():
        return await _journey(runtime, maps, floors, start, goal, avoid, profile, draft=by)


@router.get("/api/maps/{slug}/route")
async def map_journey(
    slug: str,
    runtime: RuntimeDep,
    maps: MapsDep,
    principal: UserDep,
    start: Annotated[str, Query(alias="from", description="`floor:x,y`, x and y in metres")],
    goal: Annotated[str, Query(alias="to", description="`floor:x,y`, x and y in metres")],
    avoid: AvoidQuery = [],  # noqa: B006 - FastAPI copies it
    version: Annotated[str, Query(pattern="^(published|draft)$")] = "published",
    profile: ProfileQuery = None,
) -> Journey:
    """The quickest way from a point of a floor to a point of another, or of the same: the
    walks on floors, and the stairs, ramps or elevators between them (404: there is none,
    or the map has no such profile)."""
    return await journey_on_map(
        runtime,
        maps,
        principal,
        slug,
        _floor_point(start),
        _floor_point(goal),
        avoid,
        draft=version == "draft",
        profile=profile,
    )


@router.get("/api/maps/{slug}/floors/{floor}/navigation")
async def map_navigation(
    slug: str,
    floor: str,
    runtime: RuntimeDep,
    maps: MapsDep,
    principal: UserDep,
    version: Annotated[str, Query(pattern="^(published|draft)$")] = "published",
) -> NavigationInfo:
    """The floor's walkways, its amenities and how many parts its walkable area is in; its
    stairs, ramps and elevators, and which of the map's profiles take them."""
    draft = version == "draft"
    grid = await _map_grid(runtime, maps, principal, slug, floor, draft)
    manifest: Mapping[str, object] | SiteManifest | None
    if draft:
        manifest = (await maps.draft(principal, slug)).manifest
    else:
        manifest = (await maps.published_manifests()).get(slug)
    elsewhere: list[VerticalEnd] = []
    if any(e.kind == "elevator" and e.bottom == floor for e in grid.verticals):
        others = [f for f in _floor_ids(manifest) if f != floor]
        for other in others:  # its landings there, their doors
            with contextlib.suppress(NotFoundError):
                scene = await maps.scene(principal if draft else None, slug, other, draft=draft)
                elsewhere += vertical_ends(scene)
    return info_of(grid, manifest_profiles(manifest), elsewhere)


@router.get("/api/maps/{slug}/floors/{floor}/route")
async def map_route(
    slug: str,
    floor: str,
    runtime: RuntimeDep,
    maps: MapsDep,
    principal: UserDep,
    start: Annotated[str, Query(alias="from", description="`x,y`, in metres")],
    goal: Annotated[str, Query(alias="to", description="`x,y`, in metres")],
    version: Annotated[str, Query(pattern="^(published|draft)$")] = "published",
    profile: ProfileQuery = None,
) -> Route:
    """The way people walk from one point to another, or a vehicle goes (`profile`; 404:
    there is none, or the map has no such profile)."""
    with _profiles_told():
        grid = await _map_grid(runtime, maps, principal, slug, floor, version == "draft", profile)
    return _route(grid, start, goal)


async def _view_grid(
    runtime: RuntimeDep,
    views: ViewsDep,
    maps: MapsDep,
    principal: UserDep,
    slug: str,
    floor: str,
    profile: str | None = None,
) -> NavGrid:
    spec = (await views.get(principal, slug)).spec
    slug_of = await published_floor_map(maps, spec.maps, spec.floors, floor)
    who = await _published_profile(runtime, maps, slug_of, floor, profile)
    return await _published(runtime, maps, slug_of, floor, who)


@router.get("/api/views/{slug}/route")
async def view_journey(
    slug: str,
    runtime: RuntimeDep,
    views: ViewsDep,
    maps: MapsDep,
    principal: UserDep,
    start: Annotated[str, Query(alias="from", description="`floor:x,y`, x and y in metres")],
    goal: Annotated[str, Query(alias="to", description="`floor:x,y`, x and y in metres")],
    avoid: AvoidQuery = [],  # noqa: B006 - FastAPI copies it
    profile: ProfileQuery = None,
) -> Journey:
    """The quickest way between two points of the view's floors, by its floors only."""
    spec = (await views.get(principal, slug)).spec
    floors = {
        floor
        for floor, of in (await maps.floor_maps()).items()
        if of in spec.maps and (not spec.floors or floor in spec.floors)
    }
    with _profiles_told():
        return await _journey(
            runtime, maps, floors, _floor_point(start), _floor_point(goal), avoid, profile
        )


@router.get("/api/views/{slug}/floors/{floor}/navigation")
async def view_navigation(
    slug: str, floor: str, runtime: RuntimeDep, views: ViewsDep, maps: MapsDep, principal: UserDep
) -> NavigationInfo:
    return info_of(await _view_grid(runtime, views, maps, principal, slug, floor))


@router.get("/api/views/{slug}/floors/{floor}/route")
async def view_route(
    slug: str,
    floor: str,
    runtime: RuntimeDep,
    views: ViewsDep,
    maps: MapsDep,
    principal: UserDep,
    start: Annotated[str, Query(alias="from", description="`x,y`, in metres")],
    goal: Annotated[str, Query(alias="to", description="`x,y`, in metres")],
    profile: ProfileQuery = None,
) -> Route:
    with _profiles_told():
        grid = await _view_grid(runtime, views, maps, principal, slug, floor, profile)
    return _route(grid, start, goal)
