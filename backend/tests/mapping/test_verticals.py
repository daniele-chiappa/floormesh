"""Stairs, ramps and elevators that join floors (ADR-0064)."""

import json
import math
from collections.abc import Sequence
from typing import Any

import pytest
import shapely

from floormesh.core.phrases import Phrase, phrase_of
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.checks import floor_issues, scene_issues
from floormesh.mapping.manifest import SiteManifest
from floormesh.mapping.primitives import ExtrusionPrimitive, OpeningPrimitive, PolygonPrimitive
from floormesh.mapping.scene import FloorScene
from floormesh.mapping.shapes import Shape
from floormesh.mapping.verticals import footprint, gather

type Points = Sequence[Sequence[float]]

BUILDING: Points = [[0, 0], [20, 0], [20, 12], [0, 12]]
STAIRS: Points = [[2, 2], [7.32, 2]]
"""A straight flight, 1.2 m wide on its axis: x 2 to 7.32, y 1.4 to 2.6."""
SHAFT: Points = [[15, 8], [17, 8], [17, 10], [15, 10]]


def feature(geometry: dict[str, Any], **properties: Any) -> dict[str, Any]:
    return {"type": "Feature", "geometry": geometry, "properties": properties}


def polygon(points: Points, **properties: Any) -> dict[str, Any]:
    ring = [list(p) for p in points]
    return feature({"type": "Polygon", "coordinates": [[*ring, ring[0]]]}, **properties)


def line(points: Points, **properties: Any) -> dict[str, Any]:
    return feature({"type": "LineString", "coordinates": [list(p) for p in points]}, **properties)


def collection(*features: dict[str, Any]) -> bytes:
    return json.dumps({"type": "FeatureCollection", "features": list(features)}).encode()


def building(floor: str) -> dict[str, Any]:
    return polygon(BUILDING, layer="buildings", generator="building", id=f"b-{floor}")


def manifest(*floors: tuple[str, float]) -> SiteManifest:
    return SiteManifest.model_validate(
        {
            "site": "verticals",
            "floors": [
                {
                    "id": floor,
                    "elevation": elevation,
                    "sources": [{"file": f"sketch/{floor}.geojson"}],
                }
                for floor, elevation in floors
            ],
        }
    )


THREE = manifest(("F0", 0.0), ("F1", 3.5), ("F2", 7.0))


def three_floors(*ground: dict[str, Any]) -> dict[str, bytes]:
    return {
        "sketch/F0.geojson": collection(building("F0"), *ground),
        "sketch/F1.geojson": collection(building("F1")),
        "sketch/F2.geojson": collection(building("F2")),
    }


def stairs(**properties: Any) -> dict[str, Any]:
    return line(STAIRS, layer="stairs", generator="stairs", id="st1", **properties)


def shaft(**properties: Any) -> dict[str, Any]:
    return polygon(SHAFT, layer="elevators", generator="elevator", id="lift", **properties)


def by_id(scene: FloorScene) -> dict[str, Any]:
    return {p.id: p for p in scene.primitives}


def area(p: PolygonPrimitive) -> shapely.Polygon:
    return shapely.Polygon(p.shape, p.holes)


def parts(p: PolygonPrimitive) -> Any:
    found: Any = p.properties["ceiling_parts"]
    return shapely.union_all([shapely.Polygon(part["shape"], part["holes"]) for part in found])


def shape(geometry: dict[str, Any], **properties: Any) -> Shape:
    return Shape(layer="stairs", geometry=shapely.geometry.shape(geometry), properties=properties)


class TestFootprint:
    @pytest.mark.parametrize(
        ("side", "bounds"),
        [
            ("axis", (0.0, -0.6, 4.0, 0.6)),
            ("left", (0.0, 0.0, 4.0, 1.2)),
            ("right", (0.0, -1.2, 4.0, 0.0)),
        ],
    )
    def test_a_flight_lies_along_its_line_on_its_side(
        self, side: str, bounds: tuple[float, ...]
    ) -> None:
        line_ = {"type": "LineString", "coordinates": [[0, 0], [4, 0]]}
        found, problem = footprint(shape(line_, side=side), "stairs")

        assert problem is None
        assert found is not None
        assert found.bounds == pytest.approx(bounds)

    def test_an_l_shaped_flight_has_its_landing_at_the_corner(self) -> None:
        line_ = {"type": "LineString", "coordinates": [[0, 0], [4, 0], [4, 3]]}
        found, _ = footprint(shape(line_, width=1), "stairs")

        assert found is not None
        # 4.5 by 1 along x to the corner's outer face, then 1 by 2.5 up from it.
        assert found.area == pytest.approx(4.5 + 2.5)

    def test_ramps_are_wider_and_elevators_are_drawn_by_their_shaft(self) -> None:
        line_ = {"type": "LineString", "coordinates": [[0, 0], [4, 0]]}
        ramp, _ = footprint(shape(line_), "ramp")
        lift, _ = footprint(
            shape({"type": "Polygon", "coordinates": [[*SHAFT, SHAFT[0]]]}), "elevator"
        )
        flat, problem = footprint(shape(line_), "elevator")

        assert ramp is not None
        assert ramp.area == pytest.approx(6)
        assert lift is not None
        assert lift.area == pytest.approx(4)
        assert flat is None
        assert problem is not None
        assert "shaft's outline" in problem
        assert phrase_of(problem) == Phrase(key="warning.elevator.openLine")


class TestGather:
    def shapes(self, **properties: Any) -> dict[str, list[Shape]]:
        line_ = {"type": "LineString", "coordinates": STAIRS}
        return {"F0": [shape(line_, generator="stairs", id="st1", **properties)]}

    def test_stairs_reach_the_next_floor_up_unless_they_say(self) -> None:
        found, said = gather(THREE, self.shapes())
        (vertical,) = found.values()

        assert (vertical.bottom, vertical.floors, vertical.serves) == (
            "F0",
            ("F0", "F1"),
            ("F0", "F1"),
        )
        assert said == {"F0": []}

    def test_stairs_may_reach_a_floor_further_up(self) -> None:
        (vertical,) = gather(THREE, self.shapes(to="F2"))[0].values()

        assert vertical.floors == ("F0", "F1", "F2")
        assert vertical.pierces("F1")
        assert vertical.pierces("F2")
        assert not vertical.pierces("F0")
        assert vertical.rises_from("F0")
        assert vertical.rises_from("F1")

    @pytest.mark.parametrize("to", ["F0", "B1"])
    def test_a_floor_that_is_not_above_is_said(self, to: str) -> None:
        found, said = gather(THREE, self.shapes(to=to))
        (vertical,) = found.values()

        assert vertical.problem is not None
        assert vertical.problem.text == f"stairs st1 reaches {to!r}, which is not a floor above F0"
        assert (vertical.floors, vertical.pierces("F1"), vertical.rises_from("F0")) == (
            ("F0",), False, False
        )  # fmt: skip
        assert said == {"F0": []}

    def test_stairs_on_the_top_floor_reach_nothing(self) -> None:
        line_ = {"type": "LineString", "coordinates": STAIRS}
        found, _ = gather(THREE, {"F2": [shape(line_, generator="stairs", id="st9")]})
        (vertical,) = found.values()

        assert vertical.problem is not None
        assert vertical.problem.text == "stairs st9 reaches no floor: there is none above F2"
        assert vertical.problem.phrase.params == {
            "kind": "stairs",
            "vertical": "st9",
            "floor": "F2",
        }

    def test_an_elevator_serves_every_floor_it_joins_unless_it_says(self) -> None:
        geometry = {"type": "Polygon", "coordinates": [[*SHAFT, SHAFT[0]]]}

        def lift(**properties: Any) -> Any:
            shapes = {
                "F0": [shape(geometry, generator="elevator", id="lift", to="F2", **properties)]
            }
            return gather(THREE, shapes)

        (every,) = lift()[0].values()
        (some,) = lift(serves=["F0", "F2"])[0].values()
        found, said = lift(serves="F0, B1")
        (wrong,) = found.values()

        assert every.serves == ("F0", "F1", "F2")
        assert (some.floors, some.serves) == (("F0", "F1", "F2"), ("F0", "F2"))
        assert wrong.serves == ("F0", "F1", "F2")
        assert said["F0"] == [
            "elevator lift cannot serve B1: it joins F0, F1, F2",
            "elevator lift serves fewer than two floors: it serves all it joins",
        ]
        assert [phrase_of(w) for w in said["F0"]] == [
            Phrase(
                key="build.elevator.cannotServe",
                params={"elevator": "lift", "wrong": "B1", "floors": "F0, F1, F2"},
            ),
            Phrase(key="build.elevator.servesTooFew", params={"elevator": "lift"}),
        ]


class TestBuild:
    def test_maps_without_stairs_are_built_as_before(self) -> None:
        site = SitePipeline().build(THREE, three_floors())

        for build in site.floors.values():
            (floor,) = build.scene.primitives
            assert isinstance(floor, PolygonPrimitive)
            assert floor.holes == ()
            assert "ceiling_parts" not in floor.properties

    def test_stairs_cut_the_floor_they_reach_and_the_ceiling_under_it(self) -> None:
        site = SitePipeline().build(THREE, three_floors(stairs()))
        ground, first, second = (by_id(site.floors[f].scene) for f in ("F0", "F1", "F2"))

        flight = ground["st1"]
        assert (flight.kind, flight.layer) == ("stairs", "stairs")
        assert {k: flight.properties[k] for k in ("width", "side", "to", "floors")} == {
            "width": 1.2,
            "side": "axis",
            "to": "F1",
            "floors": ["F0", "F1"],
        }
        hole = area(flight)
        assert hole.bounds == pytest.approx((2, 1.4, 7.32, 2.6))

        # The ground floor stays whole; its building's ceiling is cut.
        assert ground["b-F0"].holes == ()
        assert parts(ground["b-F0"]).equals(area(ground["b-F0"]).difference(hole))
        # The first floor has the hole, a void in it, and a ceiling whole above it.
        assert area(first["b-F1"]).equals(shapely.Polygon(BUILDING).difference(hole))
        void = first["st1"]
        assert void.kind == "void"
        assert {
            k: void.properties[k] for k in ("vertical", "of", "from", "served", "step_off")
        } == {
            "vertical": "st1",
            "of": "stairs",
            "from": "F0",
            "served": True,
            "step_off": [7.62, 2.0],  # 30 cm past the top step
        }
        # What clients draw the stairs' upper part from, there.
        assert {k: void.properties[k] for k in ("axis", "riser", "going", "width")} == {
            "axis": [[2, 2], [7.32, 2]], "riser": 0.175, "going": 0.28, "width": 1.2
        }  # fmt: skip
        assert void.properties["flights"] == flight.properties["flights"]
        assert area(void).equals(hole)
        assert parts(first["b-F1"]).equals(shapely.Polygon(BUILDING))
        # The second floor knows nothing of it.
        assert second["b-F2"].holes == ()
        assert "ceiling_parts" not in second["b-F2"].properties
        assert [w for w in site.warnings if "st1" in w] == []

    def test_an_elevator_goes_through_every_floor_it_joins(self) -> None:
        site = SitePipeline().build(THREE, three_floors(shaft(to="F2", serves=["F0", "F2"])))
        ground, first, second = (by_id(site.floors[f].scene) for f in ("F0", "F1", "F2"))
        hole = shapely.Polygon(SHAFT)

        # For people and goods; 1.5 m square inside its walls and gaps: 11 people (ADR-0066).
        assert ground["lift"].properties == {
            "for": "both", "capacity": 11, "to": "F2", "floors": ["F0", "F1", "F2"],
            "serves": ["F0", "F2"],
        }  # fmt: skip
        assert len(first["b-F1"].holes) == 1
        assert len(second["b-F2"].holes) == 1
        assert first["lift"].kind == second["lift"].kind == "void"
        # Its ceilings: cut on the floors it rises from, whole on the one it ends at.
        assert parts(ground["b-F0"]).equals(shapely.Polygon(BUILDING).difference(hole))
        assert parts(first["b-F1"]).equals(shapely.Polygon(BUILDING).difference(hole))
        assert parts(second["b-F2"]).equals(shapely.Polygon(BUILDING))

    def test_a_room_s_false_ceiling_is_cut_too(self) -> None:
        room = polygon(
            [[0, 0], [10, 0], [10, 6], [0, 6]], layer="rooms", generator="zone", id="hall",
            type="room", ceiling=2.7,
        )  # fmt: skip
        site = SitePipeline().build(THREE, three_floors(room, stairs()))
        hall = by_id(site.floors["F0"].scene)["hall"]

        assert area(hall).area == pytest.approx(60)
        assert parts(hall).area == pytest.approx(60 - 5.32 * 1.2)

    def test_a_room_over_a_stairwell_is_on_the_floor(self) -> None:
        room = polygon(
            [[0, 0], [10, 0], [10, 6], [0, 6]], layer="rooms", generator="zone", id="landing",
            type="room",
        )  # fmt: skip
        files = three_floors(stairs())
        files["sketch/F1.geojson"] = collection(building("F1"), room)
        scene = SitePipeline().build(THREE, files).floors["F1"].scene

        assert [i.code for i in scene_issues(scene) if i.code == "outside-floor"] == []

    def test_one_floor_alone_is_cut_by_what_reaches_it(self) -> None:
        files = three_floors(stairs())
        alone = SitePipeline().build_floor(THREE, "F1", files)
        without = SitePipeline().build_floor(
            THREE, "F1", {"sketch/F1.geojson": files["sketch/F1.geojson"]}
        )

        assert len(by_id(alone.scene)["b-F1"].holes) == 1
        assert "st1" in by_id(alone.scene)
        assert by_id(without.scene)["b-F1"].holes == ()

    def test_stairs_that_reach_no_floor_stay_on_theirs(self) -> None:
        site = SitePipeline().build(THREE, three_floors(stairs(to="nowhere")))

        said = by_id(site.floors["F0"].scene)["st1"].properties

        assert "to" not in said
        assert "risers" not in said
        assert said["unreached"] == "stairs st1 reaches 'nowhere', which is not a floor above F0"
        assert by_id(site.floors["F1"].scene)["b-F1"].holes == ()
        issues = [i for i in scene_issues(site.floors["F0"].scene) if i.code.startswith("vertical")]
        assert [(i.code, i.ids, i.message) for i in issues] == [
            ("vertical-floor-missing", ("st1",), said["unreached"])
        ]
        assert issues[0].phrase is not None
        assert issues[0].phrase.key == "build.vertical.notAbove"
        assert issues[0].phrase.params["to"] == "nowhere"

    def test_a_floor_split_by_a_stairwell_keeps_its_id_on_the_larger_part(self) -> None:
        across = line([[10, -1], [10, 13]], layer="stairs", generator="stairs", id="cut", width=2)
        files = three_floors(across)
        files["sketch/F1.geojson"] = collection(
            polygon(BUILDING, layer="floor", generator="floor", id="slab")
        )
        site = SitePipeline().build(THREE, files)
        first = by_id(site.floors["F1"].scene)

        assert {"slab", "slab:2"} <= set(first)
        assert any("floor slab is cut in 2" in w for w in site.warnings)


class TestSteps:
    def issues(self, scene: FloorScene) -> list[tuple[str, tuple[str, ...]]]:
        return [(i.code, i.ids) for i in scene_issues(scene) if i.code.startswith("stairs")]

    def test_stairs_climb_from_their_floor_to_the_one_they_reach(self) -> None:
        site = SitePipeline().build(THREE, three_floors(stairs()))
        said = by_id(site.floors["F0"].scene)["st1"].properties

        assert (said["rise"], said["risers"], said["riser"], said["going"]) == (
            3.5,
            20,
            0.175,
            0.28,
        )
        assert said["flights"] == [
            {"start": [2.0, 2.0], "end": [7.32, 2.0], "risers": 20, "base": 0.0}
        ]
        assert (said["landings"], said["ends"], said["steep"]) == ([], [[2, 2], [7.32, 2]], False)
        assert "length" not in said
        # A storey of 3.5 m climbed in one flight: 20 risers in a row.
        assert self.issues(site.floors["F0"].scene) == [("stairs-long", ("st1",))]

    def test_stairs_too_steep_or_too_long_are_told(self) -> None:
        short = line([[2, 2], [6, 2]], layer="stairs", generator="stairs", id="steep")
        u = line([[2, 5], [5.2, 5], [5.2, 6.3], [2, 6.3]], layer="stairs", generator="stairs",
                 id="u")  # fmt: skip
        site = SitePipeline().build(THREE, three_floors(short, u))
        issues = [i for i in scene_issues(site.floors["F0"].scene) if i.code.startswith("stairs")]

        assert [(i.code, i.ids) for i in issues] == [
            ("stairs-steep", ("steep",)),
            ("stairs-long", ("steep",)),
        ]
        assert issues[0].message == (
            "stairs steep are too steep: risers of 17.5 cm on treads of 21.1 cm; a line of "
            "5.32 m would"
        )
        assert issues[1].message == (
            "stairs steep have a flight of 20 risers in a row, more than 15 without a landing"
        )
        assert [(i.phrase.key, i.phrase.params) for i in issues if i.phrase] == [
            ("check.stairsSteep.withLine", {"stairs": "steep", "riser": 17.5, "going": 21.1,
                                            "length": 5.32}),
            ("check.stairsLong", {"stairs": "steep", "risers": 20, "most": 15}),
        ]  # fmt: skip

    def test_stairs_may_ask_lower_risers_and_longer_flights(self) -> None:
        own = line([[2, 2], [8, 2]], layer="stairs", generator="stairs", id="st1",
                   riser_max=0.16, max_risers=25)  # fmt: skip
        site = SitePipeline().build(THREE, three_floors(own))
        said = by_id(site.floors["F0"].scene)["st1"].properties

        assert (said["risers"], said["riser_max"], said["max_risers"]) == (22, 0.16, 25)
        assert self.issues(site.floors["F0"].scene) == []


def issues_of(scene: FloorScene, *codes: str) -> list[tuple[str, tuple[str, ...], str]]:
    return [(i.code, i.ids, i.message) for i in scene_issues(scene) if i.code in codes]


class TestShafts:
    def floors(self, **properties: Any) -> dict[str, FloorScene]:
        site = SitePipeline().build(THREE, three_floors(shaft(to="F2", **properties)))
        return {floor: build.scene for floor, build in site.floors.items()}

    def test_a_shaft_has_its_walls_on_every_floor_and_doors_where_it_serves(self) -> None:
        scenes = self.floors(serves=["F0", "F2"])

        for floor, scene in scenes.items():
            walls = [
                p
                for p in scene.primitives
                if isinstance(p, ExtrusionPrimitive) and p.properties.get("elevator") == "lift"
            ]
            doors = [p for p in scene.primitives if p.properties.get("elevator") == "lift"
                     and isinstance(p, OpeningPrimitive)]  # fmt: skip
            assert walls, floor
            # Inside its outline, 0.2 m thick, as high as the storey (3 m when unknown).
            inside = shapely.Polygon(SHAFT).buffer(1e-6)
            assert all(inside.covers(shapely.Polygon(w.shape)) for w in walls)
            assert {w.properties["thickness"] for w in walls} == {0.2}
            # Drawn on F0, as their voids say: the editor of F1 keeps them as the build's.
            assert {p.properties["from"] for p in [*walls, *doors]} == {"F0"}
            assert len(doors) == (0 if floor == "F1" else 1), floor
        (door,) = [p for p in scenes["F0"].primitives if isinstance(p, OpeningPrimitive)]
        # On side 0, from (15, 8) to (17, 8): its front to the south, outside the shaft.
        assert (door.center, door.theta, door.width, door.head) == ((16.0, 8.1), 0.0, 0.9, 2.1)
        # Its floor in its id: openings are live entities, by their ids (ADR-0022).
        assert [d.id for s in scenes.values() for d in s.primitives
                if isinstance(d, OpeningPrimitive)] == ["lift:door:F0", "lift:door:F2"]  # fmt: skip
        assert (door.motion, door.leaves, door.properties) == (
            "slide", 2, {"elevator": "lift", "landing": "F0", "from": "F0", "walls": ["lift:shaft"],
                         "covered": door.properties["covered"]},
        )  # fmt: skip
        assert any(p.id == f"{door.id}:lintel" for p in scenes["F0"].primitives)
        assert issues_of(scenes["F1"], "elevator-no-door") == []

    def test_a_door_on_another_side_and_a_shaft_drawn_clockwise(self) -> None:
        clockwise = polygon(SHAFT[::-1], layer="elevators", generator="elevator", id="cw",
                            to="F1", doors="F1:2")  # fmt: skip
        site = SitePipeline().build(THREE, three_floors(clockwise))
        doors = {
            floor: next(p for p in b.scene.primitives if isinstance(p, OpeningPrimitive))
            for floor, b in site.floors.items()
            if floor != "F2"
        }

        # Drawn (15,10) (17,10) (17,8) (15,8): side 0 is the north side, its front north.
        assert doors["F0"].center == (16.0, 9.9)
        assert doors["F0"].theta == pytest.approx(math.pi)
        # Side 2, from (17, 8) to (15, 8): the south side, its front south.
        assert doors["F1"].center == (16.0, 8.1)
        assert doors["F1"].theta == pytest.approx(0.0)

    def test_a_floor_served_without_a_door_or_with_one_onto_nothing_is_told(self) -> None:
        scenes = self.floors(doors=["F1:none", "F2:1"], serves=["F0", "F1", "F2"])
        no_door = issues_of(scenes["F1"], "elevator-no-door")

        assert no_door == [
            ("elevator-no-door", ("lift",), "elevator lift serves F1 but has no landing door on it")
        ]
        # Side 1 is the east side, x = 17: in the building, a door one can reach.
        assert issues_of(scenes["F2"], "elevator-no-door") == []
        edge = polygon([[19, 8], [21, 8], [21, 10], [19, 10]], layer="elevators",
                       generator="elevator", id="edge", door=1)  # fmt: skip
        site = SitePipeline().build(THREE, three_floors(edge))
        (told,) = issues_of(site.floors["F0"].scene, "elevator-no-door")
        assert told[2] == "elevator edge: where one waits at its landing door is not on the floor"

    def test_walls_left_to_the_building(self) -> None:
        scene = self.floors(walls=False)["F1"]

        assert [p for p in scene.primitives if p.kind == "wall"] == []


class TestRampsAndLandings:
    def test_a_ramp_climbs_at_one_slope_and_too_steep_is_told(self) -> None:
        gentle = line([[2, 6], [12, 6], [12, 11]], layer="ramps", generator="ramp", id="r1",
                      to="F1", max_slope=0.4)  # fmt: skip
        steep = line([[2, 9], [8, 9]], layer="ramps", generator="ramp", id="r2")
        scene = SitePipeline().build(THREE, three_floors(gentle, steep)).floors["F0"].scene
        said = by_id(scene)["r1"].properties

        assert (said["rise"], said["max_slope"], len(said["runs"]), len(said["landings"])) == (
            3.5, 0.4, 2, 1
        )  # fmt: skip
        assert said["slope"] == pytest.approx(3.5 / (9.25 + 4.25), abs=1e-6)
        assert said["landings"][0]["z"] == pytest.approx(9.25 * said["slope"], abs=1e-5)
        assert issues_of(scene, "ramp-steep") == [
            ("ramp-steep", ("r2",), "ramp r2 is too steep: 58.3 % where 8 % is the most; a "
             "line of 43.75 m would do")
        ]  # fmt: skip

    def test_where_one_steps_on_or_off_is_on_the_floor_and_clear(self) -> None:
        across = line([[1.7, 0], [1.7, 4]], layer="walls", generator="wall", id="w")
        files = three_floors(stairs(), across)
        upper = line([[7.62, 0], [7.62, 4]], layer="walls", generator="wall", id="w2")
        files["sketch/F1.geojson"] = collection(building("F1"), upper)
        site = SitePipeline().build(THREE, files)

        assert issues_of(site.floors["F0"].scene, "landing-blocked") == [
            ("landing-blocked", ("st1",), "stairs st1: where one steps on is blocked by wall w")
        ]
        assert issues_of(site.floors["F1"].scene, "landing-blocked") == [
            ("landing-blocked", ("st1",), "stairs st1: where one steps off is blocked by wall w2")
        ]


def floors_apart(*ground: dict[str, Any]) -> list[tuple[str, str | None]]:
    """What `floor_issues` says of the test building with these on its ground floor."""
    site = SitePipeline().build(THREE, three_floors(*ground))
    found = floor_issues({floor: built.scene for floor, built in site.floors.items()})
    return [(issue.code, issue.floor) for issue in found]


def test_floors_no_stairs_ramp_or_elevator_joins_are_told() -> None:
    assert floors_apart() == []  # floors as islands: nothing joins any, nothing to say
    # Stairs up to F1 alone: F2 is out of reach.
    assert floors_apart(stairs()) == [("floor-unreachable", "F2")]
    # An elevator to F2 passing F1 by: F1 is out of reach, F2 by elevator only.
    assert floors_apart(shaft(to="F2", serves=["F0", "F2"])) == [
        ("floor-unreachable", "F1"),
        ("floor-no-way-out", "F2"),
    ]
    # Stairs to F1 and an elevator to every floor: F2 has no way out on foot.
    assert floors_apart(stairs(), shaft(to="F2")) == [("floor-no-way-out", "F2")]
    # Stairs to F1, and from F1 to F2: every floor on foot.
    site = SitePipeline().build(
        THREE,
        {
            "sketch/F0.geojson": collection(building("F0"), stairs()),
            "sketch/F1.geojson": collection(
                building("F1"),
                line([[10, 2], [15.32, 2]], layer="stairs", generator="stairs", id="st2"),
            ),
            "sketch/F2.geojson": collection(building("F2")),
        },
    )
    assert floor_issues({floor: built.scene for floor, built in site.floors.items()}) == []
    # A basement by elevator only: it has no way out on foot; the ground floor does.
    site = SitePipeline().build(
        manifest(("B1", -3.5), ("F0", 0.0), ("F1", 3.5)),
        {
            "sketch/B1.geojson": collection(building("B1"), shaft(to="F1")),
            "sketch/F0.geojson": collection(building("F0"), stairs()),
            "sketch/F1.geojson": collection(building("F1")),
        },
    )
    found = floor_issues({floor: built.scene for floor, built in site.floors.items()})
    assert [(issue.code, issue.floor) for issue in found] == [("floor-no-way-out", "B1")]
    assert "F0 is reached by elevator only" in found[0].message
