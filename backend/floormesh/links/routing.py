"""Routes of cables (ADR-0021): from one end's anchor, through the waypoints, to the other.

A route is made of legs, from stop to stop (the ends and the waypoints). A leg
is straight, or routed automatically on the floor's `RoutingGraph`: in cable
trays first, then along the outlines of walls, racks and columns widened by a
clearance, crossing short gaps (doors, aisles) where it must, found with A*.
Cables "run on the walls": crossing open space costs more than following an
outline, and a tray less than both.

A cable that uses a tray climbs to it where it leaves the previous point and
comes down above the next stop; the parts inside the tray carry its id
(`LinkSegment.tray`), so that clients show only the short pieces to the tray,
unless the cable is selected.

A route is floor by floor: points on the same floor make segments (split where
a tray begins or ends), and a change of floor starts another one. Between two
stops on different floors, the cable rises (or drops) straight where it leaves
the first one, to the height of the next stop above the other floor: a waypoint
on each floor, one above the other, is a riser in a shaft. The riser is not a
segment: it goes from the last point of one segment to the first of the next,
and a floor the cable only leaves from has a segment of no length there.
Coordinates are rounded to the millimetre, so the same inputs always give the
same route. A cable whose end does not exist is `dangling`.
"""

import heapq
import itertools
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final, Literal

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import substring
from shapely.strtree import STRtree

from floormesh.core.geometry import Vec2, Vec3
from floormesh.core.links import LinkSegment, RoutePolicy, Waypoint
from floormesh.mapping.primitives import ExtrusionPrimitive, PolygonPrimitive
from floormesh.mapping.scene import FloorScene

type RouteProblem = Literal["dangling"]
type Prefer = Literal["trays", "walls", "any"]

PRECISION: Final = 3
"""Decimals kept: millimetres."""

STEP: Final = 1.5
"""Metres between the nodes put along an outline or a tray."""

MAX_CROSSING: Final = 15.0
"""The longest a cable crosses open space in one go (a door, an aisle, a hall), metres."""

TRAY_JOIN: Final = 1.0
"""Trays closer than this (metres) are joined: a cable goes from one to the other."""

CONNECT: Final = 12
"""Nodes an end or a waypoint is joined to, at most (the nearest it can see)."""

SIMPLIFY: Final = 0.01
"""Points closer than this to the line through their neighbours are dropped (1 cm)."""

ALONG: Final = 1.0
"""Cost per metre along an outline."""

CROSSING: Final[dict[str, float]] = {"walls": 1.6, "trays": 1.6, "any": 1.0}
"""Cost per metre across open space, by preference: walls first, or the shortest."""

IN_TRAY: Final[dict[str, float]] = {"trays": 0.8, "walls": 1.0, "any": 1.0}
"""Cost per metre in a tray, by preference."""

type EdgeKind = str
"""`along` an outline, `cross` open space, or the id of the tray it runs in."""


@dataclass(frozen=True, slots=True)
class Anchor:
    """Where a cable attaches to an entity: its position, or its container's."""

    x: float
    y: float
    z: float
    floor: str


@dataclass(frozen=True, slots=True)
class Route:
    segments: tuple[LinkSegment, ...]
    length: float
    """Metres along the segments in 3D, and up the risers between floors (when the
    floors' elevations are known)."""

    problem: RouteProblem | None = None


@dataclass(frozen=True, slots=True)
class Stop:
    floor: str
    at: Vec3
    leg: Literal["straight", "auto"] = "straight"
    """How the route reaches this stop from the previous one."""

    tray: str | None = None
    """The tray a straight leg to this stop runs in."""


@dataclass(frozen=True, slots=True)
class Hop:
    """A point of an automatic leg: where, the height of the tray it is on (if it is on
    one), and the tray the leg runs in to get there (`None` outside trays)."""

    x: float
    y: float
    z: float | None = None
    tray: str | None = None


@dataclass(frozen=True, slots=True)
class Tray:
    """A cable tray of a floor: its centre line, and the height cables run at in it."""

    id: str
    path: LineString
    z: float


type Router = Callable[[str, Vec2, Vec2], Sequence[Hop] | None]
"""The hops between two stops on a floor (both excluded), or `None` for a straight leg."""


def _point(x: float, y: float, z: float) -> Vec3:
    return (round(x, PRECISION), round(y, PRECISION), round(z, PRECISION))


def stops_of(a: Anchor, b: Anchor, policy: RoutePolicy) -> list[Stop]:
    """The ends and the waypoints, each with how the route reaches it."""
    mode = policy.mode
    stops = [Stop(a.floor, _point(a.x, a.y, a.z))]
    floor = a.floor
    for waypoint in policy.waypoints:
        floor = waypoint.floor or floor
        leg = mode if waypoint.leg == "inherit" else waypoint.leg
        stops.append(Stop(floor, _point(*waypoint.at), leg, waypoint.tray))
    stops.append(Stop(b.floor, _point(b.x, b.y, b.z), mode))
    return stops


def _leg(previous: Stop, stop: Stop, hops: Sequence[Hop]) -> list[tuple[Vec3, str | None]]:
    """The points of an automatic leg after `previous`, each with the tray it is reached
    in: up to a tray where the leg meets one, down again above `stop`. Out of trays, a
    leg keeps the height it has."""
    points: list[tuple[Vec3, str | None]] = []
    x, y, z = previous.at
    for hop in hops:
        height = hop.z if hop.z is not None else z
        if height != z:  # a riser where the cable is, to the tray's height
            points.append((_point(x, y, height), None))
            z = height
        x, y = hop.x, hop.y
        points.append((_point(x, y, z), hop.tray))
    if z != stop.at[2]:
        points.append((_point(stop.at[0], stop.at[1], z), None))  # above the stop, then down
    return points


def build_route(
    stops: Sequence[Stop],
    router: Router | None = None,
    elevations: Mapping[str, float] | None = None,
) -> Route:
    """The route through `stops`: automatic legs on one floor go through `router`.
    Between floors, a riser from one point to the next counts with the floors'
    `elevations`."""
    points: list[tuple[str, Vec3, str | None]] = []
    for index, stop in enumerate(stops):
        previous = stops[index - 1] if index else None
        if previous is not None and previous.floor != stop.floor:
            # The riser, where the cable leaves: on to the next floor at the stop's height.
            x, y, _ = previous.at
            previous = replace(previous, floor=stop.floor, at=_point(x, y, stop.at[2]), tray=None)
            points.append((stop.floor, previous.at, None))
        if (
            previous is not None
            and router is not None
            and stop.leg == "auto"
            and previous.floor == stop.floor
            and previous.at[:2] != stop.at[:2]
        ):
            hops = router(stop.floor, previous.at[:2], stop.at[:2]) or ()
            points += [(stop.floor, p, tray) for p, tray in _leg(previous, stop, hops)]
            points.append((stop.floor, stop.at, None))
        else:
            points.append((stop.floor, stop.at, stop.tray))

    # Runs of points on one floor, in one tray (or out of trays): the segments.
    runs: list[tuple[str, str | None, list[Vec3]]] = []
    for floor, point, tray in points:
        last = runs[-1] if runs else None
        if last is not None and last[0] == floor and last[2][-1] == point:
            continue  # a repeated point adds nothing
        if last is None or last[0] != floor:
            runs.append((floor, tray, [point]))
        elif len(last[2]) == 1:
            runs[-1] = (floor, tray, [*last[2], point])
        elif last[1] == tray:
            last[2].append(point)
        else:
            runs.append((floor, tray, [last[2][-1], point]))
    # A single point (both ends at one place, a floor only left from): no length.
    segments = tuple(
        LinkSegment(floor=floor, points=(*run, run[0]) if len(run) == 1 else tuple(run), tray=tray)
        for floor, tray, run in runs
    )
    length = sum(math.dist(p, q) for s in segments for p, q in itertools.pairwise(s.points))
    for here, there in itertools.pairwise(segments):
        if here.floor == there.floor:
            continue  # the next part in a tray, or out of it: the same point
        if elevations and here.floor in elevations and there.floor in elevations:
            (x1, y1, z1), (x2, y2, z2) = here.points[-1], there.points[0]
            start = (x1, y1, elevations[here.floor] + z1)
            end = (x2, y2, elevations[there.floor] + z2)
            length += math.dist(start, end)
    return Route(segments=segments, length=round(length, PRECISION), problem=None)


def straight_route(a: Anchor | None, b: Anchor | None, waypoints: Sequence[Waypoint] = ()) -> Route:
    """The route through the waypoints in straight lines."""
    if a is None or b is None:
        return Route(segments=(), length=0.0, problem="dangling")
    policy = RoutePolicy(mode="straight", waypoints=tuple(waypoints))
    return build_route(stops_of(a, b, policy))


class RoutingGraph:
    """Where cables can run on one floor: in its trays, along the obstacles' outlines
    widened by the clearance, and across short gaps between them; only on the floor."""

    def __init__(
        self,
        obstacles: Iterable[Polygon],
        clearance: float,
        *,
        floor: Polygon | None = None,
        trays: Iterable[Tray] = (),
        step: float = STEP,
        max_crossing: float = MAX_CROSSING,
    ) -> None:
        self.clearance = clearance
        blocked = shapely.union_all([p.buffer(clearance, join_style="mitre") for p in obstacles])
        self._inside = blocked.buffer(-1e-4) if not blocked.is_empty else blocked
        shapely.prepare(self._inside)
        self._floor = floor.buffer(0.05) if floor is not None else None
        if self._floor is not None:
            shapely.prepare(self._floor)

        nodes: list[Vec2] = []
        heights: list[float | None] = []
        tray_of: list[str | None] = []
        edges: dict[int, list[tuple[int, float, EdgeKind]]] = {}
        index: dict[tuple[float, float, str | None], int] = {}

        def node(x: float, y: float, tray: Tray | None = None) -> int:
            key = (
                round(float(x), PRECISION),
                round(float(y), PRECISION),
                tray.id if tray else None,
            )
            found = index.get(key)
            if found is None:
                found = index[key] = len(nodes)
                nodes.append((key[0], key[1]))
                heights.append(tray.z if tray else None)
                tray_of.append(tray.id if tray else None)
            return found

        polygons = list(getattr(blocked, "geoms", [blocked])) if not blocked.is_empty else []
        rings = [r for p in polygons for r in (p.exterior, *p.interiors)]
        for ring in rings:
            coords = shapely.get_coordinates(shapely.segmentize(ring, step))
            ids = [node(x, y) for x, y in coords]
            for i, j in itertools.pairwise(ids):
                if i != j and self._on_floor(LineString([nodes[i], nodes[j]])):
                    self._link(edges, nodes, i, j, "along")
        for tray in trays:
            coords = shapely.get_coordinates(shapely.segmentize(tray.path, step))
            ids = [node(x, y, tray) for x, y in coords]
            for i, j in itertools.pairwise(ids):
                if i != j:
                    self._link(edges, nodes, i, j, tray.id)

        usable = [
            i for i, p in enumerate(nodes) if tray_of[i] is not None or self._on_floor(Point(p))
        ]
        self.nodes = nodes
        self._heights = heights
        self._tray_of = tray_of
        self._usable = np.array(usable, dtype=int)
        points = shapely.points([nodes[i] for i in usable]) if usable else np.array([])
        self._tree = STRtree(points)

        # Crossings: doors, aisles, halls and the ways into trays; trays that meet join.
        if len(usable):
            left, right = self._tree.query(points, predicate="dwithin", distance=max_crossing)
            pairs = [(usable[a], usable[b]) for a, b in zip(left, right, strict=True) if a < b]
            crossings = []
            for i, j in pairs:
                a_tray, b_tray = tray_of[i], tray_of[j]
                if a_tray is not None and b_tray is not None:
                    if a_tray != b_tray and math.dist(nodes[i], nodes[j]) <= TRAY_JOIN:
                        self._link(edges, nodes, i, j, a_tray)
                else:
                    crossings.append((i, j))
            if crossings:
                lines = shapely.linestrings([[nodes[i], nodes[j]] for i, j in crossings])
                free = np.asarray(~shapely.intersects(self._inside, lines), dtype=bool)
                if self._floor is not None:
                    free &= shapely.covers(self._floor, lines)
                for (i, j), ok in zip(crossings, free, strict=True):
                    if ok and not self._has(edges, i, j):
                        self._link(edges, nodes, i, j, "cross")
        self._edges = edges

    # --- graph ---------------------------------------------------------------------------

    @staticmethod
    def _link(
        edges: dict[int, list[tuple[int, float, EdgeKind]]],
        nodes: list[Vec2],
        i: int,
        j: int,
        kind: EdgeKind,
    ) -> None:
        length = math.dist(nodes[i], nodes[j])
        edges.setdefault(i, []).append((j, length, kind))
        edges.setdefault(j, []).append((i, length, kind))

    @staticmethod
    def _has(edges: dict[int, list[tuple[int, float, EdgeKind]]], i: int, j: int) -> bool:
        return any(k == j for k, _, _ in edges.get(i, ()))

    def _on_floor(self, geometry: shapely.Geometry) -> bool:
        return self._floor is None or bool(self._floor.covers(geometry))

    def free(self, a: Vec2, b: Vec2, *, leaving: Sequence[Vec2] = ()) -> bool:
        """Whether a straight line from `a` to `b` stays out of the obstacles (except near
        the points it is `leaving`, which may be inside them) and on the floor."""
        segment = LineString([a, b])
        line: shapely.Geometry = segment
        for point in leaving:
            line = shapely.difference(line, Point(point).buffer(self.clearance * 2 + 0.05))
        blocked = not shapely.is_empty(line) and bool(self._inside.intersects(line))
        return not blocked and self._on_floor(segment)

    # --- routes --------------------------------------------------------------------------

    def route(
        self, a: Vec2, b: Vec2, *, prefer: Prefer = "walls", orthogonal: bool = False
    ) -> list[Vec2] | None:
        """The points between `a` and `b` (both excluded), or `None` when there is no way."""
        hops = self.plan(a, b, prefer=prefer, orthogonal=orthogonal)
        return None if hops is None else [(h.x, h.y) for h in hops]

    def plan(
        self, a: Vec2, b: Vec2, *, prefer: Prefer = "walls", orthogonal: bool = False
    ) -> list[Hop] | None:
        """The hops between `a` and `b` (both excluded), with the trays they run in."""
        if prefer == "any" and self.free(a, b, leaving=(a, b)):
            return []
        found = self._search(a, b, CROSSING.get(prefer, 1.6), IN_TRAY.get(prefer, 1.0))
        if found is None:
            return None
        if orthogonal:
            found = self._orthogonal(a, b, found)
        return self._simplified(a, b, found)

    def _simplified(self, a: Vec2, b: Vec2, hops: list[Hop]) -> list[Hop]:
        """Drop points in line with their neighbours (1 cm), keeping tray entries and exits."""
        full = [Hop(*a), *hops, Hop(*b)]
        out: list[Hop] = []
        previous = full[0]
        for i in range(1, len(full) - 1):
            hop, following = full[i], full[i + 1]
            same = hop.tray == following.tray and hop.z == following.z == previous.z
            line = LineString([(previous.x, previous.y), (following.x, following.y)])
            if same and line.length > 0 and line.distance(Point(hop.x, hop.y)) <= SIMPLIFY:
                continue
            out.append(Hop(round(hop.x, PRECISION), round(hop.y, PRECISION), hop.z, hop.tray))
            previous = hop
        return out

    def _entries(self, p: Vec2) -> list[tuple[int, float]]:
        """The nodes `p` can reach directly, nearest first, with their distance: the
        nearest on outlines, and the nearest of each tray in reach."""
        if not len(self._usable):
            return []
        near = self._tree.query(Point(p), predicate="dwithin", distance=MAX_CROSSING * 2)
        if len(near) < CONNECT:  # a wider look: the nearest nodes of all
            distances = [math.dist(p, self.nodes[i]) for i in self._usable]
            near = np.argsort(distances, kind="stable")[: CONNECT * 3]
        found = sorted(
            (math.dist(p, self.nodes[self._usable[k]]), int(self._usable[k])) for k in near
        )
        if not found:
            return []
        # One test for all the candidates, leaving out where `p` stands (it may be inside):
        # each line starts a little away from `p`, towards its node.
        origin = np.array(p, dtype=float)
        targets = np.array([self.nodes[i] for _, i in found], dtype=float)
        offsets = targets - origin
        lengths = np.maximum(np.linalg.norm(offsets, axis=1), 1e-9)
        away = np.minimum((self.clearance * 2 + 0.05) / lengths, 1.0)[:, None]
        clipped = shapely.linestrings(np.stack([origin + offsets * away, targets], axis=1))
        free = np.asarray(~shapely.intersects(self._inside, clipped), dtype=bool)
        if self._floor is not None:
            ends = np.broadcast_to(origin, targets.shape)
            lines = shapely.linestrings(np.stack([ends, targets], axis=1))
            free &= shapely.covers(self._floor, lines)
        entries = [(i, distance) for (distance, i), ok in zip(found, free, strict=True) if ok]
        outlines = [e for e in entries if self._tray_of[e[0]] is None][:CONNECT]
        trays: dict[str, tuple[int, float]] = {}
        for i, distance in entries:
            tray = self._tray_of[i]
            if tray is not None and tray not in trays:
                trays[tray] = (i, distance)
        return outlines + list(trays.values())

    def _search(self, a: Vec2, b: Vec2, crossing: float, in_tray: float) -> list[Hop] | None:
        """A* from `a` to `b` on the graph, each edge costed by its kind."""
        start, goal = -1, -2
        starts = self._entries(a)
        goals = dict(self._entries(b))
        if not starts or not goals:
            return None
        points: dict[int, Vec2] = {start: a, goal: b}

        def at(i: int) -> Vec2:
            return points[i] if i < 0 else self.nodes[i]

        def rate(kind: EdgeKind) -> float:
            return ALONG if kind == "along" else crossing if kind == "cross" else in_tray

        best = min(ALONG, crossing, in_tray)
        open_: list[tuple[float, float, int]] = []
        came: dict[int, tuple[int, EdgeKind]] = {}
        cost: dict[int, float] = {start: 0.0}
        for i, distance in starts:
            g = distance * crossing
            if g < cost.get(i, math.inf):
                cost[i], came[i] = g, (start, "cross")
                heapq.heappush(open_, (g + math.dist(self.nodes[i], b) * best, g, i))
        done: set[int] = set()
        while open_:
            _, g, i = heapq.heappop(open_)
            if i == goal:
                break
            if i in done:
                continue
            done.add(i)
            neighbours = [
                (j, length * rate(kind), kind) for j, length, kind in self._edges.get(i, ())
            ]
            if i in goals:
                neighbours.append((goal, goals[i] * crossing, "cross"))
            for j, step, kind in neighbours:
                total = g + step
                if total < cost.get(j, math.inf) - 1e-9:
                    cost[j], came[j] = total, (i, kind)
                    heuristic = 0.0 if j == goal else math.dist(at(j), b) * best
                    heapq.heappush(open_, (total + heuristic, total, j))
        if goal not in came:
            return None
        path: list[tuple[int, EdgeKind]] = []
        i = goal
        while i != start:
            previous, kind = came[i]
            path.append((i, kind))
            i = previous
        hops = []
        for i, kind in reversed(path[1:]):  # the goal is not a hop
            x, y = self.nodes[i]
            tray = kind if kind not in ("along", "cross") else None
            hops.append(Hop(x, y, self._heights[i], tray))
        return hops

    def _orthogonal(self, a: Vec2, b: Vec2, hops: list[Hop]) -> list[Hop]:
        """Turn diagonal legs out of trays into two at right angles, where the corner is free."""
        full = [Hop(*a), *hops, Hop(*b)]
        out: list[Hop] = []
        for p, q in itertools.pairwise(full):
            if q.tray is None and abs(p.x - q.x) > 1e-6 and abs(p.y - q.y) > 1e-6:
                for x, y in ((q.x, p.y), (p.x, q.y)):
                    corner = (x, y)
                    if self.free((p.x, p.y), corner, leaving=((p.x, p.y),)) and self.free(
                        corner, (q.x, q.y), leaving=((q.x, q.y),)
                    ):
                        out.append(Hop(x, y))
                        break
            out.append(q)
        return out[:-1]


type Obstacles = tuple[list[Polygon], Polygon | None, list[Tray]]
"""What cables are routed around on a floor, and what they may follow (`obstacles_of`)."""


def obstacles_of(scene: FloorScene) -> Obstacles:
    """What cables go around on a floor (every volume but trays, and the lintels over
    doorways: cables go through doors), the floor, and its trays."""
    solids = [
        Polygon(p.shape, p.holes)
        for p in scene.primitives
        if isinstance(p, ExtrusionPrimitive) and p.kind not in ("tray", "lintel")
    ]
    floors = [
        Polygon(p.shape, p.holes)
        for p in scene.primitives
        if isinstance(p, PolygonPrimitive) and p.kind == "floor"
    ]
    trays = []
    for p in scene.primitives:
        if not isinstance(p, ExtrusionPrimitive) or p.kind != "tray":
            continue
        path = p.properties.get("path")
        coords: list[Vec2] = []
        for c in path if isinstance(path, list) else []:
            if isinstance(c, list) and len(c) >= 2:
                x, y = c[0], c[1]
                if isinstance(x, int | float) and isinstance(y, int | float):
                    coords.append((float(x), float(y)))
        if len(coords) >= 2:
            trays.append(Tray(id=p.id, path=LineString(coords), z=p.base_z + p.height / 2))
    outline = shapely.union_all(floors) if floors else None
    return (
        [s for s in solids if s.is_valid and not s.is_empty],
        outline if isinstance(outline, Polygon) else None,
        trays,
    )


def along_walls(walls: Sequence[Polygon], start: Vec2, end: Vec2, clearance: float) -> list[Vec2]:
    """Waypoints on the faces of these walls, in this order, from `start` towards `end`
    ("follow these walls"): along each wall's outline, widened by the clearance, the
    shorter way from where the route reaches it to where it leaves for the next."""
    points: list[Vec2] = []
    current = Point(start)
    for index, wall in enumerate(walls):
        widened = wall.buffer(clearance, join_style="mitre")
        if not isinstance(widened, Polygon):
            continue
        ring = LineString(widened.exterior.coords)
        target = walls[index + 1].centroid if index + 1 < len(walls) else Point(end)
        total = ring.length
        a, b = ring.project(current), ring.project(target)
        forward, backward = (b - a) % total, (a - b) % total
        if forward <= backward:
            pieces = [(a, min(a + forward, total))] + (
                [(0.0, a + forward - total)] if a + forward > total else []
            )
            arc = [c for s, e in pieces for c in substring(ring, s, e).coords]
        else:
            pieces = [(b, min(b + backward, total))] + (
                [(0.0, b + backward - total)] if b + backward > total else []
            )
            arc = [c for s, e in pieces for c in substring(ring, s, e).coords][::-1]
        for x, y in arc:
            point = (round(x, PRECISION), round(y, PRECISION))
            if not points or points[-1] != point:
                points.append(point)
        current = Point(points[-1]) if points else current
    return points
