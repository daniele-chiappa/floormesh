"""Copies of sketch features, as the editor makes them (`editor/arrange.ts`): duplicated
once, repeated in a series along a direction or on a grid of rows and columns, and a
rectangle split into a row of racks with aisles between them. Copies get ids of their
own and leave the original's devices (`sources`) behind: a copied door is another door."""

import math
from collections.abc import Iterable, Sequence
from typing import Any, Literal

from floormesh.editing.convert import Feature, Geometry
from floormesh.editing.geometry import Pt, fixed, open_ring
from floormesh.editing.ids import id_prefix, new_id


class Ids:
    """Ids new features may not take: the sketch's, the floor's drawings' (built first,
    they would keep theirs), and those the same operation gave already."""

    def __init__(self, sketch: Iterable[str] = (), drawings: Iterable[str] = ()) -> None:
        self.sketch = set(sketch)
        self.drawings = set(drawings)
        self.given: set[str] = set()

    def new(self, layer: str) -> str:
        given = new_id(id_prefix(layer), self.sketch, self.drawings, self.given)
        self.given.add(given)
        return given


def series(
    items: Sequence[Feature],
    ids: Ids,
    *,
    columns: int,
    column_step: float,
    rows: int = 1,
    row_step: float = 0.0,
    angle: float = 0.0,
) -> list[Feature]:
    """Copies of `items` on a grid of `columns` by `rows`, the items themselves first: along
    `angle` (degrees counter-clockwise from the site's x axis), rows to its left; none
    for a grid of one."""
    columns, rows = max(1, math.floor(columns)), max(1, math.floor(rows))
    if not items or columns * rows < 2:
        return []
    u, v = _axes(angle)
    offsets: list[Pt] = []
    for row in range(rows):
        for column in range(columns):
            if not row and not column:
                continue
            a, b = column * column_step, row * row_step
            offsets.append((a * u[0] + b * v[0], a * u[1] + b * v[1]))
    return _copies(items, offsets, ids)


def duplicate(items: Sequence[Feature], ids: Ids, offset: Pt) -> list[Feature]:
    """`items` copied once, moved by `offset`."""
    return _copies(items, [offset], ids) if items else []


def rack_row(
    item: Feature,
    ids: Ids,
    *,
    count: int,
    aisle: float,
    along: Literal["long", "short"] = "long",
) -> tuple[Feature, list[Feature]] | None:
    """The rectangle `item` split into `count` racks with an aisle between each two: the
    first keeps its id and name (and its rack properties, if it was a rack), the others
    copy them. `None` when it is not a rectangle or the racks would have no depth."""
    layout = rack_layout(item["geometry"], count=count, aisle=aisle, along=along)
    if layout is None:
        return None
    own = item["properties"]
    properties: dict[str, Any] = (
        own
        if own.get("generator") == "rack"
        else {
            "id": item["id"], "layer": "racks", "generator": "rack", "levels": 1,
            **({"name": own["name"]} if isinstance(own.get("name"), str) and own["name"] else {}),
        }
    )  # fmt: skip
    first, *others = (_polygon(ring) for ring in layout[0])
    kept: Feature = {"id": item["id"], "geometry": first, "properties": properties}
    copies = []
    for geometry in others:
        copy = _without_devices(properties)
        given = ids.new(str(copy.get("layer", "")))
        copies.append({"id": given, "geometry": geometry, "properties": {**copy, "id": given}})
    return kept, copies


def rack_layout(
    geometry: Geometry, *, count: int, aisle: float, along: Literal["long", "short"] = "long"
) -> tuple[list[list[Pt]], float] | None:
    """How a rectangle splits into a row of racks: their outlines and their depth; `None`
    when the geometry is not a rectangle, or too narrow for the racks and their aisles."""
    corners = rectangle_of(geometry)
    count = math.floor(count)
    if corners is None or count < 2:
        return None
    p0, p1, _, p3 = corners
    first = (p1[0] - p0[0], p1[1] - p0[1])
    second = (p3[0] - p0[0], p3[1] - p0[1])
    first_longer = math.hypot(*first) >= math.hypot(*second)
    # Racks run along one side and stand side by side across the other.
    length_wise, across = (first, second) if first_longer == (along == "long") else (second, first)
    width = math.hypot(*across)
    depth = (width - (count - 1) * aisle) / count
    if not depth > 0:
        return None
    unit = (across[0] / width, across[1] / width)
    racks = []
    for i in range(count):
        offset = i * (depth + aisle)
        start = (p0[0] + unit[0] * offset, p0[1] + unit[1] * offset)
        end = (start[0] + length_wise[0], start[1] + length_wise[1])
        deep = (unit[0] * depth, unit[1] * depth)
        racks.append([start, end, (end[0] + deep[0], end[1] + deep[1]),
                      (start[0] + deep[0], start[1] + deep[1])])  # fmt: skip
    return racks, depth


def rectangle_of(geometry: Geometry) -> tuple[Pt, Pt, Pt, Pt] | None:
    """The four corners of a rectangle (in any direction), or `None` for another shape."""
    if geometry["type"] != "Polygon" or len(geometry["coordinates"]) != 1:
        return None
    ring = open_ring([(p[0], p[1]) for p in geometry["coordinates"][0]])
    if len(ring) != 4:
        return None
    for i in range(4):
        a, b, c = ring[i], ring[(i + 1) % 4], ring[(i + 2) % 4]
        e1 = (b[0] - a[0], b[1] - a[1])
        e2 = (c[0] - b[0], c[1] - b[1])
        lengths = math.hypot(*e1) * math.hypot(*e2)
        # Right angles, within about a tenth of a degree.
        if not lengths or abs(e1[0] * e2[0] + e1[1] * e2[1]) / lengths > 0.002:
            return None
    return ring[0], ring[1], ring[2], ring[3]


def translate(geometry: Geometry, dx: float, dy: float) -> Geometry:
    """Moved by `(dx, dy)`, a height kept; a polygon's rings closed."""

    def moved(position: Sequence[float]) -> list[float]:
        return [position[0] + dx, position[1] + dy, *position[2:3]]

    match geometry["type"]:
        case "Point":
            return {"type": "Point", "coordinates": moved(geometry["coordinates"])}
        case "LineString":
            return {
                "type": "LineString",
                "coordinates": [moved(p) for p in geometry["coordinates"]],
            }
    rings = []
    for ring in geometry["coordinates"]:
        points = [moved(p) for p in ring]
        if len(points) > 1 and points[0][:2] == points[-1][:2]:
            points = points[:-1]
        rings.append([*points, points[0]])
    return {"type": "Polygon", "coordinates": rings}


def _axes(degrees: float) -> tuple[Pt, Pt]:
    radians = degrees * math.pi / 180
    cos, sin = math.cos(radians), math.sin(radians)
    return (cos, sin), (-sin, cos)


def _copies(items: Sequence[Feature], offsets: Sequence[Pt], ids: Ids) -> list[Feature]:
    copies = []
    for dx, dy in offsets:
        for item in items:
            properties = _without_devices(item["properties"])
            given = ids.new(str(properties.get("layer", "")))
            copies.append({
                "id": given,
                "geometry": _exact(translate(item["geometry"], dx, dy)),
                "properties": {**properties, "id": given},
            })  # fmt: skip
    return copies


def _without_devices(properties: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in properties.items() if key != "sources"}


def _polygon(ring: Sequence[Pt]) -> Geometry:
    points = [[fixed(x, 6), fixed(y, 6)] for x, y in ring]
    return {"type": "Polygon", "coordinates": [[*points, points[0]]]}


def _exact(geometry: Geometry) -> Geometry:
    """Coordinates to the micrometre, so that 10 + 8.4 is 18.4."""

    def fix(value: Any) -> Any:
        if isinstance(value, list):
            return [fix(v) for v in value]
        return fixed(value, 6) if isinstance(value, int | float) else value

    return {**geometry, "coordinates": fix(geometry["coordinates"])}
