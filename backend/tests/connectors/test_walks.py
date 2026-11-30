"""Simulated people walking journeys between floors (ADR-0065): up and down stairs, by
elevator, the floor changing on the landing they get off at."""

import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import shapely

from floormesh.connectors import walks
from floormesh.connectors.crew import Crew, CrewSimulation
from floormesh.connectors.elevators import ElevatorSimulation, SimulatedElevator
from floormesh.connectors.simulator import SimulatorConfig, SimulatorConnector
from floormesh.connectors.walks import Pose
from floormesh.mapping.journeys import LIFT_WAIT, FloorPoint, Journey, Journeys, VerticalLeg
from floormesh.views.navigation import NavigationService
from tests.connectors.support import make_context
from tests.mapping.test_journeys import floors, grids
from tests.mapping.test_verticals import THREE, Points, polygon, shaft, stairs
from tests.support import FakeClock

YARD: Points = [[0.5, 9], [3, 9], [3, 11.5], [0.5, 11.5]]
"""The muster point, on the ground floor (F0)."""

CANTEEN: Points = [[9, 8], [12, 8], [12, 11], [9, 11]]
"""The break area, upstairs (F1)."""


def amenity(zone_id: str, ring: Points, kind: str) -> dict[str, Any]:
    return polygon(ring, layer="zones", generator="zone", id=zone_id, type="amenity",
                   amenity=kind)  # fmt: skip


def navigation() -> NavigationService:
    """The test building's three floors: stairs from F0 to F1, an elevator from F0 to F2, the
    yard on F0 and the canteen on F1."""
    found = grids(
        THREE,
        floors(
            F0=[stairs(), shaft(to="F2"), amenity("yard", YARD, "muster_point")],
            F1=[amenity("canteen", CANTEEN, "break_area")],
        ),
    )
    service = NavigationService()
    service._grids = {grid.floor: (None, grid) for grid in found}
    service._journeys = Journeys(found)
    return service


def follow(start: Pose, journey: Journey, tick: float = 0.25) -> list[tuple[float, Pose]]:
    """Where one walking the journey is, tick after tick, until its end."""
    pose, way = Pose(start.floor, start.x, start.y), walks.of(journey)
    seen, t = [], 0.0
    while way and t < 600:
        walks.walk(pose, way, tick, 1.2)
        t += tick
        seen.append((t, Pose(pose.floor, pose.x, pose.y, pose.z, pose.theta)))
    return seen


def test_down_the_stairs_the_floor_changes_on_the_landing_they_get_off_at() -> None:
    service = navigation()
    journey = service.journey(FloorPoint(floor="F1", x=18, y=2), FloorPoint(floor="F0", x=1, y=11))
    assert journey is not None
    [_, down, _] = journey.legs
    assert isinstance(down, VerticalLeg)
    assert down.z == (0.0, 0.0, -3.5, -3.5)  # level 30 cm, down the flight, level 30 cm

    seen = follow(Pose("F1", 18, 2), journey)

    on_stairs = [p for _, p in seen if 2 < p.x < 7.32 and abs(p.y - 2) < 1e-6]
    assert on_stairs
    for p in on_stairs:  # on the floor they got on at, below it as the flight goes down
        assert p.floor == "F1"
        assert p.z == pytest.approx(-3.5 * (7.32 - p.x) / 5.32, abs=1e-6)
    downstairs = [p for _, p in seen if p.floor == "F0"]
    assert downstairs[0].x <= 1.7 + 1e-6  # off the flight's foot
    assert all(p.z == 0 for p in downstairs)
    end, last = seen[-1]
    assert (last.floor, last.x, last.y) == ("F0", 1, 11)
    walked = sum(leg.length for leg in journey.legs if leg.kind == "walk") / 1.2
    assert end == pytest.approx(walked + down.seconds, abs=0.25)  # each leg as long as it says


def test_by_elevator_they_wait_get_in_and_ride() -> None:
    service = navigation()
    journey = service.journey(FloorPoint(floor="F2", x=18, y=2), FloorPoint(floor="F0", x=1, y=11))
    assert journey is not None
    lift = journey.legs[1]
    assert isinstance(lift, VerticalLeg)
    assert lift.kind == "elevator"
    assert (lift.points, lift.z) == (
        ((16.0, 7.5), (16.0, 9.0), (16.0, 9.0), (16.0, 7.5)),
        (0.0, 0.0, -7.0, -7.0),
    )

    seen = follow(Pose("F2", 18, 2), journey)

    at_door = [t for t, p in seen if (p.floor, p.x, p.y, p.z) == ("F2", 16, 7.5, 0)]
    assert at_door[-1] - at_door[0] >= LIFT_WAIT - 0.25  # waiting for the car
    riding = [p for _, p in seen if (p.x, p.y) == (16, 9) and p.z < 0]
    assert riding
    assert {p.floor for p in riding} == {"F2"}  # until they get off
    assert seen[-1][1].floor == "F0"


def test_by_the_simulator_s_car_they_wait_for_it_ride_it_and_get_off_at_their_floor() -> None:
    # Iteration 21: the simulator has the elevator's car, down at F0: it comes for them.
    service = navigation()
    journey = service.journey(FloorPoint(floor="F2", x=18, y=2), FloorPoint(floor="F0", x=1, y=11))
    assert journey is not None
    leg = journey.legs[1]
    assert isinstance(leg, VerticalLeg)
    assert leg.capacity == 11  # the map's: 1.5 m square
    car = SimulatedElevator.model_validate(
        {"id": "car-1", "elevator": "lift", "at": [16, 9], "idle": "stay",
         "stops": [{"floor": "F0", "z": 0}, {"floor": "F1", "z": 3.5}, {"floor": "F2", "z": 7}]}
    )  # fmt: skip
    lifts = ElevatorSimulation((car,), random.Random(1))  # noqa: S311
    pose, way = Pose("F2", 18, 2), walks.of(journey)
    seen, t = [], 0.0
    while way and t < 300:
        t = round(t + 0.25, 2)
        lifts.step(t, 0.25)
        walks.walk(pose, way, 0.25, 1.2, lifts, "p-1")
        seen.append((t, Pose(pose.floor, pose.x, pose.y, pose.z), lifts.cars[0].z))

    at_door = [t for t, p, _ in seen if (p.floor, p.x, p.y, p.z) == ("F2", 16, 7.5, 0)]
    # Waiting the car up from F0 (7 m at 1 m/s and its doors), not LIFT_WAIT.
    assert 7 < at_door[-1] - at_door[0] < LIFT_WAIT - 10
    riding = [(p, z) for _, p, z in seen if (p.x, p.y) == (16, 9)]
    assert {p.floor for p, _ in riding} == {"F2"}  # until they get off
    assert all(p.z == pytest.approx(z - 7, abs=1e-3) for p, z in riding)  # the car's height
    assert min(p.z for p, _ in riding) == -7
    assert (seen[-1][1].floor, seen[-1][1].z) == ("F0", 0)


def test_the_crew_has_its_break_in_the_canteen_upstairs_and_comes_back() -> None:
    config = Crew.model_validate(
        {
            "entrance": [1, 6],
            "clock": {"reader": "TC-R", "at": [3, 6]},
            "benches": [{"id": "wb-1", "at": [10, 6], "counter": "CNT-1", "terminal": "TRM-1"}],
            "shift": "10m", "break_every": "20s", "break_for": "10s", "needs_every": "10h",
            "slow_every": "10h", "speed": 1.2,
        }
    )  # fmt: skip
    service = navigation()
    simulation = CrewSimulation(
        config,
        "F0",
        random.Random(1),  # noqa: S311
        navigation=lambda: service,
        clock=lambda: datetime(2026, 10, 25, 8, tzinfo=UTC),
        floors=["F1"],
    )
    positions = []
    t = 0.0
    while t < 120:
        t = round(t + 0.5, 3)
        for report in simulation.step(t, 0.5):
            if report.entity_id == "op-01":
                positions.append((simulation.doing("op-01"), report.fields["position"]))

    canteen = shapely.Polygon(CANTEEN)
    there = next(
        n
        for n, (_, pos) in enumerate(positions)
        if pos[4] == "F1" and canteen.covers(shapely.Point(pos[0], pos[1]))
    )
    climbing = [pos for _, pos in positions[:there] if pos[4] == "F0" and pos[3] > 0]
    assert climbing  # up the stairs, on the ground floor until off them
    assert max(pos[3] for pos in climbing) <= 3.5
    # Back down to the bench, at work again.
    assert any(doing == "working" and pos[4] == "F0" for doing, pos in positions[there:])


def test_an_evacuation_takes_people_upstairs_down_the_stairs_never_by_elevator(
    clock: FakeClock,
) -> None:
    area = [[8, 4], [14, 4], [14, 11], [8, 11]]
    config = SimulatorConfig.model_validate(
        {"floor": "F1", "floors": ["F0"], "seed": 2,
         "people": {"count": 4, "area": area, "max_pause": "0s"}}
    )  # fmt: skip
    context = replace(make_context(clock), navigation=navigation())
    sim = SimulatorConnector("sim", config, context, type_name="simulator")
    sim.step(timedelta(milliseconds=200))

    sim._evacuate(True)

    ways = [person.way for person in sim._world.people]
    assert all(w for w in ways)
    assert all(s.wait == 0 for w in ways for s in w.stretches)  # no elevator
    below = False
    for _ in range(600):
        for patch in sim.step(timedelta(seconds=0.5)):
            assert patch.position is not None
            below |= patch.position.floor == "F1" and patch.position.z < 0
    yard = shapely.Polygon(YARD)
    for person in sim._world.people:
        assert person.pose.floor == "F0"
        assert yard.covers(shapely.Point(person.pose.x, person.pose.y))
    assert below  # down the stairs, below the floor they got on at

    sim._evacuate(False)  # back upstairs, to wander their area again
    for _ in range(600):
        sim.step(timedelta(seconds=0.5))
    assert {person.pose.floor for person in sim._world.people} == {"F1"}
