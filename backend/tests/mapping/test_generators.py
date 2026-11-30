import math
from typing import Any, cast

import pytest
import shapely

from floormesh.core.phrases import Phrase, phrase_of
from floormesh.mapping.builder import zones_of
from floormesh.mapping.generators import GeneratorContext, GeneratorRegistry, UnknownGeneratorError
from floormesh.mapping.generators.builtin import (
    BuildingGenerator,
    FixtureGenerator,
    FloorGenerator,
    IgnoreGenerator,
    LocationGenerator,
    PassthroughGenerator,
    RackGenerator,
    WallGenerator,
    ZoneGenerator,
)
from floormesh.mapping.primitives import (
    ExtrusionPrimitive,
    ModelPrimitive,
    PolygonPrimitive,
    PolylinePrimitive,
)
from floormesh.mapping.scene import Bounds, FloorInfo, FloorScene
from floormesh.mapping.shapes import Shape

SQUARE = shapely.box(0, 0, 10, 10)


def context(layer: str = "layer", used: set[str] | None = None) -> GeneratorContext:
    return GeneratorContext(floor="A1", layer=layer, used_ids=used if used is not None else set())


def shape(geometry: Any, **properties: Any) -> Shape:
    return Shape("layer", geometry, properties)


def said(warnings: list[str]) -> list[tuple[str, dict[str, Any]] | None]:
    """Each warning's phrase (ADR-0074), as its key and its values."""
    return [(p.key, p.params) if (p := phrase_of(w)) else None for w in warnings]


def test_registry_discovers_the_built_in_generators() -> None:
    registry = GeneratorRegistry.discover()

    assert registry.names == [
        "building",
        "door",
        "elevator",
        "fixture",
        "floor",
        "gate",
        "ignore",
        "location",
        "passthrough",
        "rack",
        "ramp",
        "sectional-door",
        "separation",
        "stairs",
        "tray",
        "wall",
        "window",
        "zone",
    ]
    with pytest.raises(UnknownGeneratorError, match="unknown generator 'escalator'"):
        registry.get("escalator")


class TestWalls:
    def test_lines_are_thickened_and_extruded(self) -> None:
        params = WallGenerator.params_model.model_validate({"height": 4.5, "thickness": 0.2})
        [wall] = WallGenerator().generate(
            [shape(shapely.LineString([(0, 0), (10, 0)]))], params, context()
        )

        assert isinstance(wall, ExtrusionPrimitive)
        assert (wall.kind, wall.height) == ("wall", 4.5)
        assert shapely.Polygon(wall.shape).area == pytest.approx(2.0)

    def test_closed_outlines_are_centre_lines_unless_solid(self) -> None:
        outline_mode = WallGenerator.params_model.model_validate({"thickness": 0.2})
        solid = WallGenerator.params_model.model_validate({"mode": "solid"})

        [loop] = WallGenerator().generate([shape(SQUARE)], outline_mode, context())
        [block] = WallGenerator().generate([shape(SQUARE)], solid, context())

        assert isinstance(loop, ExtrusionPrimitive)
        assert len(loop.holes) == 1  # a ring of wall around the room
        assert shapely.Polygon(block.shape).area == pytest.approx(100)  # type: ignore[union-attr]

    def test_a_shape_can_be_a_solid_wall_whatever_the_rule(self) -> None:
        params = WallGenerator.params_model.model_validate({"mode": "outline"})
        footprint = shapely.box(0, 0, 10, 0.3)

        [solid] = WallGenerator().generate([shape(footprint, mode="solid")], params, context())
        [outline] = WallGenerator().generate([shape(footprint)], params, context())

        assert isinstance(solid, ExtrusionPrimitive)
        assert isinstance(outline, ExtrusionPrimitive)
        assert shapely.Polygon(solid.shape).area == pytest.approx(3.0)
        assert shapely.Polygon(outline.shape).area > 3.0  # the outline thickened into a ring

    def test_pillars_are_walls_of_their_own_kind(self) -> None:
        columns = WallGenerator.params_model.model_validate({"mode": "solid", "kind": "column"})
        walls = WallGenerator.params_model.model_validate({})
        pillar = shapely.box(0, 0, 0.5, 0.5)

        [by_rule] = WallGenerator().generate([shape(pillar)], columns, context())
        [by_shape] = WallGenerator().generate([shape(pillar, kind="column")], walls, context())
        [odd] = WallGenerator().generate([shape(pillar, kind="Not A Kind")], walls, context())

        assert (by_rule.kind, by_shape.kind, odd.kind) == ("column", "column", "wall")
        with pytest.raises(ValueError, match="kind"):
            WallGenerator.params_model.model_validate({"kind": "Column!"})

    def test_a_face_on_the_line_stays_there_whatever_the_thickness(self) -> None:
        params = WallGenerator.params_model.model_validate({"thickness": 0.3})
        line = shapely.LineString([(0, 0), (10, 0)])
        left, right, axis, inner, outer = WallGenerator().generate(
            [
                shape(line, side="left"),
                shape(line, side="right"),
                shape(line),
                shape(SQUARE, side="inside"),  # its outer face on the outline
                shape(SQUARE, side="outside"),  # its inner face on it
            ],
            params,
            context(),
        )

        bounds = [shapely.Polygon(w.shape).bounds for w in (left, right, axis)]  # type: ignore[union-attr]
        assert bounds == [(0, 0, 10, 0.3), (0, -0.3, 10, 0), (0, -0.15, 10, 0.15)]
        assert (left.properties, axis.properties) == (
            {"thickness": 0.3, "side": "left"},
            {"thickness": 0.3},  # as before: no side said
        )
        for wall, outside in ((inner, (0, 0, 10, 10)), (outer, (-0.3, -0.3, 10.3, 10.3))):
            assert isinstance(wall, ExtrusionPrimitive)
            assert shapely.Polygon(wall.shape).bounds == outside
            assert shapely.Polygon(wall.shape, wall.holes).area == pytest.approx(
                (outside[2] - outside[0]) ** 2 - (outside[2] - outside[0] - 0.6) ** 2
            )

    def test_a_side_the_shape_cannot_have_is_reported_and_the_axis_kept(self) -> None:
        ctx = context("walls")
        params = WallGenerator.params_model.model_validate({"side": "left"})  # the rule's
        lined, ringed = WallGenerator().generate(
            [shape(shapely.LineString([(0, 0), (4, 0)]), id="w1", side="inside"), shape(SQUARE)],
            params,
            ctx,
        )

        assert shapely.Polygon(lined.shape).bounds == (0, -0.1, 4, 0.1)  # type: ignore[union-attr]
        assert "side" not in ringed.properties
        assert ctx.warnings == [
            "layer 'walls': w1: side 'inside' ignored on a line: on its axis",
            "layer 'walls': walls: side 'left' ignored on an outline: on its axis",
        ]
        assert said(ctx.warnings) == [
            ("warning.wall.sideOnLine", {"wall": "w1", "side": "inside", "layer": "walls"}),
            ("warning.wall.sideOnOutline", {"wall": "walls", "side": "left", "layer": "walls"}),
        ]

    def test_up_to_the_floor_above_from_its_base(self) -> None:
        params = WallGenerator.params_model.model_validate({"height": 3})
        line = shapely.LineString([(0, 0), (4, 0)])
        storey = GeneratorContext(floor="A1", layer="walls", used_ids=set(), storey_height=4.5)
        top = GeneratorContext(floor="A2", layer="walls", used_ids=set())

        reaching, raised, own = WallGenerator().generate(
            [
                shape(line, to_storey=True),
                shape(line, to_storey="yes", base_z=1),
                shape(line, height=2.5),
            ],
            params,
            storey,
        )
        [unknown] = WallGenerator().generate([shape(line, id="w9", to_storey=True)], params, top)

        heights = [w.height for w in (reaching, raised, own, unknown)]  # type: ignore[union-attr]
        assert heights == [4.5, 3.5, 2.5, 3.0]
        assert top.warnings == [
            "layer 'walls': w9: up to the floor above, which the manifest does not tell "
            "(the floor's height): 3 m high"
        ]
        assert said(top.warnings) == [
            ("warning.wall.storeyUnknown", {"wall": "w9", "height": 3.0, "layer": "walls"})
        ]

    def test_shape_properties_override_parameters(self) -> None:
        params = WallGenerator.params_model.model_validate({})
        [wall] = WallGenerator().generate(
            [shape(shapely.LineString([(0, 0), (1, 0)]), height="7.5")], params, context()
        )

        assert isinstance(wall, ExtrusionPrimitive)
        assert wall.height == 7.5


def test_racks_from_footprints_or_centre_lines() -> None:
    params = RackGenerator.params_model.model_validate(
        {"levels": 4, "level_height": 1.5, "depth": 1}
    )

    racks = RackGenerator().generate(
        [shape(shapely.box(0, 0, 5, 1)), shape(shapely.LineString([(0, 5), (10, 5)]))],
        params,
        context(),
    )

    assert [r.kind for r in racks] == ["rack", "rack"]
    assert all(isinstance(r, ExtrusionPrimitive) and r.height == 6.0 for r in racks)
    assert shapely.Polygon(racks[1].shape).area == pytest.approx(10.0)  # type: ignore[union-attr]


def test_walls_and_racks_on_mezzanines_with_their_own_levels() -> None:
    walls = WallGenerator.params_model.model_validate({"height": 3})
    racks = RackGenerator.params_model.model_validate({"levels": 2, "level_height": 1.5})

    [wall] = WallGenerator().generate(
        [shape(shapely.LineString([(0, 0), (4, 0)]), base_z="3.2", height=2.5)], walls, context()
    )
    [rack, grounded] = RackGenerator().generate(
        [
            shape(shapely.box(0, 0, 4, 1), base_z=3.2, levels=3, level_height=1.1),
            shape(shapely.box(0, 2, 4, 3), base_z=-1, level_height=0),
        ],
        racks,
        context(),
    )

    assert isinstance(wall, ExtrusionPrimitive)
    assert (wall.base_z, wall.height) == (3.2, 2.5)
    assert isinstance(rack, ExtrusionPrimitive)
    assert rack.base_z == 3.2
    assert rack.height == pytest.approx(3.3)
    assert rack.properties == {"levels": 3, "level_height": 1.1}
    # Below the floor and flat levels are not allowed: the floor and the rule's level height.
    assert isinstance(grounded, ExtrusionPrimitive)
    assert (grounded.base_z, grounded.height) == (0.0, 3.0)


class TestStructuredRacks:
    """Racks with bays, levels and slots (ADR-0040)."""

    PLAIN = RackGenerator.params_model.model_validate({"levels": 3, "level_height": 1.2})

    def test_a_plain_rack_stays_as_it_was(self) -> None:
        [rack] = RackGenerator().generate([shape(shapely.box(0, 0, 10, 1))], self.PLAIN, context())

        assert isinstance(rack, ExtrusionPrimitive)
        assert rack.properties == {"levels": 3, "level_height": 1.2}

    def test_a_footprint_runs_along_its_longest_edge_cut_into_bays(self) -> None:
        params = RackGenerator.params_model.model_validate(
            {"type": "pallet", "level_heights": [1.5, 1.2, 1.2], "slots_per_bay": 3}
        )

        [rack] = RackGenerator().generate(
            [shape(shapely.box(2, 0, 30, 1.1), id="A-01")], params, context()
        )

        assert isinstance(rack, ExtrusionPrimitive)
        assert (rack.id, rack.height) == ("A-01", 3.9)
        assert rack.properties["levels"] == 3
        assert "level_height" not in rack.properties  # not one height
        assert rack.properties["structure"] == {
            "type": "pallet",
            "origin": [2.0, 0.0],
            "theta": 0.0,
            "length": 28.0,
            "depth": 1.1,
            "bays": 10,  # 28 m of 2.7 m bays: ten of 2.8 m
            "slots": 3,
            "sides": 1,
            "levels": [0.0, 1.5, 2.7],
            "codes": [],  # no pattern, no codes
        }

    def test_a_centre_line_is_a_run_per_segment_facing_right(self) -> None:
        params = RackGenerator.params_model.model_validate(
            {"levels": 6, "level_height": 1, "depth": 2.4}
        )
        line = shapely.LineString([(0, 0), (0, 10), (5, 10)])

        racks = RackGenerator().generate(
            [shape(line, id="B", type="shelving", double_sided="yes")], params, context()
        )

        assert [r.id for r in racks] == ["B", "B-2"]
        first, second = (r.properties["structure"] for r in racks)
        assert isinstance(first, dict)
        assert isinstance(second, dict)
        # Up the y axis: its left is -x, so the run starts 1.2 m to the right of the line.
        assert first["origin"] == [1.2, 0.0]
        assert first["theta"] == pytest.approx(math.pi / 2)
        assert (first["length"], first["depth"], first["sides"]) == (10.0, 2.4, 2)
        assert (first["type"], first["bays"]) == ("shelving", 10)
        assert first["levels"] == [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
        assert (second["origin"], second["length"]) == ([0.0, 8.8], 5.0)
        assert racks[0].properties["level_height"] == 1.0

    def test_a_shape_s_own_settings_win_and_bad_ones_are_said(self) -> None:
        params = RackGenerator.params_model.model_validate({"bay_width": 2})
        ctx = context()

        [rack] = RackGenerator().generate(
            [
                shape(
                    shapely.box(0, 0, 9, 1),
                    id="C",
                    level_heights="1.6, 1.4",
                    slots_per_bay="2.5",
                    type="drive-in",
                    double_sided="maybe",
                )
            ],
            params,
            ctx,
        )

        structure = rack.properties["structure"]
        assert isinstance(structure, dict)
        # 9 m of 2 m bays: 4.5 rounds up, as in the client.
        assert (structure["type"], structure["bays"], structure["slots"]) == ("pallet", 5, 1)
        assert structure["levels"] == [0.0, 1.6]
        assert len(ctx.warnings) == 3
        assert "drive-in" in ctx.warnings[0]

    def test_a_footprint_that_is_not_a_rectangle_fills_the_one_around_it(self) -> None:
        params = RackGenerator.params_model.model_validate({"type": "pallet"})
        ctx = context()
        skewed = shapely.Polygon([(0, 0), (10, 0), (10, 1), (2, 1)])

        [rack] = RackGenerator().generate([shape(skewed, id="D")], params, ctx)

        assert shapely.Polygon(rack.shape).area == pytest.approx(10.0)  # type: ignore[union-attr]
        assert "not a rectangle" in ctx.warnings[0]


class TestLocationCodes:
    """Codes of structured racks' slots (ADR-0040)."""

    def test_codes_count_along_a_whole_row_and_keep_their_settings(self) -> None:
        params = RackGenerator.params_model.model_validate(
            {"type": "pallet", "levels": 2, "code_pattern": "{aisle}-{column:02}-{level}"}
        )
        ctx = context()
        row = shapely.LineString([(0, 0), (5.4, 0), (5.4, 2.7)])

        first, second = RackGenerator().generate(
            [shape(row, id="R", aisle=7, numbering="reverse", codes="1/2/1=TOP")], params, ctx
        )

        one, two = (r.properties["structure"] for r in (first, second))
        assert isinstance(one, dict)
        assert isinstance(two, dict)
        # Three bays in all, counted from the end of the row: 3 and 2 here, 1 there.
        assert one["codes"] == ["7-03-1", "TOP", "7-02-1", "7-02-2"]
        assert two["codes"] == ["7-01-1", "7-01-2"]
        assert first.properties["aisle"] == "7"
        assert first.properties["numbering"] == "reverse"
        assert first.properties["codes"] == ["1/2/1/1=TOP"]
        assert ctx.warnings == []

    def test_what_is_wrong_with_codes_is_said(self) -> None:
        params = RackGenerator.params_model.model_validate({"type": "shelving"})
        ctx = context()

        racks = RackGenerator().generate(
            [
                shape(shapely.box(0, 0, 3, 1), id="A", code_pattern="{row}"),
                shape(shapely.box(0, 2, 3, 3), id="B", code_pattern="{column}", codes="9/1/1=X"),
            ],
            params,
            ctx,
        )
        RackGenerator().generate(
            [shape(shapely.box(0, 4, 3, 5), id="C", code_pattern="{column}")],
            RackGenerator.params_model.model_validate({}),
            ctx,
        )

        structure = racks[0].properties["structure"]
        assert isinstance(structure, dict)
        assert structure["codes"] == []
        assert [w.split(": ", 2)[1:] for w in ctx.warnings] == [
            [
                "A",
                "code_pattern: unknown part {row}: use aisle, rack, column, bay, level, slot, side",
            ],
            ["B", "1 code(s) set by hand for bays it does not have (bay 9 of 3)"],
            ["C", "codes need bays"],
        ]
        assert said(ctx.warnings) == [
            (
                "warning.rack.patternUnknownPart",
                {
                    "rack": "A",
                    "part": "row",
                    "parts": "aisle, rack, column, bay, level, slot, side",
                    "layer": "layer",
                },
            ),
            (
                "warning.rack.codesBeyond",
                {"rack": "B", "n": 1, "bay": 9, "bays": 3, "layer": "layer"},
            ),
            ("warning.rack.codesNeedBays", {"rack": "C", "layer": "layer"}),
        ]


def test_locations_drawn_by_hand_are_points_or_areas_with_a_code() -> None:
    params = LocationGenerator.params_model.model_validate({"size": 2})
    ctx = context()

    point, area = LocationGenerator().generate(
        [
            shape(shapely.Point(5, 5), id="dock-1", code="DOCK-1", rotation=45, height=1.2),
            shape(shapely.box(0, 0, 4, 3), id="floor-a", code=" FLOOR-A ", base_z=3.2),
            shape(shapely.Point(9, 9), id="nameless"),
            shape(shapely.LineString([(0, 0), (1, 1)]), id="line", code="X"),
        ],
        params,
        ctx,
    )

    assert isinstance(point, PolygonPrimitive)
    assert (point.kind, point.properties) == ("location", {"code": "DOCK-1", "height": 1.2})
    assert shapely.Polygon(point.shape).area == pytest.approx(4.0, abs=0.01)  # to the mm
    assert max(x for x, _ in point.shape) == pytest.approx(5 + math.sqrt(2), abs=0.001)  # 45°
    assert area.properties == {"code": "FLOOR-A", "base_z": 3.2}
    assert ["nameless" in ctx.warnings[0], "not a line" in ctx.warnings[1]] == [True, True]
    assert said(ctx.warnings) == [
        ("warning.location.noCode", {"location": "nameless", "max": 64, "layer": "layer"}),
        ("warning.location.line", {"location": "line", "layer": "layer"}),
    ]


def test_what_is_said_of_a_rack_without_an_id_is_said_of_a_rack() -> None:
    ctx = context()

    RackGenerator().generate(
        [shape(shapely.box(0, 0, 3, 1), code_pattern="{column}")],
        RackGenerator.params_model.model_validate({}),
        ctx,
    )

    assert ctx.warnings == ["layer 'layer': a rack: codes need bays"]
    assert said(ctx.warnings) == [("warning.rack.noId.codesNeedBays", {"layer": "layer"})]


class TestBuildings:
    def test_a_building_is_the_floor_its_walls_close_with_its_name_and_number(self) -> None:
        params = BuildingGenerator.params_model.model_validate({})
        [building] = BuildingGenerator().generate(
            [shape(SQUARE, id="building-1", name="Offices", number=2)], params, context()
        )

        assert isinstance(building, PolygonPrimitive)
        assert (building.id, building.kind, building.style.fill) == (
            "building-1",
            "floor",
            "#e8e6e1",
        )
        assert building.properties == {"building": "building-1", "name": "Offices", "number": "2"}

    def test_open_lines_are_reported(self) -> None:
        ctx = context("buildings")
        params = BuildingGenerator.params_model.model_validate({})
        lines = [shape(shapely.LineString([(0, 0), (1, 1)]))]

        assert BuildingGenerator().generate(lines, params, ctx) == []
        assert ctx.warnings == [
            "layer 'buildings': 1 open line(s) ignored: a building needs a closed outline"
        ]
        assert said(ctx.warnings) == [
            ("warning.building.openLines", {"n": 1, "layer": "buildings"})
        ]


class TestFloors:
    def test_a_floor_s_use_gives_its_colour_and_a_lawn_has_grass(self) -> None:
        ctx = context("outdoor")
        params = FloorGenerator.params_model.model_validate({})
        lawn, yard, own, odd, plain = FloorGenerator().generate(
            [
                shape(SQUARE, id="lawn", use="Lawn", building="building-1", name="Garden"),
                shape(SQUARE, id="yard", use="yard"),
                shape(SQUARE, id="own", use="lawn", color="#33AA33"),
                shape(SQUARE, id="odd", color="green"),
                shape(SQUARE, id="plain", name="Hall A"),
            ],
            params,
            ctx,
        )

        assert lawn.properties == {"use": "lawn", "name": "Garden", "building": "building-1"}
        assert (lawn.style.fill, lawn.style.pattern) == ("#8db86b", "grass")
        assert (yard.style.fill, yard.style.pattern) == ("#c4c3be", None)
        assert (own.style.fill, own.style.pattern) == ("#33aa33", "grass")  # its own colour
        assert (odd.style.fill, plain.style.fill) == ("#e8e6e1", "#e8e6e1")
        assert plain.properties == {}  # a plain floor keeps no name, as before
        assert ctx.warnings == ["layer 'outdoor': invalid floor color 'green': using '#e8e6e1'"]
        assert said(ctx.warnings) == [
            (
                "warning.floor.colorInvalid",
                {"given": "green", "color": "#e8e6e1", "layer": "outdoor"},
            )
        ]


class TestZones:
    def test_a_building_s_room_is_an_outline_with_its_use_number_and_building(self) -> None:
        params = ZoneGenerator.params_model.model_validate({})
        room, agv = ZoneGenerator().generate(
            [
                shape(SQUARE, type="room", use="Office", number="1.01", building="building-1"),
                shape(SQUARE, type="agv"),
            ],
            params,
            context(),
        )

        assert room.properties == {
            "type": "room",
            "use": "office",
            "number": "1.01",
            "building": "building-1",
            "label": "1.01",
            "label_at": [5.0, 5.0],
        }
        assert (room.style.fill, room.style.stroke, room.style.opacity) == (None, "#5c6370", 1.0)
        assert (agv.style.fill, agv.style.opacity) == ("#f08c00", 0.3)
        assert "label" not in agv.properties

    def test_a_room_says_how_high_its_false_ceiling_is(self) -> None:
        params = ZoneGenerator.params_model.model_validate({})
        ctx = context()
        low, odd, agv = ZoneGenerator().generate(
            [
                shape(SQUARE, type="room", id="low", ceiling="2.7"),
                shape(SQUARE, type="room", id="odd", ceiling="high"),
                shape(SQUARE, type="agv", ceiling=2.7),  # only a room's
            ],
            params,
            ctx,
        )

        assert low.properties["ceiling"] == 2.7
        assert "ceiling" not in odd.properties
        assert "ceiling" not in agv.properties
        assert ctx.warnings == ["layer 'layer': room odd: invalid ceiling 'high': ignored"]
        assert said(ctx.warnings) == [
            ("warning.zone.ceilingInvalid", {"room": "odd", "ceiling": "high", "layer": "layer"})
        ]

    def test_a_room_s_label_is_its_number_and_name_where_it_has_the_most_room(self) -> None:
        params = ZoneGenerator.params_model.model_validate({})
        ell = shapely.Polygon([(0, 0), (10, 0), (10, 2), (2, 2), (2, 10), (0, 10)])
        named, nameless = ZoneGenerator().generate(
            [
                shape(ell, type="room", number="1.02", name="Offices"),
                shape(SQUARE, type="room", name="Hall"),
            ],
            params,
            context(),
        )

        assert named.properties["label"] == "1.02 Offices"
        x, y = cast(list[float], named.properties["label_at"])
        assert ell.contains(shapely.Point(x, y))  # not its centroid, outside it
        corner = 2 * math.sqrt(2) / (1 + math.sqrt(2))  # the widest circle, in the corner
        assert shapely.Point(x, y).distance(ell.exterior) == pytest.approx(corner, abs=0.02)
        assert nameless.properties["label"] == "Hall"

    def test_type_from_the_rule_colour_by_type_and_names(self) -> None:
        params = ZoneGenerator.params_model.model_validate({"type": "DANGER", "opacity": 0.4})
        [zone] = ZoneGenerator().generate(
            [shape(SQUARE, id="press-area", name="Press area")], params, context()
        )

        assert isinstance(zone, PolygonPrimitive)
        assert (zone.id, zone.kind) == ("press-area", "zone")
        assert zone.properties == {"type": "danger", "name": "Press area"}
        assert (zone.style.fill, zone.style.opacity) == ("#e24b4a", 0.4)

    def test_a_shape_type_wins_over_the_rule_and_invalid_ones_are_reported(self) -> None:
        ctx = context("zone:danger")
        params = ZoneGenerator.params_model.model_validate({"type": "danger"})
        zones = ZoneGenerator().generate(
            [shape(SQUARE, type="Picking"), shape(SQUARE, type="no good")], params, ctx
        )

        assert [z.properties["type"] for z in zones] == ["picking", "danger"]
        assert [z.style.fill for z in zones] == ["#2f9e6e", "#e24b4a"]
        assert ctx.warnings == ["layer 'zone:danger': invalid zone type 'no good': using 'danger'"]
        assert said(ctx.warnings) == [
            (
                "warning.zone.typeInvalid",
                {"given": "no good", "type": "danger", "layer": "zone:danger"},
            )
        ]

    def test_steadiness_from_the_rule_or_the_shape_for_the_zone_engine(self) -> None:
        params = ZoneGenerator.params_model.model_validate({"exit_margin": 0.3})
        steady, lingering = ZoneGenerator().generate(
            [shape(SQUARE, id="a"), shape(SQUARE, id="b", exit_margin="0", min_dwell="2")],
            params,
            context(),
        )

        assert steady.properties == {"type": "zone", "exit_margin": 0.3}
        assert lingering.properties == {"type": "zone", "min_dwell": 2.0}  # its own margin: 0
        scene = FloorScene(
            site="s",
            floor=FloorInfo(id="A1"),
            bounds=Bounds(min=(0, 0), max=(1, 1)),
            primitives=(steady, lingering),
        )
        zones = {zone.id: zone for zone in zones_of(scene)}
        assert (zones["a"].exit_margin, zones["a"].min_dwell) == (0.3, 0.0)
        assert (zones["b"].exit_margin, zones["b"].min_dwell) == (0.0, 2.0)

    def test_open_lines_are_reported(self) -> None:
        ctx = context("zone:x")
        params = ZoneGenerator.params_model.model_validate({})

        assert (
            ZoneGenerator().generate([shape(shapely.LineString([(0, 0), (1, 1)]))], params, ctx)
            == []
        )
        assert ctx.warnings == [
            "layer 'zone:x': 1 open line(s) ignored: a zone needs a closed outline"
        ]
        assert phrase_of(ctx.warnings[0]) == Phrase(
            key="warning.zone.openLines", params={"n": 1, "layer": "zone:x"}
        )


def test_invalid_polygons_are_repaired() -> None:
    bowtie = shapely.Polygon([(0, 0), (4, 4), (4, 0), (0, 4)])
    params = FloorGenerator.params_model.model_validate({})

    floors = FloorGenerator().generate([shape(bowtie)], params, context())

    assert len(floors) == 2
    areas = [shapely.Polygon(f.shape).area for f in floors if isinstance(f, PolygonPrimitive)]
    assert sum(areas) == pytest.approx(8)


def test_passthrough_and_ignore() -> None:
    params = PassthroughGenerator.params_model.model_validate({"width": 0.1})
    drawn = PassthroughGenerator().generate(
        [shape(shapely.LineString([(0, 0), (1, 0)])), shape(SQUARE), shape(shapely.Point(1, 1))],
        params,
        context(),
    )

    assert [type(p) for p in drawn] == [PolylinePrimitive, PolygonPrimitive]
    ignore = IgnoreGenerator.params_model.model_validate({})
    assert IgnoreGenerator().generate([shape(SQUARE)], ignore, context()) == []


def test_ids_prefer_the_shape_id_and_stay_unique_per_floor() -> None:
    used: set[str] = set()
    params = FloorGenerator.params_model.model_validate({})
    first = context("Floor Plan!", used)
    second = context("Floor Plan!", used)

    ids = [
        p.id
        for p in FloorGenerator().generate(
            [shape(SQUARE, id="hall"), shape(SQUARE, id="hall"), shape(SQUARE, id="bad id")],
            params,
            first,
        )
        + FloorGenerator().generate([shape(SQUARE)], params, second)
    ]

    assert ids == ["hall", "floor-plan-1", "floor-plan-2", "floor-plan-3"]


def test_coordinates_are_rounded_to_millimetres_without_negative_zero() -> None:
    params = FloorGenerator.params_model.model_validate({})
    [floor] = FloorGenerator().generate(
        [shape(shapely.box(-0.00001, 0.123456, 5, 5))], params, context()
    )

    assert isinstance(floor, PolygonPrimitive)
    assert (0.0, 0.123) in floor.shape
    assert all(str(x) != "-0.0" for point in floor.shape for x in point)


def test_slivers_thinner_than_a_millimetre_are_dropped() -> None:
    """A CAD hatch can be thinner than the scenes' millimetre: rounded, it has two corners
    (a real drawing failed to build)."""
    quad = shapely.Polygon(
        [(29.4871, 53.1291), (29.4872, 53.1292), (26.3012, 51.6792), (26.3011, 51.6791)]
    )
    triangle = shapely.Polygon([(1.0001, 1.0001), (3, 2), (1.0002, 1.0002)])
    params = PassthroughGenerator.params_model.model_validate({})

    drawn = PassthroughGenerator().generate(
        [shape(quad), shape(triangle), shape(SQUARE)], params, context()
    )

    assert [len(p.shape) for p in drawn if isinstance(p, PolygonPrimitive)] == [4]


class TestFixtures:
    def test_points_become_models_of_their_widget(self) -> None:
        params = FixtureGenerator.params_model.model_validate({})
        [fixture] = FixtureGenerator().generate(
            [
                shape(
                    shapely.Point(3, 4),
                    widget="extinguisher",
                    id="fx-1",
                    generator="fixture",
                    rotation=90,
                    scale=2,
                    z=1.2,
                    name="Extinguisher 1",
                    serial="A-17",
                )
            ],
            params,
            context("fixtures"),
        )

        assert isinstance(fixture, ModelPrimitive)
        assert (fixture.id, fixture.kind, fixture.ref) == ("fx-1", "fixture", "widget:extinguisher")
        assert fixture.transform.translation == (3.0, 4.0, 1.2)
        assert fixture.transform.theta == pytest.approx(math.pi / 2)
        assert fixture.transform.scale == (2.0, 2.0, 2.0)
        assert fixture.properties == {
            "name": "Extinguisher 1",
            "serial": "A-17",
            "widget": "extinguisher",
        }

    def test_what_cannot_be_placed_is_reported(self) -> None:
        ctx = context("fixtures")
        ctx.widgets = {"extinguisher"}
        params = FixtureGenerator.params_model.model_validate({"widget": "extinguisher"})

        fixtures = FixtureGenerator().generate(
            [
                shape(shapely.Point(0, 0)),  # the rule's widget
                shape(shapely.Point(1, 0), widget="door-9", scale=0),
                shape(shapely.Point(2, 0), widget="Not Valid"),
                shape(SQUARE, widget="extinguisher"),
            ],
            params,
            ctx,
        )

        assert [f.ref for f in fixtures if isinstance(f, ModelPrimitive)] == [
            "widget:extinguisher",
            "widget:door-9",
        ]
        assert ctx.warnings == [
            "layer 'fixtures': fixture scale 0.0 out of range: using 1",
            "layer 'fixtures': 1 outline(s) or line(s) ignored: fixtures are points",
            "layer 'fixtures': 1 point(s) without a valid `widget` ignored",
            "layer 'fixtures': unknown widget(s) door-9: clients draw the generic one",
        ]
        assert said(ctx.warnings) == [
            ("warning.fixture.scaleOutOfRange", {"scale": 0.0, "layer": "fixtures"}),
            ("warning.fixture.notPoints", {"n": 1, "layer": "fixtures"}),
            ("warning.fixture.noWidget", {"n": 1, "layer": "fixtures"}),
            ("warning.fixture.widgetsUnknown", {"widgets": "door-9", "layer": "fixtures"}),
        ]
