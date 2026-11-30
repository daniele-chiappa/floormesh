"""A building's rooms and floor, from its walls (iteration 18, ADR-0062).

The building's floor runs along its walls' outer faces, when they close a ring: they are
joined as the map builds them (`joined_walls`), so that its corners are theirs. The rooms
are the free spaces the floor's walls leave inside it, parted where a room separation runs;
a space smaller than `MIN_ROOM` is no room (a shaft, the gap of a double wall).

A room worked out again keeps the id, name, number and use of the room it overlaps most,
when that is more than half of either; a new one is numbered after the building's last
(`1.04`). When the building's number changed, its rooms are numbered after it again
(`1.03` becomes `2.03`); a number written otherwise stays.

What the editor asks after each change to the walls (`POST …/rooms`), and what agents ask
through MCP (`building_rooms`).
"""

import re
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any, Final

import numpy as np
import shapely
from pydantic import Field
from shapely.geometry.base import BaseGeometry

from floormesh.core.model import ContractModel
from floormesh.core.types import Identifier
from floormesh.mapping.generators.builtin import WallParams, joined_walls, wall_body
from floormesh.mapping.importers.geojson import geometry_of
from floormesh.mapping.manifest import WallType
from floormesh.mapping.shapes import Shape
from floormesh.mapping.sketch import PolygonGeometry, SketchFeature

MIN_ROOM: Final = 0.5
"""Square metres: a smaller space is no room."""

_GRID: Final = 1e-6
_PLACES: Final = 4
"""Coordinates kept to a tenth of a millimetre, as converted elements are."""

ROOMS_LAYER: Final = "rooms"

_NUMBERED: Final = re.compile(r"(.+)\.(\d+)")
"""A room's number after its building's: `1.03`, `A.2.14`."""


class RoomsRequest(ContractModel):
    """A building of a floor and what bounds its rooms, as the editor has them now: the
    floor's walls (those of other buildings too, which may part this one's rooms), its room
    separations, its rooms and the building itself."""

    building: Identifier
    features: tuple[SketchFeature, ...] = Field(max_length=20_000)


class RoomsResult(ContractModel):
    closed: bool
    """Whether the building's walls close a ring: else it has neither rooms nor a floor."""

    rooms: tuple[SketchFeature, ...] = ()
    """Its rooms as they are now: those kept with their ids, and new ones."""

    removed: tuple[str, ...] = ()
    """Its rooms that are gone."""

    building: SketchFeature | None = None
    """The building, its floor along the walls' outer faces."""


class RoomsError(ValueError):
    """The request names no building among its features."""


def rooms_of(
    features: Sequence[SketchFeature],
    building_id: str,
    types: Mapping[str, WallType] | None = None,
    params_of: Callable[[str], WallParams] | None = None,
    taken: Collection[str] = (),
) -> RoomsResult:
    """A building's rooms and floor, from the walls and separations among `features`:
    `params_of` gives a layer's wall parameters (its rule's), the defaults when `None`; new
    rooms take no id of `taken` (zones of other maps, whose ids are unique across maps)."""
    building = next(
        (
            f
            for f in features
            if f.properties.id == building_id and f.properties.generator == "building"
        ),
        None,
    )
    if building is None:
        raise RoomsError(f"no building {building_id!r} among the features")
    walls = _bodies([f for f in features if f.properties.generator == "wall"], types, params_of)
    own_parts = [p for f, parts in walls if _extra(f).get("building") == building_id for p in parts]
    own = _united(own_parts) if own_parts else None
    outline = _outline(own)
    old = [
        f
        for f in features
        if f.properties.generator == "zone"
        and _extra(f).get("type") == "room"
        and _extra(f).get("building") == building_id
    ]
    if outline is None or own is None:
        return RoomsResult(closed=False, removed=tuple(str(f.properties.id) for f in old))
    others = [p for f, parts in walls if _extra(f).get("building") != building_id for p in parts]
    walled = own if not others else shapely.union_all([own, *others], grid_size=_GRID)
    free = outline.difference(walled, grid_size=_GRID)
    separations = [
        geometry_of(f)
        for f in features
        if f.properties.generator == "separation" and f.geometry.type == "LineString"
    ]
    spaces = _reading([p for p in _parted(free, separations) if p.area >= MIN_ROOM])
    ids = {str(f.properties.id) for f in features} | set(taken)
    rooms, removed = _matched(spaces, old, building, ids)
    floor = building.model_copy(
        update={"geometry": _geometries([shapely.Polygon(outline.exterior)])[0]}
    )
    return RoomsResult(closed=True, rooms=tuple(rooms), removed=tuple(removed), building=floor)


def _reading(spaces: list[shapely.Polygon]) -> list[shapely.Polygon]:
    """The spaces in reading order, by their centres: from the top of the plan down, then
    from left to right. New rooms are numbered so, whatever order the geometry gives."""
    if not spaces:
        return spaces
    centres = shapely.get_coordinates(shapely.centroid(spaces)).round(3)
    order = sorted(range(len(spaces)), key=lambda i: (-centres[i][1], centres[i][0]))
    return [spaces[i] for i in order]


def _united(parts: Sequence[BaseGeometry]) -> BaseGeometry:
    """The walls' pieces as one: joined by the floor's network, they tile without
    overlapping, edge to edge, and a coverage's union is ten times faster than a union's.
    Pieces that overlap (walls drawn on one another) are united the slow way."""
    if shapely.coverage_is_valid(parts):
        return shapely.coverage_union_all(parts)
    return shapely.union_all(parts, grid_size=_GRID)


def _extra(feature: SketchFeature) -> dict[str, Any]:
    return feature.properties.model_extra or {}


def _bodies(
    walls: Sequence[SketchFeature],
    types: Mapping[str, WallType] | None,
    params_of: Callable[[str], WallParams] | None,
) -> list[tuple[SketchFeature, list[BaseGeometry]]]:
    """The walls' footprints, in pieces: those drawn to meet as the floor's network joins
    them (their runs; what overlaps is left for the union), the others on their own."""
    params = params_of or (lambda _layer: WallParams())
    shapes = [
        Shape(f.properties.layer, geometry_of(f), f.properties.as_shape_properties()) for f in walls
    ]
    runs = joined_walls(shapes, params, None, types, overlaps=False)
    result: list[tuple[SketchFeature, list[BaseGeometry]]] = []
    for feature, shape in zip(walls, shapes, strict=True):
        if id(shape) in runs:
            parts: list[BaseGeometry] = [part for run in runs[id(shape)] for part in run.parts]
        else:
            body = wall_body(shape, types, params(shape.layer))
            parts = [body] if body is not None and not body.is_empty else []
        if parts:
            result.append((feature, parts))
    return result


def _outline(walls: BaseGeometry | None) -> shapely.Polygon | None:
    """The building's floor: what its walls (united) close, out to their outer faces;
    `None` when they close no ring."""
    if walls is None:
        return None
    filled = [
        shapely.Polygon(p.exterior)
        for p in shapely.get_parts(walls)
        if isinstance(p, shapely.Polygon)
    ]
    largest = max(filled, key=lambda p: p.area, default=None)
    if largest is None or largest.difference(walls).area < MIN_ROOM:
        return None  # nothing inside: the walls close no ring
    return largest


def _parted(free: BaseGeometry, separations: Sequence[BaseGeometry]) -> list[shapely.Polygon]:
    """The free spaces, cut where separations run across them."""
    spaces = [p for p in shapely.get_parts(free) if isinstance(p, shapely.Polygon)]
    if not separations:
        return spaces
    lines = shapely.union_all(separations)
    result: list[shapely.Polygon] = []
    for space in spaces:
        crossing = lines.intersection(space)
        if crossing.is_empty:
            result.append(space)
            continue
        # The space's edges and the separations across it, made into faces again.
        pieces = shapely.polygonize(
            shapely.get_parts(shapely.union_all([space.boundary, crossing]))
        )
        result.extend(
            p for p in shapely.get_parts(pieces) if space.contains(p.representative_point())
        )
    return result


def _matched(
    spaces: Sequence[shapely.Polygon],
    old: Sequence[SketchFeature],
    building: SketchFeature,
    taken: set[str],
) -> tuple[list[SketchFeature], list[str]]:
    """The rooms the spaces are: those they overlap most keep their id, name, number and
    use; the others are new, numbered after the building's last."""
    number = str(_extra(building).get("number") or "1")
    before = [(f, geometry_of(f)) for f in _renumbered(old, number)]
    shapes = [shape for _, shape in before]
    tree = shapely.STRtree(shapes)
    # Each space against the old rooms near it, at once: a thousand rooms make some nine
    # thousand pairs, too many to intersect one by one.
    spaces_at, before_at = tree.query(spaces)
    overlaps = shapely.area(
        shapely.intersection(
            np.asarray(spaces, dtype=object)[spaces_at], np.asarray(shapes, dtype=object)[before_at]
        )
    )
    pairs = sorted(
        zip(overlaps.tolist(), spaces_at.tolist(), before_at.tolist(), strict=True), reverse=True
    )
    kept: dict[int, SketchFeature] = {}
    used: set[int] = set()
    for overlap, i, j in pairs:
        if i in kept or j in used or overlap <= 0:
            continue
        if overlap > 0.5 * min(spaces[i].area, before[j][1].area):
            kept[i] = before[j][0]
            used.add(j)
    last = max((_sequence(_extra(f).get("number"), number) for f, _ in before), default=0)
    rooms: list[SketchFeature] = []
    for i, geometry in enumerate(_geometries(spaces)):
        if i in kept:
            rooms.append(kept[i].model_copy(update={"geometry": geometry}))
            continue
        last += 1
        room_id = _free_id(f"room-{_slug(number)}-{last:02d}", taken)
        taken.add(room_id)
        properties = {
            "layer": ROOMS_LAYER, "generator": "zone", "type": "room", "id": room_id,
            "number": f"{number}.{last:02d}", "building": building.properties.id,
        }  # fmt: skip
        rooms.append(SketchFeature.model_validate({"geometry": geometry, "properties": properties}))
    removed = [str(f.properties.id) for j, (f, _) in enumerate(before) if j not in used]
    return rooms, removed


def _renumbered(rooms: Sequence[SketchFeature], number: str) -> list[SketchFeature]:
    """The rooms numbered after their building again, when its number changed: those
    numbered after the one most of them are, when it is not the building's."""
    found = [(f, _NUMBERED.fullmatch(str(_extra(f).get("number") or ""))) for f in rooms]
    prefixes = Counter(match.group(1) for _, match in found if match)
    if not prefixes:
        return list(rooms)
    prefix = min(prefixes, key=lambda p: (-prefixes[p], p))
    if prefix == number:
        return list(rooms)
    result: list[SketchFeature] = []
    for feature, match in found:
        if match and match.group(1) == prefix:
            properties = {**feature.properties.model_dump(), "number": f"{number}.{match.group(2)}"}
            feature = feature.model_copy(
                update={"properties": type(feature.properties).model_validate(properties)}
            )
        result.append(feature)
    return result


def _sequence(number: object, building: str) -> int:
    """A room number's sequence in its building: 3 for `1.03`."""
    found = re.fullmatch(rf"{re.escape(building)}\.(\d+)", str(number or ""))
    return int(found.group(1)) if found else 0


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-._") or "1"


def _free_id(wanted: str, taken: set[str]) -> str:
    candidate, n = wanted, 1
    while candidate in taken:
        n += 1
        candidate = f"{wanted}-{n}"
    return candidate


def _from_lowest(ring: list[list[float]]) -> list[list[float]]:
    """A closed ring from its lowest point, then its leftmost: where it starts no longer
    depends on how the walls were united, so a room that did not change keeps its
    coordinates."""
    points = ring[:-1]
    k = min(range(len(points)), key=lambda i: (points[i][1], points[i][0]))
    return [*points[k:], *points[:k], points[k]]


def _geometries(polygons: Sequence[shapely.Polygon]) -> list[PolygonGeometry]:
    """Polygons as sketch features' geometries, to a tenth of a millimetre, without the
    vertices along their edges (where a wall stands at a T): all at once, for a building's
    thousand rooms."""
    simple = shapely.simplify(np.asarray(polygons, dtype=object), 0)
    result: list[PolygonGeometry] = []
    for polygon, simplified in zip(polygons, simple, strict=True):
        if isinstance(simplified, shapely.Polygon) and not simplified.is_empty:
            polygon = simplified
        rings = [polygon.exterior, *polygon.interiors]
        # Python's round, not numpy's: the decimal's nearest float, as rooms had them.
        coordinates = [
            _from_lowest([[round(x, _PLACES) + 0.0, round(y, _PLACES) + 0.0] for x, y in coords])
            for coords in (shapely.get_coordinates(r).tolist() for r in rings)
        ]
        result.append(
            PolygonGeometry.model_validate({"type": "Polygon", "coordinates": coordinates})
        )
    return result
