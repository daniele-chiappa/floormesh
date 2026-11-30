"""Straight routes of cables (ADR-0021): through the waypoints, floor by floor."""

import itertools
import json
import math
import time
from pathlib import Path

import pytest
import shapely
from shapely.geometry import LineString

from floormesh.core.links import LinkSegment, RoutePolicy, Waypoint
from floormesh.links.routing import (
    Anchor,
    Hop,
    RoutingGraph,
    Tray,
    along_walls,
    build_route,
    obstacles_of,
    stops_of,
    straight_route,
)
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.manifest import SiteManifest
from floormesh.mapping.sitedir import load_site_directory

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


def test_a_route_runs_from_end_to_end_through_the_waypoints() -> None:
    route = straight_route(
        Anchor(0, 0, 0.1234567, "A1"),
        Anchor(10, 8, 3, "A1"),
        [Waypoint(at=(0, 0, 3)), Waypoint(at=(10, 0, 3)), Waypoint(at=(10, 0, 3))],
    )
    assert route.segments == (
        LinkSegment(floor="A1", points=((0, 0, 0.123), (0, 0, 3), (10, 0, 3), (10, 8, 3))),
    )
    assert route.length == pytest.approx(2.877 + 10 + 8)  # a repeated waypoint adds nothing
    assert route.problem is None


def test_a_route_goes_floor_by_floor_and_says_what_is_wrong() -> None:
    risers = straight_route(
        Anchor(0, 0, 0, "A1"),
        Anchor(5, 5, 0, "A2"),
        [Waypoint(at=(1, 0, 0)), Waypoint(at=(1, 0, 0), floor="A2")],
    )
    assert [s.floor for s in risers.segments] == ["A1", "A2"]
    assert risers.problem is None

    # To another floor: up where the cable leaves, then on; a segment of no length below.
    risen = straight_route(Anchor(0, 0, 0, "A1"), Anchor(5, 5, 0, "A2"))
    assert risen.problem is None
    assert [(s.floor, s.points) for s in risen.segments] == [
        ("A1", ((0, 0, 0), (0, 0, 0))),
        ("A2", ((0, 0, 0), (5, 5, 0))),
    ]
    dangling = straight_route(Anchor(0, 0, 0, "A1"), None)
    assert (dangling.segments, dangling.length, dangling.problem) == ((), 0.0, "dangling")
    here = straight_route(Anchor(1, 1, 0, "A1"), Anchor(1, 1, 0, "A1"))
    assert here.segments == (LinkSegment(floor="A1", points=((1, 1, 0), (1, 1, 0))),)
    assert (here.length, here.problem) == (0, None)


# --- automatic routes ------------------------------------------------------------------


def room_with_a_door() -> RoutingGraph:
    """20 by 10 m, cut in two by a wall at x = 10 with a door from y = 7 to 8."""
    wall_low = shapely.box(9.9, 0, 10.1, 7)
    wall_high = shapely.box(9.9, 8, 10.1, 10)
    return RoutingGraph([wall_low, wall_high], 0.1, floor=shapely.box(0, 0, 20, 10))


def test_automatic_routes_go_through_doors_along_walls() -> None:
    graph = room_with_a_door()
    path = graph.route((2, 2), (18, 2))
    assert path is not None
    line = LineString([(2, 2), *path, (18, 2)])
    assert line.intersects(shapely.box(9.8, 7, 10.2, 8))  # through the door
    assert not line.intersects(shapely.box(9.95, 0, 10.05, 6.9))  # not through the wall
    assert graph.route((2, 2), (18, 2)) == path  # the same every time
    assert room_with_a_door().route((2, 2), (18, 2)) == path

    orthogonal = graph.route((2, 2), (18, 2), orthogonal=True)
    assert orthogonal is not None
    points = [(2, 2), *orthogonal, (18, 2)]
    assert all(p[0] == q[0] or p[1] == q[1] for p, q in itertools.pairwise(points))

    assert graph.route((2, 2), (8, 6), prefer="any") == []  # in sight: straight
    assert graph.route((2, 2), (25, 2)) is None  # off the floor: no way


def test_routes_run_along_walls_rather_than_across_halls() -> None:
    graph = RoutingGraph([shapely.box(0, 9.9, 30, 10.1)], 0.1, floor=shapely.box(0, 0, 30, 10))
    along = graph.route((1, 9), (29, 9), prefer="walls")
    assert along is not None
    assert along == [(1.338, 9.8), (28.662, 9.8)]  # on the wall's face (9.9), 0.1 m off
    assert graph.route((1, 9), (29, 9), prefer="any") == []


def demo_floor() -> RoutingGraph:
    manifest, files = load_site_directory(DEMO)
    scene = SitePipeline().build(manifest, files).floors["A1"].scene
    obstacles, floor, trays = obstacles_of(scene)
    return RoutingGraph(obstacles, 0.1, floor=floor, trays=trays)


@pytest.mark.performance
def test_the_demo_cables_golden_routes_and_budget() -> None:
    graph = demo_floor()
    assert graph.route((2, 15), (30, 22)) == [(2.0, 16.0), (11.9, 20.7), (28.7, 20.7)]
    assert graph.route((58, 15), (50, 8)) == [(58.0, 16.0)]
    assert graph.route((2, 15), (10, 8), orthogonal=True) == [(2.0, 16.0), (10, 16.0)]
    # With a preference for trays, the fibre between the cabinets runs in the north one.
    hops = graph.plan((2, 15), (58, 15), prefer="trays")
    assert hops is not None
    assert [(h.x, h.y, h.tray) for h in hops] == [
        (2.0, 16.0, None),
        (2.0, 23.5, "tray-north"),
        (58.0, 23.5, "tray-north"),
        (58.0, 16.0, "tray-north"),
    ]
    assert all(type(h.x) is float for h in hops)
    # Every cable of the demo (six access points, the fibre between the cabinets) under 50 ms
    # of CPU: the time the work takes, not the time a busy machine (CI) makes it wait. A busy
    # machine still slows the work some, sharing its cores and caches: on a Ryzen 7 5700G,
    # about 19 ms, and 33 ms with all 16 threads busy; on 4 shared vCPUs it once took 50.06.
    access_points = [(10, 8), (30, 8), (50, 8), (10, 22), (30, 22), (50, 22)]
    best = math.inf
    for _ in range(5):
        start = time.thread_time()
        for ap in access_points:
            assert graph.route((2, 15) if ap[0] <= 30 else (58, 15), ap) is not None
        assert graph.route((2, 15), (58, 15)) is not None
        best = min(best, time.thread_time() - start)
    assert best < 0.050


def test_legs_are_automatic_or_straight_as_the_policy_and_waypoints_say() -> None:
    graph = room_with_a_door()

    def router(floor: str, a: tuple[float, float], b: tuple[float, float]) -> list[Hop] | None:
        return graph.plan(a, b)

    policy = RoutePolicy.model_validate(
        {"mode": "auto", "waypoints": [{"at": [15, 5, 2.8], "leg": "straight"}]}
    )
    stops = stops_of(Anchor(2, 2, 0, "A1"), Anchor(18, 2, 0, "A1"), policy)
    assert [s.leg for s in stops] == ["straight", "straight", "auto"]
    route = build_route(stops, router)
    points = route.segments[0].points
    assert points[0] == (2, 2, 0)
    assert points[1] == (15, 5, 2.8)  # straight to the waypoint, through the wall
    assert points[-1] == (18, 2, 0)
    assert build_route(stops).segments[0].points == ((2, 2, 0), (15, 5, 2.8), (18, 2, 0))


# --- trays -------------------------------------------------------------------------------


def hall_with_a_tray(
    **properties: object,
) -> tuple[list[shapely.Polygon], shapely.Polygon | None, list[Tray]]:
    """20 by 10 m with a tray along y = 5, from x = 2 to 18, hung at 3 m (0.1 m deep)."""
    features = [
        {
            "type": "Feature",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[0, 0], [20, 0], [20, 10], [0, 10], [0, 0]]],
            },
            "properties": {"layer": "floor", "generator": "floor", "id": "hall"},
        },
        {
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [[2, 5], [18, 5]]},
            "properties": {"layer": "trays", "generator": "tray", "id": "T1", **properties},
        },
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [1, 1]},
            "properties": {"layer": "trays", "generator": "tray", "id": "stray"},
        },
    ]
    data = json.dumps({"type": "FeatureCollection", "features": features}).encode()
    manifest = SiteManifest.model_validate(
        {"site": "s", "floors": [{"id": "A1", "sources": [{"file": "sketch/A1.geojson"}]}]}
    )
    build = SitePipeline().build(manifest, {"sketch/A1.geojson": data}).floors["A1"]
    assert any("trays are lines" in w for w in build.warnings)
    tray = next(p for p in build.scene.primitives if p.id == "T1")
    assert (tray.kind, tray.type) == ("tray", "extrusion")
    return obstacles_of(build.scene)


def test_trays_are_hung_boxes_that_cables_climb_to_run_in() -> None:
    obstacles, floor, trays = hall_with_a_tray()
    assert obstacles == []  # a tray is no obstacle
    assert [(t.id, t.z, list(t.path.coords)) for t in trays] == [("T1", 3.05, [(2, 5), (18, 5)])]

    graph = RoutingGraph(obstacles, 0.1, floor=floor, trays=trays)
    hops = graph.plan((2, 1), (18, 1), prefer="trays")
    assert hops is not None
    assert [(h.x, h.y, h.z, h.tray) for h in hops] == [
        (2, 5, 3.05, None),  # into the tray: the piece that stays in sight
        (18, 5, 3.05, "T1"),  # along it
    ]
    policy = RoutePolicy(mode="auto", prefer="trays")
    route = build_route(
        stops_of(Anchor(2, 1, 0, "A1"), Anchor(18, 1, 0, "A1"), policy),
        lambda floor, a, b: graph.plan(a, b, prefer="trays"),
    )
    assert [(s.tray, s.points) for s in route.segments] == [
        (None, ((2, 1, 0), (2, 1, 3.05), (2, 5, 3.05))),  # up, then to the tray
        ("T1", ((2, 5, 3.05), (18, 5, 3.05))),  # hidden by the tray unless selected
        (None, ((18, 5, 3.05), (18, 1, 3.05), (18, 1, 0))),  # out, above the end, down
    ]
    assert route.length == pytest.approx(2 * (3.05 + 4) + 16)
    # Without a preference for trays, the floor is shorter.
    assert graph.plan((2, 1), (18, 1), prefer="any") == []


def test_a_tray_has_its_own_size_and_height() -> None:
    _, _, trays = hall_with_a_tray(width=0.6, height=0.2, base_z=2.5)
    assert trays[0].z == pytest.approx(2.6)


def test_following_walls_runs_along_their_faces_the_shorter_way() -> None:
    wall = shapely.box(5, 0, 5.2, 8)  # the bottom end is nearer
    points = along_walls([wall], (2, 3), (8, 3), 0.1)
    assert points == [(4.9, 3), (4.9, -0.1), (5.3, -0.1), (5.3, 3)]
    other = shapely.box(10, 2, 10.2, 4)
    both = along_walls([wall, other], (2, 3), (15, 3), 0.1)
    assert both[:4] == points  # round the first, then on to the second
    assert all(x >= 9.9 for x, _ in both[-3:])


def test_a_riser_between_floors_counts_in_the_length() -> None:
    policy = RoutePolicy(
        waypoints=(Waypoint(at=(5, 0, 2.5)), Waypoint(at=(5, 0, 0.5), floor="A2")),
    )
    stops = stops_of(Anchor(0, 0, 0, "A1"), Anchor(5, 4, 0, "A2"), policy)
    without = build_route(stops)
    risen = build_route(stops, elevations={"A1": 0, "A2": 4})
    assert [s.floor for s in risen.segments] == ["A1", "A2"]
    # On A1 to the riser (5 m and 2.5 up), up from 2.5 m to 4.5 m, then on A2.
    assert risen.length == pytest.approx(without.length + 2.0)
