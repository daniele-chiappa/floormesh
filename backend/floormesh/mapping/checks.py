"""Checks of a built floor before it is published, anchored to the ids involved.

Builds already warn about what they skip. These checks look at the result:
zones that partly overlap (a zone inside another one is fine: a hazard area
inside a department), objects outside the floor, doors and windows in no
wall, wider than their wall or overlapping (ADR-0022) and, in 3D, fixtures inside
walls or racks, racks going into walls or other racks, low headroom under
what is raised above the floor (as the manifest's `checks` say), and walkways
nothing connects or amenities nobody can walk to (ADR-0028); of buildings drawn by their
walls, rooms without a door or tiny, walls drawn on one another, openings at a corner and
buildings their walls do not close (ADR-0062). Location codes given twice in a map are
errors (ADR-0040). Clashes with other maps are checked by the map service, which knows
them, as it knows the views that would lose zones the draft no longer has.
"""

import math
import re
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

import numpy as np
import shapely
from pydantic import ValidationError
from shapely.geometry.base import BaseGeometry
from shapely.strtree import STRtree

from floormesh.core.model import ContractModel
from floormesh.core.phrases import Phrase, Said
from floormesh.core.types import FloorId, Identifier
from floormesh.core.zones import Zone
from floormesh.mapping.check_phrases import CHECKS
from floormesh.mapping.generators import polygons
from floormesh.mapping.generators.openings import HOSTED, MIN_CUT, footprint
from floormesh.mapping.locations import locations_of
from floormesh.mapping.manifest import CheckOptions, Profile, SiteManifest
from floormesh.mapping.navigation import HEADROOM, NavGrid, VerticalEnd, vertical_ends
from floormesh.mapping.primitives import (
    ExtrusionPrimitive,
    ModelPrimitive,
    OpeningPrimitive,
    PolygonPrimitive,
    Primitive,
)
from floormesh.mapping.profiles import Refusal, refusal, vehicles
from floormesh.mapping.scene import FloorScene
from floormesh.mapping.stairs import MAX_RISERS, SLOPE_MAX
from floormesh.mapping.verticals import waiting_spot

type IssueCode = Literal[
    "build-error",
    "build-warning",
    "floor-taken",
    "zone-taken",
    "zones-overlap",
    "outside-floor",
    "fixture-inside",
    "solids-overlap",
    "low-headroom",
    "opening-no-wall",
    "opening-too-wide",
    "openings-overlap",
    "walkways-apart",
    "amenity-unreachable",
    "code-taken",
    # Buildings drawn by their walls (ADR-0062).
    "room-no-door",
    "room-tiny",
    "wall-overlap",
    "opening-at-corner",
    "building-open",
    # Views filtering zones, or showing floors, the draft no longer has.
    "view-zone-gone",
    "view-floor-gone",
    # Stairs, ramps and elevators between floors (ADR-0064).
    "stairs-steep",
    "stairs-long",
    "ramp-steep",
    "vertical-floor-missing",
    "landing-blocked",
    "elevator-no-door",
    "opening-id-taken",
    "floor-unreachable",
    "floor-no-way-out",
    # Vehicles between floors and on their lanes (ADR-0066).
    "elevator-too-small",
    "floor-unreachable-by",
    "lane-too-narrow",
]

OVERLAP_M2: Final = 0.01
"""Overlaps smaller than this (a shared edge drawn twice) are not reported."""

FLOOR_TOLERANCE: Final = 0.05
"""Metres an object may stick out of the floor (walls sit on its outline)."""

SOLID_TOLERANCE: Final = 0.05
"""Metres a fixture may sink into a wall or rack (one mounted on a wall sits on its face)."""

_STRUCTURE: Final = ("wall", "column", "rack")
"""Volumes nothing may stand inside (pillars are walls of kind `column`)."""

ROOM_MIN: Final = 1.0
"""Square metres: a room smaller than this is reported (a space under 0.5 is no room)."""

CORNER: Final = 0.1
"""Metres from a node within which an opening's jamb is at a corner."""

_DOORS: Final = frozenset({"door", "gate", "sectional_door"})
"""Openings one walks through: a window is no way into a room."""

PASSAGE_MIN: Final = 0.5
"""Gaps under a raised solid lower than this (a plinth) are not passages: no headroom check."""

NARROW_AREA: Final = 0.1
"""Square metres: a narrow bit of a lane smaller than this (a corner, a sliver) is left out."""

LANE_SLACK: Final = 0.005
"""Metres a lane may be narrower than a vehicle needs and not be told: what drawing leaves."""

NARROWEST_STEPS: Final = 10
"""Halvings in looking for how narrow a lane gets: to a millimetre for a vehicle 1 m wide."""

MAX_LANE_IDS: Final = 5
"""Lanes a floor out of a vehicle's reach names, at most."""

_LAYER = re.compile(r"(?:^|: )layer '([^']+)'")


class Issue(ContractModel):
    code: IssueCode
    severity: Literal["error", "warning"]
    floor: FloorId | None = None
    ids: tuple[Identifier, ...] = ()
    """Primitives (and sketch features, which share their ids) involved."""

    layer: str | None = None
    message: str
    phrase: Phrase | None = None
    """`message` as a key and its values, for a client to write it in the person's language
    (ADR-0074); none for a build's own words (a third party's generator)."""

    @classmethod
    def said(
        cls,
        said: Said,
        *,
        code: IssueCode,
        severity: Literal["error", "warning"],
        floor: FloorId | None = None,
        ids: tuple[Identifier, ...] = (),
        layer: str | None = None,
    ) -> "Issue":
        """An issue saying what a phrasebook said (`CHECKS.say`), in English and as a phrase."""
        return cls(
            code=code, severity=severity, floor=floor, ids=ids, layer=layer,
            message=said.text, phrase=said.phrase,
        )  # fmt: skip


class DraftCheck(ContractModel):
    issues: tuple[Issue, ...]
    ok: bool
    """No error: the draft can be published (warnings are for the editor to judge)."""


REPLACING: Final = 0.1
"""A zone of the draft takes the place of one gone when it covers this much of it at least."""


@dataclass(frozen=True, slots=True)
class ViewOnMap:
    """A view on a map: the zones it shows only (none: all), the floors it lists (none: all
    the maps'), and whether who checks may read it."""

    view: str
    title: str
    zones: tuple[str, ...]
    readable: bool
    """Whether who checks may read the view: one they cannot is counted, never named."""

    floors: tuple[str, ...] = ()


def gone_zones(
    published: Sequence[Zone], draft: Sequence[Zone]
) -> dict[str, tuple[Zone, Zone | None]]:
    """The zones the published version has and the draft has not, by id: a room
    split or merged gets new ids. Each with the zone of the draft taking its place, if one
    does: on its floor, of its type, covering most of it (a tenth at least)."""
    kept = {zone.id for zone in draft}
    found: dict[str, tuple[Zone, Zone | None]] = {}
    for zone in published:
        if zone.id in kept:
            continue
        area = _area_of(zone)
        best: Zone | None = None
        most = float(shapely.area(area)) * REPLACING
        for other in draft:
            if other.floor != zone.floor or other.type != zone.type:
                continue
            shared = float(shapely.area(shapely.intersection(area, _area_of(other))))
            if shared > 0 and shared >= most:
                best, most = other, shared
        found[zone.id] = (zone, best)
    return found


def view_zone_issues(
    gone: Mapping[str, tuple[Zone, Zone | None]], filters: Sequence[ViewOnMap]
) -> list[Issue]:
    """Views that would show nothing of the zones gone once the draft is published: one
    warning a view and zone, anchored to the zone taking its place; the views who checks
    cannot read, counted in one more."""
    issues: list[Issue] = []
    unread = 0
    for view in filters:
        lost = [zone for zone in view.zones if zone in gone]
        if lost and not view.readable:
            unread += 1
        if not lost or not view.readable:
            continue
        for zone_id in lost:
            zone, instead = gone[zone_id]
            shown = {"title": view.title, "view": view.view, "zone": zone_id}
            if instead is None:
                said = CHECKS.say("check.viewZoneGone.notReplaced", **shown, type=zone.type)
            elif instead.name:
                said = CHECKS.say(
                    "check.viewZoneGone.replacedNamed",
                    **shown,
                    instead=instead.id,
                    name=instead.name,
                )
            else:
                said = CHECKS.say("check.viewZoneGone.replaced", **shown, instead=instead.id)
            issues.append(
                Issue.said(
                    said,
                    code="view-zone-gone",
                    severity="warning",
                    floor=zone.floor,
                    ids=(instead.id,) if instead else (),
                )
            )
    if unread:
        issues.append(
            Issue.said(
                CHECKS.say("check.viewZoneGone.unreadOne", n=unread)
                if unread == 1
                else CHECKS.say("check.viewZoneGone.unreadMany", n=unread),
                code="view-zone-gone",
                severity="warning",
            )
        )
    return issues


def view_floor_issues(gone: Sequence[str], views: Sequence[ViewOnMap]) -> list[Issue]:
    """Views that show floors the published version has and the draft has not: once it is
    published, they show them no more, and a view that lists such a floor is refused when
    saved until the floor is taken out of its list. One warning a view and floor; the views
    who checks cannot read, counted in one more."""
    issues: list[Issue] = []
    unread = 0
    for view in views:
        lost = [floor for floor in gone if not view.floors or floor in view.floors]
        if lost and not view.readable:
            unread += 1
        if not lost or not view.readable:
            continue
        for floor in lost:
            listed = floor in view.floors
            issues.append(
                Issue.said(
                    CHECKS.say(
                        "check.viewFloorGone.listed" if listed else "check.viewFloorGone.notListed",
                        title=view.title,
                        view=view.view,
                        floor=floor,
                    ),
                    code="view-floor-gone",
                    severity="warning",
                    floor=floor,
                )
            )
    if unread:
        issues.append(
            Issue.said(
                CHECKS.say("check.viewFloorGone.unreadOne", n=unread)
                if unread == 1
                else CHECKS.say("check.viewFloorGone.unreadMany", n=unread),
                code="view-floor-gone",
                severity="warning",
            )
        )
    return issues


def _area_of(zone: Zone) -> shapely.Geometry:
    return shapely.make_valid(shapely.Polygon(zone.shape, zone.holes))


def layer_of(warning: str) -> str | None:
    """The layer a build warning is about (`layer 'walls': ...`), if it says."""
    found = _LAYER.search(warning)
    return found[1] if found else None


MAX_CODE_ISSUES: Final = 20
"""Codes given twice that are listed one by one; the rest are counted in one more issue."""


def code_issues(scenes: Mapping[str, FloorScene]) -> list[Issue]:
    """Location codes given to more than one slot of a map, on any of its floors (ADR-0040)."""
    where: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for floor_id, scene in scenes.items():
        for location in locations_of(scene, "draft"):
            where[location.code].append((floor_id, location.source))
    repeated = sorted(code for code, places in where.items() if len(places) > 1)
    issues = [
        Issue.said(
            CHECKS.say(
                "check.codeTaken.slots",
                code=code,
                n=len(where[code]),
                slots=", ".join(dict.fromkeys(source for _, source in where[code])),
            ),
            code="code-taken",
            severity="error",
            floor=where[code][0][0],
            ids=tuple(dict.fromkeys(source for _, source in where[code])),
        )
        for code in repeated[:MAX_CODE_ISSUES]
    ]
    if len(repeated) > MAX_CODE_ISSUES:
        issues.append(
            Issue.said(
                CHECKS.say("check.codeTaken.more", n=len(repeated) - MAX_CODE_ISSUES),
                code="code-taken",
                severity="error",
            )
        )
    return issues


def opening_issues(scenes: Mapping[str, FloorScene]) -> list[Issue]:
    """Openings of the same id on more than one floor: they are live entities, by their ids
    (ADR-0022), and only the first is (ADR-0064)."""
    where: dict[str, list[str]] = defaultdict(list)
    for floor_id, scene in scenes.items():
        for p in scene.primitives:
            if isinstance(p, OpeningPrimitive):
                where[p.id].append(floor_id)
    return [
        Issue.said(
            CHECKS.say(
                "check.openingIdTaken",
                opening=opening_id,
                n=len(floors),
                floors=", ".join(floors),
                first=floors[0],
            ),
            code="opening-id-taken",
            severity="warning",
            floor=floors[1],
            ids=(opening_id,),
        )
        for opening_id, floors in sorted(where.items())
        if len(floors) > 1
    ]


def floor_issues(scenes: Mapping[str, FloorScene]) -> list[Issue]:
    """Floors their stairs, ramps and elevators leave apart (ADR-0064), in a map that has
    some: a floor none of them joins to the ground floor (`floor-unreachable`), and one from
    which the ground floor is reached by elevator only (`floor-no-way-out`: no way out on
    foot, as in an evacuation). The ground floor is the one at the elevation nearest 0, the
    lower of two: a basement is a floor like the others."""
    joins = _joins(scenes)
    if joins is None:
        return []
    ground, on_foot, any_way = joins
    reached, walked = _reached(ground, any_way), _reached(ground, on_foot)
    issues = []
    for floor in sorted(scenes, key=lambda f: (scenes[f].floor.elevation, f)):
        if floor not in reached:
            issues.append(
                Issue.said(
                    CHECKS.say("check.floorUnreachable", floor=floor, ground=ground),
                    code="floor-unreachable",
                    severity="warning",
                    floor=floor,
                )
            )
        elif floor not in walked:
            issues.append(
                Issue.said(
                    CHECKS.say("check.floorNoWayOut", floor=floor, ground=ground),
                    code="floor-no-way-out",
                    severity="warning",
                    floor=floor,
                )
            )
    return issues


def _joins(
    scenes: Mapping[str, FloorScene],
) -> tuple[str, dict[str, set[str]], dict[str, set[str]]] | None:
    """The ground floor, and the floors each is joined to on foot and in any way, as the
    stairs, ramps and elevators say they join them; `None` in a map they join none of."""
    elevations = {floor: scene.floor.elevation for floor, scene in scenes.items()}
    on_foot: dict[str, set[str]] = defaultdict(set)
    any_way: dict[str, set[str]] = defaultdict(set)
    joined = False
    for scene in scenes.values():
        for p in scene.primitives:
            if not isinstance(p, PolygonPrimitive) or p.kind not in ("stairs", "ramp", "elevator"):
                continue
            said = p.properties.get("serves" if p.kind == "elevator" else "floors")
            floors = [f for f in said if f in elevations] if isinstance(said, list) else []
            if p.kind != "elevator":
                floors = floors[:1] + floors[-1:]  # one gets on and off at its ends only
            if len(floors) < 2:
                continue  # it reaches no floor: `vertical-floor-missing`
            joined = True
            for a in floors:
                for b in floors:
                    if a != b:
                        any_way[a].add(b)
                        if p.kind != "elevator":
                            on_foot[a].add(b)
    if not joined or len(scenes) < 2:
        return None
    ground = min(scenes, key=lambda floor: (abs(elevations[floor]), elevations[floor], floor))
    return ground, on_foot, any_way


def _reached(start: str, ways: Mapping[str, set[str]]) -> set[str]:
    """The floors reached from `start` by these ways, it among them."""
    reached, todo = {start}, [start]
    while todo:
        for other in ways.get(todo.pop(), ()):
            if other not in reached:
                reached.add(other)
                todo.append(other)
    return reached


def vehicle_issues(scenes: Mapping[str, FloorScene], manifest: SiteManifest) -> list[Issue]:
    """Of a map with vehicles (ADR-0066): elevators for goods, or for both, no vehicle gets
    into (`elevator-too-small`), and floors with a vehicle's lanes that no ramp or elevator
    it takes joins to the ground floor (`floor-unreachable-by`), for each vehicle with lanes
    on some floor. A floor nothing joins is `floor-unreachable` already."""
    found = vehicles(manifest)
    if not found:
        return []
    landings: dict[tuple[str, str], list[tuple[str, VerticalEnd]]] = defaultdict(list)
    ramps: list[VerticalEnd] = []
    for floor, scene in sorted(scenes.items(), key=lambda item: item[1].floor.elevation):
        for end in vertical_ends(scene):
            if end.kind == "elevator":
                landings[(end.bottom, end.vertical)].append((floor, end))
            elif end.kind == "ramp" and end.to in scenes:
                ramps.append(end)
    return [
        *_small_elevators(scenes, landings, found),
        *_vehicles_apart(scenes, landings, ramps, found),
    ]


def _gets_in(profile: Profile, end: VerticalEnd) -> Refusal | None:
    """Why a vehicle does not get into an elevator's car at this landing."""
    return refusal(profile, "elevator", use=end.use, cars=[(end.cabin, end.door)])


def _small_elevators(
    scenes: Mapping[str, FloorScene],
    landings: Mapping[tuple[str, str], list[tuple[str, VerticalEnd]]],
    found: Sequence[Profile],
) -> list[Issue]:
    issues = []
    for (bottom, lift), ends in sorted(landings.items()):
        use = ends[0][1].use
        if use == "people":
            continue
        least = min(2, len(ends))  # it gets on at a landing and off at another
        why: list[Said] = []
        for profile in found:
            refused = [(end, said) for _, end in ends if (said := _gets_in(profile, end))]
            if len(ends) - len(refused) >= least:
                break
            why.append(_why_not_in(profile, *refused[0]))
        else:
            drawn = _primitive(scenes.get(bottom), lift, "elevator")
            issues.append(
                Issue.said(
                    CHECKS.say(
                        "check.elevatorTooSmall.goods"
                        if use == "goods"
                        else "check.elevatorTooSmall.both",
                        elevator=lift,
                        why=why,
                    ),
                    code="elevator-too-small",
                    severity="warning",
                    floor=bottom,
                    ids=(lift,),
                    layer=drawn.layer if drawn is not None else None,
                )
            )
    return issues


def _why_not_in(profile: Profile, end: VerticalEnd, said: Refusal) -> Said:
    name, side = profile.name or profile.id, 2 * profile.margin
    width, length = (profile.width or 0.0) + side, (profile.length or 0.0) + side
    if said == "door" and end.door is not None:
        return CHECKS.say("check.vehicleNotIn.door", vehicle=name, width=width, door=end.door)
    if end.cabin is None:
        return CHECKS.say("check.vehicleNotIn.anyway", vehicle=name)
    depth, across = end.cabin
    return CHECKS.say(
        "check.vehicleNotIn.car",
        vehicle=name, length=length, width=width, depth=depth, across=across,
    )  # fmt: skip


def _kept_phrase(kept: object) -> Phrase | None:
    """A phrase a build kept in a primitive's properties, if it is one."""
    try:
        return Phrase.model_validate(kept) if kept is not None else None
    except ValidationError:
        return None


def _primitive(scene: FloorScene | None, pid: str, kind: str) -> Primitive | None:
    if scene is None:
        return None
    return next((p for p in scene.primitives if p.id == pid and p.kind == kind), None)


def _vehicles_apart(
    scenes: Mapping[str, FloorScene],
    landings: Mapping[tuple[str, str], list[tuple[str, VerticalEnd]]],
    ramps: Sequence[VerticalEnd],
    found: Sequence[Profile],
) -> list[Issue]:
    joins = _joins(scenes)
    if joins is None:
        return []
    ground, _, any_way = joins
    reached_by_any = _reached(ground, any_way)
    issues = []
    for profile in found:
        lanes = {
            floor: ids
            for floor, scene in scenes.items()
            if (ids := [p.id for p in _zones(scene) if p.properties.get("type") in profile.goes_on])
        }
        if not lanes:
            continue  # it goes wherever there is floor: no lanes to reach
        ways: dict[str, set[str]] = defaultdict(set)
        for foot in ramps:
            if foot.to and refusal(profile, "ramp", slope=foot.slope, width=foot.width) is None:
                ways[foot.bottom].add(foot.to)
                ways[foot.to].add(foot.bottom)
        for ends in landings.values():
            served = [floor for floor, end in ends if _gets_in(profile, end) is None]
            for a in served:
                ways[a].update(b for b in served if b != a)
        reached = _reached(ground, ways)
        name = profile.name or profile.id
        for floor in sorted(lanes, key=lambda f: (scenes[f].floor.elevation, f)):
            if floor in reached or floor not in reached_by_any:
                continue
            ids = lanes[floor]
            listed = ", ".join(ids[:MAX_LANE_IDS]) + (", …" if len(ids) > MAX_LANE_IDS else "")
            issues.append(
                Issue.said(
                    CHECKS.say(
                        "check.floorUnreachableBy",
                        vehicle=name,
                        floor=floor,
                        ground=ground,
                        lanes=listed,
                    ),
                    code="floor-unreachable-by",
                    severity="warning",
                    floor=floor,
                    ids=tuple(ids[:MAX_LANE_IDS]),
                )
            )
    return issues


def lane_issues(scene: FloorScene, found: Sequence[Profile]) -> list[Issue]:
    """Lanes narrower somewhere than the widest vehicle going on them, with its margin on
    each side (ADR-0066): one warning a lane, where it is narrowest. Lanes side by side are
    one lane: a vehicle goes across them."""
    widest: dict[str, Profile] = {}
    for profile in found:
        for lane in profile.goes_on:
            if lane not in widest or _room(profile) > _room(widest[lane]):
                widest[lane] = profile
    zones = [(p, shapely.Polygon(p.shape, p.holes)) for p in _zones(scene)]
    unions: dict[str, BaseGeometry] = {}
    issues = []
    for zone, area in zones:
        vehicle = widest.get(str(zone.properties.get("type")))
        if vehicle is None or not area.is_valid:
            continue
        if vehicle.id not in unions:
            unions[vehicle.id] = shapely.union_all(
                [a for p, a in zones if p.properties.get("type") in vehicle.goes_on and a.is_valid]
            )
        need = _room(vehicle)
        # What is narrower inside the lane depends on the lanes within `need` of it alone.
        near = unions[vehicle.id].intersection(area.buffer(need))
        pieces = _narrow(near, area, need - LANE_SLACK)
        if not pieces:
            continue
        low, high = 0.0, need - LANE_SLACK
        for _ in range(NARROWEST_STEPS):
            middle = (low + high) / 2
            if narrower := _narrow(near, area, middle):
                high, pieces = middle, narrower
            else:
                low = middle
        where = max(pieces, key=lambda piece: piece.area).representative_point()
        name = zone.properties.get("name")
        issues.append(
            Issue.said(
                CHECKS.say(
                    "check.laneTooNarrow",
                    lane=name if isinstance(name, str) else zone.id,
                    narrowest=high,
                    x=where.x,
                    y=where.y,
                    vehicle=vehicle.name or vehicle.id,
                    need=need,
                    width=vehicle.width,
                    margin=vehicle.margin,
                ),
                code="lane-too-narrow",
                severity="warning",
                floor=scene.floor.id,
                ids=(zone.id,),
                layer=zone.layer,
            )
        )
    return issues


def _room(profile: Profile) -> float:
    """How wide a lane a vehicle needs: its width and its margin on each side."""
    return (profile.width or 0.0) + 2 * profile.margin


def _narrow(near: BaseGeometry, area: shapely.Polygon, width: float) -> list[shapely.Polygon]:
    """The bits of `area` narrower than `width` (no disk that wide fits over them within
    `near`), tiny ones left out."""
    half = width / 2
    fits = near.buffer(-half, join_style="mitre").buffer(half, join_style="mitre")
    return [piece for piece in polygons(area.difference(fits)) if piece.area >= NARROW_AREA]


def _zones(scene: FloorScene) -> list[PolygonPrimitive]:
    return [p for p in scene.primitives if isinstance(p, PolygonPrimitive) and p.kind == "zone"]


def scene_issues(
    scene: FloorScene, checks: CheckOptions | None = None, fleet: Sequence[Profile] = ()
) -> list[Issue]:
    """What is wrong on a floor, as the manifest's `checks` say, and the lanes too narrow
    for its vehicles (`fleet`)."""
    checks = checks or CheckOptions()
    floor_id = scene.floor.id
    issues: list[Issue] = []
    zones = [
        (p.id, shapely.Polygon(p.shape, p.holes), p.properties.get("type") == "room")
        for p in scene.primitives
        if isinstance(p, PolygonPrimitive) and p.kind == "zone"
    ]
    geometries = [shape for _, shape, _ in zones]
    tree = STRtree(geometries)
    for i, (a_id, a, a_room) in enumerate(zones):
        for j in tree.query(a):
            if j <= i:
                continue
            b_id, b, b_room = zones[j]
            if a_room != b_room:  # zones of use lie across a building's rooms
                continue
            area = a.intersection(b).area
            contained = a.covers(b) or b.covers(a)
            if area > OVERLAP_M2 and not contained:
                issues.append(
                    Issue.said(
                        CHECKS.say("check.zonesOverlap", a=a_id, b=b_id, area=area),
                        code="zones-overlap",
                        severity="warning",
                        floor=floor_id,
                        ids=(a_id, b_id),
                    )
                )

    # A stairwell or a shaft from below is no floor to stand on, but rooms lie across it.
    floors = [
        shapely.Polygon(p.shape, p.holes)
        for p in scene.primitives
        if isinstance(p, PolygonPrimitive) and p.kind in ("floor", "void")
    ]
    if floors:
        outline = shapely.union_all(floors).buffer(FLOOR_TOLERANCE)
        for primitive in scene.primitives:
            area = isinstance(
                primitive, ExtrusionPrimitive | PolygonPrimitive
            ) and primitive.kind in ("rack", "zone")
            if isinstance(primitive, ModelPrimitive):
                geometry: shapely.Geometry = shapely.Point(primitive.transform.translation[:2])
            elif area and isinstance(primitive, ExtrusionPrimitive | PolygonPrimitive):
                geometry = shapely.Polygon(primitive.shape, primitive.holes)
            else:
                continue
            if not outline.covers(geometry):
                issues.append(
                    Issue.said(
                        CHECKS.say("check.outsideFloor", kind=primitive.kind, id=primitive.id),
                        code="outside-floor",
                        severity="warning",
                        floor=floor_id,
                        ids=(primitive.id,),
                        layer=primitive.layer,
                    )
                )
    issues += _opening_issues(scene)
    issues += _building_issues(scene)
    issues += _vertical_issues(scene)
    issues += navigation_issues(scene)
    if fleet:
        issues += lane_issues(scene, fleet)
    solids = [p for p in scene.primitives if isinstance(p, ExtrusionPrimitive)]
    if checks.clearance:
        issues += _clearance_issues(scene, solids)
    if checks.min_headroom:
        issues += [
            Issue.said(
                CHECKS.say(
                    "check.lowHeadroom",
                    headroom=solid.base_z,
                    kind=solid.kind,
                    id=solid.id,
                    least=checks.min_headroom,
                ),
                code="low-headroom",
                severity="warning",
                floor=floor_id,
                ids=(solid.id,),
                layer=solid.layer,
            )
            for solid in solids
            if PASSAGE_MIN <= solid.base_z < checks.min_headroom
        ]
    return issues


def navigation_issues(scene: FloorScene) -> list[Issue]:
    """Walkways nothing connects, and amenities people cannot walk to (ADR-0028); only on
    floors with walkways or amenities."""
    grid = NavGrid.from_scene(scene)
    if not grid.walkways and not grid.amenities:
        return []
    floor_id = scene.floor.id
    issues: list[Issue] = []
    zones = {
        p.id: shapely.Polygon(p.shape, p.holes)
        for p in scene.primitives
        if isinstance(p, PolygonPrimitive) and p.id in grid.walkways
    }
    if grid.islands > 1:
        apart = sorted(w for w, area in zones.items() if 1 not in _islands_in(grid, area))
        issues.append(
            Issue.said(
                CHECKS.say(
                    "check.walkwaysApart.unreached", n=grid.islands, walkways=", ".join(apart)
                )
                if apart
                else CHECKS.say("check.walkwaysApart.parts", n=grid.islands),
                code="walkways-apart",
                severity="warning",
                floor=floor_id,
                ids=tuple(apart),
            )
        )
    for amenity in grid.amenities:
        islands = _islands_in(grid, amenity.area)
        if 1 not in islands:
            issues.append(
                Issue.said(
                    CHECKS.say(
                        "check.amenityUnreachable.noWayIn"
                        if not islands
                        else "check.amenityUnreachable.apart",
                        kind=amenity.kind,
                        amenity=amenity.name or amenity.id,
                    ),
                    code="amenity-unreachable",
                    severity="warning",
                    floor=floor_id,
                    ids=(amenity.id,),
                )
            )
    return issues


def _islands_in(grid: NavGrid, area: shapely.Polygon) -> set[int]:
    """The walkable islands of the grid's cells in `area`."""
    minx, miny, maxx, maxy = area.bounds
    r0, c0 = grid.cell_of((minx, miny))
    r1, c1 = grid.cell_of((maxx, maxy))
    rows, cols = grid.shape
    r0, c0, r1, c1 = max(r0, 0), max(c0, 0), min(r1 + 1, rows), min(c1 + 1, cols)
    if r0 >= r1 or c0 >= c1:
        return set()
    xs = grid.origin[0] + (np.arange(c0, c1) + 0.5) * grid.cell
    ys = grid.origin[1] + (np.arange(r0, r1) + 0.5) * grid.cell
    inside = shapely.contains_xy(area, *np.meshgrid(xs, ys))
    labels = grid.labels[r0:r1, c0:c1][inside]
    return {int(label) for label in labels if label}


OPENING_SLACK: Final = 0.05
"""Metres of an opening's width that may stick out of its wall."""


def _vertical_issues(scene: FloorScene) -> list[Issue]:
    """Of stairs, ramps and elevators (ADR-0064): those reaching no floor, stairs and ramps
    too steep, flights too long, where one steps on or off them not on the floor or
    blocked, and floors an elevator serves without a door one can reach."""
    floor_id = scene.floor.id
    issues: list[Issue] = []

    def issue(code: IssueCode, primitive: Primitive, said: Said) -> None:
        issues.append(
            Issue.said(
                said,
                code=code,
                severity="warning",
                floor=floor_id,
                ids=(primitive.id,),
                layer=primitive.layer,
            )
        )

    areas = [p for p in scene.primitives if isinstance(p, PolygonPrimitive)]
    if not any(p.kind in ("stairs", "ramp", "elevator", "void") for p in areas):
        return issues
    ground = shapely.union_all(
        [shapely.Polygon(p.shape, p.holes) for p in areas if p.kind == "floor"]
    )
    solids = [
        (p, shapely.Polygon(p.shape, p.holes))
        for p in scene.primitives
        if isinstance(p, ExtrusionPrimitive) and p.base_z < HEADROOM
    ]
    openings = [p for p in scene.primitives if isinstance(p, OpeningPrimitive)]

    def stand(point: object) -> ExtrusionPrimitive | Literal["off"] | None:
        """Why one cannot stand there: off the floor, or what is in the way."""
        if not isinstance(point, list) or len(point) != 2:
            return None
        at = shapely.Point(float(point[0]), float(point[1]))
        if ground.is_empty or not ground.covers(at):
            return "off"
        for solid, shape in solids:
            if shape.covers(at):
                return solid
        return None

    def cannot(
        why: ExtrusionPrimitive | Literal["off"], off: str, blocked: str, **values: object
    ) -> Said:
        """Why one cannot stand there, said by `off` (off the floor) or `blocked`."""
        if isinstance(why, str):
            return CHECKS.say(off, **values)
        return CHECKS.say(blocked, **values, solidKind=why.kind.replace("_", " "), solid=why.id)

    for p in areas:
        said = p.properties
        if p.kind in ("stairs", "ramp", "elevator") and isinstance(
            unreached := said.get("unreached"), str
        ):
            # The build's words (`unreached`), with their phrase when the build kept one.
            issues.append(
                Issue(
                    code="vertical-floor-missing",
                    severity="warning",
                    floor=floor_id,
                    ids=(p.id,),
                    layer=p.layer,
                    message=unreached,
                    phrase=_kept_phrase(said.get("unreached_phrase")),
                )
            )
        if p.kind == "stairs":
            _stairs_issues(p, issue)
        if p.kind == "ramp" and said.get("steep") is True:
            slope, most = _number(said.get("slope")), _number(said.get("max_slope")) or SLOPE_MAX
            steep = {"ramp": p.id, "slope": (slope or 0) * 100, "most": most * 100}
            issue(
                "ramp-steep",
                p,
                CHECKS.say("check.rampSteep.withLine", **steep, length=n)
                if (n := _number(said.get("length")))
                else CHECKS.say("check.rampSteep.plain", **steep),
            )
        if p.kind in ("stairs", "ramp") and (why := stand(said.get("step_on"))) is not None:
            issue(
                "landing-blocked",
                p,
                cannot(
                    why,
                    "check.landingBlocked.stepOn.offFloor",
                    "check.landingBlocked.stepOn.blocked",
                    kind=p.kind,
                    vertical=p.id,
                ),
            )
        of = said.get("of")
        if (
            p.kind == "void"
            and of in ("stairs", "ramp")
            and (why := stand(said.get("step_off"))) is not None
        ):
            issue(
                "landing-blocked",
                p,
                cannot(
                    why,
                    "check.landingBlocked.stepOff.offFloor",
                    "check.landingBlocked.stepOff.blocked",
                    kind=of,
                    vertical=said.get("vertical"),
                ),
            )
        lift = (
            p.id if p.kind == "elevator" else str(said.get("vertical"))
            if p.kind == "void" and of == "elevator" else None
        )  # fmt: skip
        if lift is None or (p.kind == "elevator" and "unreached" in said):
            continue  # an elevator that reaches no floor has no landing to want a door on
        serves = said.get("serves")
        served = (
            said.get("served") is True
            if p.kind == "void"
            else not isinstance(serves, list) or floor_id in serves
        )
        doors = [o for o in openings if o.properties.get("elevator") == lift]
        if served and not doors:
            issue(
                "elevator-no-door",
                p,
                CHECKS.say("check.elevatorNoDoor.noDoor", elevator=lift, floor=floor_id),
            )
        for door in doors:
            if (why := stand(list(waiting_spot(door)))) is not None:
                issue(
                    "elevator-no-door",
                    door,
                    cannot(
                        why,
                        "check.elevatorNoDoor.waiting.offFloor",
                        "check.elevatorNoDoor.waiting.blocked",
                        elevator=lift,
                    ),
                )
    return issues


def _stairs_issues(
    stairs: PolygonPrimitive, issue: Callable[[IssueCode, Primitive, Said], None]
) -> None:
    """Stairs too steep for Blondel's rule, and flights with too many risers in a row."""
    said = stairs.properties
    riser, going = _number(said.get("riser")), _number(said.get("going"))
    flights = said.get("flights")
    if said.get("steep") is True and riser and going:
        steep = {"stairs": stairs.id, "riser": riser * 100, "going": going * 100}
        issue(
            "stairs-steep",
            stairs,
            CHECKS.say("check.stairsSteep.withLine", **steep, length=n)
            if (n := _number(said.get("length")))
            else CHECKS.say("check.stairsSteep.plain", **steep),
        )
    most = _number(said.get("max_risers")) or MAX_RISERS
    longest = max(
        (
            int(f["risers"])  # type: ignore[arg-type]
            for f in (flights if isinstance(flights, list) else [])
            if isinstance(f, dict) and "risers" in f
        ),
        default=0,
    )
    if longest > most:
        issue(
            "stairs-long",
            stairs,
            CHECKS.say("check.stairsLong", stairs=stairs.id, risers=longest, most=most),
        )


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def _opening_issues(scene: FloorScene) -> list[Issue]:
    """Doors and windows in no wall or wider than theirs, and openings overlapping."""
    floor_id = scene.floor.id
    openings = [p for p in scene.primitives if isinstance(p, OpeningPrimitive)]
    issues = []
    for opening in openings:
        walls = opening.properties.get("walls")
        covered = opening.properties.get("covered")
        named = {"kind": opening.kind.replace("_", " "), "opening": opening.id}
        if not walls and opening.kind in HOSTED:
            issues.append(
                Issue.said(
                    CHECKS.say("check.openingNoWall", **named),
                    code="opening-no-wall",
                    severity="warning",
                    floor=floor_id,
                    ids=(opening.id,),
                    layer=opening.layer,
                )
            )
        elif walls and isinstance(covered, int | float) and covered < opening.width - OPENING_SLACK:
            issues.append(
                Issue.said(
                    CHECKS.say(
                        "check.openingTooWide", **named, width=opening.width, covered=covered
                    ),
                    code="opening-too-wide",
                    severity="warning",
                    floor=floor_id,
                    ids=(opening.id,),
                    layer=opening.layer,
                )
            )
    shapes = [footprint(o) for o in openings]
    for i, a in enumerate(openings):
        for j in range(i + 1, len(openings)):
            if shapes[i].intersection(shapes[j]).area > OVERLAP_M2:
                b = openings[j]
                issues.append(
                    Issue.said(
                        CHECKS.say("check.openingsOverlap", a=a.id, b=b.id),
                        code="openings-overlap",
                        severity="warning",
                        floor=floor_id,
                        ids=(a.id, b.id),
                        layer=a.layer,
                    )
                )
    return issues


def _building_issues(scene: FloorScene) -> list[Issue]:
    """Of buildings drawn by their walls (ADR-0062): rooms without a door or tiny, walls of a
    building drawn on one another, openings at a corner, buildings their walls do not close."""
    floor_id = scene.floor.id
    issues: list[Issue] = []

    def issue(code: IssueCode, ids: tuple[str, ...], layer: str, said: Said) -> None:
        issues.append(
            Issue.said(said, code=code, severity="warning", floor=floor_id, ids=ids, layer=layer)
        )

    openings = [p for p in scene.primitives if isinstance(p, OpeningPrimitive)]
    cuts = {o.id: footprint(o) for o in openings}
    walls = [p for p in scene.primitives if isinstance(p, ExtrusionPrimitive) and p.kind == "wall"]
    issues_of_rooms(scene, openings, cuts, issue)
    nodes = _wall_overlaps(walls, issue)
    for opening in openings:
        hosts = opening.properties.get("walls")
        if not isinstance(hosts, list):
            continue
        dx = math.cos(opening.theta) * opening.width / 2
        dy = math.sin(opening.theta) * opening.width / 2
        x, y = opening.center
        jambs = ((x - dx, y - dy), (x + dx, y + dy))
        near = min(
            (
                _along(jamb, nodes[str(host)])
                for host in hosts
                if str(host) in nodes
                for jamb in jambs
            ),
            default=math.inf,
        )
        if near < CORNER:
            issue(
                "opening-at-corner",
                (opening.id,),
                opening.layer,
                CHECKS.say(
                    "check.openingAtCorner",
                    kind=opening.kind.replace("_", " "),
                    opening=opening.id,
                    distance=near * 100,
                ),
            )
    for building in scene.primitives:
        bid = building.properties.get("building")
        if not (isinstance(building, PolygonPrimitive) and building.kind == "floor"):
            continue
        if not isinstance(bid, str) or bid != building.id:
            continue  # an area outside its walls says its building too
        own = [w for w in walls if w.properties.get("building") == bid]
        ids = {w.id for w in own}
        # Its doors and windows cut its walls: their cuts close the ring again.
        crossing = [cuts[o.id] for o in openings if ids & set(_ids(o.properties.get("walls")))]
        shapes = [shapely.Polygon(w.shape, w.holes) for w in own]
        united = shapely.union_all([*shapes, *crossing], grid_size=1e-6) if own else None
        closed = united is not None and any(
            shapely.Polygon(ring).area >= ROOM_HOLE
            for part in shapely.get_parts(united)
            if isinstance(part, shapely.Polygon)
            for ring in part.interiors
        )
        if not closed:
            name = building.properties.get("name") or bid
            issue(
                "building-open",
                (building.id,),
                building.layer,
                CHECKS.say("check.buildingOpen", building=name),
            )
    return issues


ROOM_HOLE: Final = 0.5
"""Square metres: the least a building's walls must close to be closed (a room's least)."""


def _along(p: tuple[float, float], line: list[tuple[float, float]]) -> float:
    """How far `p` is from the nearer end of `line`, along it (an opening's jamb on a wall's
    axis is half its thickness off its line)."""
    (ax, ay), (bx, by) = line
    length = math.dist(line[0], line[1])
    if length == 0:
        return math.dist(p, line[0])
    t = ((p[0] - ax) * (bx - ax) + (p[1] - ay) * (by - ay)) / length
    return min(abs(t), abs(length - t))


def _ids(value: object) -> list[str]:
    return [str(v) for v in value] if isinstance(value, list) else []


def issues_of_rooms(
    scene: FloorScene,
    openings: list[OpeningPrimitive],
    cuts: Mapping[str, shapely.Polygon],
    issue: Callable[[IssueCode, tuple[str, ...], str, Said], None],
) -> None:
    """Rooms too small, and rooms with no door that do not open into another room."""
    rooms = [
        p
        for p in scene.primitives
        if isinstance(p, PolygonPrimitive)
        and p.kind == "zone"
        and p.properties.get("type") == "room"
    ]
    shapes = [shapely.Polygon(r.shape, r.holes) for r in rooms]
    doors = [cuts[o.id] for o in openings if o.kind in _DOORS]
    door_tree = STRtree(doors)
    room_tree = STRtree(shapes)
    for i, (room, shape) in enumerate(zip(rooms, shapes, strict=True)):
        name = str(room.properties.get("label") or room.properties.get("name") or room.id)
        if shape.area < ROOM_MIN:
            issue(
                "room-tiny",
                (room.id,),
                room.layer,
                CHECKS.say("check.roomTiny", room=name, area=shape.area, least=ROOM_MIN),
            )
        through_door = any(
            shape.intersection(doors[j]).area > MIN_CUT for j in door_tree.query(shape)
        )
        # A room parted from another by a separation, with no wall between, opens into it.
        open_to = any(
            int(j) != i and shape.distance(shapes[j]) < 0.01
            for j in room_tree.query(shape.buffer(0.01))
        )
        if not through_door and not open_to:
            issue("room-no-door", (room.id,), room.layer, CHECKS.say("check.roomNoDoor", room=name))


def _wall_overlaps(
    walls: list[ExtrusionPrimitive],
    issue: Callable[[IssueCode, tuple[str, ...], str, Said], None],
) -> dict[str, list[tuple[float, float]]]:
    """Walls drawn on other walls over more than `HIDDEN_MIN` (their runs taken whole, the
    build says in `hidden`); and the nodes of each wall's volume (its run's line), for
    openings at a corner."""
    nodes: dict[str, list[tuple[float, float]]] = {}
    for wall in walls:
        hidden = wall.properties.get("hidden")
        if isinstance(hidden, int | float) and hidden > HIDDEN_MIN:
            issue(
                "wall-overlap",
                (wall.id,),
                wall.layer,
                CHECKS.say("check.wallOverlap", wall=wall.id, length=hidden),
            )
        line = wall.properties.get("line")
        if not isinstance(line, list):
            continue
        ends = [
            (float(x), float(y))
            for p in line
            if isinstance(p, list) and len(p) >= 2
            for x, y in [p[:2]]
            if isinstance(x, int | float) and isinstance(y, int | float)
        ]
        if len(ends) == 2:
            nodes[wall.id] = ends
    return nodes


HIDDEN_MIN: Final = 0.5
"""Metres of a wall another one takes whole before it is reported: a wall drawn a little
too long into another one is not."""


def _clearance_issues(scene: FloorScene, solids: list[ExtrusionPrimitive]) -> list[Issue]:
    """Fixtures inside walls or racks, racks going into walls or other racks."""
    floor_id = scene.floor.id
    issues: list[Issue] = []
    footprints = [shapely.Polygon(s.shape, s.holes) for s in solids]
    tree = STRtree(footprints)

    def between(solid: ExtrusionPrimitive, z: float) -> bool:
        return solid.base_z - SOLID_TOLERANCE <= z < solid.base_z + solid.height - SOLID_TOLERANCE

    for fixture in scene.primitives:
        if not isinstance(fixture, ModelPrimitive) or fixture.kind != "fixture":
            continue
        x, y, z = fixture.transform.translation
        point = shapely.Point(x, y)
        for i in tree.query(point):
            solid = solids[i]
            inside = footprints[i].buffer(-SOLID_TOLERANCE).contains(point)
            if solid.kind in _STRUCTURE and inside and between(solid, z):
                issues.append(
                    Issue.said(
                        CHECKS.say(
                            "check.fixtureInside",
                            fixture=fixture.id,
                            kind=solid.kind,
                            solid=solid.id,
                        ),
                        code="fixture-inside",
                        severity="warning",
                        floor=floor_id,
                        ids=(fixture.id, solid.id),
                        layer=fixture.layer,
                    )
                )
                break

    for i, rack in enumerate(solids):
        if rack.kind != "rack":
            continue
        for j in tree.query(footprints[i]):
            other = solids[j]
            if j == i or other.kind not in _STRUCTURE or (other.kind == "rack" and j < i):
                continue
            low, high = (
                max(rack.base_z, other.base_z),
                min(rack.base_z + rack.height, other.base_z + other.height),
            )
            area = footprints[i].intersection(footprints[j]).area
            if high > low and area > OVERLAP_M2:
                issues.append(
                    Issue.said(
                        CHECKS.say("check.solidsOverlap.racks", a=rack.id, b=other.id, area=area)
                        if other.kind == "rack"
                        else CHECKS.say(
                            "check.solidsOverlap.intoSolid",
                            rack=rack.id,
                            kind=other.kind,
                            solid=other.id,
                            area=area,
                        ),
                        code="solids-overlap",
                        severity="warning",
                        floor=floor_id,
                        ids=(rack.id, other.id),
                        layer=rack.layer,
                    )
                )
    return issues
