"""Walking routes on the published maps (ADR-0028), for connectors, views and the editor.

The service keeps each published floor's walkable grid, built from its scene
in a worker thread when the maps are loaded and whenever what is published
changes, and kept by map version; and the grids joined by their stairs, ramps
and elevators, for journeys between floors (ADR-0065). A map's vehicles (its
manifest's profiles, ADR-0066) have grids and journeys of their own, on that
map's floors, made at the same time. Routes and journeys are then asked for
synchronously, by connectors walking simulated people (`context.navigation`) as
by the API, for someone or something's profile (`person` unless it says); the
last ones are remembered, for the same trips come back often.
"""

import asyncio
import functools
import uuid
from collections import OrderedDict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Final

import structlog

from floormesh.core.geometry import Vec2
from floormesh.core.model import ContractModel
from floormesh.core.types import FloorId, Identifier
from floormesh.mapping.journeys import PERSON, Avoid, FloorPoint, Journey, Journeys
from floormesh.mapping.manifest import Profile, SiteManifest
from floormesh.mapping.navigation import Amenity, NavGrid, VerticalEnd
from floormesh.mapping.profiles import ElevatorUse, Refusal, profiles, refusal, vehicles
from floormesh.mapping.scene import FloorScene
from floormesh.mapping.verticals import VerticalKind
from floormesh.views.maps import MapService

log = structlog.get_logger(__name__)

ROUTES_KEPT: Final = 2048
ROUNDING: Final = 0.25
"""Metres ends are rounded to when looking up a route already worked out."""


class AmenityInfo(ContractModel):
    id: Identifier
    kind: str
    name: str | None
    centre: Vec2
    """Where people go in it."""


class ProfileTakes(ContractModel):
    """Whether someone or something of a profile takes a stairs, a ramp or an elevator."""

    profile: Identifier
    refused: Refusal | None = None
    """Why not (`None`: it takes it): it takes no `stairs`; a ramp too `steep` or too
    `narrow`; an elevator for `people` or for `goods`; its `car` too small, or a landing
    `door` too narrow."""


class VerticalInfo(ContractModel):
    """A stairs, a ramp or an elevator drawn on the floor (ADR-0064), and who takes it, by
    each profile of the map (ADR-0066)."""

    id: Identifier
    kind: VerticalKind
    slope: float | None = None
    """A ramp's, a fraction."""

    width: float | None = None
    """A stairs' or a ramp's."""

    use: ElevatorUse | None = None
    capacity: int | None = None
    """An elevator's: who it is for, how many people its car carries."""

    takes: tuple[ProfileTakes, ...] = ()


class NavigationInfo(ContractModel):
    """A floor's walkable area, in short (ADR-0028)."""

    floor: FloorId
    walkways: tuple[Identifier, ...]
    """Its walkways (none: walkable wherever it has floor)."""

    islands: int
    """Walkable parts nothing connects (1: all of it is connected)."""

    amenities: tuple[AmenityInfo, ...]
    cell: float
    verticals: tuple[VerticalInfo, ...] = ()
    """Its stairs, ramps and elevators, and who takes them (a map's floor)."""


class Route(ContractModel):
    floor: FloorId
    points: tuple[Vec2, ...]
    """From the start to the end, a point at each turn."""

    length: float
    """Metres."""


class RouteTest(ContractModel):
    """A route on a floor scene not published yet (the editor's preview)."""

    scene: FloorScene
    start: Vec2
    goal: Vec2


class RouteTestResult(ContractModel):
    route: Route | None
    """`null`: no way between the two points."""

    navigation: NavigationInfo


def info_of(
    grid: NavGrid,
    found: Mapping[str, Profile] | None = None,
    elsewhere: Iterable[VerticalEnd] = (),
) -> NavigationInfo:
    """A grid in short; with a map's profiles (`found`), its floor's verticals and who takes
    them, its elevators by their landings on other floors too (`elsewhere`)."""
    return NavigationInfo(
        floor=grid.floor,
        walkways=grid.walkways,
        islands=grid.islands,
        amenities=tuple(
            AmenityInfo(id=a.id, kind=a.kind, name=a.name, centre=a.centre) for a in grid.amenities
        ),
        cell=grid.cell,
        verticals=verticals_of(grid.floor, (*grid.verticals, *elsewhere), found)
        if found is not None
        else (),
    )


def verticals_of(
    floor: str, ends: Iterable[VerticalEnd], found: Mapping[str, Profile]
) -> tuple[VerticalInfo, ...]:
    """The stairs, ramps and elevators drawn on a floor, from their ends (a stairs' or a
    ramp's foot; an elevator's landings, on every floor it serves), and who takes them, as
    journeys say (`refusal`)."""
    feet: dict[str, VerticalEnd] = {}
    lifts: dict[str, list[VerticalEnd]] = {}
    for end in ends:
        if end.bottom != floor:
            continue
        if end.kind == "elevator":
            lifts.setdefault(end.vertical, []).append(end)
        elif end.to is not None:
            feet.setdefault(end.vertical, end)
    found_ = sorted(found.values(), key=lambda p: p.id)
    infos = [
        VerticalInfo(
            id=foot.vertical, kind=foot.kind, slope=foot.slope, width=foot.width,
            takes=tuple(
                ProfileTakes(profile=p.id, refused=refusal(p, foot.kind, slope=foot.slope,
                                                           width=foot.width))
                for p in found_
            ),
        )
        for foot in feet.values()
    ]  # fmt: skip
    for lift, landings in lifts.items():
        first = landings[0]
        cars = [(end.cabin, end.door) for end in landings]
        infos.append(
            VerticalInfo(
                id=lift, kind="elevator", use=first.use, capacity=first.capacity,
                takes=tuple(
                    ProfileTakes(profile=p.id, refused=refusal(p, "elevator", use=first.use,
                                                               cars=cars))
                    for p in found_
                ),
            )
        )  # fmt: skip
    return tuple(sorted(infos, key=lambda info: info.id))


def route_of(grid: NavGrid, start: Vec2, goal: Vec2) -> Route | None:
    points = grid.path(start, goal)
    if points is None:
        return None
    return Route(floor=grid.floor, points=tuple(points), length=round(grid.length(points), 2))


async def grid_of(scene: FloorScene, profile: Profile | None = None) -> NavGrid:
    """A scene's grid, people's or a vehicle's (`profile`), built in a worker thread (a big
    floor takes a moment)."""
    grid = await asyncio.to_thread(functools.partial(NavGrid.from_scene, scene, profile=profile))
    await asyncio.to_thread(lambda: grid.labels)  # its islands too, while at it
    return grid


async def journeys_of(grids: Iterable[NavGrid]) -> Journeys:
    """Grids joined by their verticals, in a worker thread (it guesses walks)."""
    return await asyncio.to_thread(Journeys, list(grids))


class UnknownProfileError(LookupError):
    """A profile a map does not have."""


def profile_in(found: Mapping[str, Profile], name: str | None, where: str) -> Profile:
    """The profile of this name among a map's (`person` when none is said)."""
    if name is None:
        return PERSON
    profile = found.get(name)
    if profile is None:
        raise UnknownProfileError(
            f"no profile {name!r} on {where}: its profiles are {', '.join(found)}"
        )
    return profile


def manifest_profiles(
    manifest: Mapping[str, object] | SiteManifest | None,
) -> Mapping[str, Profile]:
    """A manifest's profiles, the built-in ones without one (a draft not saved yet)."""
    if manifest is None:
        return profiles()
    if isinstance(manifest, SiteManifest):
        return profiles(manifest)
    return profiles(SiteManifest.model_validate(manifest))


@dataclass(slots=True)
class _Fleet:
    """A map's vehicle: its grids on the map's published floors, and its journeys."""

    version: uuid.UUID | None
    profile: Profile
    grids: dict[str, NavGrid]
    journeys: Journeys


class NavigationService:
    def __init__(self, maps: MapService | None = None) -> None:
        self.maps = maps
        self._grids: dict[str, tuple[uuid.UUID | None, NavGrid]] = {}
        self._maps_of: dict[str, str] = {}
        """Floor → the published map it belongs to."""

        self._profiles: dict[str, Mapping[str, Profile]] = {}
        """Published map → its profiles."""

        self._fleets: dict[tuple[str, str], _Fleet] = {}
        self._routes: OrderedDict[tuple[str, int, int, int, int], Route | None] = OrderedDict()
        self._journeys = Journeys(())
        self._trips: OrderedDict[tuple[object, ...], Journey | None] = OrderedDict()
        self._lock = asyncio.Lock()

    async def refresh(self) -> None:
        """Build the grids of the floors published anew; forget those no longer published."""
        if self.maps is None:
            return
        async with self._lock:
            floors = await self.maps.floor_maps()
            versions = await self.maps.published_versions()
            changed = bool(set(self._grids) - set(floors))
            for floor in set(self._grids) - set(floors):
                del self._grids[floor]
            for floor, slug in sorted(floors.items()):
                version = versions.get(slug)
                known = self._grids.get(floor)
                if known is not None and known[0] == version:
                    continue
                changed = True
                try:
                    grid = await grid_of(await self.maps.scene(None, slug, floor))
                except Exception:
                    log.exception("no walking routes for this floor", floor=floor, map=slug)
                    continue
                self._grids[floor] = (version, grid)
                log.info(
                    "walking routes ready",
                    floor=floor,
                    islands=grid.islands,
                    amenities=len(grid.amenities),
                )
            self._routes.clear()
            if changed:  # the walks between landings are kept while nothing changes
                self._journeys = await journeys_of(grid for _, grid in self._grids.values())
            await self._refresh_fleets(self.maps, floors, versions)
            self._trips.clear()

    async def _refresh_fleets(
        self,
        maps: MapService,
        floors: Mapping[str, str],
        versions: Mapping[str, uuid.UUID | None],
    ) -> None:
        """Build the grids and journeys of the vehicles of the maps published anew."""
        manifests = await maps.published_manifests()
        self._maps_of = dict(floors)
        self._profiles = {slug: profiles(manifest) for slug, manifest in manifests.items()}
        wanted = {
            (slug, vehicle.id): vehicle
            for slug, manifest in manifests.items()
            for vehicle in vehicles(manifest)
        }
        for key in set(self._fleets) - set(wanted):
            del self._fleets[key]
        for (slug, name), vehicle in sorted(wanted.items()):
            version = versions.get(slug)
            known = self._fleets.get((slug, name))
            if known is not None and known.version == version and known.profile == vehicle:
                continue
            try:
                grids = {
                    floor: await grid_of(await maps.scene(None, slug, floor), vehicle)
                    for floor, of in sorted(floors.items())
                    if of == slug
                }
                journeys = await journeys_of(grids.values())
            except Exception:
                log.exception("no routes for this vehicle", map=slug, profile=name)
                continue
            self._fleets[(slug, name)] = _Fleet(version, vehicle, grids, journeys)
            log.info("vehicle routes ready", map=slug, profile=name, floors=len(grids))

    # --- what connectors and the API ask ------------------------------------------------

    def profile(self, floor: str, name: str | None) -> Profile:
        """The profile of this name on the published map a floor belongs to (`person`
        when none is said); `UnknownProfileError` when it has none of that name."""
        if name is None:
            return PERSON
        slug = self._maps_of.get(floor)
        found = self._profiles.get(slug, profiles()) if slug is not None else profiles()
        return profile_in(found, name, f"map {slug!r}" if slug is not None else f"floor {floor!r}")

    def serves(self, floors: Collection[str], name: str | None) -> bool:
        """Whether these published floors have their grids for this profile, built."""
        try:
            who = self.profile(next(iter(floors)), name) if floors else PERSON
        except UnknownProfileError:
            return False  # maybe a map just published: its profiles are not known yet
        return set(floors) <= set(self._journeys_for(who, next(iter(floors), "")).grids)

    def grid(self, floor: str, profile: Profile | None = None) -> NavGrid | None:
        """A published floor's grid: people's, or a vehicle's (`profile`)."""
        if profile is not None and profile.kind == "vehicle":
            fleet = self._fleets.get((self._maps_of.get(floor, ""), profile.id))
            return fleet.grids.get(floor) if fleet is not None else None
        known = self._grids.get(floor)
        return known[1] if known is not None else None

    def _journeys_for(self, profile: Profile, floor: str) -> Journeys:
        if profile.kind != "vehicle":
            return self._journeys
        fleet = self._fleets.get((self._maps_of.get(floor, ""), profile.id))
        return fleet.journeys if fleet is not None else Journeys(())

    def amenities(self, floor: str, kind: str | None = None) -> list[Amenity]:
        grid = self.grid(floor)
        if grid is None:
            return []
        return [a for a in grid.amenities if kind is None or a.kind == kind]

    def route(
        self, floor: str, start: Vec2, goal: Vec2, profile: str | None = None
    ) -> Route | None:
        """The way from `start` to `goal` on a published floor, or `None` (no such floor,
        or no way), for someone or something of a profile (`person` unless it says)."""
        who = self.profile(floor, profile)
        grid = self.grid(floor, who)
        if grid is None:
            return None
        key = (
            floor if who.kind != "vehicle" else f"{floor}\0{who.id}",
            round(start[0] / ROUNDING),
            round(start[1] / ROUNDING),
            round(goal[0] / ROUNDING),
            round(goal[1] / ROUNDING),
        )
        if key in self._routes:
            self._routes.move_to_end(key)
            return self._routes[key]
        found = route_of(grid, start, goal)
        self._routes[key] = found
        if len(self._routes) > ROUTES_KEPT:
            self._routes.popitem(last=False)
        return found

    def path(
        self, floor: str, start: Vec2, goal: Vec2, profile: str | None = None
    ) -> list[Vec2] | None:
        """The route's points (`connectors.base.Navigation`)."""
        found = self.route(floor, start, goal, profile)
        return list(found.points) if found is not None else None

    @property
    def journeys(self) -> Journeys:
        """The published floors joined by their stairs, ramps and elevators, for people."""
        return self._journeys

    def journey(
        self,
        start: FloorPoint,
        goal: FloorPoint,
        avoid: Collection[Avoid] = (),
        floors: Collection[str] | None = None,
        profile: str | None = None,
    ) -> Journey | None:
        """The quickest way between two points of published floors (ADR-0065), on `floors`
        only when they are said, for someone or something of a profile of the start's map
        (`person` unless it says, ADR-0066); `None` when there is none."""
        who = self.profile(start.floor, profile)
        key = (
            start.floor,
            round(start.x / ROUNDING),
            round(start.y / ROUNDING),
            goal.floor,
            round(goal.x / ROUNDING),
            round(goal.y / ROUNDING),
            frozenset(avoid),
            frozenset(floors) if floors is not None else None,
            who.id,
        )
        if key in self._trips:
            self._trips.move_to_end(key)
            known = self._trips[key]
            return known.model_copy(update={"start": start, "goal": goal}) if known else None
        journeys = self._journeys_for(who, start.floor)
        found = journeys.journey(start, goal, avoid=avoid, floors=floors, profile=who)
        self._trips[key] = found
        if len(self._trips) > ROUTES_KEPT:
            self._trips.popitem(last=False)
        return found

    def nearest(
        self,
        start: FloorPoint,
        kind: str,
        avoid: Collection[Avoid] = (),
        floors: Collection[str] | None = None,
    ) -> tuple[Amenity, Journey] | None:
        """The amenity of a kind (`muster_point`...) people get to the quickest from `start`,
        on published floors (`floors` only, when they are said), and the journey there;
        `None` when they can get to none."""
        found = [
            (amenity, FloorPoint(floor=floor, x=amenity.centre[0], y=amenity.centre[1]))
            for floor, grid in self._journeys.grids.items()
            if floors is None or floor in floors
            for amenity in grid.amenities
            if amenity.kind == kind
        ]
        if not found:
            return None
        quickest = self._journeys.nearest(
            start, [goal for _, goal in found], avoid=avoid, floors=floors
        )
        if quickest is None:
            return None
        reached, journey = quickest
        return found[reached][0], journey
