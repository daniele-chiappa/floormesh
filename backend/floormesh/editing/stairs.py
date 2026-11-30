"""A stairs' or a ramp's walking line worked out from where it starts and which way it
climbs (ADR-0064): what an agent asks for (`make_stairs`) rather than a line it measures
itself. The line is the axis; the build works the steps out of it as it always does
(`floormesh.mapping.stairs`), and the line is made so that they come out as asked:

- stairs: the fewest risers under `riser_max`, treads of a stride of 0.63 m (Blondel);
- a ramp: as steep as `max_slope`, no steeper;
- `L`: two flights (runs) at a right angle, `U`: two side by side, `well` apart, the
  treads (the climb) split in two, the first one the larger; a landing at every corner,
  as wide as the stairs.
"""

import math
from dataclasses import dataclass
from typing import Final, Literal

from floormesh.editing.geometry import Pt
from floormesh.mapping.stairs import (
    EPSILON,
    RISER_MAX,
    SLOPE_MAX,
    STRIDE_BEST,
    layout,
    ramp,
)

type Shape = Literal["straight", "L", "U"]
type Turn = Literal["left", "right"]

WELL: Final = 0.1
"""Between a U's two flights, metres."""

SLACK: Final = 0.001
"""A millimetre more of ramp, that rounding never makes it a little too steep."""


@dataclass(frozen=True, slots=True)
class Made:
    points: tuple[Pt, ...]
    risers: int | None = None
    riser: float | None = None
    going: float | None = None
    slope: float | None = None


def stairs_line(
    start: Pt,
    heading: float,
    rise: float,
    *,
    shape: Shape = "straight",
    turn: Turn = "left",
    width: float = 1.2,
    riser_max: float = RISER_MAX,
    well: float = WELL,
) -> Made | None:
    """The line of stairs climbing `rise` from `start`, setting off along `heading`
    (radians); `None` when there is nothing to climb, or the build makes other steps of it."""
    if rise <= 0:
        return None
    flights = 1 if shape == "straight" else 2
    risers = max(math.ceil(rise / riser_max - EPSILON), 2 * flights)
    going = STRIDE_BEST - 2 * rise / risers
    treads = risers - flights
    first = math.ceil(treads / flights)
    runs = [first * going, (treads - first) * going][:flights]
    points = _line(start, heading, runs, shape, turn, width, well)
    made = layout(points, width, "axis", rise, riser_max)
    if made is None or made.steep or made.risers != risers:
        return None
    return Made(points, risers=made.risers, riser=round(made.riser, 6),
                going=round(made.going, 6))  # fmt: skip


def ramp_line(
    start: Pt,
    heading: float,
    rise: float,
    *,
    shape: Shape = "straight",
    turn: Turn = "left",
    width: float = 1.5,
    max_slope: float = SLOPE_MAX,
    well: float = WELL,
) -> Made | None:
    """The line of a ramp climbing `rise` from `start` as steep as `max_slope`; `None` when
    there is nothing to climb."""
    if rise <= 0 or max_slope <= 0:
        return None
    halves = 1 if shape == "straight" else 2
    run = rise / max_slope / halves + SLACK
    points = _line(start, heading, [run] * halves, shape, turn, width, well)
    made = ramp(points, width, "axis", rise, max_slope)
    if made is None or made.steep:
        return None
    return Made(points, slope=round(made.slope, 6))


def _line(
    start: Pt,
    heading: float,
    runs: list[float],
    shape: Shape,
    turn: Turn,
    width: float,
    well: float,
) -> tuple[Pt, ...]:
    """The axis: the runs, and a corner landing half the width deep on each side of a corner
    (a right angle's); a U's middle, its flights' axes `width` + `well` apart."""
    ux, uy = math.cos(heading), math.sin(heading)
    sign = 1.0 if turn == "left" else -1.0
    vx, vy = -uy * sign, ux * sign  # across, to the side it turns to
    x, y = start
    points = [(x, y)]
    if shape == "straight":
        points.append((x + runs[0] * ux, y + runs[0] * uy))
    elif shape == "L":
        x, y = x + (runs[0] + width / 2) * ux, y + (runs[0] + width / 2) * uy
        points.append((x, y))
        points.append((x + (width / 2 + runs[1]) * vx, y + (width / 2 + runs[1]) * vy))
    else:
        x, y = x + (runs[0] + width / 2) * ux, y + (runs[0] + width / 2) * uy
        points.append((x, y))
        x, y = x + (width + well) * vx, y + (width + well) * vy
        points.append((x, y))
        points.append((x - (width / 2 + runs[1]) * ux, y - (width / 2 + runs[1]) * uy))
    return tuple((round(px, 3) + 0.0, round(py, 3) + 0.0) for px, py in points)
