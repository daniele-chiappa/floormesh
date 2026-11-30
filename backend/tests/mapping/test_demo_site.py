"""The demo site end to end: DXF + SVG → scene, glTF, cache, zones and the simulator."""

from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import trimesh
import yaml

from floormesh.cli import main
from floormesh.connectors.base import ConnectorContext
from floormesh.connectors.manager import ConnectorsFile
from floormesh.connectors.simulator import SimulatorConfig, SimulatorConnector
from floormesh.core.bus import EventBus
from floormesh.core.events import ZoneEntered
from floormesh.core.expressions import Expression
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.core.zones import ZoneEngine
from floormesh.mapping import builder
from floormesh.mapping.builder import SiteBuild, SiteBuildError, SitePipeline, source_hash
from floormesh.mapping.cache import SceneCache
from floormesh.mapping.checks import scene_issues
from floormesh.mapping.gltf import scene_to_glb
from floormesh.mapping.manifest import SiteManifest
from floormesh.mapping.primitives import ExtrusionPrimitive, OpeningPrimitive
from floormesh.mapping.scene import FloorScene
from floormesh.mapping.sitedir import load_site_directory
from floormesh.storage.assets import FilesystemAssetStorage
from tests.support import FakeClock

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


@pytest.fixture(scope="module")
def demo() -> tuple[SiteManifest, dict[str, bytes]]:
    return load_site_directory(DEMO)


@pytest.fixture(scope="module")
def build(demo: tuple[SiteManifest, dict[str, bytes]]) -> SiteBuild:
    return SitePipeline().build(*demo)


def test_the_demo_floor_has_walls_racks_zones_and_floor(build: SiteBuild) -> None:
    floor = build.floors["A1"]
    kinds = sorted({p.kind for p in floor.scene.primitives})

    assert kinds == [
        "column",
        "door",
        "floor",
        "gate",
        "lintel",
        "rack",
        "sectional_door",
        "shape",
        "sill",
        "tray",
        "wall",
        "window",
        "zone",
    ]
    # Its doors, gates and windows stand in their walls (the gate on its own, at the entrance).
    codes = {i.code for i in scene_issues(floor.scene)}
    assert not {c for c in codes if c.startswith("opening")}
    bay = next(p for p in floor.scene.primitives if p.id == "bay-1")
    assert isinstance(bay, OpeningPrimitive)
    assert (bay.kind, bay.width, bay.head, bay.timeout) == ("sectional_door", 4, 4, 15)
    assert [s.role for s in bay.sources] == ["contact", "actuator", "command"]
    trays = [
        p for p in floor.scene.primitives if isinstance(p, ExtrusionPrimitive) and p.kind == "tray"
    ]
    assert [(t.id, t.base_z) for t in trays] == [("tray-north", 3.0), ("tray-south", 3.0)]
    assert sum(p.kind == "rack" for p in floor.scene.primitives) == 8
    assert floor.scene.bounds.model_dump() == {"min": (-0.15, -0.15), "max": (60.15, 30.15)}
    assert floor.warnings == []


def test_zones_come_from_both_the_svg_and_the_dxf(build: SiteBuild) -> None:
    zones = {zone.id: zone for zone in build.zones}

    assert {zone_id: zone.type for zone_id, zone in zones.items()} == {
        "charging-bay": "charging",
        "office": "office",
        "picking-area": "picking",
        "press-area": "danger",
        "zone-storage-1": "storage",
    }
    press = zones["press-area"]
    assert sorted(press.shape) == [(26.0, 3.0), (26.0, 9.0), (34.0, 3.0), (34.0, 9.0)]
    assert press.name == "Press area"


def test_builds_are_deterministic_and_keyed_by_content(
    demo: tuple[SiteManifest, dict[str, bytes]], build: SiteBuild
) -> None:
    manifest, files = demo
    again = SitePipeline().build(manifest, files)
    edited = {**files, "maps/a1-layout.svg": files["maps/a1-layout.svg"] + b"\n"}

    assert again.floors["A1"].scene == build.floors["A1"].scene
    assert again.source_hash == build.source_hash
    assert source_hash(manifest, edited) != build.source_hash


def test_scene_json_round_trips(build: SiteBuild) -> None:
    scene = build.floors["A1"].scene

    assert FloorScene.model_validate_json(scene.model_dump_json()) == scene


def test_scene_glb_is_valid_gltf_with_y_up(build: SiteBuild) -> None:
    data = scene_to_glb(build.floors["A1"].scene)

    loaded = trimesh.load(trimesh.util.wrap_as_stream(data), file_type="glb", force="scene")
    assert isinstance(loaded, trimesh.Scene)
    (min_x, _, min_z), (max_x, max_y, max_z) = loaded.bounds
    assert data[:4] == b"glTF"
    # Everything but the route marking (an outline) and the openings (clients draw them):
    # the walls cut by the doors and windows, with their lintels and sills.
    assert len(loaded.geometry) == 39
    assert max_y == pytest.approx(6.0)  # racks: 5 levels of 1.2 m, now along +y
    assert (min_x, max_x) == pytest.approx((-0.15, 60.15))
    assert (min_z, max_z) == pytest.approx((-30.15, 0.15))  # site y becomes -z


async def test_scene_cache(build: SiteBuild, tmp_path: Path) -> None:
    cache = SceneCache(FilesystemAssetStorage(tmp_path))

    assert await cache.scene(build.source_hash, "A1") is None
    await cache.store(build)

    assert await cache.scene(build.source_hash, "A1") == build.floors["A1"].scene
    glb = await cache.glb(build.source_hash, "A1")
    assert glb is not None
    assert glb[:4] == b"glTF"


async def test_scenes_are_built_again_after_an_upgrade(build: SiteBuild, tmp_path: Path) -> None:
    # A published version keeps its source hash: a new FloorMesh or plugin must miss its scenes.
    assets = FilesystemAssetStorage(tmp_path)
    await SceneCache(assets, pipeline="floormesh 1\nfloormesh-extra==1.0").store(build)

    upgraded = SceneCache(assets, pipeline="floormesh 1\nfloormesh-extra==1.1")
    same = SceneCache(assets, pipeline="floormesh 1\nfloormesh-extra==1.0")

    assert await upgraded.scene(build.source_hash, "A1") is None
    assert await same.scene(build.source_hash, "A1") == build.floors["A1"].scene


def test_the_pipeline_counts_the_plugins_installed(
    demo: tuple[SiteManifest, dict[str, bytes]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def points(group: str) -> list[SimpleNamespace]:
        dist = SimpleNamespace(name="floormesh-extra", version="1.2")
        return [SimpleNamespace(dist=dist, value="extra:Importer")] if "importers" in group else []

    plain = source_hash(*demo)
    builder.pipeline_fingerprint.cache_clear()
    monkeypatch.setattr(builder, "entry_points", points)
    try:
        fingerprint = builder.pipeline_fingerprint()
    finally:
        builder.pipeline_fingerprint.cache_clear()

    assert fingerprint.splitlines()[1:] == ["floormesh-extra==1.2"]
    assert source_hash(*demo, pipeline=fingerprint) != plain


def test_errors_are_collected(demo: tuple[SiteManifest, dict[str, bytes]]) -> None:
    manifest, files = demo
    broken = manifest.model_copy(
        update={
            "layer_rules": (
                *manifest.layer_rules[:1],
                manifest.layer_rules[1].model_copy(update={"generator": "escalator"}),
            )
        }
    )

    with pytest.raises(
        SiteBuildError,
        match=r"missing source file 'maps/a1-layout\.svg'.*unknown generator 'escalator'",
    ):
        SitePipeline().build(broken, {"maps/a1-structure.dxf": files["maps/a1-structure.dxf"]})


def test_invalid_generator_parameters_name_the_layer(
    demo: tuple[SiteManifest, dict[str, bytes]],
) -> None:
    manifest, files = demo
    rules = list(manifest.layer_rules)
    rules[0] = rules[0].model_copy(update={"params": {"height": -1}})

    with pytest.raises(
        SiteBuildError, match="layer 'A-WALL': invalid parameters for generator 'wall'"
    ):
        SitePipeline().build(manifest.model_copy(update={"layer_rules": tuple(rules)}), files)


def test_unmatched_layers_are_reported(demo: tuple[SiteManifest, dict[str, bytes]]) -> None:
    manifest, files = demo
    only_walls = manifest.model_copy(update={"layer_rules": manifest.layer_rules[:1]})

    warnings = SitePipeline().build(only_walls, files).floors["A1"].warnings

    assert "layer 'RACKS' matches no rule: 8 shape(s) skipped" in warnings


def test_agvs_of_the_demo_simulator_enter_the_danger_zone(build: SiteBuild) -> None:
    """Acceptance criterion 6, server side: the route crosses the press area."""
    clock = FakeClock()
    bus = EventBus()
    entered = bus.subscribe(ZoneEntered)
    ingestor = Ingestor(store=EntityStore(), bus=bus, zones=ZoneEngine(build.zones), clock=clock)
    instance = next(
        c for c in ConnectorsFile.load(DEMO / "connectors.yaml").connectors if c.type == "simulator"
    )
    simulator = SimulatorConnector(
        instance.id,
        SimulatorConfig.model_validate(instance.config),
        ConnectorContext(ingestor=ingestor, bus=bus, clock=clock),
        type_name="simulator",
    )

    for _ in range(600):  # two simulated minutes at 5 Hz
        clock.advance(0.2)
        for patch in simulator.step(timedelta(milliseconds=200)):
            simulator.emit(patch)

    danger = [
        e for e in entered.drain()
        if isinstance(e, ZoneEntered) and e.entity_id.startswith("agv") and e.zone.type == "danger"
    ]  # fmt: skip
    assert danger, "no AGV entered the press area"
    assert {e.zone.id for e in danger} == {"press-area"}
    assert Expression("event.zone.type == 'danger'").matches(
        {"event": danger[0].model_dump(mode="json")}
    )


def test_cli_builds_scene_files(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["map", "build", str(DEMO), "--out", str(tmp_path)]) == 0

    output = capsys.readouterr().out
    assert (
        "floor A1: 4 column, 1 door, 1 floor, 1 gate, 4 lintel, 8 rack, 1 sectional_door, "
        "1 shape, 2 sill, 2 tray, 13 wall, 2 window, 5 zone"
    ) in output
    assert "zone press-area (danger)" in output
    assert (
        FloorScene.model_validate_json((tmp_path / "A1.scene.json").read_text()).site
        == "demo-plant"
    )
    assert (tmp_path / "A1.scene.glb").read_bytes()[:4] == b"glTF"


def test_cli_reports_broken_sites(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "site.yaml").write_text(
        yaml.safe_dump({"site": "x", "floors": [{"id": "A1", "sources": [{"file": "a.svg"}]}]})
    )

    assert main(["map", "build", str(tmp_path)]) == 1
    assert "missing source file 'a.svg'" in capsys.readouterr().err
