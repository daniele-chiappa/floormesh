"""Walls that meet (iteration 18, ADR-0062): the walls of a floor drawn with the Wall tool,
noded where they touch, each run between two nodes a polygon whose faces meet the faces of
the runs beside it, with no gap and no overlap.

A wall is its line, as drawn, and where it stands on it (`side`): its axis on the line, or
a face, the wall to the left or the right of the line's direction. A floor's walls are
resolved in three passes:

1. **Joins.** The lines are noded: where one ends on another (a T), where two cross (an X),
   where they share an end (an L). At each node the runs leaving it are taken by angle,
   and the faces of two runs side by side meet where their lines cross: the inner corner
   of an L, the mitre of its outer corner (bevelled past `MITRE_LIMIT` thicknesses), a
   step where a straight wall changes thickness. Two runs share the line between their
   corners; three or more share the node's middle in slices. Plain vector arithmetic: the editor's
   engine joins walls the same way while they are drawn (`contracts/editing/walls.json`).
2. **The taller owns the corner**, then the thicker. Where walls of different heights
   meet, what a lower run took of the node within a higher one's faces goes to the higher
   one: the taller wall turns the corner whole, the lower one stands against it. Between
   walls as high, the thicker does: a partition stops at the outer wall's face. A run is
   as high as its segment (`WallLine.tops`): a wall's taller segment turns its corners.
3. **No overlap left.** Walls meeting where no node is (a wall ending inside another one's
   thickness, two walls drawn on one another) are cut by those before them: the taller,
   then the thicker, then the first drawn.
"""

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final, Literal

import shapely
from shapely import STRtree
from shapely.geometry.base import BaseGeometry

type Pt = tuple[float, float]
type LineSide = Literal["axis", "left", "right"]

TOLERANCE: Final = 1e-4
"""Metres: an end this close to another wall's line meets it there."""

MITRE_LIMIT: Final = 4.0
"""An outer corner further from its node than this many thicknesses is bevelled."""

ARC_STEP: Final = math.pi / 36
"""Radians: an arc is drawn as chords spanning no more than this (5°)..."""

ARC_SAGITTA: Final = 0.01
"""...and no further than this from it (metres)."""

MAX_ARC_PIECES: Final = 128

_PARALLEL: Final = 1e-9
_SLIVER: Final = 1e-9
"""Square metres of overlap or of a piece below which there is none."""

_GRID: Final = 1e-6
_PER_METRE: Final = 1e6
"""Metres: polygons are on this grid, and so are what cutting them gives. Two runs' shared
edge is then the same edge, which GEOS's overlay would otherwise misread when its ends
differ in their last bits."""


@dataclass(frozen=True, slots=True)
class WallLine:
    """A wall to join: its line as drawn, and where it stands on it."""

    key: str
    points: tuple[Pt, ...]
    thickness: float
    side: LineSide = "axis"
    closed: bool = False
    top: float = 3.0
    """Its top above the floor (`base_z + height`): the taller owns a corner."""

    tops: tuple[float, ...] | None = None
    """Each segment's top, one a segment of `points` (the closing one too), when a wall's
    segments differ (`heights`, iteration 19); `None`: `top` all along."""

    @property
    def offsets(self) -> tuple[float, float]:
        """How far its left and its right faces stand from its line."""
        if self.side == "left":
            return self.thickness, 0.0
        if self.side == "right":
            return 0.0, self.thickness
        return self.thickness / 2, self.thickness / 2


@dataclass(slots=True)
class Run:
    """A wall's run between two nodes, and its polygon."""

    wall: str
    index: int
    """Its place along its wall's line, from 0."""

    start: Pt
    end: Pt
    top: float = 3.0
    """Its segment's top above the floor: the taller owns a corner."""

    ring: list[Pt] = field(default_factory=list)
    """Its outline, counter-clockwise, after the joins and the owners (passes 1 and 2)."""

    polygon: shapely.Polygon | shapely.MultiPolygon = field(default_factory=shapely.Polygon)
    """One polygon, or the pieces left of it beside a wall drawn on it (pass 3)."""

    @property
    def parts(self) -> list[shapely.Polygon]:
        if isinstance(self.polygon, shapely.Polygon):
            return [self.polygon]  # the run whole: most of them
        return [p for p in shapely.get_parts(self.polygon) if isinstance(p, shapely.Polygon)]


def arc_points(a: Pt, b: Pt, bulge: float) -> list[Pt]:
    """The points between `a` and `b` on the arc their `bulge` makes, as chords: a DXF
    polyline's bulge, the tangent of a quarter of the arc's angle, counter-clockwise when
    positive. The editor's engine draws the same points (`contracts/editing/arcs.json`)."""
    chord = math.dist(a, b)
    if bulge == 0 or chord == 0:
        return []
    theta = 4 * math.atan(bulge)
    radius = chord / (2 * abs(math.sin(theta / 2)))
    sweep = abs(theta)
    pieces = math.ceil(sweep / ARC_STEP)
    if radius > ARC_SAGITTA:
        pieces = max(pieces, math.ceil(sweep / (2 * math.acos(1 - ARC_SAGITTA / radius))))
    pieces = min(MAX_ARC_PIECES, max(1, pieces))
    # The centre, from the chord's middle along its left normal (right for a long arc).
    offset = chord / (2 * math.tan(theta / 2))
    cx = (a[0] + b[0]) / 2 - (b[1] - a[1]) / chord * offset
    cy = (a[1] + b[1]) / 2 + (b[0] - a[0]) / chord * offset
    start = math.atan2(a[1] - cy, a[0] - cx)
    return [
        (
            cx + radius * math.cos(start + theta * k / pieces),
            cy + radius * math.sin(start + theta * k / pieces),
        )
        for k in range(1, pieces)
    ]


def curved(points: Sequence[Pt], bulges: Sequence[float] | None, closed: bool) -> list[Pt]:
    """A line's points with its arcs (`bulges`, one a segment) drawn as chords."""
    if not bulges or not any(bulges):
        return list(points)
    result: list[Pt] = []
    n = len(points)
    for i in range(n if closed else n - 1):
        a, b = points[i], points[(i + 1) % n]
        result.append(a)
        result.extend(arc_points(a, b, bulges[i]) if i < len(bulges) else [])
    if not closed:
        result.append(points[-1])
    return result


def curved_values[T](
    values: Sequence[T], points: Sequence[Pt], bulges: Sequence[float] | None, closed: bool
) -> list[T]:
    """A value a segment of a line (its `heights`) for each chord `curved` draws."""
    if not bulges or not any(bulges):
        return list(values)
    result: list[T] = []
    n = len(points)
    for i in range(n if closed else n - 1):
        bulge = bulges[i] if i < len(bulges) else 0.0
        result.extend([values[i]] * (len(arc_points(points[i], points[(i + 1) % n], bulge)) + 1))
    return result


def resolve(lines: Sequence[WallLine], overlaps: bool = True) -> dict[str, list[Run]]:
    """Each wall's runs, in order along its line, joined to the others'. Without `overlaps`,
    what walls drawn on one another still overlap is left as it is (pass 3 skipped): enough
    for the space they take, united (a building's rooms)."""
    runs, records = _network(lines)
    rank = {line.key: (-line.thickness, i) for i, line in enumerate(lines)}
    walls = {line.key: line for line in lines}
    corners = _Corners(records)
    for i, run in enumerate(runs):
        run.ring = _ring(i, run, corners, walls)
    _taller_owns(runs, records)
    for run in runs:
        run.polygon = shapely.Polygon(run.ring)
    if overlaps:
        _cut_overlaps(runs, rank)
    result: dict[str, list[Run]] = {line.key: [] for line in lines}
    for run in runs:
        if run.polygon.area > _SLIVER:
            result[run.wall].append(run)
    return result


# --- 1. Joins ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _End:
    """A run leaving a node: its direction from it and its faces seen walking that way."""

    run: int
    at_start: bool
    direction: Pt
    left: float
    right: float
    length: float
    thickness: float


type _Nodes = dict[Pt, list[_End]]


def _network(lines: Sequence[WallLine]) -> tuple[list[Run], _Nodes]:
    """The lines noded where they touch: their runs, and each node's runs by angle."""
    segments: list[tuple[int, Pt, Pt, float]] = []
    for index, line in enumerate(lines):
        kept = _distinct(line.points, line.closed)
        points = [point for _, point in kept]
        following = [*points[1:], points[0]] if line.closed and len(points) > 2 else points[1:]
        segments.extend(
            (index, a, b, _top(line, kept[k][0]))
            for k, (a, b) in enumerate(zip(points, following, strict=False))
        )
    cuts: list[list[float]] = [[0.0, 1.0] for _ in segments]
    snapped = _Snap()
    boxes = STRtree([shapely.LineString([a, b]).buffer(TOLERANCE) for _, a, b, _ in segments])
    for i, (_, a, b, _) in enumerate(segments):
        for j in boxes.query(shapely.LineString([a, b])):
            if j <= i:
                continue
            _, c, d, _ = segments[j]
            for t, u in _meetings(a, b, c, d):
                cuts[i].append(t)
                cuts[j].append(u)
    runs: list[Run] = []
    nodes: _Nodes = {}
    counts: dict[int, int] = {}
    for (index, a, b, top), ts in zip(segments, cuts, strict=True):
        line = lines[index]
        left, right = line.offsets
        along = sorted(set(ts))
        points = [snapped(_at(a, b, t)) for t in along]
        for start, end in itertools.pairwise(points):
            length = math.dist(start, end)
            if length <= TOLERANCE:
                continue
            direction = ((end[0] - start[0]) / length, (end[1] - start[1]) / length)
            run = len(runs)
            runs.append(Run(line.key, counts.get(index, 0), start, end, top))
            counts[index] = counts.get(index, 0) + 1
            back = (-direction[0], -direction[1])
            nodes.setdefault(start, []).append(
                _End(run, True, direction, left, right, length, line.thickness)
            )
            nodes.setdefault(end, []).append(
                _End(run, False, back, right, left, length, line.thickness)
            )
    for ends in nodes.values():
        ends.sort(key=lambda e: math.atan2(e.direction[1], e.direction[0]))
    return runs, nodes


def _distinct(points: Sequence[Pt], closed: bool) -> list[tuple[int, Pt]]:
    """The points of a line apart from the one before, each with its place in the line."""
    kept: list[tuple[int, Pt]] = []
    for i, point in enumerate(points):
        if not kept or math.dist(kept[-1][1], point) > TOLERANCE:
            kept.append((i, (float(point[0]), float(point[1]))))
    if closed and len(kept) > 2 and math.dist(kept[0][1], kept[-1][1]) <= TOLERANCE:
        kept.pop()
    return kept


def _top(line: WallLine, start: int) -> float:
    """The top of a line's segment drawn from its point `start` on: past the points drawn on
    that one, the first segment that goes somewhere."""
    if not line.tops:
        return line.top
    n = len(line.points)
    for k in range(start, n if line.closed else n - 1):
        if math.dist(line.points[k], line.points[(k + 1) % n]) > TOLERANCE:
            return line.tops[k] if k < len(line.tops) else line.top
    return line.top


def _meetings(a: Pt, b: Pt, c: Pt, d: Pt) -> list[tuple[float, float]]:
    """Where segments `ab` and `cd` meet, as parameters along each: where they cross, where
    one ends on the other, the ends of a stretch they share."""
    r = (b[0] - a[0], b[1] - a[1])
    s = (d[0] - c[0], d[1] - c[1])
    lr, ls = math.hypot(*r), math.hypot(*s)
    if lr == 0 or ls == 0:
        return []
    denominator = _cross(r, s)
    w = (c[0] - a[0], c[1] - a[1])
    if abs(denominator) > _PARALLEL * lr * ls:
        t = _cross(w, s) / denominator
        u = _cross(w, r) / denominator
        if (
            -TOLERANCE / lr <= t <= 1 + TOLERANCE / lr
            and -TOLERANCE / ls <= u <= 1 + TOLERANCE / ls
        ):
            return [(min(1.0, max(0.0, t)), min(1.0, max(0.0, u)))]
        return []
    if abs(_cross(w, r)) / lr > TOLERANCE:
        return []  # parallel, apart
    found = []
    for p, on_ab in ((c, True), (d, True), (a, False), (b, False)):
        if on_ab:
            t = _dot((p[0] - a[0], p[1] - a[1]), r) / (lr * lr)
            if -TOLERANCE / lr <= t <= 1 + TOLERANCE / lr:
                found.append((min(1.0, max(0.0, t)), 0.0 if p == c else 1.0))
        else:
            u = _dot((p[0] - c[0], p[1] - c[1]), s) / (ls * ls)
            if -TOLERANCE / ls <= u <= 1 + TOLERANCE / ls:
                found.append((0.0 if p == a else 1.0, min(1.0, max(0.0, u))))
    return found


class _Snap:
    """Points within `TOLERANCE` of one already seen become it, so that runs meet at a node
    whatever rounding their lines' crossing had."""

    def __init__(self) -> None:
        self._cells: dict[tuple[int, int], list[Pt]] = {}

    def __call__(self, point: Pt) -> Pt:
        cx, cy = math.floor(point[0] / TOLERANCE), math.floor(point[1] / TOLERANCE)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for seen in self._cells.get((cx + dx, cy + dy), ()):
                    if math.dist(seen, point) <= TOLERANCE:
                        return seen
        self._cells.setdefault((cx, cy), []).append(point)
        return point


class _Corners:
    """Each node's corners, worked out once for all the runs that meet there: corner `i`
    is where the faces of ends `i - 1` and `i` meet (`_corner`)."""

    def __init__(self, nodes: _Nodes) -> None:
        self.nodes = nodes
        self._of: dict[Pt, list[list[Pt] | None]] = {}

    def at(self, node: Pt) -> list[list[Pt] | None]:
        corners = self._of.get(node)
        if corners is None:
            ends = self.nodes[node]
            corners = [_corner(node, ends[i - 1], ends[i]) for i in range(len(ends))]
            self._of[node] = corners
        return corners


def _ring(index: int, run: Run, corners: _Corners, walls: dict[str, WallLine]) -> list[Pt]:
    """The run between the ends its two nodes give it; its plain body when those do not
    make one."""
    start = _end_points(index, corners, run.start, at_start=True)
    end = _end_points(index, corners, run.end, at_start=False)
    if start is not None and end is not None:
        ring = _on_grid([*start, *end])
        if _simple(ring):
            return ring
    return _body(run, walls[run.wall])


def _body(run: Run, line: WallLine) -> list[Pt]:
    """The run alone, square at both ends."""
    left, right = line.offsets
    dx, dy = run.end[0] - run.start[0], run.end[1] - run.start[1]
    length = math.hypot(dx, dy)
    nx, ny = -dy / length, dx / length
    corners = [
        (run.start[0] - nx * right, run.start[1] - ny * right),
        (run.start[0] + nx * left, run.start[1] + ny * left),
        (run.end[0] + nx * left, run.end[1] + ny * left),
        (run.end[0] - nx * right, run.end[1] - ny * right),
    ]
    return _on_grid(corners)


def _end_points(run: int, corners: _Corners, node: Pt, *, at_start: bool) -> list[Pt] | None:
    """Where run `run` ends at `node`, from its right face to its left one, seen leaving
    the node; `None` when its neighbours' faces do not meet it there."""
    ends = corners.nodes[node]
    k = next(i for i, e in enumerate(ends) if e.run == run and e.at_start == at_start)
    own = ends[k]
    if len(ends) == 1:
        normal = _left_normal(own.direction)
        return [_shift(node, normal, -own.right), _shift(node, normal, own.left)]
    around = corners.at(node)
    right = around[k]
    left = around[(k + 1) % len(ends)]
    if right is None or left is None:
        return None
    points = [right[-1], _split(right)]
    if len(ends) > 2:
        # The node's middle, shared in slices: the node lies between each run's faces, so
        # that every slice stays within its run's.
        if any(corner is None for corner in around):
            return None
        points.append(node)
    points += [_split(left), left[0]]
    return _deduped(points)


def _corner(node: Pt, first: _End, second: _End) -> list[Pt] | None:
    """Where the left face of `first` meets the right face of `second`, the next run
    counter-clockwise: one point, or two (a bevel, a step) from `first`'s face to
    `second`'s; `None` for faces that meet nowhere sensible (runs over one another, an
    angle so sharp that they would meet past a run's end)."""
    a, b = first.direction, second.direction
    na, nb = _left_normal(a), _left_normal(b)
    on_first = _shift(node, na, first.left)
    on_second = _shift(node, nb, -second.right)
    sine, cosine = _cross(a, b), _dot(a, b)
    if abs(sine) <= _PARALLEL:
        if cosine > 0:
            return None  # two runs leaving the node the same way: drawn on one another
        return [on_first] if math.dist(on_first, on_second) <= TOLERANCE else [on_first, on_second]
    w = (on_second[0] - on_first[0], on_second[1] - on_first[1])
    s = _cross(w, b) / sine
    u = _cross(w, a) / sine
    point = (on_first[0] + a[0] * s, on_first[1] + a[1] * s)
    if sine > 0:  # the faces close in: an inner corner, ahead on both runs
        if not (-TOLERANCE <= s <= first.length + TOLERANCE):
            return None
        if not (-TOLERANCE <= u <= second.length + TOLERANCE):
            return None
        return [point]
    # The faces open out: a mitre behind the node on both runs, bevelled when too far, or
    # when it would fall ahead on one (a face on the line meeting nothing on that side).
    if s > TOLERANCE or u > TOLERANCE:
        return [on_first, on_second]
    if math.dist(point, node) > MITRE_LIMIT * max(first.thickness, second.thickness):
        return [on_first, on_second]  # bevelled
    return [point]


def _split(corner: list[Pt]) -> Pt:
    """Where two runs' ends part on a corner: the point, or the middle of a bevel."""
    if len(corner) == 1:
        return corner[0]
    (x1, y1), (x2, y2) = corner[0], corner[-1]
    return ((x1 + x2) / 2, (y1 + y2) / 2)


# --- 2. The taller owns the corner ------------------------------------------------------


def _taller_owns(runs: list[Run], nodes: _Nodes) -> None:
    for node, ends in nodes.items():
        weight = {end.run: (runs[end.run].top, end.thickness) for end in ends}
        if len(set(weight.values())) < 2:
            continue
        corners = [_corner(node, ends[i - 1], ends[i]) or [] for i in range(len(ends))]
        far = max((math.dist(node, p) for corner in corners for p in corner), default=0.0)
        reach = far * (1 + 1e-6) + TOLERANCE
        for higher in sorted(ends, key=lambda e: weight[e.run], reverse=True):
            for lower in ends:
                if weight[lower.run] >= weight[higher.run]:
                    continue
                if abs(_cross(higher.direction, lower.direction)) <= _PARALLEL:
                    continue  # a wall going on lower beyond a step: its own
                _hand_over(node, higher, lower, reach, runs)


def _hand_over(node: Pt, higher: _End, lower: _End, reach: float, runs: list[Run]) -> None:
    """What `lower`'s run has within `higher`'s faces about the node, to `higher`'s run: when
    it lies against it, and what the lower run keeps is what lies beyond the higher one's
    face. Otherwise each keeps its own."""
    giving, taking = runs[lower.run], runs[higher.run]
    d, n = higher.direction, _left_normal(higher.direction)
    band = [
        (_shift(node, n, -higher.right), n),
        (_shift(node, n, higher.left), (-n[0], -n[1])),
        (_shift(node, d, reach), (-d[0], -d[1])),
        (_shift(node, d, -reach), d),
    ]
    piece = _on_grid(_clip(giving.ring, band))
    if _area(piece) <= _SLIVER:
        return
    if _cross(d, lower.direction) > 0:  # the lower run on the higher one's left
        beyond = (_shift(node, n, higher.left), n)
    else:
        beyond = (_shift(node, n, -higher.right), (-n[0], -n[1]))
    kept = _on_grid(_clip(giving.ring, [beyond]))
    if abs(_area(kept) + _area(piece) - _area(giving.ring)) > _SLIVER or not _simple(kept):
        return  # what the band takes is not all on the node's side of the face
    grown = _spliced(taking.ring, piece)
    if grown is None or not _simple(grown):
        return
    taking.ring, giving.ring = grown, kept


def _clip(ring: list[Pt], planes: list[tuple[Pt, Pt]]) -> list[Pt]:
    """`ring` within half-planes, each a point on its edge and the normal into it
    (Sutherland-Hodgman)."""
    for origin, normal in planes:
        if not ring:
            break

        def inside(p: Pt, o: Pt = origin, m: Pt = normal) -> float:
            return (p[0] - o[0]) * m[0] + (p[1] - o[1]) * m[1]

        clipped: list[Pt] = []
        for i, current in enumerate(ring):
            previous = ring[i - 1]
            now, before = inside(current), inside(previous)
            if now >= 0:
                if before < 0:
                    clipped.append(_between(previous, current, before, now))
                clipped.append(current)
            elif before >= 0:
                clipped.append(_between(previous, current, before, now))
        ring = clipped
    return ring


def _between(a: Pt, b: Pt, at_a: float, at_b: float) -> Pt:
    """Where segment `ab` crosses the line its ends are `at_a` and `at_b` from."""
    t = at_a / (at_a - at_b)
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def _spliced(ring: list[Pt], piece: list[Pt]) -> list[Pt] | None:
    """Two counter-clockwise rings sharing a chain of edges, made one along it; `None` when
    they share no edge."""
    edges = {(piece[j], piece[(j + 1) % len(piece)]): j for j in range(len(piece))}
    n, m = len(ring), len(piece)
    start = next(
        (i for i in range(n) if (ring[(i + 1) % n], ring[i]) in edges), None
    )  # ring's edge i, run backwards by the piece
    if start is None:
        return None
    # Grow the shared chain both ways: ring[s..e] forwards is the piece's backwards.
    s, e = start, (start + 1) % n
    for _ in range(n):
        if (ring[s], ring[(s - 1) % n]) in edges and (s - 1) % n != e:
            s = (s - 1) % n
        else:
            break
    for _ in range(n):
        if (ring[(e + 1) % n], ring[e]) in edges and (e + 1) % n != s:
            e = (e + 1) % n
        else:
            break
    outside = [ring[(e + k) % n] for k in range((s - e) % n + 1)]  # e round to s
    at_s = piece.index(ring[s])
    at_e = piece.index(ring[e])
    beside = [piece[(at_s + k) % m] for k in range(1, (at_e - at_s) % m)]  # after s, before e
    return _on_grid(outside + beside)


# --- 3. No overlap left -----------------------------------------------------------------


def _cut_overlaps(runs: list[Run], rank: dict[str, tuple[float, int]]) -> None:
    order = sorted(
        range(len(runs)), key=lambda i: (-runs[i].top, *rank[runs[i].wall], runs[i].index)
    )
    tree = STRtree([run.polygon for run in runs])
    placed: set[int] = set()
    for i in order:
        run = runs[i]
        before = [j for j in tree.query(run.polygon) if j in placed and j != i]
        for j in before:
            other = runs[j].polygon
            if run.polygon.intersection(other, grid_size=_GRID).area > _SLIVER:
                run.polygon = _kept(run.polygon.difference(other, grid_size=_GRID))
        placed.add(i)


# --- Helpers ----------------------------------------------------------------------------


def _on_grid(points: Sequence[Pt]) -> list[Pt]:
    """A ring's points on the grid, counter-clockwise, without points repeated."""
    gridded: list[Pt] = []
    for x, y in points:
        point = (_to_grid(x), _to_grid(y))
        if not gridded or point != gridded[-1]:
            gridded.append(point)
    while len(gridded) > 1 and gridded[0] == gridded[-1]:
        gridded.pop()
    gridded = _unspiked(gridded)
    return gridded[::-1] if _area(gridded) < 0 else gridded


def _unspiked(ring: list[Pt]) -> list[Pt]:
    """`ring` without the points where it turns right back on itself, within `TOLERANCE`, nor
    points repeated: a run drawn by its face, its face through a node where its neighbour's
    face meets it behind the node, goes out along that face and back."""
    i = 0
    while len(ring) > 2 and i < len(ring):
        before, point, after = ring[i - 1], ring[i], ring[(i + 1) % len(ring)]
        u = (before[0] - point[0], before[1] - point[1])
        v = (after[0] - point[0], after[1] - point[1])
        longer = max(_dot(u, u), _dot(v, v))
        off = _cross(u, v)
        if point == after or (_dot(u, v) > 0 and off * off <= TOLERANCE * TOLERANCE * longer):
            del ring[i]
            i = 0
        else:
            i += 1
    return ring


def _to_grid(value: float) -> float:
    """The grid's nearest value, as `Math.floor(v * 1e6 + 0.5) / 1e6` gives it in the
    editor's engine: the same operations, the same float."""
    return math.floor(value * _PER_METRE + 0.5) / _PER_METRE + 0.0


def _area(ring: Sequence[Pt]) -> float:
    """Signed: positive counter-clockwise."""
    return (
        sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, [*ring[1:], *ring[:1]], strict=True))
        / 2
    )


def _simple(ring: Sequence[Pt]) -> bool:
    """A ring with an area, whose edges meet only their neighbours, at their ends."""
    n = len(ring)
    if n < 3 or abs(_area(ring)) <= _SLIVER:
        return False
    if _convex(ring):
        return True  # most runs' rings: no pair of edges to try
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue  # neighbours share an end
            c, d = ring[j], ring[(j + 1) % n]
            if _touch(a, b, c, d):
                return False
    return True


def _convex(ring: Sequence[Pt]) -> bool:
    """Whether every turn of the ring is a left one, strictly, and the ring goes round once:
    a convex ring, simple. (A star turns left at each point too, but goes round twice.)"""
    turned = 0.0
    n = len(ring)
    for i in range(n):
        a, b, c = ring[i - 1], ring[i], ring[(i + 1) % n]
        u = (b[0] - a[0], b[1] - a[1])
        v = (c[0] - b[0], c[1] - b[1])
        sine = _cross(u, v)
        if sine <= 0:
            return False
        turned += math.atan2(sine, _dot(u, v))
    return abs(turned - 2 * math.pi) < 1e-6


def _touch(a: Pt, b: Pt, c: Pt, d: Pt) -> bool:
    """Whether segments `ab` and `cd` have a point in common."""
    d1, d2 = _side(c, d, a), _side(c, d, b)
    d3, d4 = _side(a, b, c), _side(a, b, d)
    if ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and (
        (d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)
    ):
        return True
    return any(
        side == 0 and _within(p, q, r)
        for side, p, q, r in ((d1, c, d, a), (d2, c, d, b), (d3, a, b, c), (d4, a, b, d))
    )


def _side(a: Pt, b: Pt, p: Pt) -> float:
    return _cross((b[0] - a[0], b[1] - a[1]), (p[0] - a[0], p[1] - a[1]))


def _within(a: Pt, b: Pt, p: Pt) -> bool:
    return min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


def _kept(geometry: BaseGeometry) -> shapely.Polygon | shapely.MultiPolygon:
    """What is left of a run, slivers of the overlap cut away aside: one polygon, or the
    pieces either side of a wall drawn on it."""
    pieces = [
        shapely.orient_polygons(g)
        for g in shapely.get_parts(geometry)
        if isinstance(g, shapely.Polygon) and g.area > _SLIVER
    ]
    if len(pieces) == 1:
        return pieces[0]
    return shapely.MultiPolygon(pieces) if pieces else shapely.Polygon()


def _deduped(points: list[Pt]) -> list[Pt]:
    kept: list[Pt] = []
    for point in points:
        if not kept or math.dist(kept[-1], point) > 1e-12:
            kept.append(point)
    return kept


def _at(a: Pt, b: Pt, t: float) -> Pt:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def _shift(point: Pt, direction: Pt, distance: float) -> Pt:
    return (point[0] + direction[0] * distance, point[1] + direction[1] * distance)


def _left_normal(direction: Pt) -> Pt:
    return (-direction[1], direction[0])


def _cross(a: Pt, b: Pt) -> float:
    return a[0] * b[1] - a[1] * b[0]


def _dot(a: Pt, b: Pt) -> float:
    return a[0] * b[0] + a[1] * b[1]
