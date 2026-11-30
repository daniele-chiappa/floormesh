"""Plane geometry as the editor's engine does it (`core/editor/geometry.ts`), number for
number: rings open or closed, signed areas, paths moved sideways with mitred corners, the
smallest rectangle around a ring."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

type Pt = tuple[float, float]


def js_round(value: float) -> float:
    """JavaScript's `Math.round`: halves go up, towards +∞ (Python's go to the even)."""
    whole = math.floor(value)
    return whole + 1 if value - whole >= 0.5 else whole


def fixed(value: float, places: int) -> float:
    """`Math.round(value * 10 ** places) / 10 ** places`, as the engine rounds coordinates;
    never `-0`."""
    scale = float(10**places)
    return js_round(value * scale) / scale + 0.0


def open_ring(ring: Sequence[Pt]) -> list[Pt]:
    """The ring without its last point when that repeats the first."""
    if len(ring) > 1 and ring[0][0] == ring[-1][0] and ring[0][1] == ring[-1][1]:
        return list(ring[:-1])
    return list(ring)


def signed_area(ring: Sequence[Pt]) -> float:
    """Shoelace area: positive for counter-clockwise rings."""
    points = open_ring(ring)
    total = 0.0
    for i, (x1, y1) in enumerate(points):
        x2, y2 = points[(i + 1) % len(points)]
        total += x1 * y2 - x2 * y1
    return total / 2


def offset_path(
    points: Sequence[Pt], distance: float, closed: bool = False, limit: float = 4
) -> list[Pt]:
    """The path moved `distance` metres to its left (negative: its right), each corner on
    the bisector where both edges' parallels meet, no further than `limit` times the
    distance; a closed path comes back closed."""
    source = open_ring(points) if closed else list(points)
    path = [
        p
        for i, p in enumerate(source)
        if i == 0 or math.hypot(p[0] - source[i - 1][0], p[1] - source[i - 1][1]) > 1e-9
    ]
    n = len(path)
    if n < 2 or distance == 0:
        return [*path, path[0]] if closed and n > 0 else path

    def normal(i: int) -> Pt:
        a, b = path[i], path[(i + 1) % n]
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        return (-(b[1] - a[1]) / length, (b[0] - a[0]) / length)

    moved: list[Pt] = []
    for i, p in enumerate(path):
        before = (i - 1 + n) % n if closed else i - 1
        after = i if closed or i < n - 1 else -1
        if before < 0 or after < 0:
            only = normal(after if before < 0 else before)
            moved.append((p[0] + only[0] * distance, p[1] + only[1] * distance))
            continue
        a, b = normal(before), normal(after)
        mx, my = a[0] + b[0], a[1] + b[1]
        squared = mx * mx + my * my
        if squared < 1e-12:  # straight back on itself: along the incoming edge's normal
            moved.append((p[0] + a[0] * distance, p[1] + a[1] * distance))
            continue
        k = (2 * distance) / squared
        mitre = math.sqrt(squared) * abs(k)
        if mitre > abs(distance) * limit:
            k *= (abs(distance) * limit) / mitre
        moved.append((p[0] + mx * k, p[1] + my * k))
    return [*moved, moved[0]] if closed else moved


def hull(points: Sequence[Pt]) -> list[Pt]:
    """The convex hull, counter-clockwise from the lowest point on the left (Andrew's
    monotone chain), points on its edges left out."""
    unique = sorted(set(points))
    if len(unique) < 3:
        return unique

    def turn(o: Pt, a: Pt, b: Pt) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[Pt] = []
    for p in unique:
        while len(lower) >= 2 and turn(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[Pt] = []
    for p in reversed(unique):
        while len(upper) >= 2 and turn(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


@dataclass(frozen=True, slots=True)
class Box:
    """A rectangle in any direction: from `start` to `end` along `along` (a unit vector, its
    longer side) and from `low` to `high` along `across` (`along` turned left)."""

    along: Pt
    across: Pt
    start: float
    end: float
    low: float
    high: float

    @property
    def length(self) -> float:
        return self.end - self.start

    @property
    def width(self) -> float:
        return self.high - self.low

    def at(self, s: float, t: float) -> Pt:
        """The point `s` along and `t` across."""
        return (s * self.along[0] + t * self.across[0], s * self.along[1] + t * self.across[1])

    def of(self, p: Pt) -> Pt:
        """How far along and across `p` is."""
        return (
            p[0] * self.along[0] + p[1] * self.along[1],
            p[0] * self.across[0] + p[1] * self.across[1],
        )


def box_of(ring: Sequence[Pt]) -> Box | None:
    """The smallest rectangle around a ring, one of its sides on an edge of the ring's hull
    (the first such edge of the smallest); `None` for a ring of no area."""
    points = hull(ring)
    if len(points) < 3:
        return None
    best: tuple[float, Box] | None = None
    for i, a in enumerate(points):
        b = points[(i + 1) % len(points)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.sqrt(dx * dx + dy * dy)
        u = (dx / length, dy / length)
        v = (-u[1], u[0])
        s = [p[0] * u[0] + p[1] * u[1] for p in points]
        t = [p[0] * v[0] + p[1] * v[1] for p in points]
        area = (max(s) - min(s)) * (max(t) - min(t))
        if best is None or area < best[0] - 1e-9:
            best = (area, Box(u, v, min(s), max(s), min(t), max(t)))
    if best is None:  # pragma: no cover - a hull of three points has edges
        return None
    box = best[1]
    if box.length >= box.width:
        return box
    # The longer side along: across turns to along, and along to across's right.
    u = box.along
    return Box(box.across, (-u[0], -u[1]), box.low, box.high, -box.end, -box.start)
