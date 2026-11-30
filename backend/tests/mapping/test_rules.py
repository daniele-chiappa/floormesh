"""Trying layer rules as they are being written (the rules editor)."""

from floormesh.mapping.generators import GeneratorRegistry
from floormesh.mapping.rules import generator_infos, try_rules

REGISTRY = GeneratorRegistry.discover()


def test_generators_publish_the_schema_of_their_parameters() -> None:
    infos = {info.name: info for info in generator_infos(REGISTRY)}

    assert {"floor", "wall", "rack", "zone", "fixture", "passthrough", "ignore"} <= set(infos)
    wall = infos["wall"]
    assert wall.description == (
        "Walls: lines thickened to `thickness` on their `side`, extruded to `height` from `base_z`."
    )
    assert set(wall.params_schema["properties"]) == {  # type: ignore[arg-type]
        "height",
        "thickness",
        "mode",
        "side",
        "to_storey",
        "kind",
        "color",
    }


def test_layers_get_the_first_matching_rule_with_the_named_groups() -> None:
    result = try_rules(
        [
            {"match": "(?i)^(walls|a-wall)$", "generator": "wall", "params": {"height": 4.5}},
            {"match": r"(?i)zone[:_-](?P<type>\w+)", "generator": "zone"},
            {"match": ".*", "generator": "passthrough"},
        ],
        ["A-WALL", "ZONE-DANGER", "notes", "A-WALL"],
        REGISTRY,
    )

    assert result.problems == ()
    assert [(m.layer, m.rule, m.generator, m.params) for m in result.layers] == [
        ("A-WALL", 1, "wall", {"height": 4.5}),
        ("ZONE-DANGER", 2, "zone", {"type": "DANGER"}),
        ("notes", 3, "passthrough", {}),
    ]


def test_problems_are_reported_rule_by_rule_and_layer_by_layer() -> None:
    result = try_rules(
        [
            {"match": "(unclosed", "generator": "wall"},
            {"match": "^racks$", "generator": "shelf"},
            {"match": "^walls$", "generator": "wall", "params": {"height": -1, "colour": "red"}},
            {"match": r"^zone:(?P<type>.+)$", "generator": "zone"},
        ],
        ["walls", "racks", "zone:Not Valid", "other"],
        REGISTRY,
    )

    assert [(p.rule, p.problem.split(":")[0]) for p in result.problems] == [
        (1, "match"),
        (2, "unknown generator 'shelf'; available"),
        (3, "unknown parameter(s)"),
    ]
    by_layer = {m.layer: m for m in result.layers}
    assert by_layer["walls"].problem is not None  # height must be positive
    assert "unknown generator" in (by_layer["racks"].problem or "")
    assert by_layer["zone:Not Valid"].problem is not None  # not a valid zone type
    assert (by_layer["other"].rule, by_layer["other"].problem) == (None, None)
