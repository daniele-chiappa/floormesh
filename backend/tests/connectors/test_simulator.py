import asyncio
import itertools
import math
from collections import Counter
from collections.abc import Collection
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
import shapely
from pydantic import ValidationError

from floormesh.connectors.base import Navigation
from floormesh.connectors.simulator import RETRY, Fault, SimulatorConfig, SimulatorConnector
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.expressions import Expression, entity_context
from floormesh.core.geometry import Vec2
from floormesh.mapping.journeys import (
    Avoid,
    FloorPoint,
    Journey,
    Journeys,
    VerticalLeg,
    WalkLeg,
)
from floormesh.mapping.manifest import Profile
from floormesh.mapping.navigation import Amenity, NavGrid
from floormesh.views.navigation import NavigationService
from tests.connectors.support import make_context
from tests.mapping.test_checks import box, feature, scene, wall
from tests.mapping.test_navigation import zone
from tests.support import FakeClock

ROUTE = [[0, 0], [20, 0], [20, 10], [0, 10]]  # 60 m loop
AREA = [[0, 0], [30, 0], [30, 20], [0, 20]]
TICK = timedelta(milliseconds=200)


def config(**overrides: Any) -> SimulatorConfig:
    fields: dict[str, Any] = {
        "floor": "A1",
        "seed": 1,
        "agvs": {"count": 5, "speed": 2.0, "route": ROUTE, "battery_start": [90, 19.5]},
        "people": {"count": 10, "area": AREA},
        "sensors": {"count": 10, "area": AREA, "every": "1s"},
    }
    fields.update(overrides)
    return SimulatorConfig.model_validate(fields)


def simulator(clock: FakeClock, **overrides: Any) -> SimulatorConnector:
    return SimulatorConnector(
        "sim", config(**overrides), make_context(clock), type_name="simulator"
    )


def by_id(patches: list[EntityPatch]) -> dict[str, EntityPatch]:
    return {patch.id: patch for patch in patches}


def xy(patch: EntityPatch) -> tuple[float, float]:
    assert patch.position is not None
    return patch.position.x, patch.position.y


def test_populates_the_acceptance_scene(clock: FakeClock) -> None:
    patches = simulator(clock).step(TICK)

    kinds = Counter(patch.kind for patch in patches)
    assert kinds == {"agv": 5, "person": 10, "sensor": 10}
    assert {p.id for p in patches if p.kind == "agv"} == {f"agv-0{i}" for i in range(1, 6)}
    assert all(p.source == "sim" and p.position and p.position.floor == "A1" for p in patches)


def test_same_seed_same_story(clock: FakeClock) -> None:
    first, second = simulator(clock), simulator(clock)

    for _ in range(20):
        assert first.step(TICK) == second.step(TICK)


class TestAgvs:
    def test_agvs_follow_the_route_at_speed_and_face_their_heading(self, clock: FakeClock) -> None:
        sim = simulator(clock)
        start = xy(by_id(sim.step(TICK))["agv-01"])

        after = by_id(sim.step(timedelta(seconds=2)))["agv-01"]

        assert start == pytest.approx((0.4, 0.0))  # 2 m/s x 0.2 s along the first leg
        assert xy(after) == pytest.approx((4.4, 0.0))
        assert after.position is not None
        assert after.position.theta == pytest.approx(0.0)
        # Turning the first corner, the heading follows the second leg (+y).
        turned = by_id(sim.step(timedelta(seconds=8)))["agv-01"]
        assert turned.position is not None
        assert turned.position.theta == pytest.approx(math.pi / 2, abs=1e-4)  # rounded

    def test_agvs_are_evenly_spaced(self, clock: FakeClock) -> None:
        agvs = [p for p in simulator(clock).step(timedelta(0)) if p.kind == "agv"]
        route = shapely.LineString([*ROUTE, ROUTE[0]])

        offsets = [route.project(shapely.Point(xy(p))) for p in agvs]

        assert offsets == pytest.approx([0, 12, 24, 36, 48])

    def test_battery_drains_and_the_low_battery_state_can_trigger(self, clock: FakeClock) -> None:
        sim = simulator(
            clock,
            agvs={
                "count": 2,
                "route": ROUTE,
                "battery_start": [90, 20.2],
                "battery_drain_per_minute": 6,
            },
        )
        low = Expression("attributes.battery < 20")

        [first, second] = [p for p in sim.step(timedelta(seconds=1)) if p.kind == "agv"]
        assert first.attributes == {"battery": 89.9, "load": False, "lift_height": 0.0}
        assert second.attributes is not None
        assert second.attributes["battery"] == 20.1

        later = by_id(sim.step(timedelta(seconds=5)))["agv-02"]
        entity = Entity(id="agv-02", kind="agv", source="sim", attributes=later.attributes or {})
        assert low.matches(entity_context(entity))

    def test_batteries_are_swapped_when_almost_empty(self, clock: FakeClock) -> None:
        sim = simulator(
            clock,
            agvs={
                "count": 1,
                "route": ROUTE,
                "battery_start": [5.05],
                "battery_drain_per_minute": 6,
            },
        )

        patch = by_id(sim.step(timedelta(seconds=1)))["agv-01"]

        assert patch.attributes is not None
        assert patch.attributes["battery"] == 100.0

    def test_load_flips_at_the_end_of_each_lap(self, clock: FakeClock) -> None:
        sim = simulator(clock, agvs={"count": 1, "speed": 10, "route": ROUTE})

        loads = [by_id(sim.step(timedelta(seconds=3)))["agv-01"].attributes for _ in range(6)]

        assert [a["load"] for a in loads if a] == [False, True, True, False, False, True]

    def test_faults_stop_the_agv_in_error(self, clock: FakeClock) -> None:
        fleet = {
            "count": 3,
            "route": ROUTE,
            "faults": [{"agv": 2, "after": "1s", "duration": "2s"}],
        }
        sim = simulator(clock, agvs=fleet)

        before = by_id(sim.step(timedelta(seconds=1)))
        during = [by_id(sim.step(timedelta(seconds=0.5))) for _ in range(3)]
        after = by_id(sim.step(timedelta(seconds=2)))

        assert before["agv-02"].status == "error"  # t = 1 s: the fault starts
        assert {d["agv-02"].status for d in during} == {"error"}
        assert len({xy(d["agv-02"]) for d in during}) == 1  # stands still
        assert after["agv-02"].status == "moving"
        assert {before["agv-01"].status, before["agv-03"].status} == {"moving"}

    def test_periodic_faults(self) -> None:
        fault = Fault(
            agv=1,
            after=timedelta(seconds=10),
            duration=timedelta(seconds=5),
            every=timedelta(seconds=60),
        )

        active = [fault.active(timedelta(seconds=s)) for s in (9, 10, 14.9, 15, 70, 76)]

        assert active == [False, True, True, False, True, False]

    def test_faults_must_target_existing_agvs(self) -> None:
        with pytest.raises(ValidationError, match="fault targets AGV 4, but the fleet has 3"):
            config(
                agvs={"count": 3, "route": ROUTE, "faults": [{"agv": 4, "after": 0, "duration": 1}]}
            )


class TestPeopleAndSensors:
    def test_people_stay_inside_their_area(self, clock: FakeClock) -> None:
        sim = simulator(clock)
        area = shapely.Polygon(AREA)

        for _ in range(300):
            for patch in sim.step(timedelta(seconds=1)):
                if patch.kind == "person":
                    assert area.covers(shapely.Point(xy(patch)))

    def test_people_carry_identifying_attributes(self, clock: FakeClock) -> None:
        person = by_id(simulator(clock).step(TICK))["person-04"]

        assert person.attributes == {"name": "Person 04", "badge": "B-1004", "role": "maintenance"}
        assert person.status in ("walking", "idle")

    def test_sensors_report_on_their_own_period(self, clock: FakeClock) -> None:
        sim = simulator(clock)

        reports = [
            sum(p.kind == "sensor" for p in sim.step(TICK)) for _ in range(10)
        ]  # 2 s of 200 ms ticks, sensors report every second

        assert reports == [10, 0, 0, 0, 0, 10, 0, 0, 0, 0]

    def test_sensor_values_and_alarm_status(self, clock: FakeClock) -> None:
        sim = simulator(
            clock,
            sensors={"count": 10, "area": AREA, "base": 21, "amplitude": 3, "alarm_above": 22},
        )

        sensors = [p for p in sim.step(TICK) if p.kind == "sensor"]

        for sensor in sensors:
            assert sensor.attributes is not None
            temperature = sensor.attributes["temperature"]
            assert isinstance(temperature, float)
            assert 15 < temperature < 27
            assert sensor.status == ("alarm" if temperature > 22 else "ok")
            assert sensor.position is not None
            assert sensor.position.z == 2.5


def test_a_silenced_sensor_says_nothing_for_a_while(clock: FakeClock) -> None:
    silenced = simulator(
        clock,
        sensors={
            "count": 3,
            "area": AREA,
            "every": "1s",
            "silences": [{"sensor": 2, "after": "2s", "duration": "3s", "every": "10s"}],
        },
    )
    heard: list[set[str]] = []
    for _ in range(40):  # 8 s
        heard.append({p.id for p in silenced.step(TICK) if p.kind == "sensor"})
    quiet = [i for i, ids in enumerate(heard) if ids and "sensor-02" not in ids]
    spoke = [i for i, ids in enumerate(heard) if "sensor-02" in ids]
    assert quiet
    assert spoke
    assert all(10 <= i < 25 for i in quiet)  # from 2 s to 5 s
    assert max(spoke) >= 25  # and it speaks again
    with pytest.raises(ValidationError, match="silence targets sensor 4"):
        config(
            sensors={
                "count": 3,
                "area": AREA,
                "silences": [{"sensor": 4, "after": "1s", "duration": "1s"}],
            }
        )


def test_an_agv_says_why_it_stops_when_its_fault_starts(clock: FakeClock) -> None:
    faulty = simulator(
        clock,
        agvs={
            "count": 3,
            "speed": 2.0,
            "route": ROUTE,
            "faults": [
                {"agv": 2, "after": "1s", "duration": "2s", "code": "E7", "text": "Bumper hit"}
            ],
        },
    )
    said = []
    for _ in range(25):  # 5 s: the fault from 1 s to 3 s
        faulty.step(TICK)
        said += faulty.said
    assert [(agv, fault.code, fault.text) for agv, fault in said] == [
        ("agv-02", "E7", "Bumper hit")
    ]


def test_sections_are_optional(clock: FakeClock) -> None:
    sim = simulator(clock, agvs=None, people=None, sensors=None)

    assert sim.step(TICK) == []


async def test_run_emits_into_ingestion(clock: FakeClock) -> None:
    sim = simulator(clock, tick="10ms")

    await sim.start()
    await asyncio.sleep(0.05)
    await sim.stop()

    store = sim.context.ingestor.store
    assert len(store) == 25
    assert sim.health.messages_total >= 25
    assert sim.health.rejected_total == 0


class TestWifi:
    """AGVs hear access points where they are now, and roam with hysteresis."""

    def place_ap(self, sim: SimulatorConnector, ap_id: str, x: float, y: float) -> None:
        now = sim.context.clock()
        position = {"x": x, "y": y, "floor": "A1", "ts_source": now, "ts_received": now}
        sim.context.ingestor.ingest(
            EntityPatch.model_validate(
                {"id": ap_id, "source": "manual", "kind": "access_point", "position": position}
            )
        )

    def wifi(self, patch: EntityPatch) -> dict[str, Any]:
        attributes = patch.attributes or {}
        return {k: attributes.get(k) for k in ("ap", "ap_rssi", "ap_candidates")}

    def one_agv(self, clock: FakeClock, **wifi: Any) -> SimulatorConnector:
        return simulator(
            clock,
            agvs={"count": 1, "speed": 0.001, "route": [[0, 0], [1, 0], [1, 1], [0, 1]]},
            people=None,
            sensors=None,
            wifi={"noise": 0, "every": "1s", **wifi},
        )

    def test_the_strongest_heard_access_point_and_the_others(self, clock: FakeClock) -> None:
        sim = self.one_agv(clock, candidates=1)
        self.place_ap(sim, "ap-near", 3, 0)
        self.place_ap(sim, "ap-mid", 10, 0)
        self.place_ap(sim, "ap-far", 12, 0)
        self.place_ap(sim, "ap-deaf", 500, 0)

        reading = self.wifi(sim.step(TICK)[0])

        # -30 - 28 log10(d): 3 m → -43.4 dBm, 10 m → -58 dBm; 500 m is not heard.
        assert reading == {
            "ap": "ap-near",
            "ap_rssi": -43.4,
            "ap_candidates": [{"id": "ap-mid", "rssi": -58.0}],
        }

    def test_moving_an_access_point_changes_the_association_with_hysteresis(
        self, clock: FakeClock
    ) -> None:
        sim = self.one_agv(clock, hysteresis=6)
        self.place_ap(sim, "ap-1", 5, 0)
        self.place_ap(sim, "ap-2", 8, 0)
        assert self.wifi(sim.step(TICK)[0])["ap"] == "ap-1"

        self.place_ap(sim, "ap-2", 4.5, 0)  # a bit closer: not enough to roam
        for _ in range(5):
            patch = sim.step(TICK)[0]
        assert self.wifi(patch)["ap"] == "ap-1"

        self.place_ap(sim, "ap-2", 1.2, 0)  # moved by hand next to the AGV: it roams
        for _ in range(5):
            patch = sim.step(TICK)[0]
        assert self.wifi(patch)["ap"] == "ap-2"

    def test_obstacles_in_between_weaken_the_signal(self, clock: FakeClock) -> None:
        rack = [[4, -1], [5, -1], [5, 1], [4, 1]]  # between the AGV and ap-behind
        sim = self.one_agv(clock, candidates=3, obstacles=[{"shape": rack, "loss": 12}])
        self.place_ap(sim, "ap-behind", 10, 0)
        self.place_ap(sim, "ap-clear", 0, 10)

        reading = self.wifi(sim.step(TICK)[0])

        # Both 10 m away, -58 dBm in the open; the rack takes 12 dB from one of them.
        assert reading == {
            "ap": "ap-clear",
            "ap_rssi": -58.0,
            "ap_candidates": [{"id": "ap-behind", "rssi": -70.0}],
        }

    def test_a_fleet_of_another_kind(self, clock: FakeClock) -> None:
        sim = simulator(
            clock,
            agvs={"id_prefix": "survey", "kind": "survey_robot", "count": 1, "route": ROUTE},
            people=None,
            sensors=None,
        )
        [patch] = sim.step(TICK)
        assert (patch.id, patch.kind) == ("survey-01", "survey_robot")

    def test_readings_are_refreshed_every_period_and_offline_ones_are_not_heard(
        self, clock: FakeClock
    ) -> None:
        sim = self.one_agv(clock)
        self.place_ap(sim, "ap-1", 5, 0)
        assert self.wifi(sim.step(TICK)[0])["ap"] == "ap-1"
        sim.context.ingestor.ingest(EntityPatch(id="ap-1", source="manual", status="offline"))
        assert self.wifi(sim.step(TICK)[0])["ap"] == "ap-1"  # until the next scan
        for _ in range(5):
            patch = sim.step(TICK)[0]
        assert self.wifi(patch) == {"ap": None, "ap_rssi": None, "ap_candidates": []}


def test_a_door_opens_and_closes_in_cycles_with_its_faults_and_forcings(clock: FakeClock) -> None:
    door = {
        "receiver": "RX",
        "actuator": "PISTON",
        "contact": "CONTACT",
        "at": [10, 0],
        "every": "60s",
        "travel": "5s",
        "open_for": "10s",
        "faults": 0.3,
        "forced": 0.5,
    }
    sim = simulator(clock, agvs=None, people=None, sensors=None, doors=[door], seed=3)
    seen: dict[str, list[dict[str, Any]]] = {"RX": [], "PISTON": [], "CONTACT": []}
    for _ in range(60 * 20):  # twenty cycles, a tick a second
        for patch in sim.step(timedelta(seconds=1)):
            seen[patch.id].append(patch.attributes or {})
    positions = [a["position"] for a in seen["PISTON"]]
    assert {a["command"] for a in seen["RX"]} == {"open", "close"}
    assert (min(positions), max(positions)) == (0, 1)
    assert 0.6 in positions  # passing through, while opening or closing
    assert {a.get("moving") for a in seen["PISTON"]} == {"opening", "closing", None}
    assert {a["contact"] for a in seen["CONTACT"]} == {"open", "closed"}
    # Some cycles it did not move at all: its command changed while it stayed closed.
    stuck = [a for a, c in zip(seen["PISTON"], seen["CONTACT"], strict=True) if a["position"] == 0]
    assert stuck
    # And now and then it was open while its actuator was closed: forced by hand.
    assert any(
        a["position"] == 0 and c["contact"] == "open"
        for a, c in zip(seen["PISTON"], seen["CONTACT"], strict=True)
    )


async def test_sirens_sound_as_they_are_told(clock: FakeClock) -> None:
    sim = simulator(
        clock,
        agvs=None,
        people=None,
        sensors=None,
        sirens=[
            {"id": "SIR-1", "at": [5, 5], "test_for": "1s"},
            {"id": "SIR-2", "broken": True},
        ],
    )

    def sounds() -> dict[str, tuple[Any, bool]]:
        patches = sim.step(TICK)
        return {p.id: ((p.attributes or {})["sound"], p.position is not None) for p in patches}

    def siren(siren_id: str) -> Entity:
        return Entity(id=siren_id, kind="siren", source="sim")

    assert sounds() == {"SIR-1": ("off", True), "SIR-2": ("off", False)}
    assert sounds() == {}  # nothing new until it is told something, or reports again
    assert await sim.command(siren("SIR-1"), "activate", {"tone": "evacuation"}) == ("done", None)
    assert sounds() == {"SIR-1": ("evacuation", True)}
    assert await sim.command(siren("SIR-1"), "activate", {"tone": "disco"}) == (
        "refused",
        "unknown tone 'disco'",
    )
    assert await sim.command(siren("SIR-1"), "silence", {}) == ("done", None)
    assert sounds() == {"SIR-1": ("off", True)}
    await sim.command(siren("SIR-1"), "test", {})
    assert sounds() == {"SIR-1": ("test", True)}
    for _ in range(3):
        assert sounds() == {}
    assert sounds() == {"SIR-1": ("off", True)}  # a test lasts its `test_for` (1 s, 5 ticks)
    assert await sim.command(siren("SIR-2"), "activate", {"tone": "continuous"}) == (
        "timed_out",
        "no answer",
    )
    assert sounds() == {}


def test_an_evacuation_takes_people_to_the_nearest_muster_point_by_the_way_there(
    clock: FakeClock,
) -> None:
    """ADR-0065: a wall from the south side nearly to the north one; a muster point just
    west of it and one farther east. People east of the wall go east, however near the
    western one is as the crow flies."""
    ground = feature(
        {"type": "Polygon", "coordinates": box(0, 0, 30, 20)},
        layer="floor", generator="floor", id="ground",
    )  # fmt: skip
    west = zone("west", box(6, 8, 9, 12), type="amenity", amenity="muster_point")
    east = zone("east", box(24, 8, 28, 12), type="amenity", amenity="muster_point")
    grid = NavGrid.from_scene(
        scene(ground, wall("w", [[12, 0], [12, 17]]), west, east, floor=False)
    )
    navigation = NavigationService()
    navigation._grids = {"A1": (None, grid)}
    navigation._journeys = Journeys([grid])
    context = replace(make_context(clock), navigation=navigation)
    sim = SimulatorConnector("sim", config(agvs=None, sensors=None), context, type_name="simulator")
    sim.step(TICK)
    centres = {a.id: a.centre for a in grid.amenities}

    sim._evacuate(True)

    tricked = 0
    for person in sim._world.people:
        here = (person.pose.x, person.pose.y)
        by_way = {
            name: grid.length(grid.path(here, centre) or []) for name, centre in centres.items()
        }
        quickest = min(by_way, key=lambda name: by_way[name])
        crow = min(centres, key=lambda name: math.dist(here, centres[name]))
        assert person.target == centres[quickest]
        assert person.way.end == ("A1", centres[quickest])
        tricked += crow != quickest
    assert tricked > 0  # someone whom the crow would have sent the wrong way


ROBOT = Profile(id="robot", name="Delivery robot", width=0.6, length=0.8)
STATIONS = {
    "dock": {"floor": "A1", "at": [2, 0]},
    "store": {"floor": "A1", "at": [2, 6]},
    "yard": {"floor": "A1", "at": [8, 6]},
    "office": {"floor": "B1", "at": [14, 0]},
}
CAR = {
    "id": "car",
    "elevator": "lift",
    "at": [10, 0],
    "stops": [{"floor": "A1", "z": 0}, {"floor": "B1", "z": 4}],
}


def _walk(floor: str, a: Vec2, b: Vec2) -> WalkLeg:
    return WalkLeg(floor=floor, points=(a, b), length=math.dist(a, b), seconds=0)


class Floors:
    """A1 and B1, 4 m above it, joined by the elevator `lift` at (10, 0), its door south of
    it on A1 and north of it on B1; straight walks. The map has a `robot`."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str, str | None]] = []

    def path(
        self, floor: str, start: Vec2, goal: Vec2, profile: str | None = None
    ) -> list[Vec2] | None:
        return [start, goal]

    def amenities(self, floor: str, kind: str | None = None) -> list[Amenity]:
        return []

    def nearest(
        self,
        start: FloorPoint,
        kind: str,
        avoid: Collection[Avoid] = (),
        floors: Collection[str] | None = None,
    ) -> tuple[Amenity, Journey] | None:
        return None

    def profile(self, floor: str, name: str | None) -> Profile:
        if name == ROBOT.id:
            return ROBOT
        raise LookupError(f"map 'demo' has no profile {name!r}")

    def journey(
        self,
        start: FloorPoint,
        goal: FloorPoint,
        avoid: Collection[Avoid] = (),
        floors: Collection[str] | None = None,
        profile: str | None = None,
    ) -> Journey | None:
        self.asked.append((start.floor, goal.floor, profile))
        here, there = (start.x, start.y), (goal.x, goal.y)
        legs: tuple[WalkLeg | VerticalLeg, ...] = (_walk(start.floor, here, there),)
        if start.floor != goal.floor:
            up = start.floor == "A1"
            door, out = ((10.0, -1.0), (10.0, 1.0)) if up else ((10.0, 1.0), (10.0, -1.0))
            rise = 4.0 if up else -4.0
            lift = VerticalLeg(
                kind="elevator", vertical="lift", floor=start.floor, to=goal.floor,
                points=(door, (10, 0), (10, 0), out), z=(0, 0, rise, rise), length=4,
                seconds=20,
            )  # fmt: skip
            legs = (_walk(start.floor, here, door), lift, _walk(goal.floor, out, there))
        return Journey(start=start, goal=goal, legs=legs, length=0, seconds=0)


def missions(
    clock: FakeClock, navigation: Navigation | None, seed: int = 1, **vehicle: Any
) -> SimulatorConnector:
    robot = {"id": "robot-1", "profile": "robot", "stations": ["dock", "office"], "dwell": "10s"}
    fields = config(
        agvs=None, people=None, sensors=None, seed=seed, stations=STATIONS,
        vehicles=[{**robot, **vehicle}], elevators=[CAR],
    )  # fmt: skip
    context = replace(make_context(clock), navigation=navigation)
    return SimulatorConnector("sim", fields, context, type_name="simulator")


def robot_in(sim: SimulatorConnector) -> tuple[EntityPatch, dict[str, Any]]:
    patch = by_id(sim.step(TICK))["robot-1"]
    assert patch.attributes is not None
    return patch, patch.attributes


class TestMissions:
    def test_its_stations_are_known_and_apart(self) -> None:
        def vehicle(**fields: Any) -> dict[str, Any]:
            return {"id": "r", "profile": "robot", "stations": ["dock", "store"], **fields}

        assert config(stations=STATIONS, vehicles=[vehicle()]).vehicles[0].dwell.seconds == 30
        with pytest.raises(ValidationError, match="vehicle 'r': no station attic"):
            config(stations=STATIONS, vehicles=[vehicle(stations=["dock", "attic"])])
        with pytest.raises(ValidationError, match="a station said twice"):
            config(stations=STATIONS, vehicles=[vehicle(stations=["dock", "dock"])])
        with pytest.raises(ValidationError, match="at least 2"):
            config(stations=STATIONS, vehicles=[vehicle(stations=["dock"])])
        with pytest.raises(ValidationError, match="vehicle 'r' said twice"):
            config(stations=STATIONS, vehicles=[vehicle(), vehicle()])

    def test_it_goes_by_elevator_to_another_floor_alone_in_the_car(self, clock: FakeClock) -> None:
        floors = Floors()
        sim = missions(clock, floors)

        robot, said = robot_in(sim)

        assert floors.asked == [("A1", "B1", "robot")]  # its profile's way
        assert (robot.kind, robot.status) == ("agv", "moving")
        assert said == {
            "profile": "robot",
            "station": None,
            "mission": {"from": "dock", "to": "office"},
            "route": [[10, -1, "A1"], [10, 0, "A1"], [10, 0, "B1"], [10, 1, "B1"], [14, 0, "B1"]],
            "size": [0.8, 0.6],
        }
        assert sim._elevators is not None
        car = sim._elevators._by_shaft["lift"]
        statuses = set()
        alone = False
        for _ in range(1500):
            robot, said = robot_in(sim)
            statuses.add(robot.status)
            if "robot-1" in car.aboard:
                alone = car.aboard["robot-1"].vehicle and len(car.aboard) == 1
            if said["station"] is not None:
                break
        assert alone  # it called the car as a vehicle
        assert statuses == {"moving", "idle"}  # idle waiting for the car
        assert robot.position is not None
        assert (robot.position.floor, xy(robot), robot.position.z) == ("B1", (14, 0), 0)
        assert robot.status == "idle"
        assert (said["station"], said["mission"], said["route"]) == ("office", None, [])

        sim.step(timedelta(seconds=10))  # its dwell
        _, said = robot_in(sim)

        assert said["mission"] == {"from": "office", "to": "dock"}
        assert floors.asked[-1] == ("B1", "A1", "robot")

    def test_its_next_station_is_another_of_its_at_random_as_the_seed_says(
        self, clock: FakeClock
    ) -> None:
        def stops(seed: int) -> list[dict[str, Any]]:
            sim = missions(clock, Floors(), seed, stations=["dock", "store", "yard"], dwell="1s")
            seen: list[dict[str, Any]] = []
            for _ in range(1000):
                mission = robot_in(sim)[1]["mission"]
                if mission is not None and (not seen or seen[-1] != mission):
                    seen.append(mission)
            return seen

        seen = stops(3)

        assert len(seen) > 10
        assert all(m["from"] != m["to"] for m in seen)
        assert all(a["to"] == b["from"] for a, b in itertools.pairwise(seen))
        assert {m["to"] for m in seen} == {"dock", "store", "yard"}
        assert stops(3) == seen

    def test_with_no_way_there_it_waits_and_says_so(self, clock: FakeClock) -> None:
        def warnings(sim: SimulatorConnector) -> list[str]:
            return [entry.message for entry in sim.health.log if entry.level == "warning"]

        # Without routes: straight on its floor, nowhere on another.
        straight = missions(clock, None, stations=["dock", "store"])
        for _ in range(10):
            robot, said = robot_in(straight)
        assert robot.status == "moving"
        x, y = xy(robot)
        assert (x, round(y, 6)) == (2, 2)
        assert said["route"] == [[2, 6, "A1"]]
        assert "size" not in said  # no map to say it
        upstairs = missions(clock, None)
        robot, said = robot_in(upstairs)
        assert (robot.status, xy(robot), said["route"]) == ("idle", (2, 0), [])
        assert said["mission"] == {"from": "dock", "to": "office"}  # given, not under way

        # A profile its map does not have: said once it is so twice in a row.
        unknown = missions(clock, Floors(), profile="drone")
        robot_in(unknown)
        assert warnings(unknown) == []
        for _ in range(round(2 * RETRY / TICK.total_seconds()) + 2):
            robot, said = robot_in(unknown)
        assert len(warnings(unknown)) == 1
        assert "has no profile 'drone'" in warnings(unknown)[0]
        assert (robot.status, said["profile"]) == ("idle", "drone")
