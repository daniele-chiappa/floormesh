"""What elements of the drawings become in the sketch, as the editor converts them
(`editor/convert.ts`, ADR-0057): walls on a line or an outline, their axis or one of
their faces on it; zones and floors from closed outlines; racks from footprints;
storage locations; doors from their opening; stairs and ramps on a walking line or filling
a rectangle, elevators' shafts from outlines (ADR-0064). Each keeps the element's id, so
that the original, hidden once converted, is replaced where views use it."""

import math
from typing import Any, Final, Literal

from floormesh.editing.geometry import (
    Box,
    Pt,
    box_of,
    fixed,
    offset_path,
    open_ring,
    signed_area,
)
from floormesh.editing.stairs import WELL
from floormesh.mapping.generators.builtin import WallSide
from floormesh.mapping.primitives import (
    ExtrusionPrimitive,
    ModelPrimitive,
    PolygonPrimitive,
    PolylinePrimitive,
    Primitive,
)

type ConvertTarget = Literal[
    "wall", "zone", "floor", "rack", "location", "door", "stairs", "ramp", "elevator"
]
type StairsShape = Literal["straight", "U"]
type Geometry = dict[str, Any]
"""GeoJSON, in site metres."""

type Feature = dict[str, Any]
"""`{"id", "geometry", "properties"}`, as the editor's items are."""

TARGETS: Final[tuple[ConvertTarget, ...]] = (
    "wall", "zone", "floor", "rack", "location", "door", "stairs", "ramp", "elevator",
)  # fmt: skip

FILLED: Final = 0.9
"""How much of its rectangle an outline fills, at least, to be stairs or a ramp."""

FLIGHT_MIN: Final = 0.6
"""How wide a U's flights are, and how long they run, at least, metres."""

WIDTHS: Final = {"stairs": 1.2, "ramp": 1.5}
"""Stairs' and ramps' widths when they do not say (the build's `WIDTHS`)."""

_Shape = tuple[Literal["line", "ring", "point"], list[Pt]]


def geometry_of(primitive: Primitive) -> Geometry | None:
    """A drawing's element as the editor reads it (`reference.ts`): outlines as polygons
    with their holes, lines, models as points; nothing for instances and openings."""
    match primitive:
        case PolygonPrimitive() | ExtrusionPrimitive():
            rings = [primitive.shape, *primitive.holes]
            return {
                "type": "Polygon",
                "coordinates": [[*map(list, ring), list(ring[0])] for ring in rings],
            }
        case PolylinePrimitive():
            points = [list(p) for p in primitive.points]
            if primitive.closed and len(points) > 2:
                points.append(points[0])
            return {"type": "LineString", "coordinates": points} if len(points) >= 2 else None
        case ModelPrimitive():
            x, y = primitive.transform.translation[:2]
            return {"type": "Point", "coordinates": [x, y]}
    return None


def _shape(geometry: Geometry) -> _Shape | None:
    match geometry["type"]:
        case "Point":
            return ("point", [])
        case "Polygon":
            ring = open_ring([(p[0], p[1]) for p in geometry["coordinates"][0]])
            return ("ring", ring) if len(ring) >= 3 else None
        case "LineString":
            points = [(p[0], p[1]) for p in geometry["coordinates"]]
            # A polyline whose ends meet is an outline, as CAD draws many.
            if len(points) >= 4 and points[0] == points[-1]:
                return ("ring", open_ring(points))
            return ("line", points) if len(points) >= 2 else None
    return None


def targets_of(geometry: Geometry) -> tuple[ConvertTarget, ...]:
    """What an element can become, from its shape."""
    shape = _shape(geometry)
    if shape is None:
        return ()
    kind, points = shape
    if kind == "point":
        return ("location",)
    if kind == "line":
        return ("wall", "door", "stairs", "ramp")
    climbs: tuple[ConvertTarget, ...] = ("stairs", "ramp") if rectangle(points) else ()
    return ("wall", "zone", "floor", "rack", "location", *climbs, "elevator")


def rectangle(ring: list[Pt]) -> Box | None:
    """The rectangle an outline fills, `FILLED` of it at least (stairs drawn in CAD by
    their outline); `None` for another shape."""
    box = box_of(ring)
    if box is None or box.width <= 0:
        return None
    return box if abs(signed_area(ring)) >= FILLED * box.length * box.width else None


def climbing(box: Box, foot: Pt, shape: StairsShape = "straight") -> tuple[list[Pt], float] | None:
    """The walking line of stairs (or a ramp) filling `box`, and how wide they are, climbing
    from its end nearer `foot`: one flight along it, as wide as it; or (`U`) two side by
    side, `WELL` apart, the first the one nearer `foot`, and at the far end a landing as
    deep as they are wide. `None` when a U's flights would be under `FLIGHT_MIN`."""
    s, t = box.of(foot)
    from_start = s - box.start <= box.end - s
    near, far = (box.start, box.end) if from_start else (box.end, box.start)
    if shape == "straight":
        middle = (box.low + box.high) / 2
        return [box.at(near, middle), box.at(far, middle)], box.width
    flight = (box.width - WELL) / 2
    if flight < FLIGHT_MIN or box.length - flight < FLIGHT_MIN:
        return None
    low, high = box.low + flight / 2, box.high - flight / 2
    first, second = (low, high) if t - box.low <= box.high - t else (high, low)
    turn = far - flight / 2 if from_start else far + flight / 2
    points = [box.at(near, first), box.at(turn, first), box.at(turn, second)]
    return [*points, box.at(near, second)], flight


def sides_of(geometry: Geometry) -> tuple[WallSide, ...]:
    """The wall sides that fit an element."""
    shape = _shape(geometry)
    if shape is None or shape[0] == "point":
        return ()
    return ("axis", "left", "right") if shape[0] == "line" else ("axis", "inside", "outside")


def convert_to(
    primitive: Primitive,
    target: ConvertTarget,
    *,
    thickness: float = 0.2,
    height: float = 3,
    side: WallSide = "axis",
    zone_type: str = "zone",
    shape: StairsShape = "straight",
    width: float | None = None,
    to: str | None = None,
    foot: Pt | None = None,
) -> Feature | None:
    """`primitive` as a sketch feature that builds a `target`, with its id and name; `None`
    when its shape cannot be one (a line as a zone, an outline's side on a line, a ramp in
    a U). Stairs and ramps reach the floor `to` (the next one up when `None`) and climb
    from `foot`: on a line, from its end nearer it, `width` wide on its `side`; in a
    rectangle, from its corner nearer it (the outline's first point when `None`)."""
    geometry = geometry_of(primitive)
    found = _shape(geometry) if geometry is not None else None
    if geometry is None or found is None or target not in targets_of(geometry):
        return None
    kind, points = found
    name = primitive.properties.get("name")
    base: dict[str, Any] = {"id": primitive.id, "layer": ""}
    if isinstance(name, str) and name:
        base["name"] = name

    def feature(geometry: Geometry, properties: dict[str, Any]) -> Feature:
        return {"id": primitive.id, "geometry": geometry, "properties": properties}

    match target:
        case "wall":
            half = thickness / 2
            properties = {
                **base, "layer": "walls", "generator": "wall",
                "thickness": thickness, "height": height,
            }  # fmt: skip
            if kind == "line":
                if side in ("inside", "outside"):
                    return None
                moved = points if side == "axis" else offset_path(
                    points, half if side == "left" else -half
                )  # fmt: skip
                return feature(_line(moved), properties)
            if side in ("left", "right"):
                return None
            # Inside a counter-clockwise ring is its left: the wall moves in, or out.
            inward = half if signed_area(points) > 0 else -half
            if side != "axis":
                distance = inward if side == "inside" else -inward
                points = open_ring(offset_path(points, distance, True))
            return feature(_polygon(points), {**properties, "mode": "outline"})
        case "zone":
            if kind != "ring":
                return None
            properties = {**base, "layer": f"zone:{zone_type}", "generator": "zone"}
            return feature(_polygon(points), {**properties, "type": zone_type})
        case "floor":
            if kind != "ring":
                return None
            return feature(_polygon(points), {**base, "layer": "floor", "generator": "floor"})
        case "rack":
            if kind != "ring":
                return None
            properties = {**base, "layer": "racks", "generator": "rack", "levels": 1}
            return feature(_polygon(points), properties)
        case "location":
            located = _polygon(points) if kind == "ring" else geometry
            return feature(located, {**base, "layer": "locations", "generator": "location"})
        case "door":
            if kind != "line":
                return None
            ends = [points[0], points[-1]]  # from jamb to jamb: the line's ends
            return feature(_line(ends), {**base, "layer": "openings", "generator": "door"})
        case "stairs" | "ramp":
            reach = {"to": to} if to else {}
            layer = "stairs" if target == "stairs" else "ramps"
            properties = {**base, "layer": layer, "generator": target}
            if kind == "line":
                if side in ("inside", "outside") or shape != "straight":
                    return None
                wide = width if width is not None else WIDTHS[target]
                if foot is not None and _apart(foot, points[-1]) < _apart(foot, points[0]):
                    points = points[::-1]  # it climbs from the other end, on the same side
                    side = {"left": "right", "right": "left"}.get(side, side)  # type: ignore[assignment]
                said = {
                    **({"width": wide} if wide != WIDTHS[target] else {}),
                    **({"side": side} if side != "axis" else {}),
                }
                return feature(_line(points), {**properties, **said, **reach})
            box = rectangle(points)
            made = None
            if box is not None and (target == "stairs" or shape == "straight"):
                made = climbing(box, foot if foot is not None else points[0], shape)
            if made is None:
                return None
            axis, wide = made
            said = {"width": fixed(wide, 4)} if fixed(wide, 4) != WIDTHS[target] else {}
            return feature(_line(axis), {**properties, **said, **reach})
        case "elevator":
            if kind != "ring":
                return None
            properties = {**base, "layer": "elevators", "generator": "elevator"}
            return feature(_polygon(points), {**properties, **({"to": to} if to else {})})
    return None  # pragma: no cover - every target is matched


def _apart(a: Pt, b: Pt) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _line(points: list[Pt]) -> Geometry:
    """To a tenth of a millimetre, as the editor writes them."""
    return {"type": "LineString", "coordinates": [[fixed(x, 4), fixed(y, 4)] for x, y in points]}


def _polygon(ring: list[Pt]) -> Geometry:
    points = [[fixed(x, 4), fixed(y, 4)] for x, y in ring]
    return {"type": "Polygon", "coordinates": [[*points, points[0]]]}
