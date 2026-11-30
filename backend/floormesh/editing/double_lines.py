"""Walls from a drawing's double lines (ADR-0062), as the editor makes them
(`editor/double-lines.ts`): CAD draws a wall as its two faces.

The straight segments of the elements chosen pair up when they are parallel (within a
degree), `minimum` to `maximum` apart, and run alongside each other: the nearest pairs
first, each segment along the stretch no nearer one took (a face broken where another wall
meets it, the three lines of a cavity wall). A pair's stretch is a wall: its axis halfway
between the lines, as thick as they are apart. Each wall's ends then reach the axis of the
wall they meet within its half thickness, so that corners and T junctions meet; the walls
join (`join`), and a building is made of them as of any walls. Elements none of whose
segments found a pair are said. Checked with the editor's engine by shared cases
(`contracts/editing/double-lines.json`).
"""

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

from floormesh.editing.convert import Feature, Geometry
from floormesh.editing.geometry import Pt, fixed

DOUBLE_MINIMUM: Final = 0.05
DOUBLE_MAXIMUM: Final = 0.6
"""Metres: how far apart two lines may be to be a wall's faces."""

SIN_PARALLEL: Final = math.sin(math.radians(1))
MIN_RUN: Final = 0.2
"""Metres: the shortest stretch of wall a pair makes; shorter ones are frames and jambs."""

SLACK: Final = 0.05
"""Metres a wall's end may fall short of, or beyond, the axis it reaches."""

_EPS: Final = 1e-9
MAX_ID: Final = 128


@dataclass(frozen=True)
class _Segment:
    element: str
    ax: float
    ay: float
    ux: float
    uy: float
    length: float


@dataclass
class _Piece:
    elements: tuple[str, str]
    ax: float
    ay: float
    ux: float
    uy: float
    length: float
    thickness: float
    ends: list[Pt] = field(default_factory=list)


@dataclass(frozen=True)
class DoubleLines:
    walls: list[Feature]
    used: list[str]
    """The elements that made walls: hidden once converted."""

    unpaired: list[str]
    """The elements none of whose segments found a pair."""


def double_line_walls(
    elements: Sequence[tuple[str, Geometry]],
    *,
    minimum: float = DOUBLE_MINIMUM,
    maximum: float = DOUBLE_MAXIMUM,
    height: float = 3,
) -> DoubleLines:
    """The walls the elements' double lines make, `minimum` to `maximum` thick."""
    segments = _segments(elements)
    candidates: list[tuple[float, float, int, int]] = []
    longest = max((s.length for s in segments), default=0.0)
    margin = maximum + longest * SIN_PARALLEL + SLACK
    for i, j in _near(
        [(s.ax, s.ay, s.ax + s.ux * s.length, s.ay + s.uy * s.length) for s in segments], margin
    ):
        s, t = segments[i], segments[j]
        found = _alongside(s, t)
        if found is None:
            continue
        distance, low, high = found
        if minimum - _EPS <= distance <= maximum + _EPS and high - low >= MIN_RUN:
            candidates.append((distance, low - high, i, j))
    candidates.sort()
    covered: list[list[Pt]] = [[] for _ in segments]
    pieces: list[_Piece] = []
    for distance, _, i, j in candidates:
        s, t = segments[i], segments[j]
        found = _alongside(s, t)
        assert found is not None  # noqa: S101 - it was a candidate
        _, low, high = found
        # The stretch on `t`, along `s`: t's own measure is k0 + k1 x.
        k0 = (s.ax - t.ax) * t.ux + (s.ay - t.ay) * t.uy
        k1 = s.ux * t.ux + s.uy * t.uy
        free = _minus([(low, high)], covered[i])
        free = _minus(free, [((c0 - k0) / k1, (c1 - k0) / k1) for c0, c1 in covered[j]])
        for a, b in free:
            if b - a < MIN_RUN:
                continue
            covered[i].append((a, b))
            covered[j].append((k0 + k1 * a, k0 + k1 * b))
            nx, ny = -s.uy, s.ux
            # Halfway between the lines: s's line moved by half the distance towards t's.
            mx = (t.ax + t.ux * t.length / 2 - s.ax) * nx + (t.ay + t.uy * t.length / 2 - s.ay) * ny
            shift = mx / 2
            pieces.append(
                _Piece(
                    elements=(s.element, t.element),
                    ax=s.ax + s.ux * a + nx * shift,
                    ay=s.ay + s.uy * a + ny * shift,
                    ux=s.ux,
                    uy=s.uy,
                    length=b - a,
                    thickness=distance,
                )
            )
    # Each end reaches no further than the half thicknesses and the slack beyond the others.
    boxes = [(p.ax, p.ay, p.ax + p.ux * p.length, p.ay + p.uy * p.length) for p in pieces]
    reaching = _near(boxes, 2 * maximum + 2 * SLACK)
    around: list[list[int]] = [[] for _ in pieces]
    for i, j in reaching:
        around[i].append(j)
        around[j].append(i)
    for n, piece in enumerate(pieces):
        others = [pieces[k] for k in sorted(around[n])]
        piece.ends = [_reach(piece, 0, others), _reach(piece, 1, others)]
    return DoubleLines(
        walls=_walls(pieces, height),
        used=[e for e, _ in elements if any(e in p.elements for p in pieces)],
        unpaired=[
            e
            for e in dict.fromkeys(s.element for s in segments)
            if not any(e in p.elements for p in pieces)
        ],
    )


def _near(
    boxes: Sequence[tuple[float, float, float, float]], margin: float
) -> list[tuple[int, int]]:
    """The pairs of segments whose boxes, `margin` wider, may meet: those of a grid's cells in
    common, in order. Only these can pair up: every pair a full search finds is among them."""
    size = max(2 * margin, 1.0)
    cells: dict[tuple[int, int], list[int]] = {}
    for n, (x0, y0, x1, y1) in enumerate(boxes):
        for cx in range(
            math.floor((min(x0, x1) - margin) / size), math.floor((max(x0, x1) + margin) / size) + 1
        ):
            for cy in range(
                math.floor((min(y0, y1) - margin) / size),
                math.floor((max(y0, y1) + margin) / size) + 1,
            ):
                cells.setdefault((cx, cy), []).append(n)
    pairs: set[tuple[int, int]] = set()
    for members in cells.values():
        pairs.update(itertools.combinations(members, 2))
    return sorted(pairs)


def _segments(elements: Sequence[tuple[str, Geometry]]) -> list[_Segment]:
    """The elements' straight segments, each running towards +x (or +y, upright)."""
    result: list[_Segment] = []
    for element, geometry in elements:
        if geometry["type"] == "LineString":
            points = geometry["coordinates"]
        elif geometry["type"] == "Polygon":
            points = geometry["coordinates"][0]
        else:
            continue
        for p, q in itertools.pairwise(points):
            x0, y0, x1, y1 = float(p[0]), float(p[1]), float(q[0]), float(q[1])
            dx, dy = x1 - x0, y1 - y0
            if dx < 0 or (dx == 0 and dy < 0):
                x0, y0, dx, dy = x1, y1, -dx, -dy
            length = math.sqrt(dx * dx + dy * dy)
            if length >= MIN_RUN:
                result.append(_Segment(element, x0, y0, dx / length, dy / length, length))
    return result


def _alongside(s: _Segment, t: _Segment) -> tuple[float, float, float] | None:
    """How far apart parallel segments are, and the stretch of `s` (from its start) that
    `t` runs alongside; `None` when they are not parallel."""
    if abs(s.ux * t.uy - s.uy * t.ux) > SIN_PARALLEL:
        return None
    nx, ny = -s.uy, s.ux
    distance = abs(
        (t.ax + t.ux * t.length / 2 - s.ax) * nx + (t.ay + t.uy * t.length / 2 - s.ay) * ny
    )
    t0 = (t.ax - s.ax) * s.ux + (t.ay - s.ay) * s.uy
    t1 = (t.ax + t.ux * t.length - s.ax) * s.ux + (t.ay + t.uy * t.length - s.ay) * s.uy
    return distance, max(0.0, min(t0, t1)), min(s.length, max(t0, t1))


def _minus(intervals: list[Pt], cuts: list[Pt]) -> list[Pt]:
    """What of `intervals` the `cuts` leave."""
    for c0, c1 in cuts:
        lo, hi = min(c0, c1), max(c0, c1)
        left: list[Pt] = []
        for a, b in intervals:
            if hi <= a or lo >= b:
                left.append((a, b))
                continue
            if lo > a:
                left.append((a, lo))
            if hi < b:
                left.append((hi, b))
        intervals = left
    return intervals


def _reach(piece: _Piece, end: int, pieces: Sequence[_Piece]) -> Pt:
    """A wall's end (0 its start, 1 its end), moved onto the axis of the wall it meets ahead
    within their half thicknesses; where it is when it meets none."""
    sign = 1 if end else -1
    ex = piece.ax + piece.ux * piece.length * end
    ey = piece.ay + piece.uy * piece.length * end
    ox, oy = piece.ux * sign, piece.uy * sign
    best: tuple[float, Pt] | None = None
    for other in pieces:
        if other is piece:
            continue
        denom = ox * other.uy - oy * other.ux
        if abs(denom) < SIN_PARALLEL:
            continue
        wx, wy = other.ax - ex, other.ay - ey
        ahead = (wx * other.uy - wy * other.ux) / denom
        along = (wx * oy - wy * ox) / denom
        reach = other.thickness / 2 + piece.thickness / 2 + SLACK
        spare = piece.thickness / 2 + SLACK
        if ahead < -_EPS or ahead > reach or along < -spare or along > other.length + spare:
            continue
        if best is None or ahead < best[0]:
            best = (ahead, (ex + ox * ahead, ey + oy * ahead))
    return best[1] if best else (ex, ey)


def _walls(pieces: Sequence[_Piece], height: float) -> list[Feature]:
    counts: dict[tuple[str, str], int] = {}
    walls: list[Feature] = []
    for piece in pieces:
        n = counts[piece.elements] = counts.get(piece.elements, 0) + 1
        # After its two lines (`:` would be a cut wall's piece's): `A..B`, then `A..B..2`.
        wall_id = "..".join(piece.elements) + (f"..{n}" if n > 1 else "")
        if len(wall_id) > MAX_ID:
            wall_id = f"double-line-{len(walls) + 1}"
        properties = {
            "id": wall_id, "layer": "walls", "generator": "wall",
            "thickness": fixed(piece.thickness, 4), "height": height, "join": True,
        }  # fmt: skip
        geometry = {
            "type": "LineString",
            "coordinates": [[fixed(x, 4), fixed(y, 4)] for x, y in piece.ends],
        }
        walls.append({"id": wall_id, "geometry": geometry, "properties": properties})
    return walls
