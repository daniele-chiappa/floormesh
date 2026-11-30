"""The demo's halls drawn in CAD, floor C1 (iteration 15, ADR-0057): the example plan, the
rules that import it, and the sketch traced over it."""

import importlib.util
import json
import math
from collections import Counter
from pathlib import Path

import pytest

from floormesh.mapping.builder import FloorBuild, SitePipeline
from floormesh.mapping.primitives import ExtrusionPrimitive
from floormesh.mapping.sitedir import load_site_directory
from floormesh.views.views import parse_spec
from floormesh.yamlio import load_yaml

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


@pytest.fixture(scope="module")
def floor() -> FloorBuild:
    manifest, files = load_site_directory(DEMO / "cad")
    build = SitePipeline().build(manifest, files)
    assert build.floors["C1"].warnings == []
    return build.floors["C1"]


def test_what_cad_hides_the_annotations_the_forklifts_and_the_title_block_stay_out(
    floor: FloorBuild,
) -> None:
    assert floor.skipped == {
        "layer_off": 6,  # the benches
        "layer_frozen": 8,  # the old layout
        "layer_excluded": 10,  # texts, a note, dimensions, the north arrow
        "block_dropped": 4,  # the forklifts
        "outside_crop": 1,  # the title block
    }
    assert floor.scene.bounds.max[0] == pytest.approx(126.0)  # hall B's east wall


def test_the_racks_are_their_blocks_footprints_the_block_array_too(floor: FloorBuild) -> None:
    racks = [p for p in floor.scene.primitives if p.kind == "rack"]

    assert len(racks) == 160
    assert all(isinstance(r, ExtrusionPrimitive) for r in racks)
    first_row = [r for r in racks if isinstance(r, ExtrusionPrimitive) and r.shape[0][1] == 12.0]
    assert len(first_row) == 20  # the MINSERT of twenty
    assert {r.properties["levels"] for r in racks} == {5}


def test_the_traced_sketch_gives_walls_cut_by_their_doors_and_zones(floor: FloorBuild) -> None:
    kinds = Counter(p.kind for p in floor.scene.primitives)

    assert (kinds["sectional_door"], kinds["gate"], kinds["door"]) == (4, 2, 2)
    assert kinds["lintel"] == 8  # one over each opening
    assert kinds["column"] == 11
    assert sorted(zone.id for zone in floor.zones) == [
        "cad-assembly-b",
        "cad-parking-a",
        "cad-storage-a",
        "zone-loading-1",  # the plan's hatch, a zone by its layer's name
    ]
    assert floor.scene.north == pytest.approx(math.radians(25), abs=1e-6)


def test_the_committed_sketch_is_the_tool_s() -> None:
    spec = importlib.util.spec_from_file_location(
        "generate_cad", DEMO / "tools" / "generate_cad.py"
    )
    assert spec is not None
    assert spec.loader is not None
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)

    committed = json.loads((DEMO / "cad" / "maps" / "c1-sketch.geojson").read_text())
    assert committed == tool.sketch()


def test_its_view_shows_the_halls() -> None:
    spec = parse_spec(load_yaml((DEMO / "views" / "cad.yaml").read_text()))

    assert (spec.id, spec.maps, spec.floors) == ("cad-halls", ("demo-cad",), ("C1",))
