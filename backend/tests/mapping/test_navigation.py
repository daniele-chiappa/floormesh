"""Walking routes (ADR-0028): the walkable area, routes around obstacles, islands, checks."""

import heapq
import itertools
import math
import random
import statistics
import time
from typing import Any

import pytest
import shapely

from floormesh.core.phrases import Phrase
from floormesh.mapping.checks import scene_issues
from floormesh.mapping.manifest import Profile
from floormesh.mapping.navigation import NavGrid
from tests.mapping.test_checks import box, feature, rack, scene, wall


def zone(zone_id: str, rings: Any, **properties: Any) -> dict[str, Any]:
    polygon = {"type": "Polygon", "coordinates": rings}
    return feature(polygon, layer="zones", generator="zone", id=zone_id, **properties)


def door(door_id: str, a: tuple[float, float], b: tuple[float, float], kind: str = "door") -> Any:
    line = {"type": "LineString", "coordinates": [list(a), list(b)]}
    return feature(line, layer="openings", generator=kind, id=door_id, height=2.1)


HALL_WITH_A_DOOR = (
    wall("w-south", [[10, 0], [10, 4.4]]),
    wall("w-north", [[10, 5.6], [10, 10]]),
    wall("w-door", [[10, 4.4], [10, 5.6]]),  # cut by the door
    door("d1", (10, 4.5), (10, 5.5)),
)


def length(points: list[tuple[float, float]]) -> float:
    return sum(math.dist(p, q) for p, q in itertools.pairwise(points))


def test_routes_go_through_doors_and_around_racks() -> None:
    grid = NavGrid.from_scene(scene(*HALL_WITH_A_DOOR, rack("r1", box(4, 3, 6, 7))))
    route = grid.path((2, 5), (18, 5))
    assert route is not None
    assert (route[0], route[-1]) == ((2, 5), (18, 5))
    assert all(abs(x - 10) > 0.3 or 4.4 < y < 5.6 for x, y in route)  # through the door
    assert 17 < length(route) < 22  # around the rack, not much more
    assert all(not (3.6 < y < 7.4 and 3.6 < x < 6.4) for x, y in route)  # kept off the rack
    assert len(route) < 10  # pulled straight: a few corners, not one point a cell


def test_routes_keep_a_body_off_the_edges_of_walkways() -> None:
    corridor, branch = box(0, 4, 20, 7), box(14, 7, 17, 10)  # an L, 3 m wide
    grid = NavGrid.from_scene(
        scene(zone("corridor", corridor, type="walkway"), zone("branch", branch, type="walkway"))
    )
    route = grid.path((1, 5.5), (15.5, 9.5))
    assert route is not None
    inner = shapely.union_all([shapely.Polygon(corridor[0]), shapely.Polygon(branch[0])]).buffer(
        -0.1
    )
    assert all(inner.covers(shapely.Point(p)) for p in route[1:-1]), route  # turning, too
    # A door narrower than a body is squeezed through when going round is much longer.
    narrow = (
        wall("w-south", [[10, 0], [10, 4.75]]),
        wall("w-north", [[10, 5.25], [10, 10]]),
        wall("w-door", [[10, 4.75], [10, 5.25]]),
        door("d1", (10, 4.75), (10, 5.25)),
    )
    grid = NavGrid.from_scene(scene(*narrow))
    assert grid.walkable_at((10, 5))
    assert not _eroded_at(grid, (10, 5))  # no room for a body in it
    squeezed = grid.path((8, 5), (12, 5))
    assert squeezed is not None
    assert length(squeezed) < 5


def test_routes_keep_off_a_door_s_jambs() -> None:
    """Through a door a body keeps off its jambs, as off any wall: the route does not hug
    the corner of the opening (the demo's people did, 9 cm into the wall)."""
    wide = (
        wall("w-south", [[10, 0], [10, 4]]),
        wall("w-north", [[10, 6], [10, 10]]),
        wall("w-door", [[10, 4], [10, 6]]),
        door("d1", (10, 4), (10, 6)),
    )
    grid = NavGrid.from_scene(scene(*wide))
    for start, goal in (((2, 1), (18, 1)), ((2, 9), (18, 9)), ((9, 2), (11, 8))):
        route = grid.path(start, goal)
        assert route is not None
        through = [(x, y) for x, y in _along(route) if abs(x - 10) < 0.35]
        assert through, (start, goal)
        assert all(4.25 <= y <= 5.75 for _, y in through), (start, goal, route)


def test_routes_never_cut_into_a_wall_beside_a_narrow_passage() -> None:
    """A door split by a wall meeting it (the demo's main door): people squeeze through the
    half they need, by its jamb, but never into it. The grid's cells are a quarter of a
    metre, and a cell's corner may be in the wall: routes turn at the cells' middles."""
    built = scene(
        zone("south", box(0.4, 0.4, 20, 4.6), type="walkway"),
        zone("north", box(0.4, 5.4, 20, 10), type="walkway"),
        wall("w-west", [[0.4, 5], [10, 5]]),
        wall("w-east", [[12, 5], [20, 5]]),
        wall("w-door", [[10, 5], [12, 5]]),
        wall("w-split", [[11, 5.3], [11, 10]]),
        door("d1", (10, 5), (12, 5)),
    )
    walls = [shapely.Polygon(p.shape) for p in built.primitives if p.kind == "wall"]
    grid = NavGrid.from_scene(built)
    for start, goal in (((2, 2), (9, 8)), ((3, 1), (10.5, 9)), ((9.5, 2), (2, 9))):
        route = grid.path(start, goal)
        assert route is not None, (start, goal)
        cut = [p for p in _along(route) if any(w.contains(shapely.Point(p)) for w in walls)]
        assert cut == [], (start, goal, route)


def _along(route: list[tuple[float, float]], step: float = 0.02) -> list[tuple[float, float]]:
    """Points along a route, `step` apart."""
    points = []
    for (x0, y0), (x1, y1) in itertools.pairwise(route):
        n = max(1, math.ceil(math.dist((x0, y0), (x1, y1)) / step))
        points += [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(n + 1)]
    return points


def _eroded_at(grid: NavGrid, point: tuple[float, float]) -> bool:
    _, labels = grid.roomy
    return bool(labels[grid.cell_of(point)] > 0)


def test_windows_let_no_one_through() -> None:
    windowed = (*HALL_WITH_A_DOOR[:3], door("win", (10, 4.5), (10, 5.5), kind="window"))
    grid = NavGrid.from_scene(scene(*windowed))
    assert grid.path((2, 5), (18, 5)) is None
    assert grid.islands == 2
    assert not grid.reachable((2, 5), (18, 5))


def test_on_walkways_only_with_their_amenities() -> None:
    grid = NavGrid.from_scene(
        scene(
            zone("corridor", box(0, 4, 20, 6), type="walkway"),
            zone("toilet", box(16, 6, 20, 10), type="amenity", amenity="toilet", name="WC"),
        )
    )
    [toilet] = grid.amenities
    assert (toilet.id, toilet.kind, toilet.name) == ("toilet", "toilet", "WC")
    assert grid.walkways == ("corridor",)
    assert not grid.walkable_at((5, 8))  # off the corridor
    route = grid.path((1, 5), toilet.centre)
    assert route is not None
    assert all(y <= 6 or x >= 16 for x, y in route)  # along the corridor, then in
    assert grid.path((5, 8.5), (1, 5)) is not None  # a start near the corridor: from it


@pytest.mark.parametrize("far", [(5, 20), (-10, 5)])
def test_starts_far_off_the_walkable_area_have_no_route(far: tuple[float, float]) -> None:
    grid = NavGrid.from_scene(scene(zone("corridor", box(0, 4, 20, 6), type="walkway")))
    assert grid.path(far, (1, 5)) is None


def test_what_stands_above_head_height_is_no_obstacle() -> None:
    beam = rack("beam", box(4, 0, 6, 10), base_z=2.2, height=0.3)
    grid = NavGrid.from_scene(scene(beam))
    route = grid.path((2, 5), (8, 5))
    assert route is not None
    assert len(route) == 2  # straight under it


def test_checks_report_walkways_apart_and_amenities_out_of_reach() -> None:
    issues = scene_issues(
        scene(
            zone("west", box(0, 4, 11, 6), type="walkway"),
            zone("east", box(14, 4, 20, 6), type="walkway"),  # nothing joins it
            zone("coffee", box(0, 6, 3, 9), type="amenity", amenity="coffee"),
            zone("muster", box(15, 6, 17, 8), type="amenity", amenity="muster_point"),
            rack("in-the-way", box(0, 6, 3, 9)),  # fills the coffee corner
        )
    )
    found = {(i.code, i.ids): i.message for i in issues if i.code != "outside-floor"}
    assert found[("walkways-apart", ("east",))] == (
        "the walkable area is in 2 parts nothing connects: east cannot be reached from the rest"
    )
    assert found[("amenity-unreachable", ("coffee",))] == "coffee coffee: people cannot get in"
    assert found[("amenity-unreachable", ("muster",))] == (
        "muster_point muster: it is apart from the rest"
    )
    phrases = {i.ids: i.phrase for i in issues if i.code != "outside-floor"}
    assert phrases[("east",)] == Phrase(
        key="check.walkwaysApart.unreached", params={"n": 2, "walkways": "east"}
    )
    assert phrases[("muster",)] == Phrase(
        key="check.amenityUnreachable.apart", params={"kind": "muster_point", "amenity": "muster"}
    )
    assert scene_issues(scene(*HALL_WITH_A_DOOR)) == []  # no walkways: nothing to check


@pytest.mark.performance
def test_a_route_across_a_large_warehouse_takes_under_50_ms() -> None:
    """Iteration 9's performance criterion: 200 m by 100 m, rows of racks, cross aisles."""
    ground = feature(
        {"type": "Polygon", "coordinates": box(0, 0, 200, 100)},
        layer="floor", generator="floor", id="ground",
    )  # fmt: skip
    racks = [
        rack(f"r-{column}-{row}", box(x, y, x + 1.2, y + 20))
        for column, x in enumerate(range(6, 194, 4))
        for row, y in enumerate((8, 40, 72))
    ]
    grid = NavGrid.from_scene(scene(ground, *racks, floor=False))
    assert grid.islands == 1
    trips = [((1, 1), (199, 99)), ((1, 99), (199, 1)), ((5, 50), (195, 30)), ((100, 1), (100, 99))]
    for start, goal in trips:
        best = math.inf
        for _ in range(3):
            began = time.thread_time()  # the work's time, not a busy machine's wait
            route = grid.path(start, goal)
            best = min(best, time.thread_time() - began)
        assert route is not None
        assert best < 0.05, f"{start} → {goal}: {best * 1000:.0f} ms"


def _on_walkable(grid: NavGrid, point: tuple[float, float]) -> bool:
    """On a walkable cell, or on the edge of one (where a route turns at a corner)."""
    x = (point[0] - grid.origin[0]) / grid.cell
    y = (point[1] - grid.origin[1]) / grid.cell
    near = {
        (math.floor(y + dy), math.floor(x + dx)) for dx in (-1e-6, 1e-6) for dy in (-1e-6, 1e-6)
    }
    return any(grid._open(row, col) for row, col in near)


def _octile(grid: NavGrid, a: tuple[int, int], b: tuple[int, int]) -> float:
    """The length of the shortest way from cell to cell in eight directions (never through
    a corner), in metres: a route pulled taut is no longer."""

    def estimate(row: int, col: int) -> float:
        dr, dc = abs(row - b[0]), abs(col - b[1])
        return max(dr, dc) + (math.sqrt(2) - 1) * min(dr, dc)

    cost, frontier = {a: 0.0}, [(estimate(*a), 0.0, a)]
    while frontier:
        _, spent, (row, col) = heapq.heappop(frontier)
        if (row, col) == b:
            return spent * grid.cell
        if spent > cost[(row, col)]:
            continue
        for dr, dc in itertools.product((-1, 0, 1), repeat=2):
            r, c = row + dr, col + dc
            if (dr or dc) and grid._open(r, c) and grid._open(row, c) and grid._open(r, col):
                total = spent + math.hypot(dr, dc)
                if total < cost.get((r, c), math.inf):
                    cost[(r, c)] = total
                    heapq.heappush(frontier, (total + estimate(r, c), total, (r, c)))
    return math.inf


@pytest.mark.parametrize("seed", range(6))
def test_routes_stay_on_the_walkable_area_among_random_obstacles(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311
    ground = feature(
        {"type": "Polygon", "coordinates": box(0, 0, 40, 25)},
        layer="floor", generator="floor", id="ground",
    )  # fmt: skip
    obstacles = []
    for n in range(25):
        x, y = rng.uniform(0, 36), rng.uniform(0, 22)
        obstacles.append(rack(f"r{n}", box(x, y, x + rng.uniform(0.3, 4), y + rng.uniform(0.3, 3))))
    grid = NavGrid.from_scene(scene(ground, *obstacles, floor=False))
    found, ratios = 0, []
    for _ in range(40):
        a, b = (rng.uniform(0, 40), rng.uniform(0, 25)), (rng.uniform(0, 40), rng.uniform(0, 25))
        route = grid.path(a, b)
        assert (route is not None) == (grid.nearest(a) is not None and grid.reachable(a, b))
        if route is None:
            continue
        found += 1
        assert length(route) >= math.dist(route[0], route[-1]) - 1e-9
        start, goal = grid.nearest(a), grid.nearest(b)
        assert start is not None
        assert goal is not None
        ratios.append(length(route) / max(_octile(grid, start, goal), 1.0))
        for p, q in itertools.pairwise(route):
            steps = max(1, math.ceil(math.dist(p, q) / 0.05))
            for n in range(steps + 1):
                t = n / steps
                point = (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)
                if n in (0, steps) and point in (route[0], route[-1]):
                    continue  # a start or an end off the area, as asked
                assert _on_walkable(grid, point), (seed, a, b, point)
    assert found > 10
    # Pulled taut, routes are about as short as the best in eight directions, often less.
    assert statistics.median(ratios) < 1
    assert max(ratios) < 1.15  # up to 5% for room from the edges, and the openings' guess


# --- vehicles (ADR-0066) ------------------------------------------------------------------


def vehicle(width: float, length: float = 1.2) -> Profile:
    return Profile(id=f"agv-{width}", width=width, length=length)


class TestVehicles:
    def test_a_vehicle_goes_on_its_lanes_where_the_floor_has_some(self) -> None:
        lane = zone("lane", box(0, 4, 20, 6), type="agv")
        aisle = zone("aisle", box(0, 7, 20, 9), type="walkway")
        drawn = scene(lane, aisle)

        agv = NavGrid.from_scene(drawn, profile=vehicle(0.8))
        people = NavGrid.from_scene(drawn)

        assert agv.profile == "agv-0.8"
        assert agv.walkways == ("lane",)
        assert agv.walkable_at((10, 5))
        assert not agv.walkable_at((10, 8))
        assert people.walkable_at((10, 8))
        assert not people.walkable_at((10, 5))
        assert people.profile is None
        # Without lanes, wherever there is floor, as people without walkways.
        assert NavGrid.from_scene(scene(aisle), profile=vehicle(0.8)).walkable_at((10, 2))

    def test_a_vehicle_keeps_half_its_width_and_its_margin_from_walls(self) -> None:
        drawn = scene(wall("w", [[12, 0], [12, 10]]))  # 0.2 m thick: faces at 11.9 and 12.1

        wide = NavGrid.from_scene(drawn, profile=vehicle(1.6))  # 0.9 m from them
        people = NavGrid.from_scene(drawn)  # 0.4 m

        assert people.walkable_at((12.875, 5))
        assert not wide.walkable_at((12.875, 5))
        assert wide.walkable_at((13.125, 5))

    def test_a_vehicle_goes_through_the_openings_it_fits(self) -> None:
        # The hall's door is 1 m wide: an AGV 0.8 m wide fits, with 0.1 m a side.
        fits = NavGrid.from_scene(scene(*HALL_WITH_A_DOOR), profile=vehicle(0.8))
        too_wide = NavGrid.from_scene(scene(*HALL_WITH_A_DOOR), profile=vehicle(0.9))

        route = fits.path((2, 5), (18, 5))
        assert route is not None
        assert all(abs(x - 10) > 0.5 or 4.9 < y < 5.1 for x, y in route)  # its middle
        assert too_wide.path((2, 5), (18, 5)) is None
        assert NavGrid.from_scene(scene(*HALL_WITH_A_DOOR)).path((2, 5), (18, 5)) is not None
        gate = (
            wall("w-south", [[10, 0], [10, 4]]),
            wall("w-north", [[10, 6], [10, 10]]),
            wall("w-gate", [[10, 4], [10, 6]]),
            door("g1", (10, 4), (10, 6), kind="sectional-door"),
        )
        assert NavGrid.from_scene(scene(*gate), profile=vehicle(1.6)).path((2, 5), (18, 5))
