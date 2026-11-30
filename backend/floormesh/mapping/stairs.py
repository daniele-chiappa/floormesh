"""Stairs' flights, steps and landings, and ramps' slopes, from their walking line
(ADR-0064), as the editor's engine works them out (`floormesh/editor/stairs.ts`), number
for number: both pass `contracts/editing/stairs.json` and `ramps.json`.

The steps are worked out along the stairs' axis: the line drawn, or that line moved half
the width when it is drawn along an edge (`side`), without the points it goes straight on
through. Each corner of the axis is a landing, as deep along each segment as the corner
needs (half the width at a right angle: the square the width makes); a segment too short
for a tread once its landings are taken is a landing all along (the middle of a U). The
other segments are flights.

The fewest risers no higher than `riser_max` climb the rise, and the treads share the
flights' length, as long as twice a riser and a tread make 0.60 to 0.66 m (Blondel's
rule): a longer line takes a riser more, until they do; a shorter one is too steep
(`steep`, with the `length` of line that would make 0.63). The treads go to the flights
as their lengths share them out, all of one depth, the deepest that fits every flight.
The last flight ends where its segment does, the others start where theirs does: what a
flight leaves of its segment is landing.

A ramp climbs at one slope along its segments, its corners and its segments too short to
slope (24 cm) landings as the stairs' are; it is too steep beyond `max_slope` (8 %, for
people).
"""

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

from floormesh.editing.geometry import Pt, js_round, offset_path

RISER_MAX: Final = 0.18
STRIDE: Final = (0.60, 0.66)
"""Twice a riser and a tread, in metres: Blondel's rule."""

STRIDE_BEST: Final = 0.63
TREAD_MIN: Final = STRIDE[0] - 2 * RISER_MAX
"""The least a flight's segment needs for a tread (0.24 m); a shorter one is a landing."""

MAX_RISERS: Final = 15
"""Risers in a row beyond which a flight wants a landing (`stairs-long`)."""

SLOPE_MAX: Final = 0.08
"""A ramp's slope for people, at most (`ramp-steep`); vehicles' ramps say their own."""

MITRE: Final = 4.0
"""How deep a corner's landing goes at most, in half widths (`offset_path`'s limit)."""

EPSILON: Final = 1e-9

type Side = Literal["axis", "left", "right"]


@dataclass(frozen=True, slots=True)
class Flight:
    start: Pt
    end: Pt
    """On the axis: its first riser's foot and its last riser's."""

    risers: int
    base: float
    """How high its first riser starts, above the floor the stairs start from."""


@dataclass(frozen=True, slots=True)
class Landing:
    shape: list[Pt]
    """Counter-clockwise, open."""

    z: float


@dataclass(frozen=True, slots=True)
class Stairs:
    risers: int
    riser: float
    going: float
    flights: list[Flight]
    landings: list[Landing]
    ends: tuple[Pt, Pt]
    """The axis' first point and last: where one steps on and where one steps off."""

    steep: bool
    length: float | None
    """When steep, how long the line drawn would make a stride of 0.63 m."""

    def as_json(self) -> dict[str, Any]:
        return {
            "risers": self.risers,
            "riser": self.riser,
            "going": self.going,
            "flights": [
                {"start": list(f.start), "end": list(f.end), "risers": f.risers, "base": f.base}
                for f in self.flights
            ],
            "landings": [
                {"shape": [list(p) for p in landing.shape], "z": landing.z}
                for landing in self.landings
            ],
            "ends": [list(self.ends[0]), list(self.ends[1])],
            "steep": self.steep,
            "length": self.length,
        }


@dataclass(frozen=True, slots=True)
class Slope:
    start: Pt
    end: Pt
    """On the axis: where it starts climbing and where it stops."""

    base: float
    top: float


@dataclass(frozen=True, slots=True)
class Ramp:
    slope: float
    runs: list[Slope]
    landings: list[Landing]
    ends: tuple[Pt, Pt]
    steep: bool
    length: float | None
    """When steep, how long the line drawn would make the slope the most allowed."""

    def as_json(self) -> dict[str, Any]:
        return {
            "slope": self.slope,
            "runs": [
                {"start": list(r.start), "end": list(r.end), "base": r.base, "top": r.top}
                for r in self.runs
            ],
            "landings": [
                {"shape": [list(p) for p in landing.shape], "z": landing.z}
                for landing in self.landings
            ],
            "ends": [list(self.ends[0]), list(self.ends[1])],
            "steep": self.steep,
            "length": self.length,
        }


def layout(
    points: Sequence[Pt],
    width: float,
    side: Side,
    rise: float,
    riser_max: float = RISER_MAX,
) -> Stairs | None:
    """The stairs a walking line makes, climbing `rise` metres; `None` when it has no room
    for a flight or nothing to climb."""
    band = _band(points, width, side)
    if band is None or rise <= 0:
        return None
    runs = band.runs()
    flights = [i for i, run in enumerate(runs) if run >= TREAD_MIN - EPSILON]
    if not flights:
        return None
    total = 0.0
    for i in flights:  # one by one, as the engine adds (`sum` compensates)
        total += runs[i]

    def fit(n: int) -> tuple[list[int], float]:
        """The treads of each flight for `n` risers, and the tread that fits them all."""
        treads = n - len(flights)
        shares = _shares([runs[i] * treads / total for i in flights], treads)
        return shares, min(runs[i] / share for i, share in zip(flights, shares, strict=True))

    def stride(n: int) -> float:
        return 2 * rise / n + fit(n)[1]

    least = max(math.ceil(rise / riser_max - EPSILON), 2 * len(flights))
    risers, steep = least, False
    length: float | None = None
    if stride(least) < STRIDE[0] - EPSILON:
        steep = True
        needed = (least - len(flights)) * (STRIDE_BEST - 2 * rise / least)
        length = _line_length(points) + needed - total
    else:
        while stride(risers) > STRIDE[1] + EPSILON and risers < least + 500:
            risers += 1
        if risers > least and stride(risers) < STRIDE[0] - EPSILON:
            closer = abs(stride(risers - 1) - STRIDE_BEST) <= abs(stride(risers) - STRIDE_BEST)
            risers -= 1 if closer else 0
    riser = rise / risers
    shares, going = fit(risers)

    placed: list[tuple[float, float, int]] = []  # chainage from, to, segment
    for k, (i, share) in enumerate(zip(flights, shares, strict=True)):
        run = share * going
        if k == len(flights) - 1:
            end = band.starts[i] + band.lengths[i] - band.after[i]
            placed.append((end - run, end, i))
        else:
            begin = band.starts[i] + band.before[i]
            placed.append((begin, begin + run, i))
    made, base = [], 0.0
    for (begin, end, i), share in zip(placed, shares, strict=True):
        made.append(Flight(band.at(i, begin), band.at(i, end), share + 1, base))
        base += (share + 1) * riser
    # What the flights leave of the band: landings, at the height of the flight below.
    gaps = [(0.0, placed[0][0], 0.0)]
    gaps += [(a[1], b[0], f.base) for a, b, f in zip(placed, placed[1:], made[1:], strict=False)]
    gaps.append((placed[-1][1], band.full, rise))
    return Stairs(
        risers=risers,
        riser=riser,
        going=going,
        flights=made,
        landings=band.landings(gaps),
        ends=(band.axis[0], band.axis[-1]),
        steep=steep,
        length=length,
    )


def ramp(
    points: Sequence[Pt],
    width: float,
    side: Side,
    rise: float,
    max_slope: float = SLOPE_MAX,
) -> Ramp | None:
    """The ramp a line makes, climbing `rise` metres at one slope along its segments, its
    corners landings; `None` when it has no room to slope or nothing to climb."""
    band = _band(points, width, side)
    if band is None or rise <= 0:
        return None
    runs = band.runs()
    sloped = [i for i, run in enumerate(runs) if run >= TREAD_MIN - EPSILON]
    if not sloped:
        return None
    total = 0.0
    for i in sloped:  # one by one, as the engine adds
        total += runs[i]
    slope = rise / total
    steep = slope > max_slope + EPSILON
    length = _line_length(points) + rise / max_slope - total if steep else None
    placed: list[tuple[float, float, Slope]] = []
    base = 0.0
    for i in sloped:
        begin = band.starts[i] + band.before[i]
        end = band.starts[i] + band.lengths[i] - band.after[i]
        top = base + runs[i] * slope
        placed.append((begin, end, Slope(band.at(i, begin), band.at(i, end), base, top)))
        base = top
    gaps = [(0.0, placed[0][0], 0.0)]
    gaps += [(a[1], b[0], a[2].top) for a, b in itertools.pairwise(placed)]
    gaps.append((placed[-1][1], band.full, rise))
    return Ramp(
        slope=slope,
        runs=[run for _, _, run in placed],
        landings=band.landings(gaps),
        ends=(band.axis[0], band.axis[-1]),
        steep=steep,
        length=length,
    )


STEP: Final = 0.3
"""Metres before the foot and past the top where one steps on and off (`landing-blocked`)."""


def axis_of(points: Sequence[Pt], width: float, side: Side) -> list[Pt] | None:
    """A stairs' or a ramp's axis: the line moved to it, without its straight-on points."""
    band = _band(points, width, side)
    return list(band.axis) if band else None


def steps_on_and_off(points: Sequence[Pt], width: float, side: Side) -> tuple[Pt, Pt] | None:
    """Where one steps on a stairs or a ramp, `STEP` before its axis starts, and where one
    steps off it, `STEP` past its end."""
    band = _band(points, width, side)
    if band is None:
        return None
    (x0, y0), (u0, v0) = band.axis[0], band.directions[0]
    (x1, y1), (u1, v1) = band.axis[-1], band.directions[-1]
    return (x0 - u0 * STEP, y0 - v0 * STEP), (x1 + u1 * STEP, y1 + v1 * STEP)


def _band(points: Sequence[Pt], width: float, side: Side) -> "_Band | None":
    """The band a line makes `width` wide on its `side`: its axis (without the points it
    goes straight on through), its edges, and how far each corner's landing reaches."""
    shift = {"axis": 0.0, "left": width / 2, "right": -width / 2}[side]
    axis = _straightened(offset_path(points, shift))
    if len(axis) < 2 or width <= 0:
        return None
    lengths, directions = [], []
    for a, b in itertools.pairwise(axis):
        size = math.hypot(b[0] - a[0], b[1] - a[1])
        lengths.append(size)
        directions.append(((b[0] - a[0]) / size, (b[1] - a[1]) / size))
    # How far each corner's landing reaches along both its segments.
    corners = []
    for (ux, uy), (vx, vy) in itertools.pairwise(directions):
        cross, dot = abs(ux * vy - uy * vx), ux * vx + uy * vy
        half_turn = cross / (1 + dot) if 1 + dot > EPSILON else MITRE
        corners.append(width / 2 * min(half_turn, MITRE))
    starts = [0.0]
    for size in lengths[:-1]:
        starts.append(starts[-1] + size)
    return _Band(
        axis=axis,
        left=offset_path(axis, width / 2),
        right=offset_path(axis, -width / 2),
        directions=directions,
        starts=starts,
        lengths=lengths,
        width=width,
        before=[0.0, *corners],
        after=[*corners, 0.0],
    )


def _straightened(path: Sequence[Pt]) -> list[Pt]:
    """The path without the points it goes straight on through: a flight is not cut there."""
    kept = list(path[:1])
    for b, c in itertools.pairwise(path[1:]):
        a = kept[-1]
        ux, uy, vx, vy = b[0] - a[0], b[1] - a[1], c[0] - b[0], c[1] - b[1]
        size = math.hypot(ux, uy) * math.hypot(vx, vy)
        if abs(ux * vy - uy * vx) > EPSILON * size or ux * vx + uy * vy < 0:
            kept.append(b)
    return [*kept, *path[-1:]] if len(path) > 1 else kept


def _line_length(points: Sequence[Pt]) -> float:
    length = 0.0
    for a, b in itertools.pairwise(points):
        length += math.hypot(b[0] - a[0], b[1] - a[1])
    return length


def _shares(ideal: Sequence[float], total: int) -> list[int]:
    """Whole treads for each flight, at least one, adding up to `total`: the largest
    remainders first, then the first flights (remainders within a nanometre are equal)."""
    shares = [max(1, math.floor(x + EPSILON)) for x in ideal]
    order = sorted(range(len(ideal)), key=lambda i: (-js_round((ideal[i] - shares[i]) * 1e9), i))
    left = total - sum(shares)
    for i in order[: max(left, 0)]:
        shares[i] += 1
    while left < 0:  # every flight given one took more than there are: the longest give
        widest = max(range(len(shares)), key=lambda i: (shares[i], -i))
        shares[widest] -= 1
        left += 1
    return shares


@dataclass(frozen=True, slots=True)
class _Band:
    """A stairs' or a ramp's band: its axis and both edges, corners mitred."""

    axis: Sequence[Pt]
    left: Sequence[Pt]
    right: Sequence[Pt]
    directions: Sequence[Pt]
    starts: Sequence[float]
    lengths: Sequence[float]
    width: float
    before: Sequence[float]
    after: Sequence[float]
    """How far the corner's landing at each segment's start, and at its end, reaches."""

    @property
    def full(self) -> float:
        return self.starts[-1] + self.lengths[-1]

    def runs(self) -> list[float]:
        """What each segment has once its landings are taken."""
        return [self.lengths[i] - self.before[i] - self.after[i] for i in range(len(self.lengths))]

    def at(self, segment: int, chainage: float) -> Pt:
        along = chainage - self.starts[segment]
        (x, y), (ux, uy) = self.axis[segment], self.directions[segment]
        return (x + ux * along, y + uy * along)

    def landings(self, gaps: Sequence[tuple[float, float, float]]) -> list[Landing]:
        """The band between chainages, at a height each, where there is some."""
        return [
            Landing(self.between(begin, end), z) for begin, end, z in gaps if end - begin > 1e-6
        ]

    def _segment(self, chainage: float, entering: bool) -> int:
        """The segment a chainage is on: the one it goes into (`entering`) or comes from."""
        for i, (start, length) in enumerate(zip(self.starts, self.lengths, strict=True)):
            end = start + length
            if (
                (start - EPSILON <= chainage < end - EPSILON)
                if entering
                else (start + EPSILON < chainage <= end + EPSILON)
            ):
                return i
        return len(self.lengths) - 1 if entering or chainage > 0 else 0

    def _cut(self, chainage: float, segment: int) -> tuple[Pt, Pt]:
        x, y = self.at(segment, chainage)
        ux, uy = self.directions[segment]
        half = self.width / 2
        return (x + uy * half, y - ux * half), (x - uy * half, y + ux * half)

    def between(self, begin: float, end: float) -> list[Pt]:
        """The band from one chainage to another, cut square to the axis at both:
        counter-clockwise, along its right edge and back along its left."""
        first, last = self._segment(begin, True), self._segment(end, False)
        right_from, left_from = self._cut(begin, first)
        right_to, left_to = self._cut(end, last)
        corners = range(first + 1, last + 1)
        ring = [
            right_from,
            *(self.right[i] for i in corners),
            right_to,
            left_to,
            *(self.left[i] for i in reversed(corners)),
            left_from,
        ]
        kept: list[Pt] = []
        for p in ring:
            if not kept or math.hypot(p[0] - kept[-1][0], p[1] - kept[-1][1]) > 1e-9:
                kept.append(p)
        if len(kept) > 1 and math.hypot(kept[0][0] - kept[-1][0], kept[0][1] - kept[-1][1]) <= 1e-9:
            kept.pop()
        return kept
