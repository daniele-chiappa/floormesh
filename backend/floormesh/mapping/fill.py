"""Filling an area of a floor (iteration 15): the space a click lands in, closed by what is
drawn around it, for the editor to keep as a zone or a floor.

What bounds an area is what stands on the floor: walls, the drawings' lines and
outlines, racks, columns, and openings from jamb to jamb (a room is closed at its door).
Floors, zones, places, locations, fixtures and cable trays bound nothing: they are
meanings laid over the floor.

Gaps up to `tolerance` are closed: the ends of open lines are pushed that much further
along their last segments, so that a line stopping short of another one, or of a corner,
meets it. The lines in a window around the click are then noded and polygonized, and the
face holding the click is the area: exact at its corners, as the lines are. A face
reaching out of the window may be cut by lines beyond it: the window grows until it holds
the whole floor, or more lines than are worth noding, before saying the area is not
closed. The area is the face's outer ring: what is drawn inside it (a table, a column)
punches no hole.

Buffering every line instead, and taking the free space between, closes sideways gaps too
but is about five times slower: 5 s for the 6,000 lines of a window of a large plan.
"""

import math
from collections.abc import Iterable
from typing import Final

import numpy as np
import shapely
from pydantic import Field
from shapely.errors import GEOSException

from floormesh.core.geometry import Vec2
from floormesh.core.model import ContractModel
from floormesh.mapping.primitives import (
    ExtrusionPrimitive,
    OpeningPrimitive,
    PolygonPrimitive,
    PolylinePrimitive,
    Primitive,
)

NOT_BOUNDING: Final = frozenset({"floor", "zone", "place", "location", "fixture", "tray"})
"""Kinds that bound no area: meanings laid over the floor, not things standing on it."""

FIRST_WINDOW: Final = 30.0
"""Metres around the click looked at first; doubled while the free space reaches its edge."""

MAX_LINES: Final = 20_000
"""Lines a window may hold: past them the search stops. A click in a vast open space of a
dense plan would otherwise node the whole floor, minutes of work for no area."""

DEFAULT_TOLERANCE: Final = 0.05
MAX_TOLERANCE: Final = 0.5


class FillRequest(ContractModel):
    """A click inside an area of a floor of the draft."""

    point: Vec2
    """Site metres."""

    tolerance: float = Field(default=DEFAULT_TOLERANCE, gt=0, le=MAX_TOLERANCE)
    """The widest gap closed, in metres: a line stopping that short of another one, or of
    a corner, meets it (and two lines in a row, twice that far apart)."""


class FillResult(ContractModel):
    """The area a click lands in, or why there is none."""

    closed: bool
    polygon: tuple[Vec2, ...] | None = None
    """Its outline, counter-clockwise, its last point not repeating the first."""

    area: float | None = None
    """Square metres."""

    message: str | None = None
    """Why there is no area: the click is on a line, or the space around it is open."""


class AreaFiller:
    """The lines of a floor that bound areas, indexed once for many clicks."""

    def __init__(self, primitives: Iterable[Primitive]) -> None:
        self._lines = bounding_lines(primitives)
        self._tree = shapely.STRtree(self._lines)
        self._bounds: tuple[float, ...] | None = (
            tuple(float(b) for b in shapely.total_bounds(self._lines)) if self._lines else None
        )

    def fill(self, point: Vec2, tolerance: float = DEFAULT_TOLERANCE) -> FillResult:
        """The area `point` lands in, gaps up to `tolerance` closed."""
        if self._bounds is None:
            return FillResult(closed=False, message="nothing is drawn on this floor to fill")
        try:
            return self._fill(point, tolerance, self._bounds)
        except GEOSException as error:
            return FillResult(closed=False, message=f"the area cannot be worked out: {error}")

    def _fill(self, point: Vec2, tolerance: float, bounds: tuple[float, ...]) -> FillResult:
        x, y = point
        min_x, min_y, max_x, max_y = bounds
        # The window holds the whole floor, and a margin, once it reaches `whole`.
        whole = 2 * max(x - min_x, max_x - x, y - min_y, max_y - y) + 2 * tolerance + 1
        click = shapely.Point(x, y)
        gap = f"a gap wider than {_cm(tolerance)} lets it out"
        size = FIRST_WINDOW
        while True:
            size = min(size, whole)
            window = shapely.box(x - size / 2, y - size / 2, x + size / 2, y + size / 2)
            found = self._tree.query(window)
            if len(found) > MAX_LINES:
                return FillResult(
                    closed=False,
                    message=f"no closed area within {size / 2:.0f} m of the click: {gap}, "
                    "or the area is larger",
                )
            near = self._tree.geometries.take(found)
            if shapely.dwithin(near, click, tolerance / 2).any():
                return FillResult(closed=False, message="the click is on a line: click inside")
            noded = shapely.node(shapely.MultiLineString([_extended(g, tolerance) for g in near]))
            faces = shapely.get_parts(shapely.polygonize(shapely.get_parts(noded)))
            holding = faces[shapely.contains(faces, click)]
            if len(holding) and holding[0].within(window):
                face = holding[0]
                break
            if size >= whole:
                return FillResult(closed=False, message=f"the area is not closed: {gap}")
            size *= 2
        outline = shapely.orient_polygons(shapely.Polygon(face.exterior))
        ring = tuple((round(px, 4), round(py, 4)) for px, py in outline.exterior.coords[:-1])
        return FillResult(closed=True, polygon=ring, area=round(outline.area, 4))


def fill_area(
    primitives: Iterable[Primitive], point: Vec2, tolerance: float = DEFAULT_TOLERANCE
) -> FillResult:
    """The area of a floor drawn with `primitives` that `point` lands in."""
    return AreaFiller(primitives).fill(point, tolerance)


def bounding_lines(primitives: Iterable[Primitive]) -> list[shapely.LineString]:
    """What bounds areas, as lines: polylines, the rings of polygons and volumes, and each
    opening from jamb to jamb."""
    lines: list[shapely.LineString] = []
    for primitive in primitives:
        if primitive.kind in NOT_BOUNDING:
            continue
        if isinstance(primitive, PolylinePrimitive):
            points = list(primitive.points)
            lines.append(shapely.LineString([*points, points[0]] if primitive.closed else points))
        elif isinstance(primitive, PolygonPrimitive | ExtrusionPrimitive):
            lines += [
                shapely.LineString([*ring, ring[0]]) for ring in (primitive.shape, *primitive.holes)
            ]
        elif isinstance(primitive, OpeningPrimitive):
            dx = math.cos(primitive.theta) * primitive.width / 2
            dy = math.sin(primitive.theta) * primitive.width / 2
            cx, cy = primitive.center
            lines.append(shapely.LineString([(cx - dx, cy - dy), (cx + dx, cy + dy)]))
    return lines


def _extended(line: shapely.LineString, distance: float) -> shapely.LineString:
    """An open line with both ends pushed `distance` further along their last segments."""
    coords = shapely.get_coordinates(line)
    if len(coords) < 2 or bool((coords[0] == coords[-1]).all()):
        return line
    coords = coords.copy()
    for end, before in ((0, 1), (-1, -2)):
        direction = coords[end] - coords[before]
        length = float(np.hypot(direction[0], direction[1]))
        if length > 0:
            coords[end] = coords[end] + direction / length * distance
    return shapely.LineString(coords)


def _cm(metres: float) -> str:
    return f"{round(metres * 100, 1):g} cm"
