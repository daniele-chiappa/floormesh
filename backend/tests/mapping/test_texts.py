"""The texts of a CAD drawing, for an agent tracing it (iteration 17, step 12)."""

import io

import pytest
from ezdxf import units
from ezdxf.document import Drawing
from ezdxf.filemanagement import new as new_drawing

from floormesh.mapping.manifest import SourceSpec
from floormesh.mapping.texts import read_texts


def to_bytes(doc: Drawing) -> bytes:
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


def plant() -> bytes:
    doc = new_drawing("R2018", setup=False)
    doc.units = units.MM
    msp = doc.modelspace()
    msp.add_text("Magazzino A", height=500, dxfattribs={"layer": "ROOMS", "insert": (10000, 5000)})
    msp.add_mtext("{\\fArial|b1;Hall} 2", dxfattribs={"layer": "ROOMS", "char_height": 300,
                                                       "insert": (20000, 5000)})  # fmt: skip
    tag = doc.blocks.new("ROOM-TAG")
    tag.add_attdef("NAME", (0, 0), dxfattribs={"height": 250})
    tag.add_circle((0, 0), 400)
    msp.add_blockref("ROOM-TAG", (30000, 5000), dxfattribs={"layer": "TAGS"}).add_attrib(
        "NAME", "Uffici", (30000, 5000), dxfattribs={"height": 250}
    )
    north = doc.blocks.new("NORTH")
    north.add_text("N", height=800, dxfattribs={"insert": (0, 1000)})  # layer 0: the reference's
    north.add_line((0, 0), (0, 900))
    msp.add_blockref("NORTH", (0, 20000), dxfattribs={"layer": "SYMBOLS", "rotation": 90})
    rack = doc.blocks.new("RACK")  # writes nothing: never exploded for its texts
    rack.add_lwpolyline([(0, 0), (2700, 0), (2700, 1100)], close=True)
    for n in range(50):
        msp.add_blockref("RACK", (n * 3000, 0), dxfattribs={"layer": "RACKS"})
    msp.add_text("  ", dxfattribs={"layer": "ROOMS"})  # blank: left out
    return to_bytes(doc)


def test_texts_where_the_drawing_writes_them() -> None:
    told = read_texts(plant(), "maps/plant.dxf", None)

    assert told.placed is False
    found = {t.text: t for t in told.texts}
    assert set(found) == {"Magazzino A", "Hall 2", "Uffici", "N"}
    assert (found["Magazzino A"].kind, found["Magazzino A"].layer) == ("text", "ROOMS")
    assert found["Magazzino A"].position == pytest.approx((10000, 5000))
    assert (found["Hall 2"].kind, found["Hall 2"].height) == ("mtext", 300)
    assert (found["Uffici"].kind, found["Uffici"].block) == ("attribute", "ROOM-TAG")
    north = found["N"]
    assert (north.layer, north.block, north.kind) == ("SYMBOLS", "NORTH", "text")
    assert north.position == pytest.approx((-1000, 20000))  # turned with its reference
    assert north.rotation == pytest.approx(90)


def test_texts_placed_as_the_source_places_the_drawing() -> None:
    source = SourceSpec(file="maps/plant.dxf", offset=(5, 0), rotation=90)

    told = read_texts(plant(), "maps/plant.dxf", source)

    found = {t.text: t for t in told.texts}
    assert told.placed is True
    assert found["Magazzino A"].position == pytest.approx((0, 10))  # mm turned, then moved
    assert found["Magazzino A"].height == pytest.approx(0.5)
    assert found["Magazzino A"].rotation == pytest.approx(90)
