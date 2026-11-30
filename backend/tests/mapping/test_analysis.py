import io

import pytest
from ezdxf import units
from ezdxf.document import Drawing
from ezdxf.filemanagement import new as new_drawing

from floormesh.mapping.analysis import analyse, estimate
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.importers import SourceImportError
from floormesh.mapping.manifest import LayerFilter, SourceSpec


def to_bytes(doc: Drawing) -> bytes:
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


def plant() -> Drawing:
    """Walls, a rack block holding a bolt block, placed once and as an array of six."""
    doc = new_drawing("R2018", setup=False)
    doc.units = units.MM
    doc.layers.add("WALLS", color=1)
    doc.layers.add("OFF", color=3).off()
    doc.layers.add("FROZEN").freeze()
    bolt = doc.blocks.new("BOLT")
    bolt.add_point((0, 0))
    rack = doc.blocks.new("RACK")
    rack.add_line((0, 0), (2000, 0))  # layer 0: the reference's
    rack.add_circle((1000, 500), 100, dxfattribs={"layer": "DETAIL"})
    rack.add_blockref("BOLT", (1000, 0))  # on layer 0 too
    msp = doc.modelspace()
    msp.add_line((0, 0), (10000, 0), dxfattribs={"layer": "WALLS"})
    msp.add_blockref("RACK", (20000, 0), dxfattribs={"layer": "WALLS", "rotation": 90})
    msp.add_blockref("RACK", (0, 5000), dxfattribs={"layer": "OFF"}).grid(
        size=(2, 3), spacing=(1000, 3000)
    )
    msp.add_text("hall A", dxfattribs={"layer": "ANNO"})
    return doc


def test_layers_tell_their_state_colour_and_what_blocks_draw_where_they_are_placed() -> None:
    facts = analyse(to_bytes(plant()), "plant.dxf")

    layers = {layer.name: layer for layer in facts.layers}
    assert set(layers) >= {"0", "WALLS", "OFF", "FROZEN", "DETAIL", "ANNO"}
    walls = layers["WALLS"]
    assert (walls.color, walls.state) == (1, "shown")
    # Its own line and the rack's (layer 0 inside the block), the bolt nested in the rack.
    assert walls.entities == {"LINE": 2, "POINT": 1}
    assert walls.references == 2  # the rack, and the bolt it places
    off = layers["OFF"]
    assert (off.color, off.state) == (3, "off")
    assert off.entities == {"LINE": 6, "POINT": 6}  # an array of six racks
    assert off.references == 12
    assert layers["FROZEN"].state == "frozen"
    assert layers["FROZEN"].entities == {}
    assert layers["DETAIL"].entities == {"CIRCLE": 7}  # on its own layer, in every rack
    assert layers["ANNO"].entities == {"TEXT": 1}
    # The rack turned by 90 degrees at x = 20 m stands along y.
    assert walls.extents is not None
    assert walls.extents.min == pytest.approx((0, 0))
    assert walls.extents.max == pytest.approx((20000, 2000))


def test_blocks_are_counted_where_they_are_placed() -> None:
    facts = analyse(to_bytes(plant()), "plant.dxf")

    blocks = {block.name: block for block in facts.blocks}
    assert blocks["RACK"].references == 7
    assert blocks["BOLT"].references == 7  # one in each rack
    assert blocks["RACK"].entities == 3  # its line, its circle, its bolt's point
    assert blocks["RACK"].size == pytest.approx((2000, 600))
    assert facts.blocks[0].name in ("BOLT", "RACK")  # the most placed first


def test_a_dynamic_block_is_told_once_by_its_own_name() -> None:
    doc = new_drawing("R2018", setup=False)
    for appid in ("AcDbDynamicBlockGUID", "AcDbBlockRepBTag"):
        doc.appids.add(appid)
    dynamic = doc.blocks.new("RACK-DYN")
    dynamic.block_record.set_xdata("AcDbDynamicBlockGUID", [(1000, "{DEMO}")])
    for length in (2000, 3000):  # two variants, as CAD makes them
        variant = doc.blocks.new_anonymous_block("U")
        variant.add_lwpolyline([(0, 0), (length, 0), (length, 1000), (0, 1000)], close=True)
        variant.block_record.set_xdata(
            "AcDbBlockRepBTag", [(1070, 1), (1005, dynamic.block_record.dxf.handle)]
        )
        doc.modelspace().add_blockref(variant.name, (0, 0))

    [block] = analyse(to_bytes(doc), "a.dxf").blocks

    assert block.name == "RACK-DYN"
    assert block.references == 2
    assert block.size == pytest.approx((3000, 1000))  # the largest variant


def test_units_and_extents_come_from_the_drawing() -> None:
    facts = analyse(to_bytes(plant()), "plant.dxf")
    unknown = new_drawing("R2018", setup=False)
    unknown.units = 0
    unknown.modelspace().add_line((0, 0), (1, 1))

    assert facts.units == "mm"
    assert facts.version == "AC1032"
    assert facts.extents is not None
    assert facts.extents.max[0] == pytest.approx(20000)
    assert analyse(to_bytes(unknown), "b.dxf").units is None


def test_what_is_not_a_dxf_is_said_so() -> None:
    with pytest.raises(SourceImportError, match="not a readable DXF"):
        analyse(b"\x00\x01garbage", "a.dxf")


def test_an_estimate_is_what_a_build_of_the_drawing_alone_makes() -> None:
    data = to_bytes(plant())
    source = SourceSpec(file="plant.dxf", skip_hidden=True, layers=LayerFilter(exclude=("^ANNO$",)))

    told = estimate(source, data, SitePipeline())

    # The walls' line, the rack's line and circle; the rack array is on a layer turned off,
    # its circles on DETAIL stay; the bolt's point stays.
    assert told.shapes == 1 + 2 + 6 + 1
    assert told.primitives == told.shapes - 1  # drawn as they are; a point draws nothing
    # Six lines and six points of the array, and the text left out with its layer.
    assert told.skipped == {"layer_excluded": 1, "layer_off": 12}
    assert told.vertices > told.primitives
    assert told.scene_bytes > 0
