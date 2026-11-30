"""Checks of built floors before publishing: zones, objects off the floor, 3D clashes."""

import json
from typing import Any

from floormesh.core.phrases import Phrase
from floormesh.core.zones import Zone
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.checks import (
    MAX_CODE_ISSUES,
    ViewOnMap,
    code_issues,
    gone_zones,
    layer_of,
    opening_issues,
    scene_issues,
    view_zone_issues,
)
from floormesh.mapping.manifest import CheckOptions, SiteManifest


def box(x0: float, y0: float, x1: float, y1: float) -> list[list[list[float]]]:
    return [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]


def feature(geometry: dict[str, Any], **properties: Any) -> dict[str, Any]:
    return {"type": "Feature", "geometry": geometry, "properties": properties}


def zone(zone_id: str, rings: Any) -> dict[str, Any]:
    return feature(
        {"type": "Polygon", "coordinates": rings}, layer="zones", generator="zone", id=zone_id
    )


def scene(*features: dict[str, Any], floor: bool = True) -> Any:
    ground = (
        [
            feature(
                {"type": "Polygon", "coordinates": box(0, 0, 20, 10)},
                layer="floor",
                generator="floor",
                id="ground",
            )
        ]
        if floor
        else []
    )
    data = json.dumps({"type": "FeatureCollection", "features": [*ground, *features]}).encode()
    manifest = SiteManifest.model_validate(
        {"site": "s", "floors": [{"id": "A1", "sources": [{"file": "sketch/A1.geojson"}]}]}
    )
    return SitePipeline().build(manifest, {"sketch/A1.geojson": data}).floors["A1"].scene


def test_partly_overlapping_zones_are_reported_nested_ones_are_not() -> None:
    issues = scene_issues(
        scene(
            zone("a", box(1, 1, 6, 6)),
            zone("b", box(4, 1, 9, 6)),  # overlaps a by 2 by 5 m
            zone("inner", box(2, 2, 3, 3)),  # inside a: a hazard in a department
            zone("touching", box(9, 1, 12, 6)),  # shares an edge with b
        )
    )

    assert [(i.code, i.ids, i.message) for i in issues] == [
        ("zones-overlap", ("a", "b"), "zones a and b overlap (10.0 m²)")
    ]
    assert issues[0].phrase == Phrase(
        key="check.zonesOverlap", params={"a": "a", "b": "b", "area": 10.0}
    )


def test_zones_of_use_lie_across_a_building_s_rooms_without_a_warning() -> None:
    def room(room_id: str, rings: Any) -> dict[str, Any]:
        shape = zone(room_id, rings)
        shape["properties"]["type"] = "room"
        return shape

    issues = scene_issues(
        scene(
            room("room-1", box(0, 0, 10, 10)),
            room("room-2", box(10, 0, 18, 10)),
            zone("agv", box(5, 2, 15, 4)),  # across both rooms
            room("room-3", box(16, 0, 20, 10)),  # rooms on rooms: still a mistake
        )
    )

    assert [(i.code, i.ids) for i in issues] == [("zones-overlap", ("room-2", "room-3"))]


def test_objects_off_the_floor_are_reported() -> None:
    point = {"type": "Point", "coordinates": [25, 5]}
    issues = scene_issues(
        scene(
            feature(point, layer="fixtures", generator="fixture", widget="extinguisher", id="fx"),
            zone("half-out", box(18, 2, 24, 4)),
            zone("in", box(1, 1, 2, 2)),
            feature(
                {"type": "LineString", "coordinates": [[0, 0], [20, 0]]},
                layer="walls",
                generator="wall",
                id="w",
            ),
        )
    )

    assert sorted((i.code, i.ids, i.layer) for i in issues) == [
        ("outside-floor", ("fx",), "fixtures"),
        ("outside-floor", ("half-out",), "zones"),
    ]
    assert all(i.severity == "warning" and i.floor == "A1" for i in issues)


def test_without_a_floor_nothing_is_off_it() -> None:
    assert scene_issues(scene(zone("z", box(100, 100, 101, 101)), floor=False)) == []


def wall(wall_id: str, points: list[list[float]], **properties: Any) -> dict[str, Any]:
    line = {"type": "LineString", "coordinates": points}
    return feature(line, layer="walls", generator="wall", id=wall_id, **properties)


def rack(rack_id: str, rings: Any, **properties: Any) -> dict[str, Any]:
    polygon = {"type": "Polygon", "coordinates": rings}
    return feature(polygon, layer="racks", generator="rack", id=rack_id, **properties)


def fixture(fixture_id: str, x: float, y: float, z: float = 0) -> dict[str, Any]:
    point = {"type": "Point", "coordinates": [x, y]}
    return feature(
        point, layer="fixtures", generator="fixture", widget="camera", id=fixture_id, z=z
    )


def test_fixtures_inside_walls_or_racks_are_reported() -> None:
    issues = scene_issues(
        scene(
            wall("w", [[10, 0], [10, 10]]),  # 0.2 m thick, 3 m high
            rack("r", box(2, 2, 6, 3), levels=2),  # 3 m high
            fixture("in-wall", 10, 5, 1.5),
            fixture("on-face", 10.1, 6, 2),  # mounted on the wall's face
            fixture("above-wall", 10, 7, 3),
            fixture("in-rack", 4, 2.5),
            fixture("on-rack", 5, 2.5, 3),  # on top of it
        )
    )

    assert sorted((i.code, i.ids, i.message) for i in issues) == [
        ("fixture-inside", ("in-rack", "r"), "fixture in-rack is inside rack r"),
        ("fixture-inside", ("in-wall", "w"), "fixture in-wall is inside wall w"),
    ]
    assert [
        (i.phrase.key, i.phrase.params) for i in sorted(issues, key=lambda i: i.ids) if i.phrase
    ] == [
        ("check.fixtureInside", {"fixture": "in-rack", "kind": "rack", "solid": "r"}),
        ("check.fixtureInside", {"fixture": "in-wall", "kind": "wall", "solid": "w"}),
    ]


def test_racks_going_into_walls_or_other_racks_are_reported() -> None:
    issues = scene_issues(
        scene(
            wall("w", [[0, 5], [20, 5]]),  # 4.9 to 5.1
            rack("into-wall", box(2, 4, 6, 5)),  # 4 by 0.1 m inside the wall
            rack("against", box(8, 3.9, 12, 4.9)),  # touches its face
            rack("a", box(14, 1, 17, 2)),
            rack("b", box(16, 1, 19, 2)),  # overlaps a by 1 by 1 m
            rack("mezzanine", box(1, 6, 9, 9), base_z=3, levels=1, level_height=0.3),
            rack("under", box(2, 7, 4, 8)),  # below it: 0 to 1.5 m
        )
    )

    assert sorted((i.code, i.ids, i.message) for i in issues) == [
        ("solids-overlap", ("a", "b"), "racks a and b overlap (1.0 m²)"),
        ("solids-overlap", ("into-wall", "w"), "rack into-wall goes into wall w (0.4 m²)"),
    ]
    assert [i.phrase for i in sorted(issues, key=lambda i: i.ids)] == [
        Phrase(key="check.solidsOverlap.racks", params={"a": "a", "b": "b", "area": 1.0}),
        Phrase(
            key="check.solidsOverlap.intoSolid",
            params={"rack": "into-wall", "kind": "wall", "solid": "w", "area": 0.4},
        ),
    ]


def test_pillars_count_as_walls() -> None:
    pillar = {"type": "Polygon", "coordinates": box(10, 4, 10.5, 4.5)}
    issues = scene_issues(
        scene(
            feature(pillar, layer="a-cols", generator="wall", mode="solid", kind="column", id="c"),
            fixture("in-pillar", 10.25, 4.25, 1),
            rack("into-pillar", box(8, 4, 10.25, 5)),
        )
    )

    assert sorted((i.code, i.ids, i.message) for i in issues) == [
        ("fixture-inside", ("in-pillar", "c"), "fixture in-pillar is inside column c"),
        ("solids-overlap", ("into-pillar", "c"), "rack into-pillar goes into column c (0.1 m²)"),
    ]


def test_low_headroom_under_what_is_raised_is_reported() -> None:
    floor = scene(
        rack("low", box(1, 1, 5, 3), base_z=1.8, levels=1, level_height=0.3),
        rack("high", box(6, 1, 9, 3), base_z=2.5, levels=1, level_height=0.3),
        wall("plinth", [[12, 1], [16, 1]], base_z=0.2),  # no passage under it
        wall("lintel", [[12, 6], [14, 6]], base_z=2, height=0.5),
    )

    assert sorted((i.code, i.ids, i.message) for i in scene_issues(floor)) == [
        ("low-headroom", ("lintel",), "2.00 m of headroom under wall lintel (less than 2.10 m)"),
        ("low-headroom", ("low",), "1.80 m of headroom under rack low (less than 2.10 m)"),
    ]
    assert scene_issues(floor)[0].phrase == Phrase(
        key="check.lowHeadroom",
        params={"headroom": 1.8, "kind": "rack", "id": "low", "least": 2.1},
    )
    assert [i.ids for i in scene_issues(floor, CheckOptions(min_headroom=1.9))] == [("low",)]
    assert scene_issues(floor, CheckOptions(min_headroom=None)) == []


def test_clearance_checks_can_be_turned_off() -> None:
    floor = scene(wall("w", [[10, 0], [10, 10]]), fixture("in-wall", 10, 5, 1.5))

    assert [i.code for i in scene_issues(floor)] == ["fixture-inside"]
    assert scene_issues(floor, CheckOptions(clearance=False)) == []
    manifest = SiteManifest.model_validate(
        {"site": "s", "floors": [{"id": "A1"}], "checks": {"min_headroom": None}}
    )
    assert manifest.checks == CheckOptions(clearance=True, min_headroom=None)


def test_build_warnings_name_their_layer() -> None:
    assert layer_of("layer 'walls': 2 open line(s) ignored") == "walls"
    assert layer_of("maps/a.svg: layer 'x' matches no rule: 1 shape(s) skipped") == "x"
    assert layer_of("suppressed id(s) not found: a") is None


def test_location_codes_given_twice_are_errors_and_counted_past_a_few() -> None:
    racks = [
        rack(f"r{n}", box(0, 2 * n, 54, 2 * n + 1), type="shelving", code_pattern="{column}")
        for n in range(2)
    ]

    issues = code_issues({"A1": scene(*racks), "A2": scene()})

    assert len(issues) == MAX_CODE_ISSUES + 1  # 54 codes on both racks: 20, then the rest
    assert (issues[0].code, issues[0].severity, issues[0].ids) == (
        "code-taken",
        "error",
        ("r0", "r1"),
    )
    assert issues[-1].message == "34 more location codes are given to more than one slot"
    assert issues[-1].phrase == Phrase(key="check.codeTaken.more", params={"n": 34})
    assert issues[0].phrase is not None
    assert issues[0].phrase.key == "check.codeTaken.slots"
    assert issues[0].phrase.params["slots"] == "r0, r1"
    assert code_issues({"A1": scene(racks[0])}) == []


def test_codes_of_locations_drawn_by_hand_count_too() -> None:
    drawn = feature(
        {"type": "Point", "coordinates": [10, 9]},
        layer="locations",
        generator="location",
        id="dock",
        code="1",
    )
    racks = rack("r", box(0, 2, 3, 3), type="shelving", code_pattern="{column}")

    [issue] = code_issues({"A1": scene(racks, drawn)})

    assert set(issue.ids) == {"r", "dock"}


def test_openings_of_the_same_id_on_two_floors_are_told() -> None:
    doors = [*building_walls(door("way-in", [2, 0.15], [2.9, 0.15]))]
    upstairs = [*building_walls(door("way-in", [7, 0.15], [7.9, 0.15]))]

    [issue] = opening_issues({"A1": scene(*doors), "A2": scene(*upstairs), "A3": scene()})

    assert (issue.code, issue.severity, issue.floor, issue.ids) == (
        "opening-id-taken", "warning", "A2", ("way-in",)
    )  # fmt: skip
    assert "only the one on A1 is live" in issue.message
    assert issue.phrase == Phrase(
        key="check.openingIdTaken",
        params={"opening": "way-in", "n": 2, "floors": "A1, A2", "first": "A1"},
    )
    assert opening_issues({"A1": scene(*doors)}) == []


def building_walls(*more: dict[str, Any]) -> list[dict[str, Any]]:
    """A building of 10 by 6 m on the ground, its outer wall inside its outline, a partition at
    x = 5; and `more`."""
    outline = {"type": "Polygon", "coordinates": box(0, 0, 10, 6)}
    return [
        feature(outline, layer="buildings", generator="building", id="b1", number="1"),
        feature(outline, layer="walls", generator="wall", id="outer", building="b1",
                thickness=0.3, side="inside"),
        feature({"type": "LineString", "coordinates": [[5, 0], [5, 6]]}, layer="walls",
                generator="wall", id="inner", building="b1", thickness=0.1),
        *more,
    ]  # fmt: skip


def room(room_id: str, x0: float, x1: float, **properties: Any) -> dict[str, Any]:
    return feature(
        {"type": "Polygon", "coordinates": box(x0, 0.3, x1, 5.7)},
        layer="rooms", generator="zone", type="room", building="b1", id=room_id, **properties,
    )  # fmt: skip


def door(door_id: str, a: list[float], b: list[float], kind: str = "door") -> dict[str, Any]:
    return feature({"type": "LineString", "coordinates": [a, b]}, layer="openings",
                   generator=kind, id=door_id)  # fmt: skip


def codes(issues: list[Any], *wanted: str) -> list[tuple[str, tuple[str, ...]]]:
    return sorted((i.code, i.ids) for i in issues if i.code in wanted)


BUILDING = ("room-no-door", "room-tiny", "wall-overlap", "opening-at-corner", "building-open")


def test_a_building_closed_with_its_rooms_through_doors_has_nothing_to_say() -> None:
    issues = scene_issues(
        scene(
            *building_walls(
                room("left", 0.3, 4.95, number="1.01"),
                room("right", 5.05, 9.7, number="1.02"),
                door("between", [5, 2], [5, 2.9]),
                door("out", [2, 0.15], [2.9, 0.15]),
            )
        )
    )

    assert codes(issues, *BUILDING) == []


def test_rooms_without_a_door_or_tiny_are_reported() -> None:
    issues = scene_issues(
        scene(
            *building_walls(
                room("left", 0.3, 4.95, number="1.01"),
                room("right", 5.05, 9.7, number="1.02"),
                door("window", [2, 0.15], [3.2, 0.15], kind="window"),  # no way in
                feature(
                    {"type": "Polygon", "coordinates": box(12, 2, 12.8, 3)},
                    layer="rooms",
                    generator="zone",
                    type="room",
                    id="shaft",
                ),
            )
        )
    )

    assert codes(issues, *BUILDING) == [
        ("room-no-door", ("left",)),
        ("room-no-door", ("right",)),
        ("room-no-door", ("shaft",)),
        ("room-tiny", ("shaft",)),
    ]


def test_walls_drawn_on_one_another_and_openings_at_a_corner_are_reported() -> None:
    issues = scene_issues(
        scene(
            *building_walls(
                # The partition drawn again over its upper half, and on beyond the building (all of
                # it would be a build warning: nothing left of it).
                feature(
                    {"type": "LineString", "coordinates": [[5, 3], [5, 9]]},
                    layer="walls",
                    generator="wall",
                    id="again",
                    building="b1",
                    thickness=0.1,
                ),
                door("corner", [9.15, 0.15], [9.95, 0.15]),  # 5 cm from the corner
            )
        )
    )

    found = codes(issues, *BUILDING)
    assert ("opening-at-corner", ("corner",)) in found
    assert any(code == "wall-overlap" and ids in {("again",), ("inner",)} for code, ids in found)
    (overlap,) = [i for i in issues if i.code == "wall-overlap"]
    assert "over 3.00 m" in overlap.message
    assert overlap.phrase is not None
    assert overlap.phrase.key == "check.wallOverlap"
    assert overlap.phrase.params["length"] == 3.0


def test_a_building_its_walls_do_not_close_is_reported() -> None:
    walls = [
        feature({"type": "LineString", "coordinates": [[0, 0], [10, 0], [10, 6], [0, 6]]},
                layer="walls", generator="wall", id="u", building="b1", thickness=0.2),
    ]  # fmt: skip
    issues = scene_issues(
        scene(
            feature({"type": "Polygon", "coordinates": box(0, 0, 10, 6)}, layer="buildings",
                    generator="building", id="b1"),
            *walls,
        )
    )  # fmt: skip

    assert codes(issues, "building-open") == [("building-open", ("b1",))]


def area(
    zone_id: str, x0: float, y0: float, x1: float, y1: float, kind: str = "room", **more: Any
) -> Zone:
    return Zone.model_validate(
        {"id": zone_id, "floor": "A1", "type": kind, "shape": box(x0, y0, x1, y1)[0], **more}
    )


def test_zones_gone_from_the_draft_and_those_taking_their_place() -> None:
    published = [
        area("room-1", 0, 0, 10, 10),
        area("room-2", 10, 0, 20, 10),
        area("store", 0, 10, 10, 20, kind="storage"),
    ]
    draft = [
        area("room-1a", 0, 0, 6, 10, name="Office A"),  # room-1 split: the larger part
        area("room-1b", 6, 0, 10, 10),
        area("room-2", 10, 0, 20, 10),
        area("picking", 0, 10, 10, 20, kind="picking"),  # where the store was, not one
        area("closet", 0, 10, 1, 10.5, kind="storage"),  # a twentieth of it
        area("upstairs", 0, 10, 10, 20, kind="storage", floor="A2"),
    ]

    gone = gone_zones(published, draft)

    assert {zone: instead and instead.id for zone, (_, instead) in gone.items()} == {
        "room-1": "room-1a",
        "store": None,
    }

    views = [
        ViewOnMap("offices", "Offices", ("room-1", "room-2"), readable=True),
        ViewOnMap("stores", "Stores", ("store",), readable=True),
        ViewOnMap("hall", "Hall", ("room-2",), readable=True),  # loses nothing
        ViewOnMap("audit", "Audit", ("room-1",), readable=False),
        ViewOnMap("safety", "Safety", ("store", "room-2"), readable=False),
        ViewOnMap("kept", "Kept", ("room-2",), readable=False),
    ]
    issues = view_zone_issues(gone, views)

    assert [(i.code, i.severity, i.floor, i.ids) for i in issues] == [
        ("view-zone-gone", "warning", "A1", ("room-1a",)),
        ("view-zone-gone", "warning", "A1", ()),
        ("view-zone-gone", "warning", None, ()),
    ]
    assert issues[0].message == (
        "view 'Offices' (offices) shows what is in zone 'room-1', which the draft no longer "
        "has: 'room-1a' (Office A) covers most of it now"
    )
    assert issues[1].message.endswith("no storage zone takes its place")
    assert issues[2].message.startswith("2 views you cannot read")  # never named
    assert "Audit" not in issues[2].message
    assert [i.phrase for i in issues] == [
        Phrase(
            key="check.viewZoneGone.replacedNamed",
            params={
                "title": "Offices", "view": "offices", "zone": "room-1", "instead": "room-1a",
                "name": "Office A",
            },
        ),
        Phrase(
            key="check.viewZoneGone.notReplaced",
            params={"title": "Stores", "view": "stores", "zone": "store", "type": "storage"},
        ),
        Phrase(key="check.viewZoneGone.unreadMany", params={"n": 2}),
    ]  # fmt: skip
