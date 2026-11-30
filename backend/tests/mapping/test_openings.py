"""Doors, gates, sectional doors and windows (ADR-0022): openings that cut the walls."""

import json
import math
from typing import Any

import pytest
import shapely

from floormesh.core.phrases import Phrase, phrase_of
from floormesh.links.routing import RoutingGraph, obstacles_of
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.checks import scene_issues
from floormesh.mapping.manifest import SiteManifest
from floormesh.mapping.primitives import ExtrusionPrimitive, OpeningPrimitive
from floormesh.mapping.scene import FloorScene


def feature(geometry: dict[str, Any], **properties: Any) -> dict[str, Any]:
    return {"type": "Feature", "geometry": geometry, "properties": properties}


def line(*points: tuple[float, float], **properties: Any) -> dict[str, Any]:
    return feature({"type": "LineString", "coordinates": [list(p) for p in points]}, **properties)


def point(x: float, y: float, **properties: Any) -> dict[str, Any]:
    return feature({"type": "Point", "coordinates": [x, y]}, **properties)


def build(*features: dict[str, Any]) -> tuple[FloorScene, list[str]]:
    """A 20 by 10 m hall with a south wall (y = 0, 3 m high, 0.2 m thick) and these."""
    sketch = {
        "type": "FeatureCollection",
        "features": [
            feature(
                {"type": "Polygon", "coordinates": [[[0, 0], [20, 0], [20, 10], [0, 10], [0, 0]]]},
                layer="floor",
                generator="floor",
                id="hall",
            ),
            line((0, 0), (20, 0), layer="walls", generator="wall", id="south", height=3),
            *features,
        ],
    }
    manifest = SiteManifest.model_validate(
        {"site": "s", "floors": [{"id": "A1", "sources": [{"file": "sketch/A1.geojson"}]}]}
    )
    built = SitePipeline().build(manifest, {"sketch/A1.geojson": json.dumps(sketch).encode()})
    floor = built.floors["A1"]
    return floor.scene, floor.warnings


def by_id(scene: FloorScene) -> dict[str, Any]:
    return {p.id: p for p in scene.primitives}


def test_a_door_cuts_its_wall_and_leaves_a_lintel() -> None:
    scene, warnings = build(
        line((5, 0), (6, 0), layer="openings", generator="door", id="d1", height=2.1)
    )
    primitives = by_id(scene)

    door = primitives["d1"]
    assert isinstance(door, OpeningPrimitive)
    assert (door.kind, door.center, door.width, door.theta) == ("door", (5.5, 0), 1, 0)
    assert (door.sill, door.head, door.motion, door.leaves) == (0, 2.1, "swing", 1)
    # The wall is cut in two, the longer piece keeping its id.
    walls = [p for p in scene.primitives if isinstance(p, ExtrusionPrimitive) and p.kind == "wall"]
    assert sorted(w.id for w in walls) == ["south", "south:2"]
    assert shapely.Polygon(primitives["south"].shape).bounds[0] == pytest.approx(6)  # 6 to 20 m
    assert shapely.Polygon(primitives["south:2"].shape).bounds[2] == pytest.approx(5)  # 0 to 5 m
    lintel = primitives["d1:lintel"]
    assert (lintel.kind, lintel.base_z, lintel.height) == ("lintel", 2.1, pytest.approx(0.9))
    assert shapely.Polygon(lintel.shape).area == pytest.approx(1 * 0.2)  # the wall's thickness
    assert lintel.properties == {"opening": "d1", "wall": "south"}
    assert warnings == []


def test_a_window_placed_as_a_point_leaves_a_sill_too() -> None:
    scene, _ = build(
        point(10, 0, layer="openings", generator="window", id="w1", width=2, rotation=180)
    )
    primitives = by_id(scene)
    window = primitives["w1"]
    assert (window.width, window.sill, window.head, window.leaves) == (2, 1, 2.2, 2)
    assert window.theta == pytest.approx(math.pi)  # drawn westwards: its front faces north
    assert (primitives["w1:sill"].base_z, primitives["w1:sill"].height) == (0, 1)
    assert primitives["w1:lintel"].base_z == pytest.approx(2.2)


def test_openings_off_the_walls_too_wide_or_overlapping_are_checked() -> None:
    scene, warnings = build(
        line((5, 5), (6, 5), layer="openings", generator="door", id="lost"),
        line((12, 5), (16, 5), layer="openings", generator="gate", id="yard"),
        line((18, 0), (22, 0), layer="openings", generator="sectional-door", id="bay"),
        line((8, 0), (10, 0), layer="openings", generator="window", id="w1"),
        line((9.5, 0), (11, 0), layer="openings", generator="door", id="d9"),
    )
    assert warnings == []
    issues = {(i.code, i.ids) for i in scene_issues(scene)}
    assert ("opening-no-wall", ("lost",)) in issues  # a gate may stand alone: not "yard"
    assert ("opening-too-wide", ("bay",)) in issues  # 4 m, 2 of them past the wall's end
    assert ("openings-overlap", ("d9", "w1")) in issues
    assert not {c for c, ids in issues if "yard" in ids}
    bay = by_id(scene)["bay"]
    assert (bay.properties["walls"], bay.properties["covered"]) == (["south"], 2)
    assert by_id(scene)["yard"].motion == "slide"


def test_cables_go_through_a_doorway_under_its_lintel() -> None:
    scene, _ = build(
        line((0, 5), (9, 5), layer="walls", generator="wall", id="middle", height=3),
        line((9, 5), (20, 5), layer="walls", generator="wall", id="middle-east", height=3),
        line((2, 5), (3, 5), layer="openings", generator="door", id="d2"),
    )
    solids, floor, trays = obstacles_of(scene)
    graph = RoutingGraph(solids, 0.1, floor=floor, trays=trays)
    route = graph.route((1, 2), (1, 8))
    assert route is not None
    assert any(1.9 < x < 3.1 and abs(y - 5) < 0.5 for x, y in route)  # through the door


def test_an_opening_links_its_devices_by_role() -> None:
    scene, warnings = build(
        line(
            (5, 0),
            (6, 0),
            layer="openings",
            generator="door",
            id="d1",
            sources="contact:D1-CONTACT, command:D1-RX",
            timeout=12,
        ),
        line(
            (8, 0),
            (9, 0),
            layer="openings",
            generator="door",
            id="d2",
            sources=[
                {"entity": "D2-PISTON", "role": "actuator"},
                {"entity": "D2", "role": "hinge"},
            ],
        ),
    )
    primitives = by_id(scene)
    assert [(s.role, s.entity) for s in primitives["d1"].sources] == [
        ("contact", "D1-CONTACT"),
        ("command", "D1-RX"),
    ]
    assert primitives["d1"].timeout == 12
    assert [(s.role, s.entity) for s in primitives["d2"].sources] == [("actuator", "D2-PISTON")]
    assert warnings == [
        "layer 'openings': an opening's source {'entity': 'D2', 'role': 'hinge'} was skipped "
        "(role: contact, actuator, command)"
    ]
    assert phrase_of(warnings[0]) == Phrase(
        key="warning.opening.sourceSkipped",
        params={"source": "{'entity': 'D2', 'role': 'hinge'}", "layer": "openings"},
    )


def test_folding_and_pocket_doors_panels_and_panes() -> None:
    scene, warnings = build(
        line((1, 0), (2.6, 0), layer="openings", generator="door", id="fold", motion="fold"),
        line((3, 0), (4.6, 0), layer="openings", generator="door", id="fold6", motion="fold",
             leaves=2, panels=3),
        line((5, 0), (5.9, 0), layer="openings", generator="door", id="pocket", motion="pocket"),
        line((7, 0), (11, 0), layer="openings", generator="sectional-door", id="bay"),
        line((12, 0), (13.8, 0), layer="openings", generator="window", id="panes", columns=3,
             rows=2),
        line((15, 0), (16, 0), layer="openings", generator="door", id="odd", motion="spin",
             panels=99),
    )  # fmt: skip
    found = {
        p.id: (p.motion, p.leaves, p.panels, p.columns, p.rows)
        for p in scene.primitives
        if isinstance(p, OpeningPrimitive)
    }

    assert found == {
        "fold": ("fold", 1, 4, 1, 1),  # four panels when it does not say
        "fold6": ("fold", 2, 3, 1, 1),
        "pocket": ("pocket", 1, 1, 1, 1),
        "bay": ("roll", 1, 5, 1, 1),  # a sectional door's sections
        "panes": ("swing", 2, 1, 3, 2),
        "odd": ("swing", 1, 30, 1, 1),  # an unknown motion is the kind's; panels at most 30
    }
    assert warnings == []
