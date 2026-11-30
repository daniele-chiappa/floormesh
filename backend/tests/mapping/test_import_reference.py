"""The DXF importer gives what the importer of 0.7.0 gave, shape for shape and in the
same order (iteration 17): primitives take their ids in the order of the shapes, and
zones, views, `suppress` lists and sketches name them."""

import io
from pathlib import Path
from typing import Any

import pytest
from ezdxf import units
from ezdxf.document import Drawing
from ezdxf.filemanagement import new as new_drawing
from ezdxf.layouts.base import BaseLayout
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from floormesh.mapping.importers.dxf import DxfImporter
from floormesh.mapping.manifest import SiteManifest, SourceSpec
from floormesh.yamlio import load_yaml
from tests.mapping.dxf_reference import ReferenceDxfImporter
from tests.mapping.oracle import differences

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"
LAYERS = ("0", "WALLS", "RACKS", "DOORS", "OFF", "FROZEN")
BLOCKS = ("B0", "B1", "B2")


def to_bytes(doc: Drawing) -> bytes:
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


def compare(data: bytes, source: SourceSpec) -> list[str]:
    return differences(ReferenceDxfImporter().load(data, source), DxfImporter().load(data, source))


@pytest.mark.parametrize(
    "site", [DEMO / "site.yaml", DEMO / "cad" / "site.yaml"], ids=["demo", "demo-cad"]
)
def test_the_demo_s_drawings(site: Path) -> None:
    manifest = SiteManifest.model_validate(load_yaml(site.read_text(encoding="utf-8")))
    sources = [s for f in manifest.floors for s in f.sources if s.extension == "dxf"]
    assert sources
    for source in sources:
        assert compare((site.parent / source.file).read_bytes(), source) == []


def test_a_warehouse_of_blocks_placed_thousands_of_times() -> None:
    doc = new_drawing("R2018", setup=False)
    doc.units = units.M
    rack = doc.blocks.new("RACK")
    rack.add_lwpolyline([(0, 0), (2.7, 0), (2.7, 1.1), (0, 1.1)], close=True)
    rack.add_circle((1.35, 0.55), 0.2, dxfattribs={"layer": "PALLETS"})
    msp = doc.modelspace()
    for n in range(2000):
        row, bay = divmod(n, 100)
        msp.add_blockref("RACK", (bay * 2.7, row * 4.6), dxfattribs={"layer": "RACKS"})
    msp.add_line((0, -1), (270, -1), dxfattribs={"layer": "WALLS"})

    for source in (
        SourceSpec(file="a.dxf"),
        SourceSpec(file="a.dxf", merge=True, simplify=0.005, min_size=0.03),
        SourceSpec(file="a.dxf", crop=((10, 10), (100, 40)), rotation=30, offset=(5, 5)),
    ):
        assert compare(to_bytes(doc), source) == []


# --- drawings made up by Hypothesis ---------------------------------------------------

mm = st.integers(-500, 500).map(lambda v: v * 10.0)
points = st.tuples(mm, mm)
layer = st.sampled_from(LAYERS)


@st.composite
def entity(draw: st.DrawFn, space: BaseLayout, blocks: tuple[str, ...]) -> None:
    """One entity added to `space`, of any kind the importer reads or skips."""
    attributes: dict[str, Any] = {"layer": draw(layer)}
    if draw(st.integers(0, 9)) == 0:
        attributes["invisible"] = 1
    kinds = ["line", "lwpolyline", "polyline", "arc", "circle", "ellipse", "spline",
             "hatch", "point", "text"] + (["insert"] * 3 if blocks else [])  # fmt: skip
    kind = draw(st.sampled_from(kinds))
    if kind == "line":
        space.add_line(draw(points), draw(points), dxfattribs=attributes)
    elif kind == "lwpolyline":
        vertices = draw(st.lists(points, min_size=2, max_size=6))
        bulges = draw(st.lists(st.sampled_from([0, 0, 0, 0.5, -1.0]), min_size=len(vertices),
                               max_size=len(vertices)))  # fmt: skip
        space.add_lwpolyline(
            [(x, y, b) for (x, y), b in zip(vertices, bulges, strict=True)],
            format="xyb", close=draw(st.booleans()), dxfattribs=attributes,
        )  # fmt: skip
    elif kind == "polyline":
        vertices = draw(st.lists(points, min_size=2, max_size=6))
        space.add_polyline2d(vertices, close=draw(st.booleans()), dxfattribs=attributes)
    elif kind == "arc":
        start, span = draw(st.sampled_from([0, 45, 200])), draw(st.sampled_from([30, 90, 270]))
        radius = draw(st.integers(1, 300)) * 10.0
        space.add_arc(draw(points), radius, start, start + span, dxfattribs=attributes)
    elif kind == "circle":
        space.add_circle(draw(points), draw(st.integers(1, 300)) * 10.0, dxfattribs=attributes)
    elif kind == "ellipse":
        major = (draw(st.integers(1, 300)) * 10.0, draw(st.integers(0, 100)) * 10.0)
        space.add_ellipse(
            draw(points), major_axis=(*major, 0), ratio=draw(st.sampled_from([0.3, 0.7, 1.0])),
            dxfattribs=attributes,
        )  # fmt: skip
    elif kind == "spline":
        space.add_spline(draw(st.lists(points, min_size=3, max_size=5, unique=True)),
                         dxfattribs=attributes)  # fmt: skip
    elif kind == "hatch":
        hatch = space.add_hatch(dxfattribs=attributes)
        hatch.paths.add_polyline_path(draw(st.lists(points, min_size=3, max_size=5)))
    elif kind == "point":
        space.add_point(draw(points), dxfattribs=attributes)
    elif kind == "text":
        space.add_text("label", dxfattribs=attributes)
    else:
        scale = draw(st.sampled_from([(1, 1), (1, 1), (2, 2), (0.5, 0.5), (-1, 1), (1, -2),
                                      (2, 0.5)]))  # fmt: skip
        attributes |= {"xscale": scale[0], "yscale": scale[1],
                       "rotation": draw(st.sampled_from([0, 0, 90, 33.3, -120]))}  # fmt: skip
        if draw(st.integers(0, 5)) == 0:  # an array of references (MINSERT)
            attributes |= {"column_count": 3, "row_count": 2, "column_spacing": 700.0,
                           "row_spacing": -900.0}  # fmt: skip
        space.add_blockref(draw(st.sampled_from(blocks)), draw(points), dxfattribs=attributes)


@st.composite
def drawings(draw: st.DrawFn) -> bytes:
    """Blocks nesting the ones before them, on every layer, references scaled, mirrored,
    turned and in arrays; layers turned off and frozen."""
    doc = new_drawing("R2018", setup=False)
    doc.units = units.MM
    for name in LAYERS[1:]:
        doc.layers.add(name)
    doc.layers.get("OFF").off()
    doc.layers.get("FROZEN").freeze()
    defined: tuple[str, ...] = ()
    for name in BLOCKS[: draw(st.integers(0, len(BLOCKS)))]:
        block = doc.blocks.new(name)
        for _ in range(draw(st.integers(1, 5))):
            draw(entity(block, defined))
        defined += (name,)
    msp = doc.modelspace()
    for _ in range(draw(st.integers(1, 12))):
        draw(entity(msp, defined))
    return to_bytes(doc)


sources = st.builds(
    SourceSpec,
    file=st.just("a.dxf"),
    units=st.sampled_from([None, "mm", "cm"]),
    rotation=st.sampled_from([0.0, 30.0, 90.0]),
    offset=st.sampled_from([(0.0, 0.0), (10.0, -5.0)]),
    skip_hidden=st.booleans(),
    layers=st.sampled_from([None, {"exclude": ["RACKS"]}, {"include": ["WALLS", "DOORS", "0"]}]),
    blocks=st.sampled_from(
        [
            (),
            ({"match": "^B1$", "action": "footprint"},),
            ({"match": "B0", "action": "point"},),
            ({"match": "^B2$", "action": "drop"}, {"match": ".", "action": "explode"}),
        ]
    ),
    blocks_as_points=st.sampled_from([(), ("DOORS",)]),
    crop=st.sampled_from([None, ((-2000, -2000), (3000, 2500)), ((0, 0), (5000, 0), (2500, 4000))]),
    merge=st.booleans(),
    simplify=st.sampled_from([None, 0.005, 0.05]),
    min_size=st.sampled_from([None, 0.03, 1.0]),
)


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(data=drawings(), source=sources)
def test_drawings_of_every_kind(data: bytes, source: SourceSpec) -> None:
    assert compare(data, source) == []
