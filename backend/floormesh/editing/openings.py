"""Doors, gates and windows on walls (ADR-0062), kept there as the editor keeps them
(`editor/hosting.ts`).

An opening names its wall in `wall`. When the wall moves, stretches or turns, the opening
keeps its distance from its segment's start, its distance from the line and its front,
within the segment; when the wall goes, its openings go with it. Checked with the editor's
engine by shared cases (`contracts/editing/openings.json`).
"""

import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from floormesh.editing.convert import Feature
from floormesh.editing.geometry import Pt, fixed

OPENING_GENERATORS: Final = frozenset({"door", "gate", "sectional-door", "window"})


@dataclass(frozen=True)
class Hosted:
    """Where an opening sits on its wall: its segment, the metres from the segment's start
    to its middle, from the line to its middle (to the left), and whether it runs the
    segment's way."""

    segment: int
    along: float
    offset: float
    forward: bool


def is_opening(feature: Feature) -> bool:
    return _props(feature).get("generator") in OPENING_GENERATORS


def hosted_on(opening: Feature, wall: Feature) -> Hosted | None:
    """Where `opening` (a line from jamb to jamb) sits on `wall`: on its nearest segment."""
    jambs = jambs_of(opening)
    segments = _segments(wall)
    if jambs is None or not segments:
        return None
    (ax, ay), (bx, by) = jambs
    middle = ((ax + bx) / 2, (ay + by) / 2)
    best = (0, _distance_to_segment(middle, *segments[0]))
    for index, (a, b) in enumerate(segments):
        d = _distance_to_segment(middle, a, b)
        if d < best[1]:
            best = (index, d)
    (sx, sy), (ex, ey) = segments[best[0]]
    length = math.hypot(ex - sx, ey - sy)
    if length == 0:
        return None
    ux = (ex - sx) / length
    uy = (ey - sy) / length
    dx = middle[0] - sx
    dy = middle[1] - sy
    return Hosted(
        segment=best[0],
        along=dx * ux + dy * uy,
        offset=ux * dy - uy * dx,
        forward=(bx - ax) * ux + (by - ay) * uy >= 0,
    )


def placed_on(wall: Feature, hosted: Hosted, width: float) -> tuple[Pt, Pt] | None:
    """An opening `width` wide where `hosted` says on `wall`, within its segment: its
    jambs, to a tenth of a millimetre."""
    segments = _segments(wall)
    if hosted.segment >= len(segments):
        return None
    (sx, sy), (ex, ey) = segments[hosted.segment]
    length = math.hypot(ex - sx, ey - sy)
    if length == 0:
        return None
    ux = (ex - sx) / length
    uy = (ey - sy) / length
    along = min(max(hosted.along, width / 2), length - width / 2) if length >= width else length / 2
    mx = sx + ux * along - uy * hosted.offset
    my = sy + uy * along + ux * hosted.offset
    half = (1 if hosted.forward else -1) * width / 2
    return (
        (fixed(mx - ux * half, 4), fixed(my - uy * half, 4)),
        (fixed(mx + ux * half, 4), fixed(my + uy * half, 4)),
    )


def followed(
    features: Sequence[Feature],
    before: Mapping[str, Feature],
    after: Mapping[str, Feature],
    skip: frozenset[str] = frozenset(),
) -> list[Feature]:
    """The openings of the walls in `before` moved with them to as they are in `after`;
    those in `skip` (moved with them already) stay as they are."""
    moved: list[Feature] = []
    for opening in features:
        properties = _props(opening)
        host = properties.get("wall")
        if (
            str(properties.get("id")) in skip
            or not is_opening(opening)
            or not isinstance(host, str)
        ):
            continue
        was, now = before.get(host), after.get(host)
        if was is None or now is None or was["geometry"] == now["geometry"]:
            continue
        jambs = jambs_of(opening)
        hosted = hosted_on(opening, was)
        if jambs is None or hosted is None:
            continue
        (ax, ay), (bx, by) = jambs
        placed = placed_on(now, hosted, math.hypot(bx - ax, by - ay))
        if placed is None:
            continue
        geometry = {"type": "LineString", "coordinates": [list(placed[0]), list(placed[1])]}
        moved.append({**opening, "geometry": geometry})
    return moved


def hosted_by(features: Sequence[Feature], walls: Sequence[str]) -> list[str]:
    """The openings `walls` host: they go with them."""
    hosts = set(walls)
    return [
        str(_props(f).get("id"))
        for f in features
        if is_opening(f)
        and _props(f).get("wall") in hosts
        and str(_props(f).get("id")) not in hosts
    ]


def jambs_of(opening: Feature) -> tuple[Pt, Pt] | None:
    """An opening's jambs: the ends of its line; `None` for a point."""
    geometry = opening["geometry"]
    if geometry["type"] != "LineString" or len(geometry["coordinates"]) < 2:
        return None
    a, b = geometry["coordinates"][0], geometry["coordinates"][-1]
    return (a[0], a[1]), (b[0], b[1])


def _props(feature: Feature) -> Mapping[str, Any]:
    properties: Mapping[str, Any] = feature.get("properties") or {}
    return properties


def _segments(wall: Feature) -> list[tuple[Pt, Pt]]:
    """A wall's segments as the editor's `segmentsOf` lists them: an outline's closing one
    last."""
    geometry = wall["geometry"]
    if geometry["type"] == "LineString":
        points = geometry["coordinates"]
    elif geometry["type"] == "Polygon":
        points = geometry["coordinates"][0]
    else:
        return []
    return [((a[0], a[1]), (b[0], b[1])) for a, b in itertools.pairwise(points)]


def _distance_to_segment(p: Pt, a: Pt, b: Pt) -> float:
    """As the editor's `closestOnSegment`: the distance from `p` to segment `ab`."""
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    length2 = dx * dx + dy * dy
    t = (
        0.0
        if length2 == 0
        else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
    )
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))
