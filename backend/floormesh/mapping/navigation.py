"""Walking routes (ADR-0028): where people walk on a floor, and the way between two points.

A floor's walkable area is its walkways (zones of type `walkway`) and the
places people walk to (zones of type `amenity`: a toilet, the coffee machine,
the break area, an exit, the muster point); a floor without walkways is
walkable wherever it has floor. Obstacles are what stands in the way below
head height (walls, racks, benches, sills: extrusions starting under
`HEADROOM`), kept `CLEARANCE` away from; doors, gates and sectional doors let
people through the walls they cut. Stairs, ramps and elevators' shafts are not
walked across: they and the voids they leave in the floors above are off the
walkable area, without a clearance, so that one reaches where one steps on them
and off them, and waits at their landing doors (ADR-0065); the grid keeps those
places, for routes between floors (`floormesh.mapping.journeys`).

The area is laid on a grid of `CELL` squares, and the grid's walkable cells
are joined into rectangles (runs of cells along a row, stacked while rows
repeat them): a route is an A* search over the rectangles, through the
openings between them, then pulled taut through those openings (the funnel
algorithm), so that people walk in straight lines and turn at corners. Routes
keep a body's width in from the edges (a cell: they go by the cells whose
eight neighbours are walkable), unless squeezing through a narrower passage
saves more than `ROOM_WORTH` of the way. A
route never cuts a corner between two cells, and stays within the walkable
area. Starts and ends off the walkable area are taken to its nearest cell.
The grid's islands (parts nothing connects) tell which places cannot be
reached.
"""

import heapq
import itertools
import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Final

import numpy as np
import numpy.typing as npt
import shapely

from floormesh.core.geometry import Vec2
from floormesh.mapping.generators.openings import footprint
from floormesh.mapping.manifest import Profile
from floormesh.mapping.primitives import ExtrusionPrimitive, OpeningPrimitive, PolygonPrimitive
from floormesh.mapping.profiles import ELEVATOR_USES, ElevatorUse, fits
from floormesh.mapping.scene import FloorScene
from floormesh.mapping.stairs import SLOPE_MAX
from floormesh.mapping.verticals import CAR_GAP, VerticalKind, car_frame, waiting_spot

WALKWAY: Final = "walkway"
AMENITY: Final = "amenity"
AMENITIES: Final = ("toilet", "coffee", "break_area", "exit", "muster_point")
"""The usual kinds of amenity (others may be named)."""

CELL: Final = 0.25
"""Metres a grid cell is wide."""

CLEARANCE: Final = 0.4
"""Metres people keep from obstacles (about half a person's width, and a margin)."""

HEADROOM: Final = 1.8
"""What starts lower than this (metres above the floor) is in people's way."""

PASSAGES: Final = frozenset({"door", "gate", "sectional_door"})
"""Openings people walk through (not windows)."""

ROOM_WORTH: Final = 1.05
"""How much longer a route keeping a body's width from the edges may be than the tightest."""

SNAP: Final = 5.0
"""Metres a start or an end may be off the walkable area: it is taken to its nearest cell."""

VERTICAL_AREAS: Final = frozenset({"stairs", "ramp", "elevator", "void"})
"""The areas of stairs, ramps and elevators, and of the voids they leave: not walked across."""


@dataclass(frozen=True, slots=True)
class Amenity:
    id: str
    kind: str
    name: str | None
    area: shapely.Polygon
    centre: Vec2
    """Where people go in it: a point inside it on the walkable area (or its centre)."""


type Ways = Callable[[Vec2], list[Vec2] | None]
"""The ways from a point to others (`NavGrid.ways_from`)."""


type Slope = tuple[Vec2, Vec2, float, float]
"""Where a flight or a run starts and ends on an axis, and how high it starts and ends."""


@dataclass(frozen=True, slots=True)
class VerticalEnd:
    """Where people get on or off a stairs, a ramp or an elevator, on a floor (ADR-0065)."""

    vertical: str
    """Its id: with `bottom`, which one it is."""

    bottom: str
    """The floor it is drawn on."""

    kind: VerticalKind
    point: Vec2
    """Where one steps on a stairs or a ramp, or off it; where one waits for an elevator."""

    to: str | None = None
    """A stairs' or a ramp's foot: the floor it reaches."""

    line: tuple[Vec2, ...] = ()
    """A stairs' or a ramp's foot: its axis, from its first step up."""

    steep: bool = False
    """A ramp steeper than `SLOPE_MAX`: no way for those who cannot take steps."""

    slopes: tuple[Slope, ...] = ()
    """A stairs' or a ramp's foot: where its flights or its runs start and end on its axis,
    and how high (from its foot) they start and end; flat between them."""

    car: Vec2 | None = None
    """An elevator's: where one rides in its car, the middle of its shaft."""

    width: float | None = None
    """A stairs' or a ramp's foot: how wide it is (ADR-0066)."""

    slope: float | None = None
    """A ramp's foot: how steep it is, a fraction."""

    use: ElevatorUse = "both"
    """An elevator's: who it is for."""

    capacity: int | None = None
    """An elevator's: how many people its car carries (the map's, ADR-0066)."""

    cabin: tuple[float, float] | None = None
    """An elevator's: its car's depth and width seen from this landing's door."""

    door: float | None = None
    """An elevator's: how wide this landing's door is."""


@dataclass(slots=True)
class NavGrid:
    floor: str
    origin: Vec2
    """The corner of the first cell, in metres."""

    cell: float
    walkable: npt.NDArray[np.bool_]
    """By row (y) then column (x)."""

    amenities: tuple[Amenity, ...] = ()
    walkways: tuple[str, ...] = ()
    """The ids of the floor's walkways (none: walkable wherever there is floor)."""

    elevation: float = 0.0
    verticals: tuple[VerticalEnd, ...] = ()
    """Where people get on and off its stairs, ramps and elevators."""

    profile: str | None = None
    """The vehicle it is the grid of; `None`: people's (ADR-0066)."""

    _labels: npt.NDArray[np.int32] | None = field(default=None, repr=False)
    _mesh: "_Mesh | None" = field(default=None, repr=False)
    _roomy: "tuple[_Mesh, npt.NDArray[np.int32]] | None" = field(default=None, repr=False)

    @property
    def shape(self) -> tuple[int, int]:
        rows, cols = self.walkable.shape
        return rows, cols

    # --- building ------------------------------------------------------------------------

    @classmethod
    def from_scene(
        cls,
        scene: FloorScene,
        *,
        cell: float = CELL,
        clearance: float = CLEARANCE,
        profile: Profile | None = None,
    ) -> "NavGrid":
        """The floor's walkable grid, as its scene draws it: for people, or for a vehicle
        (`profile`, ADR-0066), on its lanes and as far from walls and racks as half its
        width and its margin, through the openings it fits through."""
        vehicle = profile if profile is not None and profile.kind == "vehicle" else None
        if vehicle is not None:
            clearance = vehicle.reach
        zones = [
            p for p in scene.primitives if isinstance(p, PolygonPrimitive) and p.kind == "zone"
        ]
        if vehicle is not None:
            walkways = [z for z in zones if z.properties.get("type") in vehicle.goes_on]
            amenity_zones = []
        else:
            walkways = [z for z in zones if z.properties.get("type") == WALKWAY]
            amenity_zones = [z for z in zones if z.properties.get("type") == AMENITY]
        if walkways:
            area = shapely.union_all(
                [shapely.Polygon(z.shape, z.holes) for z in (*walkways, *amenity_zones)]
            )
        else:
            floors = [
                shapely.Polygon(p.shape, p.holes)
                for p in scene.primitives
                if isinstance(p, PolygonPrimitive) and p.kind == "floor"
            ]
            (x0, y0), (x1, y1) = scene.bounds.min[:2], scene.bounds.max[:2]
            area = shapely.union_all(floors) if floors else shapely.box(x0, y0, x1, y1)
        solids = [
            shapely.Polygon(p.shape, p.holes)
            for p in scene.primitives
            if isinstance(p, ExtrusionPrimitive) and p.base_z < HEADROOM
        ]
        blocked = shapely.union_all(solids).buffer(clearance) if solids else shapely.Polygon()
        free = area.difference(blocked)
        passages = [
            _passage(p, clearance, vehicle)
            for p in scene.primitives
            if isinstance(p, OpeningPrimitive)
            and p.kind in PASSAGES
            and (vehicle is None or fits(vehicle, (math.inf, math.inf), p.width))
        ]
        if passages:
            free = free.union(shapely.union_all(passages).intersection(area.buffer(clearance)))
        verticals = [
            shapely.Polygon(p.shape, p.holes)
            for p in scene.primitives
            if isinstance(p, PolygonPrimitive) and p.kind in VERTICAL_AREAS
        ]
        if verticals:
            free = free.difference(shapely.union_all(verticals))
        minx, miny, maxx, maxy = area.bounds if not area.is_empty else (0.0, 0.0, cell, cell)
        cols = max(1, math.ceil((maxx - minx) / cell))
        rows = max(1, math.ceil((maxy - miny) / cell))
        xs = minx + (np.arange(cols) + 0.5) * cell
        ys = miny + (np.arange(rows) + 0.5) * cell
        grid_x, grid_y = np.meshgrid(xs, ys)
        shapely.prepare(free)
        walkable = shapely.contains_xy(free, grid_x, grid_y) if not free.is_empty else None
        mask = (
            np.asarray(walkable, dtype=bool)
            if walkable is not None
            else np.zeros((rows, cols), dtype=bool)
        )
        grid = cls(
            floor=scene.floor.id,
            origin=(float(minx), float(miny)),
            cell=cell,
            walkable=mask,
            walkways=tuple(z.id for z in walkways),
            elevation=scene.floor.elevation,
            verticals=vertical_ends(scene),
            profile=vehicle.id if vehicle is not None else None,
        )
        grid.amenities = tuple(grid._amenity(z, free) for z in amenity_zones)
        return grid

    def _amenity(self, zone: PolygonPrimitive, free: shapely.Geometry) -> Amenity:
        area = shapely.Polygon(zone.shape, zone.holes)
        inside = area.intersection(free)
        point = (inside if not inside.is_empty else area).representative_point()
        name = zone.properties.get("name")
        return Amenity(
            id=zone.id,
            kind=str(zone.properties.get("amenity") or "amenity"),
            name=str(name) if name else None,
            area=area,
            centre=(round(point.x, 2), round(point.y, 2)),
        )

    # --- cells ---------------------------------------------------------------------------

    def cell_of(self, point: Vec2) -> tuple[int, int]:
        """(row, column) of a point, maybe off the grid."""
        return (
            math.floor((point[1] - self.origin[1]) / self.cell),
            math.floor((point[0] - self.origin[0]) / self.cell),
        )

    def centre(self, row: int, col: int) -> Vec2:
        return (
            round(self.origin[0] + (col + 0.5) * self.cell, 3),
            round(self.origin[1] + (row + 0.5) * self.cell, 3),
        )

    def _open(self, row: int, col: int) -> bool:
        rows, cols = self.shape
        return 0 <= row < rows and 0 <= col < cols and bool(self.walkable[row, col])

    def walkable_at(self, point: Vec2) -> bool:
        return self._open(*self.cell_of(point))

    def snap(self, point: Vec2) -> tuple[Vec2, int] | None:
        """Where a route from or to a point starts or ends (the point itself when it is
        walkable, else its nearest cell's centre, within `SNAP`), and its island."""
        found = self.nearest(point)
        if found is None:
            return None
        return self._on(point, found), int(self.labels[found])

    def nearest(self, point: Vec2, within: float = SNAP) -> tuple[int, int] | None:
        """The walkable cell nearest to a point, within `within` metres."""
        row, col = self.cell_of(point)
        if self._open(row, col):
            return row, col
        reach = math.ceil(within / self.cell)
        rows, cols = self.shape
        r0, r1 = max(0, row - reach), min(rows, row + reach + 1)
        c0, c1 = max(0, col - reach), min(cols, col + reach + 1)
        if r0 >= r1 or c0 >= c1:
            return None
        found = np.argwhere(self.walkable[r0:r1, c0:c1])
        if not len(found):
            return None
        distances = (found[:, 0] + r0 - row) ** 2 + (found[:, 1] + c0 - col) ** 2
        best = found[int(np.argmin(distances))]
        if math.sqrt(float(np.min(distances))) * self.cell > within:
            return None
        return int(best[0]) + r0, int(best[1]) + c0

    # --- islands -------------------------------------------------------------------------

    @property
    def mesh(self) -> "_Mesh":
        if self._mesh is None:
            self._mesh = _Mesh.of(self.walkable)
        return self._mesh

    @property
    def roomy(self) -> "tuple[_Mesh, npt.NDArray[np.int32]]":
        """The mesh of the cells a body's width in from the edges, and its islands."""
        if self._roomy is None:
            mesh = _Mesh.of(_eroded(self.walkable))
            self._roomy = (mesh, mesh.islands())
        return self._roomy

    @property
    def labels(self) -> npt.NDArray[np.int32]:
        """Each walkable cell's island (1, 2...; 0 off the walkable area), largest first."""
        if self._labels is None:
            self._labels = self.mesh.islands()
        return self._labels

    @property
    def islands(self) -> int:
        return int(self.labels.max())

    def island_of(self, point: Vec2) -> int:
        found = self.nearest(point)
        return int(self.labels[found]) if found is not None else 0

    def reachable(self, a: Vec2, b: Vec2) -> bool:
        island = self.island_of(a)
        return island != 0 and island == self.island_of(b)

    # --- routes --------------------------------------------------------------------------

    def path(self, start: Vec2, goal: Vec2) -> list[Vec2] | None:
        """The way from `start` to `goal`, turning only where it must; `None` if there is
        none (off the walkable area by more than `SNAP`, or on another island)."""
        a, b = self.nearest(start), self.nearest(goal)
        if a is None or b is None or self.labels[a] != self.labels[b]:
            return None
        begin, end = self._on(start, a), self._on(goal, b)
        mesh = self.mesh
        way = mesh.route(
            int(mesh.owner[a]), int(mesh.owner[b]), self._cells(begin), self._cells(end)
        )
        if way is None:
            return None
        # With room, unless the squeeze saves much (a gap narrower than a body).
        roomy = self._roomy_way(begin, end, a, b)
        if roomy is not None and _length(roomy) <= _length(way) * ROOM_WORTH:
            way = roomy
        points = [self._metres(p) for p in way]
        points[0], points[-1] = begin, end
        return _dedupe(points)

    def ways_from(self, start: Vec2) -> "Ways":
        """The ways from a point to every other, at once (a search over the whole floor):
        each about as long as `path`'s, the rectangles to go through chosen by the
        nearest points of their openings (not the goal's direction), then pulled taut."""
        a = self.nearest(start)
        if a is None:
            return lambda goal: None
        begin = self._on(start, a)
        mesh = self.mesh
        first = int(mesh.owner[a])
        came = mesh.tree(first, self._cells(begin))

        def to(goal: Vec2) -> list[Vec2] | None:
            b = self.nearest(goal)
            if b is None or self.labels[a] != self.labels[b]:
                return None
            index = int(mesh.owner[b])
            crossed = []
            while index != first:
                index, portal = came[index]
                crossed.append((portal, mesh.rects[index].r1 == portal.row))
            end = self._on(goal, b)
            portals = [_sides(portal, up) for portal, up in reversed(crossed)]
            points = [
                self._metres(p) for p in _funnel(self._cells(begin), portals, self._cells(end))
            ]
            points[0], points[-1] = begin, end
            return _dedupe(points)

        return to

    def _roomy_way(
        self, begin: Vec2, end: Vec2, a: tuple[int, int], b: tuple[int, int]
    ) -> list[Vec2] | None:
        """The way a body's width in from the edges, in cells, if both ends have room
        next to them on the same island of it."""
        mesh, labels = self.roomy
        near_a, near_b = _room_by(labels, a), _room_by(labels, b)
        if near_a is None or near_b is None or labels[near_a] != labels[near_b]:
            return None
        first = self._cells(begin) if near_a == a else _middle(near_a)
        last = self._cells(end) if near_b == b else _middle(near_b)
        way = mesh.route(int(mesh.owner[near_a]), int(mesh.owner[near_b]), first, last)
        if way is None:
            return None
        return [self._cells(begin), *way, self._cells(end)]  # a step to the room, if off it

    def _cells(self, point: Vec2) -> Vec2:
        """A point in cell units (from the grid's corner): x along columns, y along rows."""
        return ((point[0] - self.origin[0]) / self.cell, (point[1] - self.origin[1]) / self.cell)

    def _metres(self, point: Vec2) -> Vec2:
        return (
            round(self.origin[0] + point[0] * self.cell, 3),
            round(self.origin[1] + point[1] * self.cell, 3),
        )

    def length(self, points: Iterable[Vec2]) -> float:
        route = list(points)
        return sum(math.dist(p, q) for p, q in itertools.pairwise(route))

    def _on(self, point: Vec2, cell: tuple[int, int]) -> Vec2:
        """The point itself when it is walkable, else its cell's centre."""
        return (point[0], point[1]) if self.cell_of(point) == cell else self.centre(*cell)


def vertical_ends(scene: FloorScene) -> tuple[VerticalEnd, ...]:
    """Where people get on and off the floor's stairs, ramps and elevators, as the build
    says (ADR-0064): a stairs' or a ramp's foot on the floor it is drawn on (`step_on`, and
    its axis), its top in the void it leaves on the floor it reaches (`step_off`); an
    elevator's landing doors."""
    floor = scene.floor.id
    found: list[VerticalEnd] = []
    shafts: dict[tuple[str, str], _Shaft] = {}  # (bottom, elevator) → it on this floor
    walls: dict[tuple[str, str], float] = {}  # (bottom, elevator) → its walls' thickness
    for p in scene.primitives:
        said = p.properties
        if isinstance(p, ExtrusionPrimitive) and p.kind == "wall":
            lift, bottom = said.get("elevator"), said.get("from")
            thickness = _float(said.get("thickness"))
            if isinstance(lift, str) and isinstance(bottom, str) and thickness is not None:
                walls[(bottom, lift)] = thickness
            continue
        if not isinstance(p, PolygonPrimitive):
            continue
        middle = shapely.Polygon(p.shape, p.holes).representative_point()
        if p.kind == "elevator":
            key = (floor, p.id)
        elif p.kind == "void" and said.get("of") == "elevator":
            key = (str(said.get("from")), str(said.get("vertical")))
        else:
            continue
        outline = tuple((x, y) for x, y in p.shape)
        middle_xy = (round(middle.x, 3), round(middle.y, 3))
        use, capacity = _use(said.get("for")), _count(said.get("capacity"))
        shafts[key] = _Shaft(middle_xy, outline, use, capacity)
    for p in scene.primitives:
        said = p.properties
        if isinstance(p, OpeningPrimitive):
            lift, bottom = said.get("elevator"), said.get("from")
            if isinstance(lift, str) and isinstance(bottom, str) and said.get("landing") == floor:
                spot = waiting_spot(p)
                shaft = shafts.get((bottom, lift))
                if shaft is None:
                    found.append(VerticalEnd(lift, bottom, "elevator", spot, car=p.center[:2]))
                    continue
                inset = walls.get((bottom, lift), 0.0) + CAR_GAP
                _, cabin = car_frame(shaft.outline, p.theta - math.pi / 2, inset)
                end = VerticalEnd(
                    lift, bottom, "elevator", spot, car=shaft.middle, use=shaft.use,
                    capacity=shaft.capacity, cabin=cabin, door=p.width,
                )  # fmt: skip
                found.append(end)
            continue
        if not isinstance(p, PolygonPrimitive):
            continue
        if p.kind in ("stairs", "ramp"):
            on, to, axis = _xy(said.get("step_on")), said.get("to"), said.get("axis")
            line = [_xy(q) for q in axis] if isinstance(axis, list) else []
            if on is None or not isinstance(to, str) or len(line) < 2 or None in line:
                continue  # it reaches no floor
            slope = said.get("slope")
            steep = isinstance(slope, int | float) and slope > SLOPE_MAX + 1e-9
            slopes = _slopes(said.get("flights" if p.kind == "stairs" else "runs"), said)
            found.append(
                VerticalEnd(
                    p.id,
                    floor,
                    "stairs" if p.kind == "stairs" else "ramp",
                    on,
                    to=to,
                    line=tuple(q for q in line if q is not None),
                    steep=p.kind == "ramp" and steep,
                    slopes=slopes,
                    width=_float(said.get("width")),
                    slope=_float(slope) if p.kind == "ramp" else None,
                )
            )
        elif p.kind == "void" and (of := said.get("of")) in ("stairs", "ramp"):
            off, vertical, bottom = (
                _xy(said.get("step_off")),
                said.get("vertical"),
                said.get("from"),
            )
            if off is not None and isinstance(vertical, str) and isinstance(bottom, str):
                found.append(
                    VerticalEnd(vertical, bottom, "stairs" if of == "stairs" else "ramp", off)
                )
    return tuple(found)


def _slopes(parts: object, said: Mapping[str, object]) -> tuple[Slope, ...]:
    """A stairs' flights (`start`, `end`, `base`, its `risers` of `riser`) or a ramp's runs
    (`start`, `end`, `base`, `top`), as the build says them."""
    if not isinstance(parts, list):
        return ()
    riser = said.get("riser")
    found: list[Slope] = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        start, end, base = _xy(part.get("start")), _xy(part.get("end")), part.get("base")
        top = part.get("top")
        if top is None and isinstance(riser, int | float) and isinstance(part.get("risers"), int):
            top = float(base if isinstance(base, int | float) else 0) + part["risers"] * riser
        if start is None or end is None or not isinstance(base, int | float):
            continue
        if not isinstance(top, int | float):
            continue
        found.append((start, end, float(base), float(top)))
    return tuple(found)


@dataclass(frozen=True, slots=True)
class _Shaft:
    """An elevator's shaft on a floor: its middle, its outline, who it is for, how many people
    its car carries."""

    middle: Vec2
    outline: tuple[Vec2, ...]
    use: ElevatorUse
    capacity: int | None = None


def _count(value: object) -> int | None:
    """A whole number above nought, as an elevator's `capacity` is."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _float(value: object) -> float | None:
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    return None


USES: Final[Mapping[object, ElevatorUse]] = {use: use for use in ELEVATOR_USES}


def _use(value: object) -> ElevatorUse:
    """Who an elevator is for, as the build says it (`both` when it does not)."""
    return USES.get(value, "both")


def _xy(value: object) -> Vec2 | None:
    if not isinstance(value, list | tuple) or len(value) != 2:
        return None
    x, y = value
    if not isinstance(x, int | float) or not isinstance(y, int | float):
        return None
    return float(x), float(y)


def _passage(
    opening: OpeningPrimitive, clearance: float, vehicle: Profile | None = None
) -> shapely.Polygon:
    """Where people cross an opening: its width, deep enough to reach either side's free
    floor past the obstacles' clearance. A vehicle's middle crosses it as far from its
    sides as half its width and its margin: what is left of the width, a cell and a half
    at least, so that a vehicle that just fits still goes through on the grid."""
    update: dict[str, float] = {"depth": opening.depth + 2 * clearance + CELL}
    if vehicle is not None:
        update["width"] = max(opening.width - 2 * vehicle.reach, 1.5 * CELL)
    return footprint(opening.model_copy(update=update))


def _eroded(walkable: npt.NDArray[np.bool_]) -> npt.NDArray[np.bool_]:
    """The walkable cells whose eight neighbours are walkable."""
    rows, cols = walkable.shape
    padded = np.zeros((rows + 2, cols + 2), dtype=bool)
    padded[1:-1, 1:-1] = walkable
    kept = walkable.copy()
    for dr, dc in itertools.product((-1, 0, 1), repeat=2):
        kept &= padded[1 + dr : rows + 1 + dr, 1 + dc : cols + 1 + dc]
    return kept


def _room_by(labels: npt.NDArray[np.int32], cell: tuple[int, int]) -> tuple[int, int] | None:
    """The cell itself if it has room around it (`labels` > 0), else the nearest of its
    neighbours that has: the straight step there stays on the walkable area."""
    rows, cols = labels.shape
    row, col = cell
    for dr, dc in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
        r, c = row + dr, col + dc
        if 0 <= r < rows and 0 <= c < cols and labels[r, c] > 0:
            return r, c
    return None


def _middle(cell: tuple[int, int]) -> Vec2:
    return (cell[1] + 0.5, cell[0] + 0.5)


@dataclass(frozen=True, slots=True)
class _Rect:
    """Walkable cells: rows `[r0, r1)`, columns `[c0, c1)`."""

    r0: int
    r1: int
    c0: int
    c1: int


@dataclass(frozen=True, slots=True)
class _Portal:
    """Where two rectangles meet: at row line `row`, from column line `c0` to `c1`."""

    row: int
    c0: int
    c1: int
    to: int
    """The rectangle on the other side."""

    def entry(self, point: Vec2, goal: Vec2, *, hedged: bool) -> Vec2:
        """Where a way from `point` to `goal` goes through it: where the straight line
        between them crosses it, or (`hedged`) halfway from there to its nearest point."""
        x = point[0]
        if goal[1] != point[1]:
            t = (self.row - point[1]) / (goal[1] - point[1])
            if 0 <= t <= 1:
                x = point[0] + (goal[0] - point[0]) * t
        if hedged:
            x = (x + point[0]) / 2
        return (min(max(x, float(self.c0)), float(self.c1)), float(self.row))


@dataclass(slots=True)
class _Mesh:
    """The walkable cells as rectangles, and where they meet (four neighbours: a way
    through never cuts a corner). Positions are in cells from the grid's corner."""

    rects: list[_Rect]
    portals: list[list[_Portal]]
    owner: npt.NDArray[np.int32]
    """Each cell's rectangle (-1 off the walkable area)."""

    @classmethod
    def of(cls, walkable: npt.NDArray[np.bool_]) -> "_Mesh":
        rows, cols = walkable.shape
        padded = np.zeros((rows, cols + 2), dtype=np.int8)
        padded[:, 1:-1] = walkable
        edges = np.diff(padded, axis=1)
        starts, ends = np.argwhere(edges == 1), np.argwhere(edges == -1)
        runs: list[list[tuple[int, int]]] = [[] for _ in range(rows)]
        for (row, c0), (_, c1) in zip(starts.tolist(), ends.tolist(), strict=True):
            runs[row].append((c0, c1))
        rects: list[_Rect] = []
        open_: dict[tuple[int, int], int] = {}
        for row in range(rows):
            still: dict[tuple[int, int], int] = {}
            for run in runs[row]:
                if run in open_:
                    still[run] = open_[run]  # the same run as the row before: taller
                else:
                    still[run] = len(rects)
                    rects.append(_Rect(row, row + 1, *run))
            for index in still.values():
                rect = rects[index]
                rects[index] = _Rect(rect.r0, row + 1, rect.c0, rect.c1)
            open_ = still
        owner = np.full((rows, cols), -1, dtype=np.int32)
        by_top: dict[int, list[int]] = {}
        for index, rect in enumerate(rects):
            owner[rect.r0 : rect.r1, rect.c0 : rect.c1] = index
            by_top.setdefault(rect.r0, []).append(index)
        portals: list[list[_Portal]] = [[] for _ in rects]
        for index, rect in enumerate(rects):
            for other in by_top.get(rect.r1, ()):  # right above it
                c0, c1 = max(rect.c0, rects[other].c0), min(rect.c1, rects[other].c1)
                if c0 < c1:
                    portals[index].append(_Portal(rect.r1, c0, c1, other))
                    portals[other].append(_Portal(rect.r1, c0, c1, index))
        return cls(rects, portals, owner)

    def islands(self) -> npt.NDArray[np.int32]:
        """Connected parts, numbered from the largest (ties: the first met, by row)."""
        part = [-1] * len(self.rects)
        sizes: list[int] = []
        for first in range(len(self.rects)):
            if part[first] >= 0:
                continue
            part[first], size, stack = len(sizes), 0, [first]
            while stack:
                index = stack.pop()
                rect = self.rects[index]
                size += (rect.r1 - rect.r0) * (rect.c1 - rect.c0)
                for portal in self.portals[index]:
                    if part[portal.to] < 0:
                        part[portal.to] = len(sizes)
                        stack.append(portal.to)
            sizes.append(size)
        ranked = sorted(range(len(sizes)), key=lambda i: -sizes[i])
        renumber = np.zeros(len(sizes), dtype=np.int32)
        for new, old in enumerate(ranked, start=1):
            renumber[old] = new
        numbers = np.concatenate([renumber[np.asarray(part, dtype=np.int64)], [0]])
        return numbers[self.owner].astype(np.int32)  # -1: the last, 0

    def route(self, start: int, goal: int, begin: Vec2, end: Vec2) -> list[Vec2] | None:
        """The way from `begin` in the rectangle `start` to `end` in `goal`: the openings
        to go through (two searches: entering each where the straight line to the goal
        crosses it, and hedging towards its nearest point), the shorter pulled taut."""
        best: list[Vec2] | None = None
        for hedged in (False, True):
            portals = self.search(start, goal, begin, end, hedged=hedged)
            if portals is None:
                return None
            way = _funnel(begin, portals, end)
            if best is None or _length(way) < _length(best):
                best = way
        return best

    def tree(self, start: int, begin: Vec2) -> dict[int, tuple[int, _Portal]]:
        """The quickest ways from `begin` in the rectangle `start` to every rectangle it
        can reach (Dijkstra's search), each rectangle reached at the nearest point of the
        opening into it: the rectangle each is reached from, and through which opening."""
        cost = {start: 0.0}
        came: dict[int, tuple[int, _Portal]] = {}
        frontier = [(0.0, start, begin)]
        while frontier:
            spent, index, at = heapq.heappop(frontier)
            if spent > cost[index]:
                continue
            for portal in self.portals[index]:
                there = (min(max(at[0], float(portal.c0)), float(portal.c1)), float(portal.row))
                total = spent + math.dist(at, there)
                if total < cost.get(portal.to, math.inf):
                    cost[portal.to] = total
                    came[portal.to] = (index, portal)
                    heapq.heappush(frontier, (total, portal.to, there))
        return came

    def search(
        self, start: int, goal: int, begin: Vec2, end: Vec2, *, hedged: bool = False
    ) -> list[tuple[Vec2, Vec2]] | None:
        """The openings to go through from the rectangle `start` (at `begin`) to `goal`
        (at `end`), as (left, right) ends facing the way: an A* search, each rectangle
        reached where the way enters it (`_Portal.entry`)."""
        if start == goal:
            return []
        cost = {start: 0.0}
        came: dict[int, tuple[int, _Portal]] = {}
        frontier = [(math.dist(begin, end), 0.0, start, begin)]
        while frontier:
            _, spent, index, at = heapq.heappop(frontier)
            if index == goal:
                crossed = []
                while index != start:
                    index, portal = came[index]
                    crossed.append((portal, self.rects[index].r1 == portal.row))
                return [_sides(portal, up) for portal, up in reversed(crossed)]
            if spent > cost[index]:
                continue
            for portal in self.portals[index]:
                there = portal.entry(at, end, hedged=hedged)
                total = spent + math.dist(at, there)
                if total < cost.get(portal.to, math.inf):
                    cost[portal.to] = total
                    came[portal.to] = (index, portal)
                    ahead = math.dist(there, end)
                    heapq.heappush(frontier, (total + ahead, total, portal.to, there))
        return None


def _sides(portal: _Portal, up: bool) -> tuple[Vec2, Vec2]:
    """An opening's (left, right) ends, walking up the rows (or down): the middles of its
    first and last cells, not their outer corners, so that a way turning there stays on
    the cells' centres, which are on the walkable area (a corner may be half a cell off it:
    beside a door's jamb, in the wall)."""
    low = (float(portal.c0) + 0.5, float(portal.row))
    high = (float(portal.c1) - 0.5, float(portal.row))
    return (low, high) if up else (high, low)


def _length(points: list[Vec2]) -> float:
    return sum(math.dist(p, q) for p, q in itertools.pairwise(points))


def _cross(a: Vec2, b: Vec2, c: Vec2) -> float:
    """Positive when `c` is to the left of the way from `a` to `b`."""
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _funnel(begin: Vec2, portals: list[tuple[Vec2, Vec2]], end: Vec2) -> list[Vec2]:
    """The shortest way from `begin` to `end` through the openings, in order: the corners
    it turns at (the simple stupid funnel algorithm)."""
    gates = [(begin, begin), *portals, (end, end)]
    path = [begin]
    apex = left = right = begin
    at_apex = at_left = at_right = 0
    i = 1
    while i < len(gates):
        new_left, new_right = gates[i]
        if _cross(apex, right, new_right) >= 0:  # the right side closes in
            if apex == right or _cross(apex, left, new_right) < 0:
                right, at_right = new_right, i
            else:  # past the left side: turn there
                path.append(left)
                apex, at_apex = left, at_left
                left = right = apex
                at_left = at_right = at_apex
                i = at_apex + 1
                continue
        if _cross(apex, left, new_left) <= 0:  # the left side closes in
            if apex == left or _cross(apex, right, new_left) > 0:
                left, at_left = new_left, i
            else:  # past the right side: turn there
                path.append(right)
                apex, at_apex = right, at_right
                left = right = apex
                at_left = at_right = at_apex
                i = at_apex + 1
                continue
        i += 1
    path.append(end)
    return path


def _dedupe(points: list[Vec2]) -> list[Vec2]:
    kept = [points[0]]
    for point in points[1:]:
        if math.dist(point, kept[-1]) > 1e-6:
            kept.append(point)
    return kept
