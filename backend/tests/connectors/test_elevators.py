"""Simulated elevators (ADR-0064): cars called from stop to stop, their doors opening at
each, reported as the server places them; called by who takes them (iteration 21)."""

import itertools
import random
from dataclasses import replace
from datetime import timedelta

import pytest
from pydantic import JsonValue

from floormesh.connectors.elevators import (
    BOOKED_FOR,
    STALE,
    ElevatorSimulation,
    Ride,
    SharedLifts,
    SimulatedElevator,
    gone,
    travel,
)
from floormesh.connectors.simulator import SimulatorConfig, SimulatorConnector
from floormesh.core.entity import Entity
from tests.connectors.support import make_context
from tests.openings.test_elevators import Site, scenes
from tests.support import FakeClock

LIFT = {
    "id": "car-1",
    "elevator": "lift",
    "at": [16, 9],
    "stops": [{"floor": "F0", "z": 0}, {"floor": "F1", "z": 3.5}, {"floor": "F2", "z": 7}],
    "idle": "random",
}
"""A car called at random when nobody calls it, as before iteration 21."""

STILL = {**LIFT, "idle": "stay"}
"""A car that goes only where it is called."""


def test_a_trip_speeds_up_runs_and_slows_down() -> None:
    total, ramp, top = travel(3.5, 1.0, 0.6)
    assert ramp == pytest.approx(1 / 0.6)
    assert top == 1.0
    assert total == pytest.approx(2 / 0.6 + (3.5 - 1 / 0.6))
    way = [gone(t / 10, 3.5, 1.0, 0.6) for t in range(0, 60)]
    assert way == sorted(way)
    assert gone(total, 3.5, 1.0, 0.6) == 3.5
    assert gone(ramp, 3.5, 1.0, 0.6) == pytest.approx(0.6 * ramp**2 / 2)
    # Too short a trip to reach full speed: up to half way, and down again.
    short, half, peak = travel(0.6, 1.0, 0.6)
    assert (half * 2, peak) == pytest.approx((short, 0.6))


def test_a_car_goes_from_stop_to_stop_its_doors_open_only_there() -> None:
    simulation = ElevatorSimulation(
        (SimulatedElevator.model_validate(LIFT),),
        random.Random(1),  # noqa: S311
    )
    reports = []
    t = 0.0
    while t < 300:
        t = round(t + 0.2, 3)
        reports += simulation.step(t, 0.2)

    heights = [r.fields["position"][3] for r in reports]
    assert {r.fields["position"][4] for r in reports} == {"F0"}  # from its bottom stop
    assert (min(heights), max(heights)) == (0, 7)
    stopped = {round(r.fields["position"][3], 3) for r in reports
               if r.fields["attributes"]["doors"] > 0}  # fmt: skip
    assert stopped == {0, 3.5, 7}
    assert all(abs(b - a) <= 0.2 + 1e-9 for a, b in itertools.pairwise(heights))
    moving = [r.fields["attributes"] for r in reports if r.fields["attributes"]["target"]]
    assert moving
    assert {a["direction"] for a in moving} == {"up", "down"}
    assert all(a["doors"] == 0 for a in moving)


def test_a_simulated_car_opens_the_landing_doors_where_it_stops() -> None:
    site = Site(scenes())
    config = SimulatorConfig.model_validate(
        {"floor": "F0", "seed": 3, "elevators": [{**LIFT, "wait": "2s"}]}
    )
    context = replace(make_context(site.clock), ingestor=site.ingestor, bus=site.bus)
    sim = SimulatorConnector("sim", config, context, type_name="simulator")
    opened: dict[str, set[str | None]] = {"F0": set(), "F1": set(), "F2": set()}
    for _ in range(1500):
        site.clock.advance(0.2)
        for patch in sim.step(timedelta(seconds=0.2)):
            assert patch.kind == "elevator"
            site.ingestor.ingest(patch)
        site.openings.step()
        car = site.store.get("car-1")
        assert car is not None
        assert car.position is not None
        assert (car.position.x, car.position.y) == (16, 9)
        for floor, status in site.doors().items():
            opened[floor].add(status)
            if status == "open":
                assert car.position.floor == floor
    assert all("open" in statuses for statuses in opened.values())


class Lift:
    """A still car of three stops (F0, F1 at 3.5 m, F2 at 7 m) and who takes it, stepped by
    tenths of a second: what each rider's `take` said at the last step."""

    def __init__(self, **config: object) -> None:
        settings = SimulatedElevator.model_validate({**STILL, **config})
        self.simulation = ElevatorSimulation((settings,), random.Random(1))  # noqa: S311
        self.t = 0.0
        self.trips: dict[str, tuple[str, str, int | None, bool]] = {}
        self.said: dict[str, Ride] = {}
        self.off: dict[str, float] = {}
        """When each got off."""

        self.reports: list[dict[str, object]] = []

    def call(self, who: str, floor: str, to: str, capacity: int | None = None, *,
             vehicle: bool = False) -> None:  # fmt: skip
        self.trips[who] = (floor, to, capacity, vehicle)

    def run(self, seconds: float) -> None:
        for _ in range(round(seconds / 0.1)):
            self.t = round(self.t + 0.1, 3)
            for report in self.simulation.step(self.t, 0.1):
                said, at = report.fields["attributes"], report.fields["position"]
                self.reports.append(said | {"z": at[3]})
            for who, (floor, to, capacity, vehicle) in list(self.trips.items()):
                ride = self.simulation.take("lift", who, floor, to, capacity, vehicle=vehicle)
                self.said[who] = ride
                if ride.off:
                    self.off[who] = self.t
                    del self.trips[who]

    @property
    def car(self) -> tuple[float, str]:
        car = self.simulation.cars[0]
        return car.z, car.phase


class TestCalls:
    def test_a_car_nobody_calls_stays_where_it_is(self) -> None:
        lift = Lift()
        lift.run(120)

        assert lift.car == (0.0, "waiting")
        assert {r["z"] for r in lift.reports} == {0.0}  # it says it is there, now and then

    def test_one_calls_it_gets_in_rides_and_gets_off_at_their_floor(self) -> None:
        lift = Lift()
        lift.call("p-1", "F0", "F2")

        lift.run(1)
        assert lift.said["p-1"] == Ride(None)  # its doors opening for them
        lift.run(3)
        assert lift.said["p-1"] == Ride(0.0)  # in, at F0
        lift.run(8)
        riding = lift.said["p-1"].z
        assert riding is not None
        assert 0 < riding < 7  # on its way up, at the car's height above F0
        lift.run(20)
        assert "p-1" in lift.off
        assert lift.car[0] == 7.0
        assert max(r["riders"] for r in lift.reports) == 1  # type: ignore[type-var]

    def test_it_collects_who_goes_its_way_and_turns_for_the_others(self) -> None:
        lift = Lift()
        lift.call("up", "F0", "F2")
        lift.run(4)  # in at F0
        lift.call("on-the-way", "F1", "F2")
        lift.call("down", "F1", "F0")
        lift.run(60)

        # Up, it stopped at F1 for who goes up there, not for who goes down: back for them.
        assert lift.off["up"] == pytest.approx(lift.off["on-the-way"])
        assert lift.off["down"] > lift.off["up"]
        assert set(lift.off) == {"up", "on-the-way", "down"}

    def test_a_full_car_leaves_who_it_has_no_room_for_to_the_next_trip(self) -> None:
        lift = Lift()
        lift.call("first", "F0", "F1", capacity=1)
        lift.call("second", "F0", "F1", capacity=1)
        lift.run(90)

        assert set(lift.off) == {"first", "second"}
        assert lift.off["second"] - lift.off["first"] > 10  # one trip each
        assert max(r["riders"] for r in lift.reports) == 1  # type: ignore[type-var]

    def test_a_vehicle_rides_alone(self) -> None:
        lift = Lift()
        lift.call("agv", "F0", "F2", vehicle=True)
        lift.call("p-1", "F0", "F2")
        lift.run(120)

        assert set(lift.off) == {"agv", "p-1"}
        assert abs(lift.off["agv"] - lift.off["p-1"]) > 10  # not in the same trip

    def test_one_gone_another_way_is_forgotten(self) -> None:
        lift = Lift()
        lift.call("gone", "F0", "F2")
        lift.run(4)  # in
        del lift.trips["gone"]  # an evacuation: they walk down the stairs
        lift.run(STALE + 60)

        assert "gone" not in lift.off
        assert lift.simulation.cars[0].aboard == {}
        assert lift.car[1] == "waiting"  # at rest, nobody to take

    def test_who_walks_in_any_simulator_takes_the_car_of_the_one_that_has_it(self) -> None:
        shared = SharedLifts()
        assert not shared.serves("lift", "F0", "F2")
        lift = Lift()
        shared.add(lift.simulation)

        assert shared.serves("lift", "F0", "F2")
        assert not shared.serves("lift", "F0", "F9")  # a floor it does not stop at
        assert shared.take("lift", "p-1", "F1", "F0") == Ride(None)  # called
        assert "p-1" in lift.simulation.cars[0].waiting
        shared.remove(lift.simulation)
        assert shared.take("lift", "p-1", "F1", "F0") == Ride(None)  # no car to come


class TestOutsideCalls:
    """Step 10: a car called from outside, as its controller would be."""

    def test_called_to_a_floor_it_goes_there_and_opens(self) -> None:
        lift = Lift()

        assert lift.simulation.call("car-1", "F2") is None
        lift.run(30)

        assert lift.car == (7.0, "waiting")
        assert lift.simulation.cars[0].buttons == set()  # answered
        lift.run(60)
        assert lift.car == (7.0, "waiting")  # and nothing else

    def test_a_vehicle_booked_rides_alone_and_is_off_once_its_doors_close_there(self) -> None:
        lift = Lift()

        assert lift.simulation.call("car-1", "F1", "F2", vehicle="amr-1") is None
        lift.call("p-1", "F1", "F2")  # one who walks, at the same stop
        lift.run(12)  # up to F1, its doors open

        in_it = [r for r in lift.reports if r["vehicle"] == "amr-1"]
        assert in_it
        assert in_it[0]["z"] == 3.5  # in at F1
        assert lift.said["p-1"] == Ride(None)  # not with it
        lift.run(15)  # up to F2, its doors open and closed, and down again for p-1
        at_f2 = {r["vehicle"] for r in lift.reports if r["z"] == 7.0}
        assert at_f2 == {"amr-1", None}  # in it until its doors closed there
        assert lift.reports[-1]["vehicle"] is None
        lift.run(60)
        assert "p-1" in lift.off  # the next trip

    def test_a_vehicle_booked_gets_in_as_those_for_its_floor_get_out(self) -> None:
        lift = Lift()
        lift.call("p-0", "F1", "F0")  # one coming down to where the vehicle waits
        lift.run(15)
        assert "p-0" in lift.simulation.cars[0].aboard

        assert lift.simulation.call("car-1", "F0", "F1", vehicle="amr-1") is None
        lift.call("p-1", "F0", "F1")  # one who walks, called after it
        lift.run(10)  # down to F0, its doors open: p-0 out, the vehicle in

        car = lift.simulation.cars[0]
        assert "p-0" in lift.off
        assert set(car.aboard) == {"amr-1"}
        assert lift.said["p-1"] == Ride(None)  # the next trip
        lift.run(20)
        assert any(r["vehicle"] == "amr-1" and r["z"] == 3.5 for r in lift.reports)
        lift.run(60)
        assert "p-1" in lift.off  # then it comes back for p-1

    def test_a_vehicle_booked_is_kept_while_its_fleet_says_so_again(self) -> None:
        simulation = Lift().simulation
        car = simulation.cars[0]
        simulation.call("car-1", "F1", "F2", vehicle="amr-1")
        simulation._now = BOOKED_FOR - 1
        simulation.call("car-1", "F1", "F2", vehicle="amr-1")  # said again
        simulation._now = BOOKED_FOR + 10
        simulation._forget(car)
        assert "amr-1" in car.waiting

        simulation._now = 2 * BOOKED_FOR
        simulation._forget(car)
        assert "amr-1" not in car.waiting  # its fleet sent it another way

    def test_the_doors_wait_for_a_vehicle_whose_fleet_says_it_is_in_and_out(self) -> None:
        lift = Lift()
        call = lift.simulation.call
        car = lift.simulation.cars[0]

        assert call("car-1", "F1", "F2", vehicle="amr-1", aboard=False) is None
        lift.run(25)  # up to F1, its doors open: far past `open_for`, they wait
        assert lift.car == (3.5, "open")
        assert set(car.aboard) == {"amr-1"}
        call("car-1", "F1", "F2", vehicle="amr-1", aboard=True)  # in: the doors close at once
        lift.run(1)
        assert lift.car[1] == "closing"

        lift.run(25)  # up to F2: the doors wait for it to be out
        assert lift.car == (7.0, "open")
        assert set(car.aboard) == {"amr-1"}
        call("car-1", "F1", "F2", vehicle="amr-1", aboard=False)  # out
        assert car.aboard == {}
        lift.run(10)
        assert lift.car == (7.0, "waiting")

    def test_a_vehicle_not_in_by_hold_for_waits_again_its_turn_kept(self) -> None:
        lift = Lift(hold_for=10)
        car = lift.simulation.cars[0]
        lift.simulation.call("car-1", "F1", "F2", vehicle="amr-1", aboard=False)
        since = car.waiting["amr-1"].since

        lift.run(18)  # up to F1 at about 7 s, its doors wait 10 s, and close
        assert lift.car == (3.5, "closing")
        assert set(car.waiting) == {"amr-1"}  # not in: it waits again
        assert car.waiting["amr-1"].since == since
        lift.run(6)  # and the car opens again for it, where it is
        assert lift.car == (3.5, "open")
        assert set(car.aboard) == {"amr-1"}

    def test_in_by_its_fleet_s_account_while_the_doors_open_again(self) -> None:
        lift = Lift(hold_for=10)
        car = lift.simulation.cars[0]
        lift.simulation.call("car-1", "F1", "F2", vehicle="amr-1", aboard=False)
        lift.run(20.5)  # given up on at F1 at about 17 s, opening again
        assert set(car.waiting) == {"amr-1"}
        assert lift.car[1] in ("opening", "open")

        lift.simulation.call("car-1", "F1", "F2", vehicle="amr-1", aboard=True)
        assert set(car.aboard) == {"amr-1"}
        assert car.aboard["amr-1"].inside

    def test_a_vehicle_still_in_at_its_floor_by_hold_for_is_out(self) -> None:
        lift = Lift(hold_for=10)
        car = lift.simulation.cars[0]
        call = lift.simulation.call
        call("car-1", "F1", "F2", vehicle="amr-1", aboard=False)
        lift.run(9)
        call("car-1", "F1", "F2", vehicle="amr-1", aboard=True)
        lift.run(12)  # to F2, its doors open at about 20 s
        assert lift.car == (7.0, "open")

        lift.run(15)  # its fleet said nothing more: out once the doors closed
        assert lift.car == (7.0, "waiting")
        assert car.aboard == {}

    def test_a_vehicle_whose_fleet_does_not_say_has_the_doors_as_before(self) -> None:
        lift = Lift()
        lift.simulation.call("car-1", "F1", "F2", vehicle="amr-1")
        lift.run(12)  # up to F1, open for `open_for` (4 s), then closing, then on to F2
        assert lift.car[1] in ("closing", "moving")
        assert not lift.simulation.cars[0].aboard["amr-1"].says

    def test_what_it_cannot_take_it_says(self) -> None:
        call = Lift().simulation.call

        assert call("car-9", "F0") == "no car 'car-9'"
        assert call("car-1", "F7") == "car-1 does not stop at 'F7'"
        assert call("car-1", "F0", vehicle="amr-1") == (
            "car-1 does not take a vehicle from 'F0' to None"
        )
        assert call("car-1", "F0", "F0", vehicle="amr-1") is not None


async def test_a_simulated_car_takes_calls_as_commands(clock: FakeClock) -> None:
    """Step 10: as the elevator widget's actions send them."""
    config = SimulatorConfig.model_validate({"floor": "F0", "elevators": [STILL]})
    sim = SimulatorConnector("sim", config, make_context(clock), type_name="simulator")
    car = Entity.model_validate({"id": "car-1", "kind": "elevator", "source": "sim"})
    elevators = sim._elevators
    assert elevators is not None

    assert await sim.command(car, "call", {"floor": "F2"}) == ("done", "called to F2")
    booking: dict[str, JsonValue] = {"floor": "F0", "to": "F1", "vehicle": "amr-1"}
    assert await sim.command(car, "call", booking) == ("done", "called to F0 for amr-1, to F1")
    assert elevators.cars[0].buttons == {2}
    assert elevators.cars[0].waiting["amr-1"].booked
    assert not elevators.cars[0].waiting["amr-1"].says
    told: dict[str, JsonValue] = {**booking, "aboard": "no"}
    assert (await sim.command(car, "call", told))[0] == "done"
    assert elevators.cars[0].waiting["amr-1"].says  # its fleet says when it is in
    assert await sim.command(car, "call", {**booking, "aboard": "maybe"}) == (
        "refused",
        "aboard is yes or no",
    )
    assert await sim.command(car, "call", {"floor": "F9"}) == (
        "refused",
        "car-1 does not stop at 'F9'",
    )
    assert await sim.command(car, "call", {"floor": "", "to": ""}) == (
        "refused",
        "call it to a floor",
    )
    assert await sim.command(car, "open", {}) == ("refused", "unknown command 'open'")
