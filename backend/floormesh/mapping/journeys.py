"""Walking routes between floors (ADR-0065): the floors' grids (ADR-0028), joined by their
stairs, ramps and elevators (ADR-0064).

People get on and off those at their landings (`VerticalEnd`): before a stairs' or a
ramp's first step and past its last (`step_on`, `step_off`), and where one waits in front
of an elevator's landing doors. A journey is the quickest way from a point of a floor to a
point of another, or of the same: walks on floors, each to a landing to take what it is
the landing of (or to the end), and the stairs, ramps and elevators between them.

It is Dijkstra's search over the landings, with the walks between them first guessed: one
search over a floor's grid from a point guesses the walks from there to every landing at
once (`NavGrid.ways_from`), and a walk is guessed the shorter of the ways from its two
ends. The walks on the quickest journey found are then walked on their floor's grid
(`NavGrid.path`), and the search starts again, until every walk of the quickest is a real
one (a lazy search: most walks are never worked out). Guesses are close, not always
short: a journey may be a little slower than the quickest (on a bench of three floors of
racks, one in ten by 1 % or so, by 3 % at worst). `exact` journeys guess walks as the crow
flies instead, never longer than they are, so that the journey is the quickest; but where
racks or walls make walks much longer than the straight line, many more are worked out.
The walks between landings are kept, for the next journeys.

People walk `WALK` metres a second; go up stairs `STAIRS_UP` metres of their line a second
and down `STAIRS_DOWN`; take `RAMP` times as long on a ramp as on as much floor; wait
`LIFT_WAIT` seconds for an elevator, which goes `LIFT_SPEED` metres a second. They may
avoid stairs (and ramps too steep for a wheelchair), or elevators.

A journey is someone's or something's: its profile (ADR-0066) says how fast it goes on the
level, and which stairs, ramps and elevators it takes (`person` unless it says). People share
their grids; a vehicle has its own, on its lanes, its walks guessed and kept as people's.
"""

import heapq
import itertools
import math
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import Annotated, Final, Literal

from pydantic import Field

from floormesh.core.geometry import Vec2
from floormesh.core.model import ContractModel
from floormesh.core.types import FloorId, Identifier
from floormesh.mapping.manifest import Profile
from floormesh.mapping.navigation import NavGrid, Slope, VerticalEnd, Ways
from floormesh.mapping.profiles import BUILT_IN, ElevatorUse, refusal
from floormesh.mapping.verticals import VerticalKind

WALK: Final = 1.2
STAIRS_UP: Final = 0.5
STAIRS_DOWN: Final = 0.6
RAMP: Final = 1.2
LIFT_WAIT: Final = 30.0
LIFT_SPEED: Final = 1.0

type Avoid = Literal["stairs", "elevators"]

ON_FOOT: Final[tuple[Avoid, ...]] = ("elevators",)
"""What an evacuation avoids: never an elevator."""

PERSON: Final = BUILT_IN[0]
"""Whose journeys they are unless they say."""


class FloorPoint(ContractModel):
    floor: FloorId
    x: float
    y: float


class WalkLeg(ContractModel):
    """A walk on a floor."""

    kind: Literal["walk"] = "walk"
    floor: FloorId
    points: tuple[Vec2, ...]
    """A point at each turn."""

    length: float
    """Metres."""

    seconds: float


class VerticalLeg(ContractModel):
    """A stairs, a ramp or an elevator taken from a floor to another."""

    kind: VerticalKind
    vertical: Identifier
    floor: FloorId
    """Where one gets on."""

    to: FloorId
    """Where one gets off."""

    points: tuple[Vec2, ...]
    """A stairs' or a ramp's line, the way one takes it, with where its flights or runs
    start and end; an elevator's: where one waits, its car on both floors, where one gets
    out."""

    z: tuple[float, ...]
    """How high each point is above the floor one gets on at (below it, going down): the
    floor changes once off, on the floor one gets off at."""

    length: float
    """Metres along a stairs' or a ramp's line; up or down an elevator's shaft."""

    seconds: float

    capacity: int | None = None
    """An elevator's: how many people its car carries, as the map says (ADR-0066)."""


type Leg = Annotated[WalkLeg | VerticalLeg, Field(discriminator="kind")]


class Journey(ContractModel):
    """The quickest way from a point of a floor to a point of another, or of the same."""

    start: FloorPoint
    goal: FloorPoint
    legs: tuple[Leg, ...]
    """Walks on floors and the verticals between them, in order."""

    length: float
    """Metres walked: on floors, stairs and ramps."""

    seconds: float
    """How long it takes."""

    profile: Identifier = "person"
    """Whose journey it is (ADR-0066)."""


@dataclass(frozen=True, slots=True)
class _Node:
    """A landing, a journey's start or its end: on the walkable area of its floor."""

    floor: str
    at: Vec2
    island: int


@dataclass(frozen=True, slots=True)
class _Passage:
    """A stairs, a ramp or an elevator, from one of its landings (`a`) to another (`b`)."""

    kind: VerticalKind
    vertical: str
    a: int
    b: int
    line: tuple[Vec2, ...]
    """From `a` to `b`."""

    heights: tuple[float, ...]
    """How high each point of `line` is above `a`'s floor."""

    length: float
    there: float
    """Seconds from `a` to `b`."""

    back: float
    steep: bool = False
    width: float | None = None
    """A stairs' or a ramp's."""

    slope: float | None = None
    """A ramp's."""

    use: ElevatorUse = "both"
    """An elevator's: who it is for."""

    capacity: int | None = None
    """An elevator's: how many people its car carries."""

    cabins: tuple[tuple[float, float] | None, tuple[float, float] | None] = (None, None)
    """An elevator's: its car seen from `a`'s door and from `b`'s."""

    doors: tuple[float | None, float | None] = (None, None)
    """An elevator's: how wide `a`'s door and `b`'s are."""

    def seconds(self, forward: bool, pace: float) -> float:
        """How long it takes from `a` to `b` (`forward`) or back, going `pace` metres a
        second on the level: a ramp at that pace, stairs and elevators as they go."""
        if self.kind == "ramp":
            return self.length * RAMP / pace
        return self.there if forward else self.back

    def takes(self, profile: Profile) -> bool:
        """Whether someone or something of this profile takes it."""
        cars = zip(self.cabins, self.doors, strict=True)
        said = refusal(profile, self.kind, slope=self.slope, width=self.width, use=self.use,
                       cars=cars)  # fmt: skip
        return said is None


@dataclass(frozen=True, slots=True)
class _Walk:
    points: tuple[Vec2, ...]
    length: float


@dataclass(slots=True)
class _Trip:
    """A journey being looked for: the landings, its start and its end (the last two), and
    the walks from the start and to the end, worked out and guessed."""

    nodes: list[_Node]
    walks: dict[tuple[int, int], "_Walk | None"]
    guesses: dict[tuple[int, int], float]
    pace: float = WALK
    """Metres a second on the level."""


@dataclass(frozen=True, slots=True)
class _Step:
    """From node `u` to node `v`: walking (`passage` is `None`), or taking a passage."""

    u: int
    v: int
    passage: _Passage | None = None


_UNKNOWN: Final = object()


class Journeys:
    """Floors' grids joined by their stairs, ramps and elevators: the quickest journeys
    between their points. Floors no vertical joins are journeys' ends all the same. Made,
    it has guessed the walks between landings (a search over a floor from each: a moment,
    for large floors with many)."""

    def __init__(self, grids: Iterable[NavGrid], *, exact: bool = False) -> None:
        self.grids = {grid.floor: grid for grid in grids}
        self.exact = exact
        self._nodes: list[_Node] = []
        self._passages: list[list[tuple[int, _Passage]]] = []
        self._groups: dict[tuple[str, int], list[int]] = {}
        self._walks: dict[tuple[int, int], _Walk | None] = {}
        self._guesses: dict[tuple[int, int], float] = {}
        # A stairs or a ramp is the same at its foot and its top: drawn on `bottom`, `id`.
        feet: dict[tuple[str, str], VerticalEnd] = {}
        tops: dict[tuple[str, str], tuple[str, VerticalEnd]] = {}
        doors: dict[tuple[str, str], list[tuple[str, VerticalEnd]]] = {}
        for floor, grid in sorted(self.grids.items()):
            for end in grid.verticals:
                key = (end.bottom, end.vertical)
                if end.kind == "elevator":
                    doors.setdefault(key, []).append((floor, end))
                elif end.to is not None:
                    feet[key] = end
                else:
                    tops[key] = (floor, end)
        for key, foot in sorted(feet.items()):
            reached = tops.get(key)
            if reached is None or reached[0] != foot.to:
                continue
            top = reached[1]
            a, b = self._node(key[0], foot.point), self._node(reached[0], top.point)
            if a is None or b is None:
                continue
            rise = self.grids[reached[0]].elevation - self.grids[key[0]].elevation
            line, heights = _climb((foot.point, *foot.line, top.point), foot.slopes, rise)
            length = _length(line)
            if foot.kind == "stairs":
                there, back = length / STAIRS_UP, length / STAIRS_DOWN
            else:
                there = back = length * RAMP / WALK
            self._link(
                _Passage(
                    foot.kind,
                    foot.vertical,
                    a,
                    b,
                    line,
                    heights,
                    length,
                    there,
                    back,
                    foot.steep,
                    width=foot.width,
                    slope=foot.slope,
                )
            )
        for (_, lift), ends in sorted(doors.items()):
            landings = sorted(
                (self.grids[floor].elevation, floor, node, end)
                for floor, end in ends
                if (node := self._node(floor, end.point)) is not None
            )
            for (z0, _, a, low), (z1, _, b, high) in itertools.combinations(landings, 2):
                rise = z1 - z0
                seconds = LIFT_WAIT + rise / LIFT_SPEED
                car = low.car or low.point
                line = (_mm(low.point), _mm(car), _mm(high.car or car), _mm(high.point))
                heights = (0.0, 0.0, rise, rise)
                self._link(
                    _Passage(
                        "elevator",
                        lift,
                        a,
                        b,
                        line,
                        heights,
                        rise,
                        seconds,
                        seconds,
                        use=low.use if low.use != "both" else high.use,
                        capacity=low.capacity or high.capacity,
                        cabins=(low.cabin, high.cabin),
                        doors=(low.door, high.door),
                    )
                )
        self._ways: list[Ways] = []
        if not exact:
            self._ways = [self.grids[node.floor].ways_from(node.at) for node in self._nodes]
            for members in self._groups.values():
                for n, u in enumerate(members):
                    for v in members[n + 1 :]:
                        self._guesses[(u, v)] = self._guess(self._nodes, u, v, self._ways[u])

    def _guess(self, nodes: list[_Node], u: int, v: int, ways: Ways) -> float:
        """A walk's length as guessed by the ways from one end and from the other (a
        landing's), the shorter."""
        grid = self.grids[nodes[u].floor]
        found = [ways(nodes[v].at)]
        if v < len(self._ways):
            found.append(self._ways[v](nodes[u].at))
        return min((grid.length(way) for way in found if way is not None), default=math.inf)

    def _node(self, floor: str, point: Vec2) -> int | None:
        grid = self.grids.get(floor)
        snapped = grid.snap(point) if grid is not None else None
        if snapped is None:
            return None  # off the walkable area: no way to it
        at, island = snapped
        self._nodes.append(_Node(floor, at, island))
        self._passages.append([])
        self._groups.setdefault((floor, island), []).append(len(self._nodes) - 1)
        return len(self._nodes) - 1

    def _link(self, passage: _Passage) -> None:
        self._passages[passage.a].append((passage.b, passage))
        self._passages[passage.b].append((passage.a, passage))

    # --- journeys ------------------------------------------------------------------------

    def journey(
        self,
        start: FloorPoint,
        goal: FloorPoint,
        *,
        avoid: Collection[Avoid] = (),
        floors: Collection[str] | None = None,
        profile: Profile = PERSON,
    ) -> Journey | None:
        """The quickest way from `start` to `goal`, on `floors` only (all when `None`), not
        taking what `avoid` says nor what `profile` does not take; `None` when there is
        none."""
        found = self.nearest(start, [goal], avoid=avoid, floors=floors, profile=profile)
        return found[1] if found is not None else None

    def nearest(
        self,
        start: FloorPoint,
        goals: Sequence[FloorPoint],
        *,
        avoid: Collection[Avoid] = (),
        floors: Collection[str] | None = None,
        profile: Profile = PERSON,
    ) -> tuple[int, Journey] | None:
        """The quickest way from `start` to the nearest of `goals` (one search): which one it
        is, and the journey; `None` when there is a way to none. The grids are `profile`'s:
        people's for people, a vehicle's own for it (`NavGrid.from_scene`)."""
        allowed = set(self.grids) if floors is None else set(floors) & set(self.grids)

        def node(point: FloorPoint) -> _Node | None:
            grid = self.grids.get(point.floor) if point.floor in allowed else None
            snapped = grid.snap((point.x, point.y)) if grid is not None else None
            return _Node(point.floor, *snapped) if snapped is not None else None

        first = node(start)
        if first is None:
            return None
        nodes = [*self._nodes, first]
        s = len(self._nodes)
        aims: dict[int, int] = {}  # a goal's node → the goal
        for n, goal in enumerate(goals):
            if (end := node(goal)) is not None:
                aims[len(nodes)] = n
                nodes.append(end)
        if not aims:
            return None
        trip = _Trip(nodes, {}, {}, profile.pace)
        if not self.exact:
            from_start = self.grids[first.floor].ways_from(first.at)
            for v in self._groups.get((first.floor, first.island), []):
                trip.guesses[(v, s)] = self._guess(nodes, s, v, from_start)
            for g in aims:
                end = nodes[g]
                ways = self.grids[end.floor].ways_from(end.at)
                for v in self._groups.get((end.floor, end.island), []):
                    trip.guesses[(v, g)] = self._guess(nodes, g, v, ways)
                if (end.floor, end.island) == (first.floor, first.island):
                    trip.guesses[(s, g)] = min(
                        self._guess(nodes, s, g, from_start), self._guess(nodes, g, s, ways)
                    )

        def usable(passage: _Passage) -> bool:
            if "stairs" in avoid and (passage.kind == "stairs" or passage.steep):
                return False
            if "elevators" in avoid and passage.kind == "elevator":
                return False
            if not passage.takes(profile):
                return False
            return nodes[passage.a].floor in allowed and nodes[passage.b].floor in allowed

        while True:
            steps = self._search(trip, s, aims, usable)
            if steps is None:
                return None
            unknown = [
                step
                for step in steps
                if step.passage is None and self._known(trip, step.u, step.v) is _UNKNOWN
            ]
            if not unknown:
                reached = aims[steps[-1].v]  # the start is none of them
                journey = self._journey(trip, steps, start, goals[reached])
                return reached, journey.model_copy(update={"profile": profile.id})
            for step in unknown:
                self._walk(trip, step.u, step.v)

    def _mine(self, u: int, v: int) -> bool:
        """Whether a walk is between landings: those are kept, for the next journeys."""
        return max(u, v) < len(self._nodes)

    def _known(self, trip: _Trip, u: int, v: int) -> object:
        walks = self._walks if self._mine(u, v) else trip.walks
        return walks.get((min(u, v), max(u, v)), _UNKNOWN)

    def _walk(self, trip: _Trip, u: int, v: int) -> None:
        a, b = min(u, v), max(u, v)
        grid = self.grids[trip.nodes[a].floor]
        points = grid.path(trip.nodes[a].at, trip.nodes[b].at)
        found = _Walk(tuple(points), grid.length(points)) if points is not None else None
        (self._walks if self._mine(a, b) else trip.walks)[(a, b)] = found

    def _cost(self, trip: _Trip, u: int, v: int) -> float:
        """Seconds walking from a node to another: as worked out, else as guessed (or as
        the crow flies, when `exact`)."""
        known = self._known(trip, u, v)
        if isinstance(known, _Walk):
            return known.length / trip.pace
        if known is None:
            return math.inf
        key = (min(u, v), max(u, v))
        guessed = (self._guesses if self._mine(u, v) else trip.guesses).get(key)
        if guessed is None:
            guessed = math.dist(trip.nodes[u].at, trip.nodes[v].at)
        return guessed / trip.pace

    def _search(
        self, trip: _Trip, s: int, aims: Collection[int], usable: Callable[[_Passage], bool]
    ) -> list[_Step] | None:
        """The quickest journey with the walks as known so far (Dijkstra's), to the first of
        the `aims` it reaches. One walks to a landing to take what it is the landing of,
        never on to another: a node is reached walking or not (the start, or off a stairs, a
        ramp or an elevator)."""
        nodes = trip.nodes
        ends: dict[tuple[str, int], list[int]] = {}
        for g in aims:
            ends.setdefault((nodes[g].floor, nodes[g].island), []).append(g)
        first = (s, False)
        cost = {first: 0.0}
        came: dict[tuple[int, bool], tuple[tuple[int, bool], _Step]] = {}
        frontier = [(0.0, s, False)]
        while frontier:
            spent, u, walked = heapq.heappop(frontier)
            state = (u, walked)
            if u in aims:
                steps = []
                while state != first:
                    state, step = came[state]
                    steps.append(step)
                return steps[::-1]
            if spent > cost[state]:
                continue
            here = nodes[u]
            ahead: list[tuple[int, float, _Passage | None]] = []
            if not walked:
                nearby = self._groups.get((here.floor, here.island), [])
                ahead += [(v, self._cost(trip, u, v), None) for v in nearby if v != u]
                ahead += [
                    (g, self._cost(trip, u, g), None)
                    for g in ends.get((here.floor, here.island), [])
                    if g != u
                ]
            if u < len(self._nodes):
                for v, link in self._passages[u]:
                    if usable(link):
                        forward = link.a == u
                        ahead.append((v, link.seconds(forward, trip.pace), link))
            for v, seconds, passage in ahead:
                total = spent + seconds
                reached = (v, passage is None)
                if total < cost.get(reached, math.inf):
                    cost[reached] = total
                    came[reached] = (state, _Step(u, v, passage))
                    heapq.heappush(frontier, (total, v, passage is None))
        return None

    def _journey(
        self, trip: _Trip, steps: list[_Step], start: FloorPoint, goal: FloorPoint
    ) -> Journey:
        nodes = trip.nodes
        legs: list[WalkLeg | VerticalLeg] = []
        for step in steps:
            passage = step.passage
            if passage is None:
                walk = self._known(trip, step.u, step.v)  # all worked out, by now
                if isinstance(walk, _Walk) and walk.length > 0:
                    legs.append(
                        WalkLeg(
                            floor=nodes[step.u].floor,
                            points=walk.points if step.u < step.v else walk.points[::-1],
                            length=round(walk.length, 2),
                            seconds=round(walk.length / trip.pace, 1),
                        )
                    )
                continue
            forward = passage.a == step.u
            heights = passage.heights
            top = heights[-1]
            legs.append(
                VerticalLeg(
                    kind=passage.kind,
                    vertical=passage.vertical,
                    floor=nodes[step.u].floor,
                    to=nodes[step.v].floor,
                    points=passage.line if forward else passage.line[::-1],
                    z=tuple(
                        round(h if forward else h - top, 3) + 0.0
                        for h in (heights if forward else heights[::-1])
                    ),
                    length=round(passage.length, 2),
                    seconds=round(passage.seconds(forward, trip.pace), 1),
                    capacity=passage.capacity if passage.kind == "elevator" else None,
                )
            )
        walked = sum(leg.length for leg in legs if leg.kind != "elevator")
        return Journey(
            start=start,
            goal=goal,
            legs=tuple(legs),
            length=round(walked, 2),
            seconds=round(sum(leg.seconds for leg in legs), 1),
        )


def climb_knots(
    line: Sequence[Vec2], slopes: Sequence[Slope], rise: float
) -> tuple[tuple[float, float], ...]:
    """How high a stairs' or a ramp's line is along it: (metres along it, height) where its
    flights or runs start and end, climbing along them and level between them; evenly up to
    `rise` when it has none (drawn flat). `height_at` reads it."""
    at = [0.0]
    for a, b in itertools.pairwise(line):
        at.append(at[-1] + math.dist(a, b))
    total = at[-1]

    def along(point: Vec2, after: float) -> float | None:
        """How far along the line a point of it is, not before `after`."""
        for n, (a, b) in enumerate(itertools.pairwise(line)):
            size = at[n + 1] - at[n]
            if at[n + 1] < after - 1e-6 or size <= 0:
                continue
            t = ((point[0] - a[0]) * (b[0] - a[0]) + (point[1] - a[1]) * (b[1] - a[1])) / size
            t = min(max(t, 0.0), size)
            on = (a[0] + (b[0] - a[0]) * t / size, a[1] + (b[1] - a[1]) * t / size)
            if math.dist(on, point) < 0.01 and at[n] + t >= after - 1e-6:
                return at[n] + t
        return None

    knots = [(0.0, 0.0)]
    for start, end, base, top in slopes:
        first = along(start, knots[-1][0])
        last = along(end, first) if first is not None else None
        if first is not None and last is not None and last > first:
            knots += [(first, base), (last, top)]
    knots.append((total, knots[-1][1] if len(knots) > 1 else rise))  # none: evenly
    return tuple(knots)


def height_at(knots: Sequence[tuple[float, float]], distance: float) -> float:
    """How high a line is `distance` metres along it (`climb_knots`)."""
    for (d0, z0), (d1, z1) in itertools.pairwise(knots):
        if d0 - 1e-9 <= distance <= d1 + 1e-9:
            return z0 if d1 - d0 <= 1e-9 else z0 + (z1 - z0) * (distance - d0) / (d1 - d0)
    return knots[-1][1] if distance > 0 else knots[0][1]


def along_line(line: Sequence[Vec2], point: Vec2) -> float:
    """How far along a line the point of it nearest `point` is."""
    best, gone, found = math.inf, 0.0, 0.0
    for a, b in itertools.pairwise(line):
        size = math.dist(a, b)
        if size > 0:
            t = ((point[0] - a[0]) * (b[0] - a[0]) + (point[1] - a[1]) * (b[1] - a[1])) / size
            t = min(max(t, 0.0), size)
            on = (a[0] + (b[0] - a[0]) * t / size, a[1] + (b[1] - a[1]) * t / size)
            if (away := math.dist(on, point)) < best:
                best, found = away, gone + t
        gone += size
    return found


def _climb(
    line: Sequence[Vec2], slopes: Sequence[Slope], rise: float
) -> tuple[tuple[Vec2, ...], tuple[float, ...]]:
    """A stairs' or a ramp's line from its foot to its top, with the points where its
    flights or runs start and end, and how high each point is (`climb_knots`)."""
    at = [0.0]
    for a, b in itertools.pairwise(line):
        at.append(at[-1] + math.dist(a, b))
    knots = climb_knots(line, slopes, rise)

    def point(distance: float) -> Vec2:
        for n, (a, b) in enumerate(itertools.pairwise(line)):
            if distance <= at[n + 1] + 1e-9 and at[n + 1] > at[n]:
                t = (distance - at[n]) / (at[n + 1] - at[n])
                return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        return line[-1]

    marks = sorted({*at, *(d for d, _ in knots)})
    points: list[Vec2] = []
    heights: list[float] = []
    for distance in marks:
        here = _mm(point(distance))
        if points and math.dist(points[-1], here) < 1e-3:
            continue
        points.append(here)
        heights.append(round(height_at(knots, distance), 3) + 0.0)
    return tuple(points), tuple(heights)


def _mm(p: Vec2) -> Vec2:
    return (round(p[0], 3) + 0.0, round(p[1], 3) + 0.0)


def _length(points: Iterable[Vec2]) -> float:
    return sum(math.dist(p, q) for p, q in itertools.pairwise(points))
