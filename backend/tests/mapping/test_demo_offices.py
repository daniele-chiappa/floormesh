"""The demo's office building, floors O0 and O1 (iteration 20), and the street below its
grounds, floor OS (iteration 21): its map, the stairs, the elevator and the ramp joining its
floors, the walks between them, its crews and elevator, its delivery robot, its view."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from floormesh.connectors.manager import ConnectorsFile
from floormesh.connectors.simulator import SimulatorConfig, SimulatorConnector
from floormesh.core.entity import Entity, Position
from floormesh.core.state import EntityStore
from floormesh.emulators.vda5050 import Vda5050Emulator
from floormesh.mapping.builder import SiteBuild, SitePipeline
from floormesh.mapping.checks import code_issues, floor_issues, opening_issues, scene_issues
from floormesh.mapping.journeys import FloorPoint, Journeys, VerticalLeg
from floormesh.mapping.navigation import NavGrid
from floormesh.mapping.sitedir import load_site_directory
from floormesh.openings.elevators import ElevatorService, shafts_of
from floormesh.views.views import parse_spec
from floormesh.yamlio import load_yaml
from tests.connectors.support import make_context
from tests.support import FakeClock

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


@pytest.fixture(scope="module")
def site() -> SiteBuild:
    manifest, files = load_site_directory(DEMO / "offices")
    return SitePipeline().build(manifest, files)


@pytest.fixture(scope="module")
def journeys(site: SiteBuild) -> Journeys:
    return Journeys(NavGrid.from_scene(floor.scene) for floor in site.floors.values())


def test_the_building_builds_clean_on_its_two_floors_and_the_street(site: SiteBuild) -> None:
    scenes = {floor: built.scene for floor, built in site.floors.items()}
    assert sorted(scenes) == ["O0", "O1", "OS"]
    for scene in scenes.values():
        assert scene_issues(scene) == []
    assert [*code_issues(scenes), *opening_issues(scenes), *floor_issues(scenes)] == []
    rooms = {p.id: str(p.properties["name"]) for s in scenes.values() for p in s.primitives
             if p.kind == "zone" and p.properties.get("type") == "room"}  # fmt: skip
    assert sorted(rooms.values()) == [
        "Canteen", "Corridor", "Lobby", "Office A", "Office B", "Office C", "Office D",
        "Toilet", "Toilet",
    ]  # fmt: skip


def test_u_stairs_and_an_elevator_join_the_floors(site: SiteBuild) -> None:
    stairs = next(p for p in site.floors["O0"].scene.primitives if p.id == "stairs")
    said = stairs.properties
    assert (said["floors"], said["risers"], said["riser"], said["steep"]) == (
        ["O0", "O1"], 20, 0.175, False,
    )  # fmt: skip
    flights = said["flights"]
    assert isinstance(flights, list)
    assert len(flights) == 2  # a U: two flights and a landing
    lifts = [p for f in ("O0", "O1") for p in site.floors[f].scene.primitives
             if p.kind == "elevator"]  # fmt: skip
    assert {p.properties["serves"] == ["O0", "O1"] for p in lifts} == {True}


def test_up_to_the_canteen_and_down_to_the_muster_point_by_the_stairs(
    journeys: Journeys,
) -> None:
    lunch = journeys.journey(FloorPoint(floor="O0", x=12.5, y=16.7),
                             FloorPoint(floor="O1", x=25.5, y=12))  # fmt: skip
    out = journeys.journey(
        FloorPoint(floor="O1", x=12.5, y=16.7), FloorPoint(floor="O0", x=5, y=5),
        avoid=["elevators"],
    )  # fmt: skip
    assert lunch is not None
    assert out is not None
    assert [(leg.kind, leg.floor) for leg in lunch.legs] == [
        ("walk", "O0"), ("stairs", "O0"), ("walk", "O1"),
    ]  # fmt: skip
    assert [leg.kind for leg in out.legs] == ["walk", "stairs", "walk"]
    assert 30 < lunch.length < 50
    assert 50 < out.length < 75


def test_its_crews_and_elevator_run() -> None:
    file = ConnectorsFile.load(DEMO / "connectors.yaml", environ={})
    kinds: set[str] = set()
    for crew in ("sim-off0", "sim-off1"):
        instance = next(i for i in file.connectors if i.id == crew)
        config = SimulatorConfig.model_validate(instance.config)
        assert config.crew is not None
        assert config.floors == (("O1",) if crew == "sim-off0" else ("O0",))
        simulator = SimulatorConnector(crew, config, make_context(FakeClock()), type_name="x")
        for _ in range(40):
            for patch in simulator.step(timedelta(seconds=0.25)):
                simulator.emit(patch)
        kinds |= {e.kind for e in simulator.context.ingestor.store.snapshot()}
    assert {"person", "siren", "elevator"} <= kinds


def test_its_delivery_robot_goes_from_the_street_up_the_ramp_and_by_the_elevator(
    site: SiteBuild,
) -> None:
    """Iteration 21: the delivery robot, an AMR of the emulator with the map's profile, from
    its dock on the street up the entrance ramp, in at the entrance and by the elevator to
    the canteen; the ramp as gentle as it climbs, the car as large as it needs."""
    manifest, _ = load_site_directory(DEMO / "offices")
    robot = next(p for p in manifest.profiles if p.id == "robot")
    grids = Journeys(NavGrid.from_scene(f.scene, profile=robot) for f in site.floors.values())
    config = Vda5050Emulator.load(DEMO / "emulators" / "vda5050.yaml", environ={})
    amr = next(v for v in config.vehicles if v.serial == "AMR-01")
    start, goal = config.stations["dock"], config.stations["canteen"]

    up = grids.journey(
        FloorPoint(floor=start.floor, x=start.at[0], y=start.at[1]),
        FloorPoint(floor=goal.floor, x=goal.at[0], y=goal.at[1]),
        profile=robot,
    )

    assert (config.profile, amr.version, amr.stations[0]) == ("robot", "3.0.0", "dock")
    assert config.maps["offices-street"] == "OS"
    assert up is not None
    assert [(leg.kind, leg.floor) for leg in up.legs] == [
        ("walk", "OS"), ("ramp", "OS"), ("walk", "O0"), ("elevator", "O0"), ("walk", "O1"),
    ]  # fmt: skip
    ramp, lift = up.legs[1], up.legs[3]
    assert isinstance(ramp, VerticalLeg)
    assert isinstance(lift, VerticalLeg)
    assert (ramp.vertical, ramp.to) == ("ramp", "O0")
    assert lift.capacity is not None  # a vehicle rides alone, whatever it says
    assert 40 < up.length < 70
    # The simulators have no vehicles of their own here any more.
    file = ConnectorsFile.load(DEMO / "connectors.yaml", environ={})
    for crew in ("sim-off0", "sim-off1"):
        instance = next(i for i in file.connectors if i.id == crew)
        assert SimulatorConfig.model_validate(instance.config).vehicles == ()


def test_the_ramp_takes_wheelchairs_too(site: SiteBuild, journeys: Journeys) -> None:
    ramp = next(p for p in site.floors["OS"].scene.primitives if p.id == "ramp")
    slope = ramp.properties["slope"]
    assert isinstance(slope, float)
    assert 0.041 < slope < 0.042  # 0.5 m over 12 m
    rolled = journeys.journey(
        FloorPoint(floor="OS", x=17, y=-7.5), FloorPoint(floor="O0", x=24, y=12),
        avoid=["stairs"],
    )  # fmt: skip
    assert rolled is not None
    assert [leg.kind for leg in rolled.legs] == ["walk", "ramp", "walk"]


def test_its_view_shows_its_floors() -> None:
    spec = parse_spec(load_yaml((DEMO / "views" / "offices.yaml").read_text()))
    assert (spec.maps, spec.floors) == (("demo-offices",), ("O0", "O1", "OS"))


def test_the_robot_on_the_ramp_is_as_high_as_the_ramp_whatever_its_map(site: SiteBuild) -> None:
    """Iteration 21: an AMR's map is the grounds' until it is off the ramp going down, the
    street's until it is off it going up; the server has it on the ramp all the same."""
    elevators = ElevatorService(EntityStore())
    elevators.set_shafts(shafts_of(f.scene for f in site.floors.values()))

    def placed(floor: str, y: float) -> tuple[str, float]:
        at = Position(x=24, y=y, z=0, floor=floor, ts_source=datetime.now(UTC))
        amr = Entity(id="amr", source="fleet", kind="agv", position=at)
        position = elevators.place(amr).position
        assert position is not None
        return position.floor, position.z

    down = placed("O0", -6.0)  # 5.8 m up a 12 m ramp rising 0.5 m
    up = placed("OS", -6.0)
    assert down == up
    assert down[0] == "OS"
    assert down[1] == pytest.approx(5.8 / 12 * 0.5, abs=0.005)
    assert placed("O0", 3.0) == ("O0", 0)  # on the grounds
    assert placed("OS", -13.0) == ("OS", 0)  # on the street, past its foot
