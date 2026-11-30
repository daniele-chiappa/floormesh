"""Where an area's label goes: the point furthest inside it (ADR-0062).

The pole of inaccessibility, found as Mapbox's polylabel does: square cells over the area,
the most promising split first, until none can beat the best by more than `precision`. The
editor's engine finds the same points (`editor/labels.ts`): the same steps and arithmetic,
checked by shared cases (`contracts/editing/labels.json`). A rectangle's label is at its
middle: the centroid is the first best, and only a better point replaces it.
"""

import heapq
import math
from collections.abc import Sequence
from typing import Final

Pt = tuple[float, float]

PRECISION: Final = 0.05
"""Metres: how close to the furthest point inside a label is placed."""


def label_point(rings: Sequence[Sequence[Pt]], precision: float = PRECISION) -> Pt:
    """The point furthest inside the polygon of `rings` (its outline, then its holes; open
    or closed), within `precision`, to the millimetre."""
    rings = [_open(ring) for ring in rings]
    outer = rings[0]
    if not outer:
        return 0.0, 0.0
    min_x = min(x for x, _ in outer)
    min_y = min(y for _, y in outer)
    max_x = max(x for x, _ in outer)
    max_y = max(y for _, y in outer)
    width = max_x - min_x
    height = max_y - min_y
    size = min(width, height)
    if size == 0:
        return _rounded(outer[0])
    best = _cell(*_centroid(outer), 0.0, rings)
    middle = _cell(min_x + width / 2, min_y + height / 2, 0.0, rings)
    if middle[1] > best[1]:
        best = middle
    if best[1] >= size / 2 - precision:
        return _rounded(best[0])  # no circle inside is wider than the box: a rectangle's middle
    queue: list[tuple[float, int, tuple[float, float, float, float]]] = []
    order = 0

    def push(x: float, y: float, h: float) -> None:
        nonlocal order
        cell = _cell(x, y, h, rings)
        heapq.heappush(queue, (-(cell[1] + h * math.sqrt(2)), order, (x, y, h, cell[1])))
        order += 1

    half = size / 2
    x = min_x
    while x < max_x:
        y = min_y
        while y < max_y:
            push(x + half, y + half, half)
            y += size
        x += size
    while queue:
        potential, _, (cx, cy, h, d) = heapq.heappop(queue)
        if d > best[1]:
            best = ((cx, cy), d)
        if -potential - best[1] <= precision:
            continue
        h /= 2
        push(cx - h, cy - h, h)
        push(cx + h, cy - h, h)
        push(cx - h, cy + h, h)
        push(cx + h, cy + h, h)
    return _rounded(best[0])


def _open(ring: Sequence[Pt]) -> list[Pt]:
    points = [(float(x), float(y)) for x, y, *_ in ring]
    return points[:-1] if len(points) > 1 and points[0] == points[-1] else points


def _rounded(point: Pt) -> Pt:
    """To the millimetre, as the engine rounds it (not `round`, which rounds half to even)."""
    return math.floor(point[0] * 1000 + 0.5) / 1000 + 0.0, math.floor(
        point[1] * 1000 + 0.5
    ) / 1000 + 0.0


def _cell(x: float, y: float, h: float, rings: Sequence[Sequence[Pt]]) -> tuple[Pt, float]:
    """A cell's centre and its signed distance to the outline: positive inside."""
    return (x, y), _signed_distance(x, y, rings)


def _signed_distance(x: float, y: float, rings: Sequence[Sequence[Pt]]) -> float:
    inside = False
    nearest = math.inf
    for ring in rings:
        n = len(ring)
        for i in range(n):
            ax, ay = ring[i]
            bx, by = ring[i - 1]
            if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
                inside = not inside
            nearest = min(nearest, _segment_distance2(x, y, ax, ay, bx, by))
    distance = math.sqrt(nearest)
    return distance if inside else -distance


def _segment_distance2(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    x, y = ax, ay
    dx = bx - x
    dy = by - y
    if dx != 0 or dy != 0:
        t = ((px - x) * dx + (py - y) * dy) / (dx * dx + dy * dy)
        if t > 1:
            x, y = bx, by
        elif t > 0:
            x += dx * t
            y += dy * t
    dx = px - x
    dy = py - y
    return dx * dx + dy * dy


def _centroid(ring: Sequence[Pt]) -> Pt:
    """The outline's centroid; its first point when it has no area."""
    area = 0.0
    cx = 0.0
    cy = 0.0
    n = len(ring)
    for i in range(n):
        ax, ay = ring[i]
        bx, by = ring[i - 1]
        f = ax * by - bx * ay
        cx += (ax + bx) * f
        cy += (ay + by) * f
        area += f * 3
    if area == 0:
        return ring[0]
    return cx / area, cy / area
