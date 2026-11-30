"""The demo's warehouse, floor W1 (iteration 12, ADR-0040): its racks and 2,400 storage
locations, its simulated stock and AGVs, its view."""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
import shapely

from floormesh.connectors.manager import ConnectorsFile
from floormesh.connectors.simulator import SimulatorConfig, SimulatorConnector
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.checks import code_issues, scene_issues
from floormesh.mapping.locations import locations_of
from floormesh.mapping.primitives import ExtrusionPrimitive
from floormesh.mapping.scene import FloorScene
from floormesh.mapping.sitedir import load_site_directory
from floormesh.views.views import parse_spec
from floormesh.yamlio import load_yaml
from tests.connectors.support import make_context
from tests.connectors.test_stock import Warehouse
from tests.support import FakeClock

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


@pytest.fixture(scope="module")
def scene() -> FloorScene:
    manifest, files = load_site_directory(DEMO / "warehouse")
    build = SitePipeline().build(manifest, files)
    assert build.floors["W1"].warnings == []
    return build.floors["W1"].scene


def test_its_racks_hold_2400_locations_with_codes(scene: FloorScene) -> None:
    assert scene_issues(scene) == []
    assert code_issues({"W1": scene}) == []
    codes = {location.code for location in locations_of(scene, "demo-warehouse")}
    racked = {code for code in codes if code[0].isdigit()}
    assert len(racked) == 2400
    assert codes - racked == {f"DOCK-{n}" for n in range(1, 5)} | {
        f"STAGE-{n:02}" for n in range(1, 9)
    }
    # Aisle 1 has its east face only (B), aisle 11 its west face only (A).
    assert {"01B-01-A1", "05A-07-B1", "05B-10-F2", "11A-01-A1"} <= codes
    assert not {"01A-01-A1", "11B-01-A1"} & codes


def test_its_agvs_drive_the_aisles_not_through_racks(scene: FloorScene) -> None:
    file = ConnectorsFile.load(DEMO / "connectors.yaml", environ={})
    instance = next(i for i in file.connectors if i.id == "sim-wh")
    config = SimulatorConfig.model_validate(instance.config)
    assert config.agvs is not None
    assert config.stock is not None
    racks = shapely.union_all(
        [
            shapely.Polygon(p.shape)
            for p in scene.primitives
            if isinstance(p, ExtrusionPrimitive) and p.kind == "rack"
        ]
    )
    route = shapely.LinearRing(config.agvs.route)
    assert not route.intersects(racks)


def test_its_agvs_head_for_its_locations() -> None:
    file = ConnectorsFile.load(DEMO / "connectors.yaml", environ={})
    instance = next(i for i in file.connectors if i.id == "sim-wh")
    config = SimulatorConfig.model_validate(instance.config)
    assert config.stock is not None
    manifest, files = load_site_directory(DEMO / "warehouse")
    floor = SitePipeline().build(manifest, files).floors["W1"].scene
    codes = sorted(loc.code for loc in locations_of(floor, "demo-warehouse"))
    warehouse = Warehouse(codes, "demo-warehouse")
    context = replace(make_context(FakeClock()), locations=warehouse)
    sim = SimulatorConnector("sim-wh", config, context, type_name="simulator")
    for _ in range(40):  # 20 s: a task every 3 s
        patches = sim.step(timedelta(seconds=0.5))
    targets = {p.id: (p.attributes or {}).get("target") for p in patches}
    assert len(targets) == 4
    assert all(target in codes for target in targets.values())
    assert len(warehouse.kept) == len(codes)  # every location has a state


def test_its_view_shows_and_searches_locations() -> None:
    spec = parse_spec(load_yaml((DEMO / "views" / "warehouse.yaml").read_text()))
    assert spec.maps == ("demo-warehouse",)
    assert spec.locations
    assert spec.search.locations
    assert spec.search.articles is not None
    assert spec.search.articles.integration is None  # from the locations' state
