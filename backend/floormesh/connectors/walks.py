"""Simulated people walking journeys (ADR-0065): on a floor at their own pace, up and down
stairs and ramps as long as a journey says, by elevator once they have waited for it.

A way is stretches: a walk on a floor, or a stairs, a ramp or an elevator taken. On those,
`z` is above the floor they got on at (below it, going down), and the floor changes once
they are off, on the floor they get off at, `z` back to 0.

An elevator whose car the simulator has (`Lifts`, iteration 21) is taken as it goes: they
call it where they wait, get in once it is there with its doors open and room for them,
ride it at its height, and get off at their floor when it opens there; a vehicle rides
alone. Another is taken as a journey says: `LIFT_WAIT` seconds waited, then up or down at
its pace.
"""

import itertools
import math
from dataclasses import dataclass, field
from typing import Protocol

from floormesh.connectors.elevators import Ride
from floormesh.core.geometry import Vec2
from floormesh.mapping.journeys import LIFT_WAIT, Journey

type Point3 = tuple[float, float, float]


@dataclass(slots=True)
class Pose:
    floor: str
    x: float
    y: float
    z: float = 0.0
    theta: float = 0.0


@dataclass(slots=True)
class Stretch:
    floor: str
    """The floor it is on."""

    to: str
    """The floor once at its end."""

    points: list[Point3]
    """What is left of it, `z` above `floor`."""

    pace: float | None = None
    """Metres a second along it; `None`: the walker's own."""

    wait: float = 0.0
    """Seconds before it starts: an elevator's."""

    lift: str | None = None
    """An elevator's: its id (its shaft's), to take its car when the simulator has it."""

    capacity: int | None = None
    """An elevator's: how many people its car carries, as the map says."""


class Lifts(Protocol):
    """Simulated elevators' cars, taken by who walks (`connectors.elevators`)."""

    def serves(self, shaft: str, floor: str, to: str) -> bool: ...

    def take(
        self,
        shaft: str,
        who: str,
        floor: str,
        to: str,
        capacity: int | None = None,
        *,
        vehicle: bool = False,
    ) -> Ride: ...


@dataclass(slots=True)
class Way:
    stretches: list[Stretch] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.stretches)

    @property
    def end(self) -> tuple[str, Vec2] | None:
        """The floor and the point it ends at."""
        if not self.stretches:
            return None
        last = self.stretches[-1]
        x, y, _ = last.points[-1] if last.points else (math.nan, math.nan, 0.0)
        return last.to, (x, y)


def on_floor(floor: str, points: list[Vec2]) -> Way:
    """A walk on a floor, through `points` (not the walker's own)."""
    return Way([Stretch(floor, floor, [(x, y, 0.0) for x, y in points])] if points else [])


def of(journey: Journey) -> Way:
    """A journey's way, from its start (where the walker is)."""
    stretches = []
    for leg in journey.legs:
        if leg.kind == "walk":
            stretches.append(
                Stretch(leg.floor, leg.floor, [(x, y, 0.0) for x, y in leg.points[1:]])
            )
            continue
        points = [(x, y, z) for (x, y), z in zip(leg.points, leg.z, strict=True)]
        lift = leg.kind == "elevator"
        wait = LIFT_WAIT if lift else 0.0
        moving = max(leg.seconds - wait, 1e-3)
        stretches.append(
            Stretch(
                leg.floor, leg.to, points[1:], pace=_length(points) / moving, wait=wait,
                lift=leg.vertical if lift else None, capacity=leg.capacity if lift else None,
            )
        )  # fmt: skip
    return Way([s for s in stretches if s.points])


def walk(
    pose: Pose,
    way: Way,
    seconds: float,
    speed: float,
    lifts: Lifts | None = None,
    who: str = "",
    *,
    vehicle: bool = False,
) -> None:
    """Move `pose` along `way` for `seconds`, `speed` metres a second where it walks; what is
    walked is gone from `way`. Elevators whose cars `lifts` has are taken as they go, by
    `who`: a `vehicle` rides alone in the car."""
    while way.stretches and seconds > 1e-9:
        stretch = way.stretches[0]
        lift = stretch.lift
        if (
            lift is not None
            and stretch.points
            and lifts is not None
            and lifts.serves(lift, stretch.floor, stretch.to)
        ):
            if not _ride(pose, way, lift, lifts, who, vehicle):
                return  # waiting for the car, or in it: the time goes by
            continue
        if stretch.wait > 0:
            waited = min(stretch.wait, seconds)
            stretch.wait -= waited
            seconds -= waited
            continue
        pace = stretch.pace or speed
        stride = pace * seconds
        while stretch.points and stride > 0:
            tx, ty, tz = stretch.points[0]
            dx, dy, dz = tx - pose.x, ty - pose.y, tz - pose.z
            distance = math.sqrt(dx * dx + dy * dy + dz * dz)
            if dx or dy:
                pose.theta = math.atan2(dy, dx)
            if distance <= stride:
                pose.x, pose.y, pose.z = tx, ty, tz
                stretch.points.pop(0)
                stride -= distance
            else:
                f = stride / distance
                pose.x, pose.y, pose.z = pose.x + dx * f, pose.y + dy * f, pose.z + dz * f
                stride = 0.0
        seconds = stride / pace
        if not stretch.points:
            if stretch.to != pose.floor:
                pose.floor, pose.z = stretch.to, 0.0  # off, on the floor they get off at
            way.stretches.pop(0)


def _ride(pose: Pose, way: Way, lift: str, lifts: Lifts, who: str, vehicle: bool) -> bool:
    """Take a car as it goes: whether they are off, out of it on the floor they get off at."""
    stretch = way.stretches[0]
    ride = lifts.take(lift, who, stretch.floor, stretch.to, stretch.capacity, vehicle=vehicle)
    if ride.z is None:
        return False  # where they wait
    x, y, _ = stretch.points[0]  # the car, on the floor they got on at
    pose.x, pose.y, pose.z = x, y, ride.z
    if not ride.off:
        return False
    out = stretch.points[-1]
    pose.floor, pose.z = stretch.to, 0.0
    way.stretches[0] = Stretch(stretch.to, stretch.to, [(out[0], out[1], 0.0)])
    return True


def duration(pose: Pose, way: Way, speed: float) -> float:
    """Seconds left to the end of `way`, from `pose`."""
    total = 0.0
    here: Point3 = (pose.x, pose.y, pose.z)
    for stretch in way.stretches:
        total += stretch.wait + _length([here, *stretch.points]) / (stretch.pace or speed)
        here = stretch.points[-1] if stretch.points else here
        if stretch.to != stretch.floor:
            here = (here[0], here[1], 0.0)
    return total


def _length(points: list[Point3]) -> float:
    return sum(math.dist(a, b) for a, b in itertools.pairwise(points))
