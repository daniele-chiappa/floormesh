import io
import math
import stat
import textwrap
import threading
from collections.abc import Callable
from pathlib import Path

import pytest
import shapely
from ezdxf import units
from ezdxf.document import Drawing
from ezdxf.filemanagement import new as new_drawing
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.importers import ImportResult, SourceImportError
from floormesh.mapping.importers.dwg import MISSING_CONVERTER, DwgImporter
from floormesh.mapping.importers.dxf import DxfImporter
from floormesh.mapping.manifest import SiteManifest, SourceSpec
from floormesh.mapping.shapes import Shape


def to_bytes(doc: Drawing) -> bytes:
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


def drawing(insunits: int = units.MM) -> Drawing:
    doc = new_drawing("R2018", setup=False)
    doc.units = insunits
    return doc


def load(doc: Drawing, **source: object) -> ImportResult:
    return DxfImporter().load(to_bytes(doc), SourceSpec(file="a.dxf", **source))  # type: ignore[arg-type]


def test_entities_units_and_layers() -> None:
    doc = drawing()
    msp = doc.modelspace()
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "WALLS"})
    msp.add_lwpolyline([(0, 0), (2000, 0), (2000, 1000)], close=True, dxfattribs={"layer": "RACKS"})
    msp.add_circle((5000, 5000), 500, dxfattribs={"layer": "COLS"})
    msp.add_arc((0, 0), 1000, 0, 90, dxfattribs={"layer": "ARCS"})
    msp.add_point((3000, 4000), dxfattribs={"layer": "PTS"})
    msp.add_text("label", dxfattribs={"layer": "ANNO"})

    result = load(doc)

    by_layer = {s.layer: s for s in result.shapes}
    assert set(by_layer) == {"WALLS", "RACKS", "COLS", "ARCS", "PTS"}
    assert by_layer["WALLS"].kind == "line"
    assert by_layer["WALLS"].geometry.length == pytest.approx(1)
    assert by_layer["RACKS"].kind == "polygon"
    assert by_layer["RACKS"].geometry.area == pytest.approx(1.0)
    # Curves are flattened within 1 cm: a 50 cm circle loses about 1.5 % of its area.
    assert by_layer["COLS"].geometry.area == pytest.approx(3.14159 * 0.25, rel=0.02)
    assert by_layer["ARCS"].kind == "line"
    assert by_layer["PTS"].geometry.coords[0] == pytest.approx((3, 4))
    assert result.warnings == []  # text is skipped silently


def test_blocks_are_expanded_and_layer_zero_inherits() -> None:
    doc = drawing()
    column = doc.blocks.new("COLUMN")
    column.add_lwpolyline([(-200, -200), (200, -200), (200, 200), (-200, 200)], close=True)
    column.add_line((0, 0), (100, 0), dxfattribs={"layer": "DETAIL"})
    outer = doc.blocks.new("PAIR")
    outer.add_blockref("COLUMN", (0, 0))
    outer.add_blockref("COLUMN", (1000, 0))
    doc.modelspace().add_blockref("PAIR", (10000, 0), dxfattribs={"layer": "A-COLS"})

    shapes = load(doc).shapes

    squares = [s for s in shapes if s.layer == "A-COLS"]
    assert len(squares) == 2
    assert squares[1].geometry.centroid.coords[0] == pytest.approx((11, 0))
    assert [s.layer for s in shapes].count("DETAIL") == 2


def test_every_copy_of_an_array_of_references_is_imported() -> None:
    doc = drawing(insunits=units.M)
    rack = doc.blocks.new("RACK")
    rack.add_line((0, 0), (2, 0))
    doc.modelspace().add_blockref("RACK", (0, 0), dxfattribs={"layer": "RACKS"}).grid(
        size=(3, 4), spacing=(5, 3)
    )  # a MINSERT: 3 rows of 4

    shapes = load(doc).shapes

    starts = sorted(s.geometry.coords[0] for s in shapes)
    assert starts == [(3.0 * c, 5.0 * r) for c in range(4) for r in range(3)]


def test_hatches_become_polygons() -> None:
    doc = drawing()
    hatch = doc.modelspace().add_hatch(dxfattribs={"layer": "ZONE-STORAGE"})
    hatch.paths.add_polyline_path([(0, 0), (4000, 0), (4000, 2000), (0, 2000)], is_closed=True)

    [shape] = load(doc).shapes

    assert shape.kind == "polygon"
    assert shape.geometry.area == pytest.approx(8.0)


def test_manifest_units_override_the_header_and_unknown_units_warn() -> None:
    doc = drawing(insunits=0)
    doc.modelspace().add_line((0, 0), (10, 0))

    unknown = load(doc)
    explicit = load(doc, units="cm", offset=(100, 0))

    assert unknown.shapes[0].geometry.length == pytest.approx(10)
    assert "assuming meters" in unknown.warnings[0]
    assert explicit.shapes[0].geometry.bounds == pytest.approx((100, 0, 100.1, 0))


def test_garbage_is_not_a_dxf() -> None:
    with pytest.raises(SourceImportError, match="not a readable DXF"):
        DxfImporter().load(b"\x00\x01garbage", SourceSpec(file="a.dxf"))


def test_a_file_ezdxf_s_loader_refuses_is_recovered() -> None:
    doc = drawing()
    doc.modelspace().add_line((0, 0), (1000, 0), dxfattribs={"layer": "WALLS"})
    # Cut before its EOF tag: ezdxf's loader refuses it, its recovery reads it.
    cut = "\n".join(to_bytes(doc).decode().splitlines()[:-2]).encode()

    result = DxfImporter().load(cut, SourceSpec(file="a.dxf"))

    assert [(s.layer, s.geometry.length) for s in result.shapes] == [("WALLS", 1.0)]


class TestDwg:
    def test_without_a_converter_the_error_says_what_to_install(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PATH", "/nonexistent")
        monkeypatch.delenv("FLOORMESH_DWG_CONVERTER", raising=False)

        with pytest.raises(SourceImportError) as caught:
            DwgImporter().load(b"AC1032", SourceSpec(file="plant.dwg"))

        assert MISSING_CONVERTER in str(caught.value)
        assert "LibreDWG" in str(caught.value)

    def test_a_converter_on_the_path_is_used(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        doc = drawing()
        doc.modelspace().add_line((0, 0), (2000, 0), dxfattribs={"layer": "WALLS"})
        converted = tmp_path / "converted.dxf"
        converted.write_bytes(to_bytes(doc))
        fake = tmp_path / "bin" / "dwg2dxf"
        fake.parent.mkdir()
        fake.write_text(
            textwrap.dedent(
                f"""\
                #!/bin/sh
                # usage: dwg2dxf -y -o OUT IN
                /bin/cp {converted} "$3"
                """
            )
        )
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        monkeypatch.setenv("PATH", str(fake.parent))
        monkeypatch.delenv("FLOORMESH_DWG_CONVERTER", raising=False)

        result = DwgImporter().load(b"AC1032", SourceSpec(file="plant.dwg"))

        assert [s.layer for s in result.shapes] == ["WALLS"]
        assert result.warnings[0] == "converted from DWG with dwg2dxf"

    def test_a_failing_converter_is_reported(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        fake = tmp_path / "dwg2dxf"
        fake.write_text("#!/bin/sh\necho 'bad file' >&2\nexit 3\n")
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        monkeypatch.setenv("FLOORMESH_DWG_CONVERTER", str(fake))

        with pytest.raises(SourceImportError, match=r"produced no DXF \(exit 3\): bad file"):
            DwgImporter().load(b"AC1032", SourceSpec(file="plant.dwg"))


def test_door_blocks_can_be_kept_whole_as_points() -> None:
    doc = drawing()
    door = doc.blocks.new("DOOR-900")
    door.add_line((0, 0), (900, 0))  # the opening, from its hinge
    door.add_arc((0, 0), 900, 0, 90)  # its swing
    msp = doc.modelspace()
    msp.add_blockref("DOOR-900", (5000, 0), dxfattribs={"layer": "A-DOOR", "rotation": 90})
    msp.add_blockref("DOOR-900", (8000, 0), dxfattribs={"layer": "A-DOOR", "xscale": -1})
    msp.add_blockref("DOOR-900", (1000, 0), dxfattribs={"layer": "A-FURN"})

    shapes = load(doc, blocks_as_points=["(?i)^a-door$"]).shapes

    doors = [s for s in shapes if s.layer == "A-DOOR"]
    assert [s.kind for s in doors] == ["point", "point"]
    turned, mirrored = doors
    assert turned.geometry.coords[0] == pytest.approx((5, 0.45))  # centred on its opening
    assert turned.properties == {"block": "DOOR-900", "rotation": 90, "width": pytest.approx(0.9)}
    assert mirrored.properties["hinge"] == "right"
    assert mirrored.geometry.coords[0] == pytest.approx((7.55, 0))
    assert {s.kind for s in shapes if s.layer == "A-FURN"} == {"line"}  # others are exploded


def hidden_layers_drawing() -> Drawing:
    """Layers shown, turned off and frozen, and a block drawing on layer 0 and others."""
    doc = drawing()
    doc.layers.add("SHOWN")
    doc.layers.add("DETAIL")
    doc.layers.add("OFF").off()
    doc.layers.add("FROZEN").freeze()
    rack = doc.blocks.new("RACK")
    rack.add_line((0, 0), (1000, 0))  # layer 0: takes the reference's
    rack.add_line((0, 0), (0, 500), dxfattribs={"layer": "DETAIL"})
    rack.add_line((0, 500), (1000, 500), dxfattribs={"layer": "FROZEN"})
    msp = doc.modelspace()
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "SHOWN"})
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "SHOWN", "invisible": 1})
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "OFF"})
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "off"})  # CAD names ignore case
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "FROZEN"})
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "NOT-IN-THE-TABLE"})
    msp.add_blockref("RACK", (5000, 0), dxfattribs={"layer": "SHOWN"})
    msp.add_blockref("RACK", (8000, 0), dxfattribs={"layer": "OFF"})
    msp.add_blockref("RACK", (9000, 0), dxfattribs={"layer": "FROZEN"})
    return doc


def test_what_cad_hides_is_left_out_when_asked() -> None:
    result = load(hidden_layers_drawing(), skip_hidden=True)

    lines = sorted((s.layer, round(s.geometry.bounds[0], 3)) for s in result.shapes)
    assert lines == [
        ("DETAIL", 5.0),  # the block on a shown layer: what it draws on shown layers
        ("DETAIL", 8.0),  # on a layer turned off: what it draws on other layers stays
        ("NOT-IN-THE-TABLE", 0.0),  # a layer CAD does not know is shown
        ("SHOWN", 0.0),
        ("SHOWN", 5.0),
    ]
    # The reference on the frozen layer goes whole, and counts once.
    assert result.skipped == {"layer_frozen": 4, "layer_off": 3, "invisible": 1}
    assert result.warnings == []


def test_what_cad_hides_is_imported_unless_asked() -> None:
    result = load(hidden_layers_drawing())

    assert len(result.shapes) == 6 + 3 * 3
    assert result.skipped == {}


def test_a_hidden_door_layer_leaves_its_doors_out() -> None:
    doc = drawing()
    doc.layers.add("A-DOOR").off()
    door = doc.blocks.new("DOOR-900")
    door.add_line((0, 0), (900, 0), dxfattribs={"layer": "A-SWING"})
    doc.modelspace().add_blockref("DOOR-900", (5000, 0), dxfattribs={"layer": "A-DOOR"})

    result = load(doc, blocks_as_points=["(?i)^a-door$"], skip_hidden=True)

    assert result.shapes == []  # kept whole, it goes whole
    assert result.skipped == {"layer_off": 1}


def test_the_build_counts_what_its_sources_left_out() -> None:
    sources = [{"file": name, "skip_hidden": True} for name in ("a.dxf", "b.dxf")]
    manifest = SiteManifest.model_validate(
        {
            "site": "plant",
            "floors": [{"id": "A1", "sources": sources}],
            "layer_rules": [{"match": ".*", "generator": "passthrough"}],
        }
    )
    data = to_bytes(hidden_layers_drawing())

    floor = SitePipeline().build(manifest, {"a.dxf": data, "b.dxf": data}).floors["A1"]

    assert floor.skipped == {"invisible": 2, "layer_frozen": 8, "layer_off": 6}


def test_layers_are_kept_and_left_out_by_pattern() -> None:
    doc = drawing()
    chair = doc.blocks.new("CHAIR")
    chair.add_line((0, 0), (500, 0))
    column = doc.blocks.new("COLUMN")
    column.add_lwpolyline([(0, 0), (400, 0), (400, 400), (0, 400)], close=True)
    column.add_line((0, 0), (0, 1000), dxfattribs={"layer": "WALLS"})
    msp = doc.modelspace()
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "WALLS"})
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "A-WALL-OLD"})
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "FURN"})
    msp.add_blockref("CHAIR", (0, 0), dxfattribs={"layer": "FURN"})
    msp.add_blockref("COLUMN", (5000, 0), dxfattribs={"layer": "STRUCT"})

    result = load(doc, layers={"include": ["(?i)wall", "^STRUCT$"], "exclude": ["OLD"]})

    assert sorted((s.layer, s.kind) for s in result.shapes) == [
        ("STRUCT", "polygon"),  # layer 0 inside the block takes the reference's
        ("WALLS", "line"),
        ("WALLS", "line"),  # what the block draws on a kept layer
    ]
    # Excluding wins over including; the chair's reference goes whole.
    assert result.skipped == {"layer_excluded": 3}


def test_a_crop_cuts_the_drawing_in_its_own_coordinates() -> None:
    doc = drawing()
    box = doc.blocks.new("BOX")
    box.add_lwpolyline([(0, 0), (1000, 0), (1000, 1000), (0, 1000)], close=True)
    pair = doc.blocks.new("PAIR")
    pair.add_line((0, 0), (1000, 0))
    pair.add_line((0, 500), (1000, 500))
    msp = doc.modelspace()
    msp.add_line((-5000, 5000), (5000, 5000), dxfattribs={"layer": "CROSSES"})
    msp.add_line((20000, 20000), (30000, 20000), dxfattribs={"layer": "OUT"})
    msp.add_lwpolyline(
        [(2000, 9000), (2000, 12000), (4000, 12000), (4000, 9000)], dxfattribs={"layer": "U"}
    )
    msp.add_lwpolyline(
        [(-1000, -1000), (1000, -1000), (1000, 1000), (-1000, 1000)],
        close=True,
        dxfattribs={"layer": "CORNER"},
    )
    # Turned over, its block's extents lie across the crop's edge: it is exploded and cut.
    msp.add_blockref("BOX", (10500, 500), dxfattribs={"layer": "TURNED", "rotation": 180})
    msp.add_blockref("PAIR", (50000, 0), dxfattribs={"layer": "FAR"})

    result = load(doc, crop=[(0, 0), (10000, 10000)], offset=(100, 0))

    by_layer: dict[str, list[Shape]] = {}
    for shape in result.shapes:
        by_layer.setdefault(shape.layer, []).append(shape)
    assert set(by_layer) == {"CROSSES", "U", "CORNER", "TURNED"}
    [crossing] = by_layer["CROSSES"]
    assert crossing.geometry.bounds == pytest.approx((100, 5, 105, 5))  # placed after the cut
    assert [s.geometry.length for s in by_layer["U"]] == pytest.approx([1, 1])  # out and back
    assert by_layer["CORNER"][0].geometry.area == pytest.approx(1)
    assert by_layer["TURNED"][0].geometry.area == pytest.approx(0.25)
    # The far reference counts once: it was never exploded into its two lines.
    assert result.skipped == {"outside_crop": 2}


@pytest.mark.parametrize(
    "crop",
    [[(0, 0), (0, 5)], [(0, 0)], [(0, 0), (4, 4), (4, 0), (0, 4)]],
    ids=["flat rectangle", "one point", "crossing itself"],
)
def test_a_crop_is_a_rectangle_or_a_simple_polygon(crop: list[tuple[float, float]]) -> None:
    with pytest.raises(ValidationError, match="a crop is two corners"):
        SourceSpec(file="a.dxf", crop=crop)  # type: ignore[arg-type]


def test_what_is_too_small_is_left_out_but_points_stay() -> None:
    doc = drawing()
    msp = doc.modelspace()
    msp.add_line((0, 0), (20, 0), dxfattribs={"layer": "BITS"})  # 2 cm
    msp.add_lwpolyline(
        [(0, 0), (10, 0), (10, 10), (0, 10)], close=True, dxfattribs={"layer": "BITS"}
    )
    msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "WALLS"})
    msp.add_point((5000, 5000), dxfattribs={"layer": "PTS"})

    result = load(doc, min_size=0.03)

    assert sorted(s.layer for s in result.shapes) == ["PTS", "WALLS"]
    assert result.skipped == {"under_min_size": 2}


def test_layer_patterns_are_checked() -> None:
    with pytest.raises(ValidationError, match="invalid regular expression"):
        SourceSpec(file="a.dxf", layers={"exclude": ["(?<=a)b"]})  # type: ignore[arg-type]


def racks_and_forklifts() -> Drawing:
    doc = drawing()
    rack = doc.blocks.new("RACK-2700")
    rack.add_lwpolyline([(0, 0), (2700, 0), (2700, 1100), (0, 1100)], close=True)
    for x in (900, 1800):  # its bays
        rack.add_line((x, 0), (x, 1100))
    forklift = doc.blocks.new("FORKLIFT")
    forklift.add_circle((0, 0), 400)
    chair = doc.blocks.new("CHAIR")
    chair.add_line((0, 0), (500, 0))
    door = doc.blocks.new("DOOR-900")
    door.add_line((0, 0), (900, 0))
    msp = doc.modelspace()
    msp.add_blockref("RACK-2700", (10000, 0), dxfattribs={"layer": "RACKS", "rotation": 30})
    msp.add_blockref("RACK-2700", (20000, 0), dxfattribs={"layer": "RACKS", "xscale": -1})
    msp.add_blockref("FORKLIFT", (0, 0), dxfattribs={"layer": "VEHICLES"})
    msp.add_blockref("CHAIR", (0, 0), dxfattribs={"layer": "FURN"})
    msp.add_blockref("DOOR-900", (5000, 0), dxfattribs={"layer": "A-DOOR"})
    return doc


def test_block_rules_make_references_footprints_points_or_nothing() -> None:
    result = load(
        racks_and_forklifts(),
        blocks=[
            {"match": "^RACK-", "action": "footprint"},
            {"match": "(?i)forklift", "action": "drop"},
            {"match": "^DOOR", "action": "point"},
        ],
    )

    by_layer: dict[str, list[Shape]] = {}
    for shape in result.shapes:
        by_layer.setdefault(shape.layer, []).append(shape)
    turned, mirrored = by_layer["RACKS"]  # one rectangle each, its bays inside
    assert turned.kind == mirrored.kind == "polygon"
    assert turned.properties == {"block": "RACK-2700"}
    assert turned.geometry.area == pytest.approx(2.7 * 1.1)
    assert mirrored.geometry.area == pytest.approx(2.7 * 1.1)
    assert isinstance(turned.geometry, shapely.Polygon)
    assert len(turned.geometry.exterior.coords) == 5
    corner = (10 + 2.7 * math.cos(math.radians(30)), 2.7 * math.sin(math.radians(30)))
    assert any(c == pytest.approx(corner) for c in turned.geometry.exterior.coords)
    assert mirrored.geometry.bounds == pytest.approx((17.3, 0, 20, 1.1))
    [door] = by_layer["A-DOOR"]
    assert door.kind == "point"
    assert door.properties["block"] == "DOOR-900"
    assert [s.kind for s in by_layer["FURN"]] == ["line"]  # no rule: exploded
    assert "VEHICLES" not in by_layer
    assert result.skipped == {"block_dropped": 1}


def test_a_block_rule_wins_over_blocks_as_points() -> None:
    shapes = load(
        racks_and_forklifts(),
        blocks_as_points=["(?i)^a-door$", "^FURN$"],
        blocks=[{"match": "^DOOR", "action": "explode"}],
    ).shapes

    assert {s.layer: s.kind for s in shapes if s.layer in ("A-DOOR", "FURN")} == {
        "A-DOOR": "line",  # its rule explodes it
        "FURN": "point",  # no rule names the chair: its layer makes it a point
    }


def test_block_rules_match_a_dynamic_block_by_its_own_name() -> None:
    doc = drawing()
    for appid in ("AcDbDynamicBlockGUID", "AcDbBlockRepBTag"):
        doc.appids.add(appid)
    dynamic = doc.blocks.new("RACK-DYN")
    dynamic.add_lwpolyline([(0, 0), (2000, 0), (2000, 1000), (0, 1000)], close=True)
    dynamic.block_record.set_xdata("AcDbDynamicBlockGUID", [(1000, "{DEMO}")])
    variant = doc.blocks.new_anonymous_block("U")  # what CAD inserts for a variant
    variant.add_lwpolyline([(0, 0), (3000, 0), (3000, 1000), (0, 1000)], close=True)
    variant.block_record.set_xdata(
        "AcDbBlockRepBTag", [(1070, 1), (1005, dynamic.block_record.dxf.handle)]
    )
    doc.modelspace().add_blockref(variant.name, (0, 0), dxfattribs={"layer": "RACKS"})

    [shape] = load(doc, blocks=[{"match": "^RACK", "action": "footprint"}]).shapes

    assert shape.properties == {"block": "RACK-DYN"}
    assert shape.geometry.area == pytest.approx(3.0)  # the variant's own geometry


def test_lines_sharing_an_end_are_joined_and_closed_chains_become_polygons() -> None:
    doc = drawing(insunits=units.M)
    msp = doc.modelspace()
    for start, end in [((0, 0), (1, 0)), ((1, 1), (0, 1)), ((1, 0), (1, 1)), ((0, 1), (0, 0))]:
        msp.add_line(start, end, dxfattribs={"layer": "ROOM"})  # a square, out of order
    msp.add_line((0, 5), (1, 5), dxfattribs={"layer": "WALL"})
    msp.add_line((1.0004, 5), (2, 5), dxfattribs={"layer": "WALL"})  # meets within 1 mm
    for end in [(10, 1), (11, 0), (10, -1)]:  # a T: three lines meeting at (10, 0)
        msp.add_line((10, 0), end, dxfattribs={"layer": "TEE"})
    msp.add_point((3, 3), dxfattribs={"layer": "PTS"})

    shapes = load(doc, merge=True).shapes

    by_layer: dict[str, list[Shape]] = {}
    for shape in shapes:
        by_layer.setdefault(shape.layer, []).append(shape)
    [room] = by_layer["ROOM"]
    assert room.kind == "polygon"
    assert room.geometry.area == pytest.approx(1)
    [wall] = by_layer["WALL"]
    assert wall.geometry.length == pytest.approx(2, abs=0.001)
    assert len(by_layer["TEE"]) == 3  # nothing is joined through a T
    assert [s.kind for s in by_layer["PTS"]] == ["point"]


def test_joined_lines_are_then_simplified() -> None:
    doc = drawing(insunits=units.M)

    def y(x: int) -> float:  # a millimetre up and down
        return 0.001 * (x % 2)

    for x in range(10):  # a wall drawn in ten pieces
        doc.modelspace().add_line((x, y(x)), (x + 1, y(x + 1)), dxfattribs={"layer": "WALL"})

    [wall] = load(doc, merge=True, simplify=0.005).shapes

    assert list(wall.geometry.coords) == [(0, 0), (10, 0)]


def polyline_drawing(points: list[tuple[float, float]], *, close: bool) -> Drawing:
    doc = drawing(insunits=units.M)
    doc.modelspace().add_lwpolyline(points, close=close, dxfattribs={"layer": "OUTLINE"})
    return doc


wiggly_lines = st.lists(
    st.tuples(st.floats(-50, 50), st.floats(-50, 50)), min_size=2, max_size=60, unique=True
)


@settings(max_examples=60, deadline=None)
@given(wiggly_lines, st.floats(0.001, 0.5))
def test_simplifying_a_line_moves_it_within_the_tolerance(
    points: list[tuple[float, float]], tolerance: float
) -> None:
    doc = polyline_drawing(points, close=False)
    [before] = load(doc).shapes
    [after] = load(doc, simplify=tolerance).shapes

    assert after.kind == before.kind
    # Both go on a micrometre grid first: measured there, GEOS divides by zero no more on
    # coordinates near zero (subnormal numbers).
    snapped = shapely.set_precision(before.geometry, 1e-6, mode="pointwise")
    assert snapped.hausdorff_distance(after.geometry) <= tolerance + 1e-9
    if after.kind == "polygon":  # its ends met: an outline
        return
    first, last = after.geometry.coords[0], after.geometry.coords[-1]
    assert math.dist(first, before.geometry.coords[0]) <= 1e-6
    assert math.dist(last, before.geometry.coords[-1]) <= 1e-6


def test_simplifying_a_line_near_zero_does_not_divide_by_zero() -> None:
    # Found by Hypothesis: a coordinate of 2e-219 made Douglas-Peucker divide by zero.
    doc = polyline_drawing([(0.0, 1.0), (0.0, 0.0), (0.0, 2.2127900828742193e-219)], close=False)

    [after] = in_time(lambda: load(doc, simplify=0.5).shapes)

    assert list(after.geometry.coords) == [(0.0, 1.0), (0.0, 0.0)]


star_polygons = st.lists(st.floats(5, 20), min_size=3, max_size=80).map(
    lambda radii: [
        (r * math.cos(2 * math.pi * i / len(radii)), r * math.sin(2 * math.pi * i / len(radii)))
        for i, r in enumerate(radii)
    ]
)


@settings(max_examples=60, deadline=None)
@given(star_polygons, st.floats(0.001, 0.5))
def test_simplifying_a_polygon_keeps_it_valid_and_its_area_within_the_tolerance(
    points: list[tuple[float, float]], tolerance: float
) -> None:
    doc = polyline_drawing(points, close=True)
    [before] = load(doc).shapes
    [after] = load(doc, simplify=tolerance).shapes

    assert after.kind == "polygon"
    assert after.geometry.is_valid
    # Its vertices go on a micrometre grid first: at most that much further.
    assert before.geometry.hausdorff_distance(after.geometry) <= tolerance + 2e-6
    # Every point of the outline moved at most `tolerance`: the area at most this much.
    assert abs(after.geometry.area - before.geometry.area) <= before.geometry.length * tolerance


def in_time[T](work: Callable[[], T], seconds: float = 20.0) -> T:
    """`work`'s result, done in a thread: GEOS does not come back to Python while it loops,
    so a loop would otherwise hold the whole suite."""
    results: list[T] = []
    thread = threading.Thread(target=lambda: results.append(work()), daemon=True)
    thread.start()
    thread.join(seconds)
    assert results, f"not done in {seconds} s"
    return results[0]


NEAR_ZERO = [
    (-4.174659041091453e-12, 14.062977399940195),
    (12.110697810671475, 44.96411890889769),
    (33.99535330969425, -0.0),
    (1.192092896e-07, 5.472614785463056e-234),
    (0.0, -5e-324),
]


@pytest.mark.parametrize("close", [False, True], ids=["line", "polygon"])
def test_coordinates_near_zero_never_hold_a_build(close: bool) -> None:
    # GEOS's topology-preserving simplifier looped forever on this line (2026-10-19).
    doc = polyline_drawing(NEAR_ZERO, close=close)

    shapes = in_time(lambda: load(doc, crop=[(-10, -10), (60, 60)], simplify=0.001).shapes)

    assert len(shapes) == 1


def test_an_outline_crossing_itself_is_cut_and_simplified_as_far_as_it_can() -> None:
    bowtie = polyline_drawing([(0, 0), (2, 2), (2, 0), (0, 2)], close=True)

    [cut] = load(bowtie, crop=[(0, 0), (1, 3)]).shapes
    [simplified] = load(bowtie, simplify=0.5).shapes

    assert cut.geometry.area == pytest.approx(1)  # its left half, a triangle
    assert simplified.kind == "polygon"  # as it was, rather than an error


def test_what_geos_cannot_cut_is_kept_whole() -> None:
    # make_valid itself refused this outline: "Overlay input is mixed-dimension".
    points = [
        (-11.0, -9.088609181289139e-136),
        (1.0, 0.0),
        (1.0, -1.0),
        (0.0, 1.0),
        (0.0, -2.0),
        (1.0, 1.0),
        (2.750665785863037e-194, 0.0),
        (0.0, -1.0),
        (2.0, 0.0),
    ]

    shapes = load(polyline_drawing(points, close=True), crop=[(-10, -10), (10, 10)]).shapes

    assert shapes


@pytest.mark.parametrize(
    ("north", "radians"),
    [(None, None), (113.42, math.radians(113.42)), (270, -math.pi / 2), (-180, math.pi)],
)
def test_a_site_s_north_goes_to_its_scenes_in_radians(
    north: float | None, radians: float | None
) -> None:
    manifest = SiteManifest.model_validate(
        {
            "site": "plant",
            "north": north,
            "floors": [{"id": "A", "sources": [{"file": "a.dxf"}]}],
            "layer_rules": [{"match": ".*", "generator": "passthrough"}],
        }
    )
    doc = drawing()
    doc.modelspace().add_line((0, 0), (1000, 0))

    scene = SitePipeline().build(manifest, {"a.dxf": to_bytes(doc)}).floors["A"].scene

    assert scene.north == (pytest.approx(radians, abs=1e-6) if radians is not None else None)
    # North moves no coordinate.
    assert scene.bounds.max == pytest.approx((1, 0))
