"""A building's rooms and floor from its walls (ADR-0062)."""

from typing import Any

import pytest
import shapely

from floormesh.mapping.buildings import MIN_ROOM, RoomsError, rooms_of
from floormesh.mapping.importers.geojson import geometry_of
from floormesh.mapping.sketch import SketchFeature
from floormesh.mapping.wall_types import wall_types


def feature(geometry: dict[str, Any], **properties: Any) -> SketchFeature:
    return SketchFeature.model_validate({"geometry": geometry, "properties": properties})


def ring(*points: tuple[float, float]) -> dict[str, Any]:
    return {"type": "Polygon", "coordinates": [[*map(list, points), list(points[0])]]}


def line(*points: tuple[float, float]) -> dict[str, Any]:
    return {"type": "LineString", "coordinates": [list(p) for p in points]}


ROOM = ((0, 0), (10, 0), (10, 6), (0, 6))


def office(*more: SketchFeature) -> list[SketchFeature]:
    """A building of 10 by 6 m, its outer wall inside its outline, a partition at x = 5."""
    return [
        feature(ring(*ROOM), layer="buildings", generator="building", id="b1", number="1"),
        feature(ring(*ROOM), layer="walls", generator="wall", id="outer", building="b1",
                thickness=0.3, side="inside"),
        feature(line((5, 0), (5, 6)), layer="walls", generator="wall", id="inner",
                building="b1", thickness=0.1),
        *more,
    ]  # fmt: skip


def rooms(found: Any) -> dict[str, tuple[str, float]]:
    return {
        str(r.properties.id): (
            r.properties.as_shape_properties()["number"],
            round(geometry_of(r).area, 3),
        )
        for r in found.rooms
    }


def test_the_spaces_the_walls_close_are_the_building_s_rooms() -> None:
    separation = feature(line((0, 3), (5, 3)), layer="rooms", generator="separation", id="s")
    found = rooms_of(office(separation), "b1", wall_types())

    assert found.closed
    # Numbered in reading order: from the top of the plan down, then left to right.
    assert rooms(found) == {
        "room-1-01": ("1.01", 12.555),  # the left one, parted in two: its upper half
        "room-1-02": ("1.02", 25.11),  # the right one, inside the walls' faces
        "room-1-03": ("1.03", 12.555),
    }
    room = found.rooms[0].properties
    assert (room.layer, room.generator) == ("rooms", "zone")
    assert {k: room.as_shape_properties()[k] for k in ("type", "building")} == {
        "type": "room", "building": "b1",
    }  # fmt: skip
    assert found.building is not None
    assert geometry_of(found.building).area == pytest.approx(60)  # the walls' outer face


def test_rooms_keep_their_ids_names_and_uses_as_the_walls_move() -> None:
    first = rooms_of(office(), "b1", wall_types())
    named = [
        r.model_copy(update={"properties": r.properties.model_copy(update={"name": f"N{i}"})})
        for i, r in enumerate(first.rooms)
    ]
    moved = [
        f if f.properties.id != "inner"
        else feature(line((6, 0), (6, 6)), layer="walls", generator="wall", id="inner",
                     building="b1", thickness=0.1)
        for f in office()
    ]  # fmt: skip
    again = rooms_of([*moved, *named], "b1", wall_types())

    assert {str(r.properties.id): r.properties.name for r in again.rooms} == {
        "room-1-01": "N0",
        "room-1-02": "N1",
    }
    assert again.removed == ()


def test_a_space_too_small_is_no_room_and_a_new_room_is_numbered_after_the_last() -> None:
    shaft = feature(ring((7, 2), (7.6, 2), (7.6, 2.6), (7, 2.6)), layer="walls",
                    generator="wall", id="shaft", building="b1", thickness=0.05)  # fmt: skip
    first = rooms_of(office(shaft), "b1", wall_types())
    assert len(first.rooms) == 2  # 0.55 by 0.55 m inside: under MIN_ROOM
    assert MIN_ROOM > 0.55**2

    across = feature(line((5, 3), (10, 3)), layer="walls", generator="wall", id="across",
                     building="b1", thickness=0.1)  # fmt: skip
    again = rooms_of([*office(across), *first.rooms], "b1", wall_types())
    numbers = sorted(r.properties.as_shape_properties()["number"] for r in again.rooms)
    assert numbers == ["1.01", "1.02", "1.03"]


def test_a_new_room_takes_no_id_another_map_s_zone_has() -> None:
    found = rooms_of(office(), "b1", wall_types(), taken={"room-1-01"})

    assert sorted(rooms(found)) == ["room-1-01-2", "room-1-02"]


def test_walls_closing_no_ring_have_no_rooms_and_their_rooms_go() -> None:
    first = rooms_of(office(), "b1", wall_types())
    opened = [
        f if f.properties.id != "outer"
        else feature(line((0, 0), (10, 0), (10, 6)), layer="walls", generator="wall",
                     id="outer", building="b1", thickness=0.3)
        for f in office()
    ]  # fmt: skip
    found = rooms_of([*opened, *first.rooms], "b1", wall_types())

    assert (found.closed, found.rooms, found.building) == (False, (), None)
    assert sorted(found.removed) == ["room-1-01", "room-1-02"]


def test_a_wall_of_another_building_parts_rooms_and_the_floor_has_the_walls_corners() -> None:
    walls = [
        feature(line(a, b), layer="walls", generator="wall", id=f"w{i}", building="b1",
                thickness=0.2)
        for i, (a, b) in enumerate(zip(ROOM, [*ROOM[1:], ROOM[0]], strict=True))
    ]  # fmt: skip
    found = rooms_of(
        [
            feature(ring(*ROOM), layer="buildings", generator="building", id="b1", number="1"),
            *walls,
            # The neighbour's wall, across this one: it parts its rooms too.
            feature(line((4, 0), (4, 6)), layer="walls", generator="wall", id="theirs",
                    building="b2", thickness=0.2),
        ],
        "b1",
        wall_types(),
    )  # fmt: skip

    assert len(found.rooms) == 2
    assert found.building is not None
    assert geometry_of(found.building).area == pytest.approx(10.2 * 6.2)  # joined corners


def test_a_building_not_among_the_features_is_said() -> None:
    with pytest.raises(RoomsError, match="no building 'nowhere'"):
        rooms_of(office(), "nowhere")


def test_rooms_are_numbered_after_their_building_again_when_its_number_changes() -> None:
    first = rooms_of(office(), "b1", wall_types())
    odd = first.rooms[1].properties.model_dump() | {"number": "Lab"}
    named = [
        first.rooms[0],
        first.rooms[1].model_copy(
            update={"properties": type(first.rooms[1].properties).model_validate(odd)}
        ),
    ]
    renamed = [
        feature(ring(*ROOM), layer="buildings", generator="building", id="b1", number="2")
        if f.properties.id == "b1"
        else f
        for f in office()
    ]
    again = rooms_of([*renamed, *named], "b1", wall_types())

    assert rooms(again) == {"room-1-01": ("2.01", 25.11), "room-1-02": ("Lab", 25.11)}
    across = feature(line((5, 3), (10, 3)), layer="walls", generator="wall", id="across",
                     building="b1", thickness=0.1)  # fmt: skip
    parted = rooms_of([*renamed, across, *again.rooms], "b1", wall_types())
    assert sorted(n for n, _ in rooms(parted).values()) == ["2.01", "2.02", "Lab"]


def test_walls_joined_edge_to_edge_or_drawn_on_one_another_give_the_same_rooms(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pieces of walls that tile are united as a coverage (fast); walls drawn on one
    another, the slow way. Both give the rooms a plain union gives."""
    over = feature(line((5, 0), (5, 6)), layer="walls", generator="wall", id="again",
                   building="b1", thickness=0.2)  # fmt: skip
    covered: list[int] = []
    coverage = shapely.coverage_union_all

    def counted(parts: Any) -> Any:
        covered.append(len(parts))
        return coverage(parts)

    monkeypatch.setattr(shapely, "coverage_union_all", counted)
    fast = rooms_of(office(), "b1", wall_types())
    overlapping = rooms_of(office(over), "b1", wall_types())
    assert len(covered) == 1  # not the second: a wall on the partition
    monkeypatch.setattr(shapely, "coverage_is_valid", lambda _parts: False)
    slow = rooms_of(office(), "b1", wall_types())
    both = {"room-1-01": ("1.01", 25.11), "room-1-02": ("1.02", 25.11)}
    assert rooms(fast) == rooms(slow) == both
    for a, b in zip(fast.rooms, slow.rooms, strict=True):
        assert geometry_of(a).symmetric_difference(geometry_of(b)).area < 1e-9
    assert sorted(rooms(overlapping).values()) == [("1.01", 24.84), ("1.02", 24.84)]
