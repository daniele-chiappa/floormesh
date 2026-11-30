"""What the draft's check tells of vehicles (iteration 21, ADR-0066): elevators none gets
into, floors with lanes none of its ramps and elevators reaches, lanes too narrow; and
stairs, ramps and elevators of a drawing, which join no floor."""

import io
from typing import Any

from ezdxf import units
from ezdxf.filemanagement import new as new_drawing

from floormesh.core.phrases import Phrase
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.checks import Issue, scene_issues, vehicle_issues
from floormesh.mapping.jobs import build_site
from floormesh.mapping.manifest import Profile, SiteManifest
from floormesh.mapping.scene import FloorScene
from tests.mapping.test_verticals import (
    THREE,
    building,
    by_id,
    collection,
    line,
    manifest,
    polygon,
    shaft,
    stairs,
)

AGV = Profile(id="agv", name="Tugger", width=0.8, length=1.2)
"""1.0 by 1.4 m with its margins: through the default 0.9 m door of a shaft, it does not go."""

TRUCK = Profile(id="truck", width=1.0, length=2.5)
"""1.2 by 2.7 m with its margins: into the 1.5 m car of a 2 m shaft, it does not go."""


def with_profiles(site: SiteManifest, *found: Profile) -> SiteManifest:
    return site.model_copy(update={"profiles": found})


def lane(points: Any, lane_id: str = "lane", **properties: Any) -> dict[str, Any]:
    said = {"type": "agv", **properties}
    return polygon(points, layer="zones", generator="zone", id=lane_id, **said)


def told(found: list[Issue], code: str) -> list[tuple[str | None, tuple[str, ...], str]]:
    return [(i.floor, i.ids, i.message) for i in found if i.code == code]


def checked(site: SiteManifest, files: dict[str, bytes]) -> list[Issue]:
    built = SitePipeline().build(site, files)
    return vehicle_issues({floor: b.scene for floor, b in built.floors.items()}, site)


def floors(*f0: dict[str, Any], f1: tuple[dict[str, Any], ...] = ()) -> dict[str, bytes]:
    return {
        "sketch/F0.geojson": collection(building("F0"), *f0),
        "sketch/F1.geojson": collection(building("F1"), *f1),
        "sketch/F2.geojson": collection(building("F2")),
    }


class TestSmallElevators:
    def test_an_elevator_no_vehicle_gets_into_is_told_with_why(self) -> None:
        found = checked(with_profiles(THREE, AGV, TRUCK), floors(shaft(to="F1")))

        assert told(found, "elevator-too-small") == [
            (
                "F0",
                ("lift",),
                "elevator lift is for people and goods, but no vehicle gets into it: Tugger "
                "needs a door 1.00 m wide, 0.90 m; truck needs 2.70 by 1.20 m of car, 1.50 by "
                "1.50 m; one for people only says `for: people`",
            )
        ]
        (issue,) = [i for i in found if i.code == "elevator-too-small"]
        assert issue.phrase == Phrase(
            key="check.elevatorTooSmall.both",
            params={
                "elevator": "lift",
                "why": [
                    Phrase(
                        key="check.vehicleNotIn.door",
                        params={"vehicle": "Tugger", "width": 1.0, "door": 0.9},
                    ),
                    Phrase(
                        key="check.vehicleNotIn.car",
                        params={
                            "vehicle": "truck", "length": 2.7, "width": 1.2,
                            "depth": 1.5, "across": 1.5,
                        },
                    ),
                ],
            },
        )  # fmt: skip

    def test_one_vehicle_getting_in_is_enough(self) -> None:
        found = checked(with_profiles(THREE, AGV, TRUCK), floors(shaft(to="F1", door_width=1.2)))

        assert told(found, "elevator-too-small") == []

    def test_one_for_people_or_a_map_without_vehicles_is_not_checked(self) -> None:
        for_people = floors(shaft(to="F1", **{"for": "people"}))
        assert told(checked(with_profiles(THREE, AGV), for_people), "elevator-too-small") == []
        assert checked(THREE, floors(shaft(to="F1"))) == []

    def test_one_for_goods_says_so_and_needs_no_hint(self) -> None:
        goods = floors(shaft(to="F1", **{"for": "goods"}))
        ((_, _, message),) = told(checked(with_profiles(THREE, AGV), goods), "elevator-too-small")

        assert message.startswith("elevator lift is for goods, but no vehicle gets into it:")
        assert "for: people" not in message
        (issue,) = [
            i for i in checked(with_profiles(THREE, AGV), goods) if i.code == "elevator-too-small"
        ]
        assert issue.phrase is not None
        assert issue.phrase.key == "check.elevatorTooSmall.goods"
        why = issue.phrase.params["why"]
        assert isinstance(why, list)
        assert [p.key for p in why] == ["check.vehicleNotIn.door"]


class TestVehiclesApart:
    def test_a_floor_with_lanes_no_elevator_it_takes_reaches_is_told(self) -> None:
        drawn = floors(stairs(), shaft(to="F1"), f1=(lane([[2, 6], [12, 6], [12, 8], [2, 8]]),))
        found = checked(with_profiles(THREE, AGV), drawn)

        assert told(found, "floor-unreachable-by") == [
            (
                "F1",
                ("lane",),
                "no ramp or elevator Tugger takes joins floor F1 to F0: it cannot reach its "
                "lanes there (lane)",
            )
        ]

    def test_an_elevator_it_gets_into_joins_them(self) -> None:
        drawn = floors(
            stairs(), shaft(to="F1", door_width=1.2), f1=(lane([[2, 6], [12, 6], [12, 8], [2, 8]]),)
        )
        assert told(checked(with_profiles(THREE, AGV), drawn), "floor-unreachable-by") == []

    def test_lanes_on_the_ground_floor_alone_are_reached(self) -> None:
        drawn = floors(stairs(), shaft(to="F1"), lane([[2, 6], [12, 6], [12, 8], [2, 8]]))
        assert told(checked(with_profiles(THREE, AGV), drawn), "floor-unreachable-by") == []

    def test_a_floor_nobody_reaches_is_floor_unreachable_alone(self) -> None:
        drawn = {
            "sketch/F0.geojson": collection(building("F0"), stairs()),
            "sketch/F1.geojson": collection(building("F1")),
            "sketch/F2.geojson": collection(building("F2"), lane([[2, 6], [12, 6], [12, 8]])),
        }
        assert told(checked(with_profiles(THREE, AGV), drawn), "floor-unreachable-by") == []

    def test_a_ramp_as_steep_as_it_climbs_joins_them(self) -> None:
        site = with_profiles(manifest(("L0", 0.0), ("L1", 0.5)), AGV)
        upper = collection(building("L1"), lane([[2, 9], [12, 9], [12, 11], [2, 11]]))

        def ramp(length: float) -> dict[str, bytes]:
            drawn = line([[2, 6], [2 + length, 6]], layer="ramps", generator="ramp", id="r")
            return {
                "sketch/L0.geojson": collection(building("L0"), drawn),
                "sketch/L1.geojson": upper,
            }

        assert told(checked(site, ramp(12)), "floor-unreachable-by") == []  # 4.2 %
        assert [f for f, _, _ in told(checked(site, ramp(8)), "floor-unreachable-by")] == [
            "L1"  # 6.25 %, steeper than its 5 %
        ]


def lanes_on(*features: dict[str, Any]) -> FloorScene:
    site = manifest(("F0", 0.0))
    return (
        SitePipeline().build(site, {"sketch/F0.geojson": collection(*features)}).floors["F0"].scene
    )


class TestNarrowLanes:
    def test_a_lane_narrower_than_the_widest_vehicle_on_it_is_told(self) -> None:
        scene = lanes_on(building("F0"), lane([[2, 2], [12, 2], [12, 2.8], [2, 2.8]]))

        assert told(scene_issues(scene, fleet=(AGV,)), "lane-too-narrow") == [
            (
                "F0",
                ("lane",),
                "lane lane narrows to 0.80 m near (7.0, 2.4): Tugger needs 1.00 m, 0.80 m and "
                "0.10 m each side",
            )
        ]
        assert told(scene_issues(scene), "lane-too-narrow") == []  # no vehicles, no check

    def test_where_it_is_narrowest_by_its_name(self) -> None:
        # Two 3 m squares joined by a corridor 2 m long and 0.7 m wide.
        dumbbell = [
            [0, 0], [3, 0], [3, 1.15], [5, 1.15], [5, 0], [8, 0], [8, 3], [5, 3], [5, 1.85],
            [3, 1.85], [3, 3], [0, 3],
        ]  # fmt: skip
        scene = lanes_on(building("F0"), lane(dumbbell, name="Dock way"))

        ((_, ids, message),) = told(scene_issues(scene, fleet=(AGV,)), "lane-too-narrow")
        assert ids == ("lane",)
        assert message.startswith("lane Dock way narrows to 0.70 m near (4.0, 1.5)")
        (issue,) = [i for i in scene_issues(scene, fleet=(AGV,)) if i.code == "lane-too-narrow"]
        assert issue.phrase is not None
        assert issue.phrase.key == "check.laneTooNarrow"
        assert (issue.phrase.params["lane"], issue.phrase.params["narrowest"]) == ("Dock way", 0.7)

    def test_lanes_side_by_side_are_one(self) -> None:
        scene = lanes_on(
            building("F0"),
            lane([[2, 2], [12, 2], [12, 2.6], [2, 2.6]], "left"),
            lane([[2, 2.6], [12, 2.6], [12, 3.2], [2, 3.2]], "right"),
        )
        assert told(scene_issues(scene, fleet=(AGV,)), "lane-too-narrow") == []

    def test_a_lane_just_wide_enough_and_other_zones_are_not_told(self) -> None:
        scene = lanes_on(
            building("F0"),
            lane([[2, 2], [12, 2], [12, 3], [2, 3]]),  # 1.0 m: just
            polygon([[2, 5], [12, 5], [12, 5.5], [2, 5.5]], layer="zones", generator="zone",
                    id="walk", type="walkway"),
        )  # fmt: skip
        assert told(scene_issues(scene, fleet=(AGV,)), "lane-too-narrow") == []

    def test_a_build_tells_them_on_its_floors_and_across(self) -> None:
        site = with_profiles(THREE, AGV)
        drawn = floors(shaft(to="F1"), lane([[2, 6], [12, 6], [12, 6.5], [2, 6.5]]))
        built = build_site(None, None, site, drawn)

        assert [i.code for i in built.floors["F0"].issues if i.code == "lane-too-narrow"] == [
            "lane-too-narrow"
        ]
        assert [i.code for i in built.codes if i.code == "elevator-too-small"] == [
            "elevator-too-small"
        ]


def plan(*entities: tuple[str, list[tuple[float, float]], bool]) -> bytes:
    doc = new_drawing("R2018", setup=False)
    doc.units = units.M
    for layer, points, closed in entities:
        doc.modelspace().add_lwpolyline(points, close=closed, dxfattribs={"layer": layer})
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


def test_stairs_and_elevators_of_a_drawing_say_they_join_no_floor() -> None:
    site = SiteManifest.model_validate(
        {
            "site": "drawn",
            "floors": [
                {"id": "F0", "sources": [{"file": "plan.dxf"}, {"file": "sketch/F0.geojson"}]},
                {"id": "F1", "elevation": 3.5, "sources": [{"file": "sketch/F1.geojson"}]},
            ],
            "layer_rules": [
                {"match": "^STAIRS$", "generator": "stairs"},
                {"match": "^LIFT$", "generator": "elevator"},
            ],
        }
    )
    files = {
        "plan.dxf": plan(
            ("STAIRS", [(2, 2), (7.32, 2)], False),
            ("LIFT", [(15, 8), (17, 8), (17, 10), (15, 10)], True),
        ),
        "sketch/F0.geojson": collection(building("F0")),
        "sketch/F1.geojson": collection(building("F1")),
    }
    scene = SitePipeline().build(site, files).floors["F0"].scene

    drawn = {p.kind: p for p in by_id(scene).values() if p.kind in ("stairs", "elevator")}
    found = scene_issues(scene)
    assert {(i.code, i.ids) for i in found if i.code.startswith(("vertical", "elevator"))} == {
        ("vertical-floor-missing", (drawn["stairs"].id,)),
        ("vertical-floor-missing", (drawn["elevator"].id,)),
    }  # and no door asked of an elevator that reaches no floor
    stairs_issue = next(i for i in found if i.ids == (drawn["stairs"].id,))
    assert stairs_issue.phrase is not None
    assert stairs_issue.phrase.key == "build.vertical.fromDrawing"
    stairs_said = stairs_issue.message
    assert stairs_said == (
        f"stairs {drawn['stairs'].id} comes from a drawing and joins no floor: convert it "
        "(Convert to in the editor) to say the floor it reaches"
    )
    assert "to" not in drawn["stairs"].properties
