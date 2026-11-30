"""Simulated operators (ADR-0028): clocking in, working, breaks, the team leader."""

import itertools
import math
import random
import uuid
from collections.abc import Collection
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import shapely

from floormesh.connectors.crew import Crew, CrewSimulation, Report
from floormesh.connectors.simulator import SimulatorConfig, SimulatorConnector
from floormesh.core.events import AlarmRaised
from floormesh.core.geometry import Vec2
from floormesh.mapping.journeys import Avoid, FloorPoint, Journey, WalkLeg
from floormesh.mapping.manifest import Profile
from floormesh.mapping.navigation import Amenity
from floormesh.mapping.profiles import BUILT_IN
from tests.connectors.support import make_context
from tests.support import FakeClock

CREW = {
    "entrance": [0, 5],
    "clock": {"reader": "TC-R", "at": [2, 5]},
    "benches": [
        {"id": "wb-1", "at": [10, 5], "counter": "CNT-1", "terminal": "TRM-1", "badge": "BDG-1",
         "rate": 3600},
    ],
    "leader": [2, 8],
    "shift": "60s",
    "off": "10s",
    "break_every": "30s",
    "break_for": "5s",
    "needs_every": "10h",
    "slow_every": "10h",
    "fix_for": "3s",
    "speed": 2,
}  # fmt: skip


class Routes:
    """Straight routes, and a break area and an exit."""

    def __init__(self) -> None:
        self.asked: list[tuple[Vec2, Vec2]] = []

    def path(
        self, floor: str, start: Vec2, goal: Vec2, profile: str | None = None
    ) -> list[Vec2] | None:
        self.asked.append((start, goal))
        return [start, goal]

    def journey(
        self,
        start: FloorPoint,
        goal: FloorPoint,
        avoid: Collection[Avoid] = (),
        floors: Collection[str] | None = None,
        profile: str | None = None,
    ) -> Journey | None:
        return None  # the crew keeps to its floor

    def nearest(
        self,
        start: FloorPoint,
        kind: str,
        avoid: Collection[Avoid] = (),
        floors: Collection[str] | None = None,
    ) -> tuple[Amenity, Journey] | None:
        """As the crow flies, the routes being straight."""
        here = (start.x, start.y)
        places = self.amenities(start.floor, kind)
        if not places:
            return None
        nearest = min(places, key=lambda a: math.dist(here, a.centre))
        self.asked.append((here, nearest.centre))
        walk = WalkLeg(floor=start.floor, points=(here, nearest.centre), length=0, seconds=0)
        goal = FloorPoint(floor=start.floor, x=nearest.centre[0], y=nearest.centre[1])
        return nearest, Journey(start=start, goal=goal, legs=(walk,), length=0, seconds=0)

    def amenities(self, floor: str, kind: str | None = None) -> list[Amenity]:
        places = [
            Amenity("pause", "break_area", "Break area", shapely.box(14, 4, 16, 6), (15, 5)),
            Amenity("door", "exit", "Exit", shapely.box(0, 0, 1, 1), (0.5, 0.5)),
        ]
        return [a for a in places if kind is None or a.kind == kind]

    def profile(self, floor: str, name: str | None) -> Profile:
        if name in (None, "person"):
            return BUILT_IN[0]
        raise LookupError(f"no profile {name!r} on floor {floor!r}")


def crew(**changes: Any) -> tuple[CrewSimulation, Routes]:
    routes = Routes()
    simulation = CrewSimulation(
        Crew.model_validate({**CREW, **changes}),
        "A1",
        random.Random(1),  # noqa: S311
        navigation=lambda: routes,
        clock=lambda: datetime(2026, 9, 29, 8, tzinfo=UTC),
    )
    return simulation, routes


def run(simulation: CrewSimulation, since: float, until: float) -> list[Report]:
    reports: list[Report] = []
    t = since
    while t < until:
        t = round(t + 0.5, 3)
        reports += simulation.step(t, 0.5)
    return reports


def of(reports: list[Report], entity_id: str) -> list[dict[str, Any]]:
    return [r.fields for r in reports if r.entity_id == entity_id]


def test_an_operator_s_shift() -> None:
    simulation, routes = crew()
    arriving = run(simulation, 0, 9)
    assert [f["attributes"]["direction"] for f in of(arriving, "TC-R")] == ["in"]
    assert simulation.doing("op-01") == "working"
    assert routes.asked[0] == ((0, 5), (2, 5))  # the clock first, then the bench
    working = run(simulation, 9, 25)
    phases = {f["attributes"]["phase"] for f in of(working, "TRM-1")}
    counts = [f["attributes"]["count"] for f in of(working, "CNT-1")]
    assert phases == {"running"}
    assert counts == sorted(counts)
    assert counts[-1] >= 15  # a piece a second
    assert of(working, "BDG-1")[-1]["attributes"]["badge"] == "B-2001"

    # On a break (30 s after sitting down): the bench pauses, then goes on.
    away = run(simulation, 25, 45)
    assert simulation.doing("op-01") in ("away", "back", "working")
    phases_away = [f["attributes"]["phase"] for f in of(away, "TRM-1")]
    assert "paused" in phases_away
    assert of(away, "BDG-1")[phases_away.index("paused")]["attributes"]["badge"] is None
    assert any(goal == (15, 5) for _, goal in routes.asked)  # to the break area
    paused_counts = [
        f["attributes"]["count"]
        for f, phase in zip(of(away, "CNT-1"), phases_away, strict=True)
        if phase == "paused"
    ]
    assert len(set(paused_counts)) == 1  # nothing made meanwhile
    back = run(simulation, 45, 60)
    assert simulation.doing("op-01") == "working"
    assert of(back, "TRM-1")[-1]["attributes"]["phase"] == "running"

    # The shift ends: badge out, out through the exit, gone; back later.
    leaving = run(simulation, 60, 80)
    assert [f["attributes"]["direction"] for f in of(leaving, "TC-R")] == ["out"]
    assert simulation.doing("op-01") == "off"
    assert of(leaving, "op-01")[-1]["position"][:2] == (0.5, 0.5)
    again = run(simulation, 80, 95)
    assert [f["attributes"]["direction"] for f in of(again, "TC-R")] == ["in"]


def test_staggered_operators_change_and_rest_one_after_the_other() -> None:
    """The demo's operators all left at once at the end of their shifts, and the
    floor stayed empty for minutes. Its timings: shifts of 40 minutes, breaks every 12."""
    benches = [
        {"id": f"wb-{n}", "at": [10 + 2 * n, 5], "counter": f"CNT-{n}", "terminal": f"TRM-{n}",
         "rate": 120}
        for n in range(1, 6)
    ]  # fmt: skip

    def longest_short(**changes: Any) -> float:
        """Over three shifts, the longest stretch with fewer than 3 operators at work."""
        simulation, _ = crew(
            benches=benches, shift="40m", off="3m", break_every="12m", break_for="2m",
            **changes,
        )  # fmt: skip
        longest = since = 0.0
        t = 0.0
        while t < 150 * 60:
            t = round(t + 1.0, 3)
            simulation.step(t, 1.0)
            working = sum(simulation.doing(f"op-0{n}") == "working" for n in range(1, 6))
            if t <= 60 or working >= 3:  # all of them come in first
                since = t
            longest = max(longest, t - since)
        return longest

    # All of them leave at once, and come back together: minutes (here the walks are short,
    # and the benches need no setup).
    assert longest_short() > 150
    assert longest_short(stagger=True) < 90  # two on a break, a third changing: briefly


def test_a_bench_set_up_stopped_and_scrapping_for_its_oee() -> None:
    """ADR-0055: each shift starts with a setup for a new order; the bench keeps `pace` of
    its orders' ideal cycle, scraps some pieces and stops now and then, its reason said or
    not."""
    simulation, _ = crew(
        pace=0.5, scrap=0.2, stop_every="8s", stop_for="3s", setup_for="4s", unexplained=0.5,
        reasons=["material"], shift="40s", break_every="10h",
    )  # fmt: skip
    reports = run(simulation, 0, 60)
    terminal = [f["attributes"] for f in of(reports, "TRM-1")]
    phases = [a["phase"] for a in terminal]
    assert phases[phases.index("setup") + 1] == "running"  # set up, then it runs
    assert {a["cycle_time"] for a in terminal} == {1.0}  # 3,600 an hour: a second a piece
    stops = [a for a in terminal if a["phase"] == "stopped"]
    assert stops
    assert {a["reason"] for a in stops} <= {"material", None}
    assert all(a["reason"] is None for a in terminal if a["phase"] != "stopped")
    counter = of(reports, "CNT-1")[-1]["attributes"]
    assert 0 < counter["scrap"] < counter["count"]
    assert counter["count"] < 20  # at half the ideal pace, in a 40 s shift
    again = run(simulation, 60, 110)  # the next shift: set up for a new order
    orders = {a["order"] for a in (f["attributes"] for f in of(again, "TRM-1"))}
    assert orders == {"ORD-4102"}
    assert "setup" in {f["attributes"]["phase"] for f in of(again, "TRM-1")}


def test_the_team_leader_sets_a_slow_bench_right() -> None:
    simulation, _ = crew()
    run(simulation, 0, 10)
    bench = simulation.bench("wb-1")
    bench.slow = True
    slow = run(simulation, 10, 20)
    counts = [f["attributes"]["count"] for f in of(slow, "CNT-1")]
    assert counts[-1] - counts[0] <= 6  # 40% of a piece a second
    simulation.alarm("wb-1")
    simulation.alarm("wb-1")  # told twice: goes once
    simulation.alarm("elsewhere")  # not a bench of theirs
    walked = run(simulation, 20, 40)
    leader = of(walked, "op-lead")
    assert any(abs(f["position"][0] - 11) < 0.01 for f in leader)  # beside the bench
    assert not bench.slow
    assert simulation.doing("op-lead") == "working"
    assert leader[-1]["position"][:2] == (2, 8)  # back at their post


def test_the_simulator_walks_its_crew_and_hears_alarms() -> None:
    clock = FakeClock()
    config = SimulatorConfig.model_validate({"floor": "A1", "crew": CREW})
    simulator = SimulatorConnector("sim", config, make_context(clock), type_name="simulator")
    for _ in range(20):
        for patch in simulator.step(timedelta(seconds=0.5)):
            simulator.emit(patch)
    store = simulator.context.ingestor.store
    operator = store.get("op-01")
    assert operator is not None
    assert (operator.kind, operator.attributes["badge"]) == ("person", "B-2001")
    assert operator.position is not None
    assert store.get("TC-R") is not None  # badged in

    def raised(priority: str) -> None:
        simulator.context.bus.publish(
            AlarmRaised(
                ts=clock(), occurrence=uuid.uuid4(), rule="slow", priority=priority,
                subject="wb-1", subject_type="entity", active=True, acknowledged=False,
            )
        )  # fmt: skip
        simulator.step(timedelta(seconds=0.5))

    raised("medium")  # for the shift's review: nobody walks
    assert simulator._crew is not None
    assert simulator._crew.doing("op-lead") == "working"
    raised("high")
    assert simulator._crew.doing("op-lead") == "to_bench"


def test_the_crowd_walks_the_routes_when_the_floor_has_them() -> None:
    routes = Routes()
    detour: dict[Vec2, Vec2] = {}

    def path(floor: str, start: Vec2, goal: Vec2, profile: str | None = None) -> list[Vec2] | None:
        corner = (start[0], goal[1])  # an L: never across
        detour[goal] = corner
        return [start, corner, goal]

    routes.path = path  # type: ignore[method-assign]
    clock = FakeClock()
    context = make_context(clock)
    area = [[0, 0], [30, 0], [30, 20], [0, 20]]
    config = SimulatorConfig.model_validate(
        {"floor": "A1", "seed": 3, "people": {"count": 1, "area": area, "max_pause": "0s"}}
    )
    simulator = SimulatorConnector(
        "sim", config, replace(context, navigation=routes), type_name="simulator"
    )
    seen = []
    for _ in range(200):
        [patch] = simulator.step(timedelta(seconds=0.2))
        assert patch.position is not None
        seen.append((patch.position.x, patch.position.y))

    # Every stretch runs along x or along y, turning at a corner: the L-shaped routes, never
    # a diagonal.
    def straight(a: Vec2, b: Vec2) -> bool:
        return abs(a[0] - b[0]) < 2e-3 or abs(a[1] - b[1]) < 2e-3

    corners = set(detour.values())
    moves = [(a, b) for a, b in itertools.pairwise(seen) if a != b]
    assert all(
        straight(a, b) or any(straight(a, c) and straight(c, b) for c in corners) for a, b in moves
    )


def test_an_evacuation_takes_everyone_to_the_muster_point_and_back() -> None:
    routes = Routes()
    muster = Amenity("yard", "muster_point", "Yard", shapely.box(20, 0, 24, 4), (22, 2))
    original = routes.amenities
    routes.amenities = lambda floor, kind=None: (  # type: ignore[method-assign]
        [muster] if kind == "muster_point" else original(floor, kind)
    )
    simulation = CrewSimulation(
        Crew.model_validate(CREW),
        "A1",
        random.Random(1),  # noqa: S311
        navigation=lambda: routes,
        clock=lambda: datetime(2026, 9, 29, 8, tzinfo=UTC),
    )
    run(simulation, 0, 10)
    assert simulation.doing("op-01") == "working"
    simulation.evacuate(True)
    out = run(simulation, 10, 25)
    assert of(out, "op-01")[-1]["position"][:2] == (22, 2)
    assert of(out, "op-lead")[-1]["position"][:2] == (22, 2)
    assert of(out, "TRM-1")[-1]["attributes"]["phase"] == "paused"
    simulation.evacuate(False)
    back = run(simulation, 25, 34)  # before the next break
    assert simulation.doing("op-01") == "working"
    assert of(back, "TRM-1")[-1]["attributes"]["phase"] == "running"
