"""A building moved as one (ADR-0062), as the editor moves it (`editor/buildings.ts`).

Its group is the building, what names it in `building` (its walls, rooms and areas outside
its walls), the doors and windows its walls host, and what lies wholly inside its outline:
racks, locations, fixtures, zones, room separations. What lies across its outline stays, as
does another building's; its neighbours' walls stay where they are. Checked with the
editor's engine by shared cases (`contracts/editing/buildings.json`).
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from floormesh.editing.arrange import translate
from floormesh.editing.convert import Feature, Geometry
from floormesh.editing.geometry import Pt, fixed, signed_area
from floormesh.mapping.walls import curved

ON_OUTLINE: Final = 1e-6
"""Metres: a point this close to the outline is on it, so inside."""


def building_of(features: Sequence[Feature], feature_id: str) -> str | None:
    """The building a feature is part of: itself, the one it names, the one its host wall
    names, or the one it lies wholly in; `None` for none."""
    by_id = {_id(f): f for f in features}
    return _building_of(features, by_id, feature_id, set())


def building_group(features: Sequence[Feature], building: str) -> list[str]:
    """The ids that go with a building, in the sketch's order (itself first)."""
    by_id = {_id(f): f for f in features}
    own = by_id.get(building)
    if own is None or not _is_building(own):
        return []
    outline = _outline(own)
    walls = {
        _id(f)
        for f in features
        if _props(f).get("generator") == "wall" and _props(f).get("building") == building
    }
    group: list[str] = []
    for feature in features:
        properties = _props(feature)
        fid = _id(feature)
        if fid == building:
            continue
        if properties.get("building") == building:
            group.append(fid)
        elif _is_building(feature) or isinstance(properties.get("building"), str):
            continue
        else:
            host = properties.get("wall")
            if (isinstance(host, str) and host in walls) or _wholly_in(feature, outline):
                group.append(fid)
    return [building, *group]


def building_centre(features: Sequence[Feature], building: str) -> Pt | None:
    """The middle of a building's outline's box: what it turns about."""
    own = next((f for f in features if _id(f) == building and _is_building(f)), None)
    points = _outline(own) if own else []
    if not points:
        return None
    xs = [x for x, _ in points]
    ys = [y for _, y in points]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def move_building(
    features: Sequence[Feature], building: str, dx: float, dy: float, degrees: float = 0
) -> list[Feature]:
    """A building's group turned `degrees` about its centre (counter-clockwise), then moved
    by `(dx, dy)`: the features changed, in the sketch's order."""
    ids = building_group(features, building)
    centre = building_centre(features, building)
    if not ids or centre is None:
        return []
    by_id = {_id(f): f for f in features}
    result: list[Feature] = []
    for fid in ids:
        feature = by_id[fid]
        geometry: Geometry = feature["geometry"]
        properties = dict(_props(feature))
        if degrees != 0:
            geometry = _rotated(geometry, centre, degrees)
            if geometry["type"] == "Point":
                properties["rotation"] = _normalized(_number(properties.get("rotation")) + degrees)
        if dx != 0 or dy != 0:
            geometry = _nano(translate(geometry, dx, dy))
        result.append({**feature, "geometry": geometry, "properties": properties})
    return result


def _building_of(
    features: Sequence[Feature], by_id: Mapping[str, Feature], fid: str, seen: set[str]
) -> str | None:
    feature = by_id.get(fid)
    if feature is None or fid in seen:
        return None
    seen.add(fid)
    if _is_building(feature):
        return fid
    properties = _props(feature)
    named = properties.get("building")
    if isinstance(named, str) and named in by_id and _is_building(by_id[named]):
        return named
    host = properties.get("wall")
    if isinstance(host, str) and (hosted := _building_of(features, by_id, host, seen)):
        return hosted
    for other in features:
        if _is_building(other) and _wholly_in(feature, _outline(other)):
            return _id(other)
    return None


def _id(feature: Feature) -> str:
    return str(_props(feature).get("id"))


def _props(feature: Feature) -> Mapping[str, Any]:
    properties: Mapping[str, Any] = feature.get("properties") or {}
    return properties


def _is_building(feature: Feature) -> bool:
    return _props(feature).get("generator") == "building"


def _number(value: object) -> float:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0.0


def _normalized(degrees: float) -> float:
    """As the editor's `normalizeDegrees`: in [0, 360), to the millionth."""
    return fixed(((degrees % 360) + 360) % 360, 6)


def _rings(geometry: Geometry) -> list[list[Pt]]:
    match geometry["type"]:
        case "Point":
            x, y, *_ = geometry["coordinates"]
            return [[(x, y)]]
        case "LineString":
            return [[(p[0], p[1]) for p in geometry["coordinates"]]]
    return [[(p[0], p[1]) for p in ring] for ring in geometry["coordinates"]]


def _rotated(geometry: Geometry, pivot: Pt, degrees: float) -> Geometry:
    """Turned about `pivot` as the editor's `shapes.rotate` does it, to the nanometre, a
    height kept."""
    radians = degrees * math.pi / 180
    cos, sin = math.cos(radians), math.sin(radians)

    def turned(position: Sequence[float]) -> list[float]:
        x = position[0] - pivot[0]
        y = position[1] - pivot[1]
        return [
            fixed(pivot[0] + x * cos - y * sin, 9),
            fixed(pivot[1] + x * sin + y * cos, 9),
            *position[2:3],
        ]

    match geometry["type"]:
        case "Point":
            return {"type": "Point", "coordinates": turned(geometry["coordinates"])}
        case "LineString":
            return {
                "type": "LineString",
                "coordinates": [turned(p) for p in geometry["coordinates"]],
            }
    return {
        "type": "Polygon",
        "coordinates": [[turned(p) for p in ring] for ring in geometry["coordinates"]],
    }


def _nano(geometry: Geometry) -> Geometry:
    """To the nanometre, as the editor's `shapes.translate` leaves it."""

    def rounded(position: Sequence[float]) -> list[float]:
        return [fixed(position[0], 9), fixed(position[1], 9), *position[2:3]]

    match geometry["type"]:
        case "Point":
            return {"type": "Point", "coordinates": rounded(geometry["coordinates"])}
        case "LineString":
            return {
                "type": "LineString",
                "coordinates": [rounded(p) for p in geometry["coordinates"]],
            }
    return {
        "type": "Polygon",
        "coordinates": [[rounded(p) for p in ring] for ring in geometry["coordinates"]],
    }


def _outline(building: Feature) -> list[Pt]:
    rings = _rings(building["geometry"])
    ring = rings[0] if rings else []
    if len(ring) > 1 and ring[0] == ring[-1]:
        ring = ring[:-1]
    return ring


def _drawn_points(feature: Feature) -> list[Pt]:
    """Its points as drawn: a wall's arcs as chords (the editor's `curvedGeometry`)."""
    geometry = feature["geometry"]
    rings = _rings(geometry)
    bulges = _bulges(feature)
    if bulges is None or geometry["type"] == "Point":
        return [p for ring in rings for p in ring]
    closed = geometry["type"] == "Polygon"
    points = rings[0][:-1] if closed else rings[0]
    drawn = curved(points, bulges, closed)
    return [*drawn, drawn[0]] if closed else drawn


def _bulges(feature: Feature) -> list[float] | None:
    """A wall's bulges, one a segment; `None` for none, or not one a segment."""
    properties = _props(feature)
    given = properties.get("bulges")
    geometry = feature["geometry"]
    if not isinstance(given, list) or properties.get("generator") != "wall":
        return None
    if geometry["type"] == "LineString":
        segments = len(geometry["coordinates"]) - 1
    elif geometry["type"] == "Polygon":
        segments = len(geometry["coordinates"][0]) - 1
    else:
        return None
    numbers = all(
        isinstance(b, int | float) and not isinstance(b, bool) and math.isfinite(b) for b in given
    )
    if len(given) != segments or not numbers:
        return None
    return [float(b) for b in given] if any(b != 0 for b in given) else None


def _wholly_in(feature: Feature, outline: Sequence[Pt]) -> bool:
    if len(outline) < 3:
        return False
    points = _drawn_points(feature)
    return bool(points) and all(_inside(p, outline) for p in points)


def _inside(point: Pt, ring: Sequence[Pt]) -> bool:
    """Inside the ring, or on it."""
    x, y = point
    within = False
    n = len(ring)
    for i in range(n):
        ax, ay = ring[i]
        bx, by = ring[i - 1]
        if _on_segment(x, y, ax, ay, bx, by):
            return True
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            within = not within
    return within


def _on_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> bool:
    dx = bx - ax
    dy = by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    ex = px - (ax + t * dx)
    ey = py - (ay + t * dy)
    return ex * ex + ey * ey <= ON_OUTLINE * ON_OUTLINE


SAME: Final = 1e-6
"""Metres within which two wall ends meet, as the editor's network has it."""


@dataclass(frozen=True)
class MadeBuilding:
    """A building made of walls drawn before the Wall tool: its floor, and its walls."""

    building: Feature
    walls: list[Feature]


def make_building(
    features: Sequence[Feature], walls: Sequence[str], building_id: str, number: int
) -> MadeBuilding | str:
    """The building walls that close a ring make, as the editor's *Make a building*
    (`network.ts`): lines whose ends meet in one loop, or one closed wall. Its floor runs
    along their outer faces; the walls say they are its, and no longer `join`. Why not, as
    text, otherwise."""
    by_id = {_id(f): f for f in features}
    chosen = [by_id[w] for w in walls if w in by_id and _props(by_id[w]).get("generator") == "wall"]
    if not chosen or len(chosen) != len(walls):
        return "Select walls only."
    if any(_props(w).get("building") for w in chosen):
        return "Some of these walls are a building\u2019s already."
    loop = _ring_of(chosen)
    if loop is None:
        return "These walls do not close one ring."
    points, owners = loop
    ccw = signed_area(points) > 0
    outward: list[float] = []
    for wall, reversed_ in owners:
        properties = _props(wall)
        thickness = _number(properties.get("thickness")) if "thickness" in properties else 0.2
        side = properties.get("side") or "axis"
        if side == "axis":
            outward.append(thickness / 2)
        elif wall["geometry"]["type"] == "Polygon":
            outward.append(0.0 if side == "inside" else thickness)
        else:
            # A line's side, against the ring's way round: outwards is the ring's right.
            left = (side == "left") != reversed_
            outward.append(0.0 if left == ccw else thickness)
    face = [
        (fixed(x, 4), fixed(y, 4))
        for x, y in offset_each(points, [-d if ccw else d for d in outward], True)
    ]
    building: Feature = {
        "id": building_id,
        "geometry": {"type": "Polygon", "coordinates": [[*map(list, face), list(face[0])]]},
        "properties": {
            "layer": "buildings", "generator": "building", "id": building_id,
            "number": str(number),
        },
    }  # fmt: skip
    made = []
    for wall in chosen:
        properties = {k: v for k, v in _props(wall).items() if k != "join"}
        made.append({**wall, "properties": {**properties, "building": building_id}})
    return MadeBuilding(building=building, walls=made)


def _ring_of(walls: Sequence[Feature]) -> tuple[list[Pt], list[tuple[Feature, bool]]] | None:
    """The ring the walls close, a segment each in order, or `None`."""
    if len(walls) == 1 and walls[0]["geometry"]["type"] == "Polygon":
        ring = [(p[0], p[1]) for p in walls[0]["geometry"]["coordinates"][0][:-1]]
        return ring, [(walls[0], False) for _ in ring]
    if any(w["geometry"]["type"] != "LineString" for w in walls):
        return None
    lines = [(w, [(p[0], p[1]) for p in w["geometry"]["coordinates"]]) for w in walls]
    points: list[Pt] = []
    owners: list[tuple[Feature, bool]] = []
    left = lines[1:]
    current, reversed_ = lines[0], False
    while True:
        run = list(reversed(current[1])) if reversed_ else current[1]
        points.extend(run[:-1])
        owners.extend((current[0], reversed_) for _ in range(len(run) - 1))
        end = run[-1]
        if not left:
            return (points, owners) if math.dist(end, points[0]) <= SAME else None
        found = next(
            (
                k
                for k, (_, line) in enumerate(left)
                if math.dist(line[0], end) <= SAME or math.dist(line[-1], end) <= SAME
            ),
            None,
        )
        if found is None:
            return None
        current = left.pop(found)
        reversed_ = math.dist(current[1][0], end) > SAME


def offset_each(points: Sequence[Pt], distances: Sequence[float], closed: bool) -> list[Pt]:
    """`points` with each segment moved sideways by its own distance (left when positive),
    the corners where the moved segments meet, as the editor's `offsetEach`."""
    n = len(points)
    segments = n if closed else n - 1
    moved: list[tuple[Pt, Pt]] = []
    for i in range(segments):
        a, b = points[i], points[(i + 1) % n]
        length = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
        nx, ny = -(b[1] - a[1]) / length, (b[0] - a[0]) / length
        d = distances[i] if i < len(distances) else 0.0
        moved.append(((a[0] + nx * d, a[1] + ny * d), (b[0] + nx * d, b[1] + ny * d)))
    result: list[Pt] = []
    for i in range(n):
        before = (
            moved[(i - 1 + segments) % segments] if closed else (moved[i - 1] if i > 0 else None)
        )
        after = moved[i % segments] if closed else (moved[i] if i < segments else None)
        if before is None:
            assert after is not None  # noqa: S101 - a path has a segment
            result.append(after[0])
        elif after is None:
            result.append(before[1])
        else:
            result.append(_meet(before, after) or after[0])
    return result


def _meet(first: tuple[Pt, Pt], second: tuple[Pt, Pt]) -> Pt | None:
    (a, b), (c, d) = first, second
    rx, ry = b[0] - a[0], b[1] - a[1]
    sx, sy = d[0] - c[0], d[1] - c[1]
    denominator = rx * sy - ry * sx
    if abs(denominator) < 1e-12:
        return None
    t = ((c[0] - a[0]) * sy - (c[1] - a[1]) * sx) / denominator
    return a[0] + rx * t, a[1] + ry * t
