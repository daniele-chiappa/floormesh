"""The demo's production hall, floor P1 (iteration 9): its map, walking routes, crews, rules."""

from datetime import timedelta
from pathlib import Path

import pytest

from floormesh.alarms.models import AlarmRuleSpec
from floormesh.connectors.envsubst import substitute
from floormesh.connectors.manager import ConnectorsFile
from floormesh.connectors.opcua.config import OpcUaConfig
from floormesh.connectors.simulator import SimulatorConfig, SimulatorConnector
from floormesh.emulators.opcua import OpcUaEmulator
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.checks import scene_issues
from floormesh.mapping.navigation import NavGrid
from floormesh.mapping.scene import FloorScene
from floormesh.mapping.sitedir import load_site_directory
from floormesh.views.views import parse_spec
from floormesh.yamlio import load_yaml
from tests.connectors.support import make_context
from tests.support import FakeClock

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


@pytest.fixture(scope="module")
def scene() -> FloorScene:
    manifest, files = load_site_directory(DEMO / "production")
    build = SitePipeline().build(manifest, files)
    return build.floors["P1"].scene


def test_the_hall_builds_clean_with_its_places(scene: FloorScene) -> None:
    assert scene_issues(scene) == []
    zones = {p.id: p.properties for p in scene.primitives if p.kind == "zone"}
    assert {z for z, props in zones.items() if props.get("level") == "department"} == {
        "assembly",
        "machining",
    }
    assert zones["cell-a1"]["parent"] == "assembly"
    assert zones["toilet"]["people"] == "hidden"
    fixtures = [p for p in scene.primitives if p.kind == "fixture"]
    assert len(fixtures) == 12  # ten workbenches and two time clocks


def test_everyone_can_walk_everywhere(scene: FloorScene) -> None:
    grid = NavGrid.from_scene(scene)
    assert grid.islands == 1
    kinds = sorted(a.kind for a in grid.amenities)
    assert kinds == ["break_area", "coffee", "exit", "exit", "muster_point", "toilet"]
    for bench in ((6, 30.7), (33, 30.7), (46, 30.7), (73, 30.7)):
        assert grid.path((40, 1.2), bench) is not None  # from the entrance
        assert grid.path(bench, (85.5, 13)) is not None  # to the muster point


def test_its_crews_and_sirens_run() -> None:
    file = ConnectorsFile.load(DEMO / "connectors.yaml", environ={})
    for crew in ("sim-asm", "sim-mac"):
        instance = next(i for i in file.connectors if i.id == crew)
        config = SimulatorConfig.model_validate(instance.config)
        assert config.crew is not None
        simulator = SimulatorConnector(crew, config, make_context(FakeClock()), type_name="x")
        for _ in range(40):
            for patch in simulator.step(timedelta(seconds=0.25)):
                simulator.emit(patch)
        store = simulator.context.ingestor.store
        assert any(e.kind == "person" for e in store.snapshot())
        assert any(e.kind == "siren" for e in store.snapshot())


def test_its_presses_are_read_over_opc_ua() -> None:
    """The emulator's presses, trusted from the certificate it keeps, in the assembly hall."""
    file = ConnectorsFile.load(DEMO / "connectors.yaml", environ={})
    instance = next(i for i in file.connectors if i.id == "presses")
    config = OpcUaConfig.model_validate(substitute(instance.config, {}))
    assert config.security == "sign_and_encrypt"
    assert [p.name for p in config.trusted_files] == ["server.der"]
    assert config.machinery is not None
    assert sorted(config.machinery.positions) == ["PR-1", "PR-2", "PR-3"]
    emulated = OpcUaEmulator.load(DEMO / "emulators" / "opcua.yaml")
    assert sorted(m.id for m in emulated.machines) == ["PR-1", "PR-2", "PR-3"]
    assert {n.attribute for n in config.machinery.nodes} >= {"pieces", "scrap", "reason", "cycle"}


def test_its_views_and_rules_are_valid() -> None:
    for name in ("production", "control-room"):
        spec = parse_spec(load_yaml((DEMO / "views" / f"{name}.yaml").read_text()))
        assert spec.maps == ("demo-production",)
    control = parse_spec(load_yaml((DEMO / "views" / "control-room.yaml").read_text()))
    assert control.layout is not None
    assert [w.tool or w.entity for w in control.layout.windows] == [
        "alarms",
        "rollcall",
        "places",
        "SIR-ASM",
        "SIR-MAC",
        "SIR-SRV",
    ]
    rules = [
        AlarmRuleSpec.model_validate(load_yaml(path.read_text()))
        for path in sorted((DEMO / "alarm-rules").glob("*.yaml"))
    ]
    assert [r.id for r in rules] == [
        "bench-unattended",
        "device-error",
        "device-offline",
        "door-forced",
        "electricity-off-work",
        "oee-low",
        "power-peak",
        "slow-bench",
        "stop-unexplained",
    ]
