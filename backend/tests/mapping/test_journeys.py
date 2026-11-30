"""Journeys between floors (ADR-0065): the floors' grids joined by their stairs, ramps and
elevators."""

import math
import time
from collections.abc import Sequence
from typing import Any

import pytest

from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.journeys import (
    LIFT_WAIT,
    STAIRS_DOWN,
    STAIRS_UP,
    WALK,
    Avoid,
    FloorPoint,
    Journey,
    Journeys,
    VerticalLeg,
    _Trip,
)
from floormesh.mapping.manifest import Profile, SiteManifest
from floormesh.mapping.navigation import NavGrid
from floormesh.mapping.profiles import BUILT_IN
from tests.mapping.test_verticals import (
    THREE,
    building,
    collection,
    line,
    manifest,
    polygon,
    shaft,
    stairs,
)

type Points = Sequence[Sequence[float]]


def grids(site: SiteManifest, files: dict[str, bytes]) -> list[NavGrid]:
    built = SitePipeline().build(site, files)
    return [NavGrid.from_scene(floor.scene) for floor in built.floors.values()]


def floors(**sketches: Sequence[dict[str, Any]]) -> dict[str, bytes]:
    """Each floor's sketch: the test building, and what is said."""
    return {
        f"sketch/{floor}.geojson": collection(building(floor), *sketches.get(floor, ()))
        for floor in ("F0", "F1", "F2")
    }


def at(floor: str, x: float, y: float) -> FloorPoint:
    return FloorPoint(floor=floor, x=x, y=y)


def kinds(journey: Journey | None) -> list[str]:
    assert journey is not None
    return [f"{leg.kind}:{leg.floor}" for leg in journey.legs]


def wall(wall_id: str, points: Points) -> dict[str, Any]:
    return line(points, layer="walls", generator="wall", id=wall_id)


DESK = at("F1", 18, 2)
MUSTER = at("F0", 1, 11)


class TestGrids:
    def test_stairs_and_shafts_are_not_walked_across_but_their_landings_are(self) -> None:
        f0, f1, f2 = grids(THREE, floors(F0=[stairs(), shaft(to="F2")]))

        assert not f0.walkable_at((4.5, 2))  # on the flight
        assert not f1.walkable_at((4.5, 2))  # in its void
        assert not f0.walkable_at((16, 9))  # in the shaft
        assert not f2.walkable_at((16, 9))
        on, off = (1.7, 2.0), (7.62, 2.0)  # 30 cm before its foot, past its top
        assert f0.walkable_at(on)
        assert f1.walkable_at(off)
        assert f0.walkable_at((16, 7.5))  # waiting for the car
        assert f2.walkable_at((16, 7.5))
        assert [(end.kind, end.point) for end in f1.verticals] == [
            ("stairs", off),
            ("elevator", (16.0, 7.5)),
        ]
        assert f0.verticals[0].to == "F1"
        assert f0.verticals[0].line == ((2.0, 2.0), (7.32, 2.0))

    def test_voids_are_not_walked_across_on_walkways_either(self) -> None:
        aisle = polygon(
            [[0.5, 0.5], [19.5, 0.5], [19.5, 3.5], [0.5, 3.5]],
            layer="zones", generator="zone", id="aisle", type="walkway",
        )  # fmt: skip
        _, f1, _ = grids(THREE, floors(F0=[stairs()], F1=[aisle]))

        assert f1.walkways == ("aisle",)
        assert not f1.walkable_at((4.5, 2))
        assert f1.walkable_at((1, 2))
        assert f1.walkable_at((8, 2))


class TestJourneys:
    def test_from_a_desk_upstairs_down_the_stairs_to_the_muster_point(self) -> None:
        journeys = Journeys(grids(THREE, floors(F0=[stairs(), shaft(to="F2")])))

        found = journeys.journey(DESK, MUSTER)

        assert kinds(found) == ["walk:F1", "stairs:F1", "walk:F0"]
        assert found is not None
        walk, down, out = found.legs
        assert isinstance(down, VerticalLeg)
        assert (walk.points[0], walk.points[-1]) == ((18, 2), (7.62, 2.0))
        assert (down.kind, down.vertical, down.floor, down.to) == ("stairs", "st1", "F1", "F0")
        assert down.points == ((7.62, 2.0), (7.32, 2.0), (2.0, 2.0), (1.7, 2.0))
        assert down.length == pytest.approx(5.92)
        assert down.seconds == pytest.approx(5.92 / STAIRS_DOWN, abs=0.05)
        assert out.points[-1] == (1, 11)
        assert found.length == pytest.approx(walk.length + down.length + out.length, abs=0.01)
        assert found.seconds == pytest.approx(sum(leg.seconds for leg in found.legs), abs=0.01)
        assert walk.seconds == pytest.approx(walk.length / WALK, abs=0.05)
        up = journeys.journey(MUSTER, DESK)
        assert kinds(up) == ["walk:F0", "stairs:F0", "walk:F1"]
        assert up is not None
        assert up.legs[1].seconds == pytest.approx(5.92 / STAIRS_UP, abs=0.05)

    def test_avoiding_elevators_or_stairs(self) -> None:
        journeys = Journeys(grids(THREE, floors(F0=[stairs(), shaft(to="F2")])))
        top = at("F2", 18, 2)

        assert kinds(journeys.journey(top, MUSTER)) == ["walk:F2", "elevator:F2", "walk:F0"]
        assert journeys.journey(top, MUSTER, avoid=["elevators"]) is None  # no stairs from F2
        assert "elevator:F1" not in kinds(journeys.journey(DESK, MUSTER, avoid=["elevators"]))
        found = journeys.journey(DESK, MUSTER, avoid=["stairs"])
        assert kinds(found) == ["walk:F1", "elevator:F1", "walk:F0"]
        assert found is not None
        lift = found.legs[1]
        assert isinstance(lift, VerticalLeg)
        assert (lift.vertical, lift.to, lift.length) == ("lift", "F0", 3.5)
        assert lift.seconds == LIFT_WAIT + 3.5
        assert journeys.journey(DESK, MUSTER, avoid=["stairs", "elevators"]) is None

    def test_a_ramp_too_steep_for_a_wheelchair_is_avoided_with_stairs(self) -> None:
        def ramp(**properties: Any) -> dict[str, Any]:
            run: Points = [[2, 6], [2.5, 6]]
            return line(run, layer="ramps", generator="ramp", id="r1", width=1.5, **properties)

        site = manifest(("F0", 0.0), ("F1", 0.5))
        ground = {f"sketch/{f}.geojson": collection(building(f)) for f in ("F0", "F1")}

        def journey(drawn: dict[str, Any], avoid: Sequence[Avoid]) -> Journey | None:
            files = {**ground, "sketch/F0.geojson": collection(building("F0"), drawn)}
            return Journeys(grids(site, files)).journey(
                at("F0", 10, 10), at("F1", 10, 2), avoid=avoid
            )

        steep = ramp(max_slope=1)  # 0.5 m in 0.5 m: for vehicles
        assert kinds(journey(steep, [])) == ["walk:F0", "ramp:F0", "walk:F1"]
        assert journey(steep, ["stairs"]) is None
        gentle = line([[2, 6], [8.6, 6]], layer="ramps", generator="ramp", id="r1")
        assert kinds(journey(gentle, ["stairs"])) == ["walk:F0", "ramp:F0", "walk:F1"]

    def test_on_one_floor_the_way_may_go_by_another(self) -> None:
        # A wall across the ground floor, no door: up the stairs, down the elevator.
        across = wall("across", [[12, 0], [12, 12]])
        journeys = Journeys(grids(THREE, floors(F0=[stairs(), shaft(to="F2"), across])))
        west, east = at("F0", 1, 11), at("F0", 19, 2)

        assert kinds(journeys.journey(west, at("F0", 3, 11))) == ["walk:F0"]
        assert kinds(journeys.journey(west, east)) == [
            "walk:F0", "stairs:F0", "walk:F1", "elevator:F1", "walk:F0",
        ]  # fmt: skip
        assert journeys.journey(west, east, floors=["F0", "F2"]) is None
        assert journeys.journey(west, at("F9", 1, 1)) is None
        assert journeys.journey(west, at("F0", 300, 300)) is None

    def test_exact_journeys_are_the_quickest_and_guessed_ones_close(self) -> None:
        """Every walk between landings worked out first: the same journeys as the lazy
        search's, exact; guessed ones as quick here."""
        second = line([[13, 6], [18.32, 6]], layer="stairs", generator="stairs", id="st2")
        site = grids(THREE, floors(F0=[stairs(), shaft(to="F2"), second]))
        trips = [
            (at("F1", 18, 2), at("F0", 1, 11)),
            (at("F1", 10, 10), at("F0", 19, 11)),
            (at("F2", 1, 1), at("F0", 12, 6)),
            (at("F0", 19, 1), at("F1", 1, 11)),
        ]
        for start, goal in trips:
            lazy = Journeys(site, exact=True)
            full = Journeys(site, exact=True)
            nodes = full._nodes
            for u in range(len(nodes)):
                for v in range(u + 1, len(nodes)):
                    if (nodes[u].floor, nodes[u].island) == (nodes[v].floor, nodes[v].island):
                        full._walk(_Trip(nodes, {}, {}), u, v)
            found, best = lazy.journey(start, goal), full.journey(start, goal)
            guessed = Journeys(site).journey(start, goal)
            assert found is not None
            assert best is not None
            assert guessed is not None
            assert found.seconds == pytest.approx(best.seconds, abs=0.11)
            assert guessed.seconds == pytest.approx(best.seconds, abs=0.11)
            assert len(lazy._walks) < len(full._walks)


def bench_site(door_width: float | None = None) -> tuple[SiteManifest, dict[str, bytes]]:
    """Three warehouse floors of 200 m by 100 m (rows of racks, cross aisles), 4 m apart;
    ten flights of stairs up from each of the lower two, in the cross aisles, and four
    elevators from the ground floor to the top, in the aisles along the long walls (their
    landing doors `door_width` wide, 0.9 m unless said)."""
    site = SiteManifest.model_validate(
        {
            "site": "bench",
            "floors": [
                {"id": f, "elevation": 4.0 * n, "sources": [{"file": f"sketch/{f}.geojson"}]}
                for n, f in enumerate(("F0", "F1", "F2"))
            ],
        }
    )

    def box(x0: float, y0: float, x1: float, y1: float) -> Points:
        return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]

    def sketch(floor: str, *extra: dict[str, Any]) -> bytes:
        ground = polygon(box(0, 0, 200, 100), layer="floor", generator="floor", id="ground")
        racks = [
            polygon(box(x, y, x + 1.2, y + 20), layer="racks", generator="rack", id=f"r-{x}-{y}")
            for x in range(6, 194, 4)
            for y in (8, 40, 72)
        ]
        return collection(ground, *racks, *extra)

    def flights(y: float) -> list[dict[str, Any]]:
        return [
            line([[x, y], [x + 6.2, y]], layer="stairs", generator="stairs", id=f"st-{x}")
            for x in range(10, 200, 19)
        ]

    doors = {} if door_width is None else {"door_width": door_width}
    lifts = [
        polygon(box(x, y, x + 2, y + 2), layer="elevators", generator="elevator",
                id=f"lift-{x}-{y}", to="F2", **doors)
        for x in (60, 140)
        for y in (3, 95)
    ]  # fmt: skip
    return site, {
        "sketch/F0.geojson": sketch("F0", *flights(34), *lifts),
        "sketch/F1.geojson": sketch("F1", *flights(66)),
        "sketch/F2.geojson": sketch("F2"),
    }


@pytest.mark.performance
def test_a_journey_across_three_large_floors_takes_under_50_ms() -> None:
    """Iteration 20's performance criterion: three floors of 200 m by 100 m, 20 stairs and
    4 elevators; each journey on a graph that knows no walk yet."""
    site, files = bench_site()
    floors_ = grids(site, files)
    for grid in floors_:
        assert grid.islands == 1
        grid.path((1, 1), (199, 99))  # its meshes built, as the service's are after a while
    assert sum(len(grid.verticals) for grid in floors_) == 2 * 20 + 3 * 4
    trips: list[tuple[FloorPoint, FloorPoint, tuple[Avoid, ...]]] = [
        (at("F2", 1, 1), at("F0", 199, 99), ()),
        (at("F2", 1, 1), at("F0", 199, 99), ("elevators",)),
        (at("F2", 100, 50), at("F0", 100, 50), ("stairs",)),
        (at("F0", 5, 50), at("F2", 195, 30), ()),
        (at("F1", 1, 99), at("F1", 199, 1), ()),
    ]
    exact = Journeys(floors_, exact=True)
    for start, goal, avoid in trips:
        best = math.inf
        found = None
        for _ in range(3):
            journeys = Journeys(floors_)
            began = time.thread_time()  # the work's time, not a busy machine's wait
            found = journeys.journey(start, goal, avoid=avoid)
            best = min(best, time.thread_time() - began)
        quickest = exact.journey(start, goal, avoid=avoid)
        assert found is not None
        assert quickest is not None
        assert quickest.seconds <= found.seconds <= quickest.seconds * 1.05
        if "elevators" in avoid:
            assert all(leg.kind != "elevator" for leg in found.legs)
        if "stairs" in avoid:
            assert [leg.kind for leg in found.legs] == ["walk", "elevator", "walk"]
        assert best < 0.05, f"{start} → {goal} {avoid}: {best * 1000:.0f} ms"


@pytest.mark.performance
def test_a_vehicle_s_journey_across_three_large_floors_takes_under_50_ms_too() -> None:
    """Iteration 21: an AGV 0.8 m wide on the same floors, its own grids, by the elevators
    (their doors 1.2 m wide), never the stairs."""
    site, files = bench_site(door_width=1.2)
    built = SitePipeline().build(site, files)
    floors_ = [NavGrid.from_scene(floor.scene, profile=AGV) for floor in built.floors.values()]
    for grid in floors_:
        assert grid.islands == 1  # 2.8 m aisles: 1.8 m for its middle
        grid.path((1, 1), (199, 99))
    trips = [
        (at("F2", 1, 1), at("F0", 199, 99)),
        (at("F0", 5, 50), at("F2", 195, 30)),
        (at("F2", 100, 50), at("F1", 100, 50)),
    ]
    exact = Journeys(floors_, exact=True)
    for start, goal in trips:
        best = math.inf
        found = None
        for _ in range(3):
            journeys = Journeys(floors_)
            began = time.thread_time()
            found = journeys.journey(start, goal, profile=AGV)
            best = min(best, time.thread_time() - began)
        quickest = exact.journey(start, goal, profile=AGV)
        assert found is not None
        assert quickest is not None
        assert quickest.seconds <= found.seconds <= quickest.seconds * 1.05
        assert [leg.kind for leg in found.legs] == ["walk", "elevator", "walk"]
        assert best < 0.05, f"{start} → {goal}: {best * 1000:.0f} ms"


def test_the_nearest_of_several_goals_by_the_way_there() -> None:
    """One search to whichever goal is the quickest: from the top of the stairs, down them
    to a point near their foot, rather than across the floor."""
    journeys = Journeys(grids(THREE, floors(F0=[stairs(), shaft(to="F2")])))
    here = at("F1", 8.2, 2.2)
    goals = [at("F1", 19, 11), at("F0", 1.2, 2.6), at("F2", 18, 2)]
    one_by_one = [journeys.journey(here, goal, avoid=["elevators"]) for goal in goals]

    found = journeys.nearest(here, goals, avoid=["elevators"])

    assert found is not None
    reached, journey = found
    assert reached == 1
    assert kinds(journey) == ["walk:F1", "stairs:F1", "walk:F0"]
    assert journey.goal == goals[1]
    first, second, third = one_by_one
    assert first is not None
    assert second is not None
    assert (second.seconds, third) == (journey.seconds, None)
    assert second.seconds < first.seconds
    assert journeys.nearest(here, [goals[2]], avoid=["elevators"]) is None
    assert journeys.nearest(here, [at("F9", 1, 1)]) is None


# --- profiles (ADR-0066) ------------------------------------------------------------------

AGV = Profile(id="agv", width=0.8, length=1.2)
"""1.4 by 1.0 m with its margins: the test shaft's car is 1.5 m square inside."""

LOW = at("F0", 10, 6)
HIGH = at("F1", 10, 6)


def vehicle_journeys(files: dict[str, bytes], profile: Profile = AGV) -> Journeys:
    built = SitePipeline().build(THREE, files)
    return Journeys(
        NavGrid.from_scene(floor.scene, profile=profile) for floor in built.floors.values()
    )


class TestProfiles:
    def test_a_vehicle_goes_up_by_the_elevator_it_fits_never_by_the_stairs(self) -> None:
        drawn = floors(F0=[stairs(), shaft(to="F1", door_width=1.2)])

        found = vehicle_journeys(drawn).journey(LOW, HIGH, profile=AGV)

        assert kinds(found) == ["walk:F0", "elevator:F0", "walk:F1"]
        assert found is not None
        assert found.profile == "agv"
        walk = found.legs[0]
        assert walk.seconds == pytest.approx(walk.length / AGV.pace, abs=0.05)
        people = Journeys(grids(THREE, drawn)).journey(LOW, HIGH)
        assert kinds(people) == ["walk:F0", "stairs:F0", "walk:F1"]
        assert people is not None
        assert people.profile == "person"

    @pytest.mark.parametrize(
        "said",
        [
            {"door_width": 0.9},  # its door narrower than 0.8 m and its margins
            {"door_width": 1.2, "for": "people"},
            {"door_width": 1.2, "wall": 0.45},  # 1.0 m square inside: too short
        ],
    )
    def test_no_way_up_for_a_vehicle_by_an_elevator_it_does_not_take(
        self, said: dict[str, Any]
    ) -> None:
        drawn = floors(F0=[stairs(), shaft(to="F1", **said)])

        assert vehicle_journeys(drawn).journey(LOW, HIGH, profile=AGV) is None

    def test_people_do_not_ride_an_elevator_for_goods(self) -> None:
        drawn = floors(F0=[shaft(to="F1", door_width=1.2, **{"for": "goods"})])

        assert Journeys(grids(THREE, drawn)).journey(LOW, HIGH) is None
        found = vehicle_journeys(drawn).journey(LOW, HIGH, profile=AGV)
        assert kinds(found) == ["walk:F0", "elevator:F0", "walk:F1"]

    def test_a_ramp_no_steeper_than_a_vehicle_climbs(self) -> None:
        site = manifest(("F0", 0.0), ("F1", 0.5))
        gentle = line([[2, 6], [8.6, 6]], layer="ramps", generator="ramp", id="r1")  # 7.6 %
        files = {
            "sketch/F0.geojson": collection(building("F0"), gentle),
            "sketch/F1.geojson": collection(building("F1")),
        }
        built = SitePipeline().build(site, files)

        def journey(profile: Profile) -> Journey | None:
            found = Journeys(
                NavGrid.from_scene(floor.scene, profile=profile) for floor in built.floors.values()
            )
            return found.journey(at("F0", 10, 10), at("F1", 10, 2), profile=profile)

        assert journey(AGV) is None  # 5 % at most
        climber = AGV.model_copy(update={"id": "climber", "max_slope": 0.08})
        assert kinds(journey(climber)) == ["walk:F0", "ramp:F0", "walk:F1"]
        wide = climber.model_copy(update={"id": "wide", "width": 1.4})  # 1.6 m: the ramp 1.5
        assert journey(wide) is None

    def test_a_wheelchair_goes_as_one_avoiding_stairs(self) -> None:
        journeys = Journeys(grids(THREE, floors(F0=[stairs(), shaft(to="F2")])))
        wheelchair = BUILT_IN[1]

        rolled = journeys.journey(DESK, MUSTER, profile=wheelchair)
        avoided = journeys.journey(DESK, MUSTER, avoid=["stairs"])

        assert kinds(rolled) == ["walk:F1", "elevator:F1", "walk:F0"]
        assert rolled is not None
        assert avoided is not None
        assert rolled.model_copy(update={"profile": "person"}) == avoided
        assert rolled.profile == "wheelchair"
