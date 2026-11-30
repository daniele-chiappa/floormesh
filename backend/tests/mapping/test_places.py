"""Places: zones in a tree, from the zones' own parents or their geometry (ADR-0025)."""

from typing import Any

import shapely

from floormesh.core.phrases import Phrase, phrase_of
from floormesh.mapping.builder import zones_of
from floormesh.mapping.generators import GeneratorContext
from floormesh.mapping.generators.builtin import ZoneGenerator
from floormesh.mapping.places import MAX_DEPTH, place_tree
from floormesh.mapping.primitives import PolygonPrimitive, Primitive
from floormesh.mapping.scene import Bounds, FloorInfo, FloorScene
from floormesh.mapping.shapes import Shape


def zone(
    id: str, x0: float, y0: float, x1: float, y1: float, **properties: Any
) -> PolygonPrimitive:
    return PolygonPrimitive(
        id=id,
        floor="A1",
        layer="zones",
        kind="zone",
        shape=((x0, y0), (x1, y0), (x1, y1), (x0, y1)),
        properties={"type": "area", **properties},
    )


def parents(primitives: list[Primitive]) -> dict[str, object]:
    return {p.id: p.properties.get("parent") for p in primitives}


def test_places_nest_by_their_geometry() -> None:
    warnings: list[str] = []
    tree = place_tree(
        [
            zone("hall", 0, 0, 20, 20, level="department"),
            zone("wc-1", 1, 1, 8, 8, level="work_centre"),
            zone("wc-1a", 2, 2, 4, 4, level="work_centre"),
            zone("wc-2", 10, 10, 15, 15, level="work_centre"),
            zone("press", 2, 2, 3, 3, type="danger"),  # a plain zone: in no tree
            zone("dock", 25, 0, 30, 5, level="department"),
        ],
        warnings,
    )
    assert parents(tree) == {
        "hall": None,
        "wc-1": "hall",
        "wc-1a": "wc-1",
        "wc-2": "hall",
        "press": None,
        "dock": None,
    }
    assert warnings == []


def test_a_parent_named_wins_and_is_checked() -> None:
    warnings: list[str] = []
    tree = place_tree(
        [
            zone("hall", 0, 0, 20, 20, level="department"),
            zone("office", 0, 0, 5, 5, level="department"),
            zone("desk", 1, 1, 2, 2, level="work_unit", parent="hall"),  # not the smallest
            zone("press", 2, 2, 3, 3, type="danger", parent="office"),  # a plain zone may
            zone("porch", 18, 18, 24, 24, level="work_unit", parent="hall"),  # half outside
            zone("lost", 1, 1, 3, 3, level="work_unit", parent="nowhere"),
            zone("self", 6, 6, 7, 7, parent="self"),
        ],
        warnings,
    )
    assert parents(tree) == {
        "hall": None,
        "office": "hall",
        "desk": "hall",
        "press": "office",
        "porch": "hall",
        "lost": None,
        "self": None,
    }
    assert warnings == [
        "zone 'lost': its parent 'nowhere' is not a zone of this floor",
        "zone 'self': its parent 'self' is not a zone of this floor",
        "zone 'porch' reaches outside its parent 'hall'",
    ]
    assert [phrase_of(w) for w in warnings] == [
        Phrase(key="build.zone.parentMissing", params={"zone": "lost", "parent": "nowhere"}),
        Phrase(key="build.zone.parentMissing", params={"zone": "self", "parent": "self"}),
        Phrase(key="build.zone.outsideParent", params={"zone": "porch", "parent": "hall"}),
    ]


def test_cycles_and_trees_too_deep_are_cut() -> None:
    warnings: list[str] = []
    tree = place_tree(
        [
            zone("a", 0, 0, 1, 1, level="x", parent="b"),
            zone("b", 0, 0, 2, 2, level="x", parent="a"),
        ],
        warnings,
    )
    assert parents(tree) == {"a": "b", "b": None}  # the link closing the cycle went
    assert warnings == ["zone 'b': its parent 'a' makes a cycle"]
    assert phrase_of(warnings[0]) == Phrase(
        key="build.zone.parentCycle", params={"zone": "b", "parent": "a"}
    )

    nested = [
        zone(f"z{i}", i, i, 40 - i, 40 - i, level="unit") for i in range(MAX_DEPTH + 3)
    ]  # each inside the one before
    warnings = []
    deep = parents(place_tree(nested, warnings))
    assert deep["z6"] == "z5"
    assert deep["z7"] is None  # 7 deep: cut, and what is below it nests from there
    assert deep["z8"] == "z7"
    assert warnings == [f"zone 'z7' is more than {MAX_DEPTH} places deep: it has no parent"]
    assert phrase_of(warnings[0]) == Phrase(
        key="build.zone.tooDeep", params={"zone": "z7", "max": MAX_DEPTH}
    )


def test_the_zone_engine_gets_the_tree() -> None:
    primitives = place_tree(
        [zone("hall", 0, 0, 20, 20, level="department"), zone("wc", 1, 1, 5, 5, level="cell")],
        [],
    )
    scene = FloorScene(
        site="s",
        floor=FloorInfo(id="A1"),
        bounds=Bounds(min=(0, 0), max=(20, 20)),
        primitives=tuple(primitives),
    )
    hall, wc = zones_of(scene)
    assert (hall.parent, hall.level) == (None, "department")
    assert (wc.parent, wc.level) == ("hall", "cell")


def test_levels_from_the_rule_or_the_shape() -> None:
    context = GeneratorContext(floor="A1", layer="zones", used_ids=set())
    square = shapely.box(0, 0, 4, 4)
    params = ZoneGenerator.params_model.model_validate({"type": "area", "level": "department"})
    by_rule, own, wrong = ZoneGenerator().generate(
        [
            Shape(layer="zones", geometry=square, properties={}),
            Shape(
                layer="zones",
                geometry=square,
                properties={"level": "Work_Centre", "parent": "hall"},
            ),
            Shape(layer="zones", geometry=square, properties={"level": "not a level"}),
        ],
        params,
        context,
    )
    assert by_rule.properties["level"] == "department"
    assert (own.properties["level"], own.properties["parent"]) == ("work_centre", "hall")
    assert wrong.properties["level"] == "department"
    assert context.warnings == [
        "layer 'zones': invalid zone level 'not a level': using 'department'"
    ]
    assert phrase_of(context.warnings[0]) == Phrase(
        key="warning.zone.levelInvalid",
        params={"given": "not a level", "level": "department", "layer": "zones"},
    )
