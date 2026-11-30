"""What a floor's index answers: kinds and layers, boxes, nearness, what holds a point."""

import math

from floormesh.mapping.primitives import (
    ExtrusionPrimitive,
    OpeningPrimitive,
    PolygonPrimitive,
    PolylinePrimitive,
)
from floormesh.mapping.query import FloorIndex
from floormesh.mapping.scene import Bounds, FloorInfo, FloorScene


def square(
    id: str, x: float, y: float, size: float, kind: str = "zone", **props: object
) -> PolygonPrimitive:
    return PolygonPrimitive(
        id=id, floor="A1", layer=kind, kind=kind, properties=dict(props),  # type: ignore[arg-type]
        shape=((x, y), (x + size, y), (x + size, y + size), (x, y + size)),
    )  # fmt: skip


def floor() -> FloorIndex:
    primitives = (
        square("hall", 0, 0, 100, kind="floor"),
        square("assembly", 10, 10, 40, name="Assembly", type="area"),
        ExtrusionPrimitive(
            id="rack-1", floor="A1", layer="RACKS", kind="rack", height=5.0,
            shape=((20, 20), (22.7, 20), (22.7, 21.1), (20, 21.1)),
            properties={"levels": 5, "note": "x" * 500, "bays": [1, 2]},
        ),
        PolylinePrimitive(
            id="line-1", floor="A1", layer="A-WALL", kind="line", width=0.4,
            points=((60, 0), (60, 100)),
        ),
        OpeningPrimitive(
            id="door-1", floor="A1", layer="A-DOOR", kind="door", center=(80, 50),
            theta=math.pi / 2, width=2.0, head=2.1,
        ),
    )  # fmt: skip
    scene = FloorScene(
        site="s", floor=FloorInfo(id="A1"), bounds=Bounds(min=(0, 0), max=(100, 100)),
        primitives=primitives,
    )  # fmt: skip
    return FloorIndex(scene)


def test_counts_and_summaries() -> None:
    index = floor()
    kinds, layers = index.counts()
    assert kinds == {"floor": 1, "zone": 1, "rack": 1, "line": 1, "door": 1}
    assert layers["RACKS"] == 1
    rack = index.summary(index.select(kinds=["rack"])[0])
    assert rack.box == (20.0, 20.0, 22.7, 21.1)
    assert rack.center == (21.35, 20.55)
    assert rack.properties["levels"] == 5
    assert len(str(rack.properties["note"])) == 120  # a text cut short
    assert "bays" not in rack.properties  # a list is no summary's
    assert index.summary(index.select(name="assem")[0]).name == "Assembly"  # any case


def test_a_box_and_a_point_select_by_the_outline_not_its_box() -> None:
    index = floor()
    ids = [index.primitives[i].id for i in index.select(within=(59.9, 40, 59.95, 41))]
    assert "line-1" in ids  # the line's half width reaches into the box
    near = index.select(near=((61.0, 50.0), 1.0))
    assert [index.primitives[i].id for i in near] == ["hall", "line-1"]  # inside it: 0 m
    near = index.select(kinds=["line"], near=((61.0, 50.0), 1.0))
    assert math.isclose(index.distance(near[0], (61.0, 50.0)), 0.8)
    turned = index.summary(index.select(kinds=["door"])[0])
    assert turned.box == (79.7, 49.0, 80.3, 51.0)  # 2 m wide, turned a quarter


def test_what_holds_a_point_the_smallest_first() -> None:
    index = floor()
    assert [index.primitives[i].id for i in index.containing((21, 20.5))] == [
        "rack-1",
        "assembly",
        "hall",
    ]
    assert [index.primitives[i].id for i in index.containing((5, 5))] == ["hall"]
    assert index.containing((150, 5)) == []
