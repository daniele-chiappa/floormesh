import math
import time

import pytest
import shapely

from floormesh.mapping import fill
from floormesh.mapping.fill import AreaFiller, fill_area
from floormesh.mapping.primitives import (
    ExtrusionPrimitive,
    OpeningPrimitive,
    PolygonPrimitive,
    PolylinePrimitive,
    Primitive,
)


def line(id: str, *points: tuple[float, float], kind: str = "line") -> PolylinePrimitive:
    return PolylinePrimitive(id=id, floor="A", layer="lines", kind=kind, points=points)


def room(gap: float, width: float = 10, depth: float = 6) -> list[Primitive]:
    """A room drawn as four lines, each stopping `gap` short of its corners."""
    w, d, g = width, depth, gap
    return [
        line("south", (g, 0), (w - g, 0)),
        line("east", (w, g), (w, d - g)),
        line("north", (w - g, d), (g, d)),
        line("west", (0, d - g), (0, g)),
    ]


def test_a_room_with_gaps_of_3_cm_is_filled_within_a_centimetre() -> None:
    found = fill_area(room(0.03), (4, 3), tolerance=0.05)

    assert found.closed
    assert found.polygon is not None
    assert found.area is not None
    outline = shapely.Polygon(found.polygon)
    assert outline.hausdorff_distance(shapely.box(0, 0, 10, 6)) <= 0.01
    assert abs(found.area - 60) < 0.1
    assert outline.exterior.is_ccw
    assert found.polygon[0] != found.polygon[-1]  # open: the last point is not the first


def test_gaps_of_10_cm_leave_the_area_open_with_a_tolerance_of_5() -> None:
    found = fill_area(room(0.1), (4, 3), tolerance=0.05)

    assert not found.closed
    assert found.polygon is None
    assert found.message == "the area is not closed: a gap wider than 5 cm lets it out"
    assert fill_area(room(0.1), (4, 3), tolerance=0.25).closed  # a wider tolerance closes it


def test_a_door_closes_its_room_and_what_stands_inside_punches_no_hole() -> None:
    walls = [
        line("south", (0, 0), (10, 0)),
        line("east", (10, 0), (10, 6)),
        line("north-a", (10, 6), (6, 6)),  # a door from x = 6 to x = 5
        line("north-b", (5, 6), (0, 6)),
        line("west", (0, 6), (0, 0)),
    ]
    door = OpeningPrimitive(
        id="door",
        floor="A",
        layer="openings",
        kind="door",
        center=(5.5, 6),
        theta=math.pi,
        width=1.0,
        head=2.1,
    )
    table = PolygonPrimitive(
        id="table",
        floor="A",
        layer="furniture",
        kind="shape",
        shape=((2, 2), (3, 2), (3, 3), (2, 3)),
    )
    zone = PolygonPrimitive(
        id="z",
        floor="A",
        layer="zone:storage",
        kind="zone",
        shape=((4, -1), (5, -1), (5, 8), (4, 8)),  # across the room: it bounds nothing
    )

    found = fill_area([*walls, door, table, zone], (8, 3))

    assert found.closed
    assert found.area is not None
    assert abs(found.area - 60) < 0.1
    assert not fill_area([*walls, table], (8, 3)).closed  # without it, a metre is open


def test_a_room_inside_walls_is_bounded_by_their_inner_faces() -> None:
    wall = ExtrusionPrimitive(
        id="w",
        floor="A",
        layer="walls",
        kind="wall",
        height=3,
        shape=((-0.2, -0.2), (10.2, -0.2), (10.2, 6.2), (-0.2, 6.2)),
        holes=(((0, 0), (0, 6), (10, 6), (10, 0)),),
    )

    found = fill_area([wall], (5, 3))

    assert found.closed
    assert found.polygon is not None
    assert shapely.Polygon(found.polygon).hausdorff_distance(shapely.box(0, 0, 10, 6)) <= 0.01


def test_a_click_on_a_line_outside_or_on_an_empty_floor_says_why() -> None:
    assert fill_area(room(0), (5, 0)).message == "the click is on a line: click inside"
    assert not fill_area(room(0), (40, 40)).closed  # outside the room: the open floor
    assert fill_area([], (1, 1)).message == "nothing is drawn on this floor to fill"


def test_a_large_hall_is_found_by_growing_the_window() -> None:
    found = fill_area(room(0.02, width=180, depth=120), (90, 60))

    assert found.closed
    assert found.area is not None
    assert abs(found.area - 180 * 120) < 1


def test_many_lines_are_indexed_once_and_each_click_stays_quick() -> None:
    # A grid of 40 x 40 rooms, 5 m each: 3280 lines.
    lines = [line(f"x{i}", (i * 5, 0), (i * 5, 200)) for i in range(41)]
    lines += [line(f"y{i}", (0, i * 5), (200, i * 5)) for i in range(41)]
    filler = AreaFiller(lines)

    started = time.perf_counter()
    found = [filler.fill((2.5 + 5 * i, 2.5 + 5 * i)) for i in range(40)]

    assert all(f.closed and f.area is not None and abs(f.area - 25) < 0.01 for f in found)
    assert time.perf_counter() - started < 5


def test_a_line_stopping_short_of_another_meets_it() -> None:
    # A partition stopping 4 cm short of the south wall: two rooms.
    left = fill_area([*room(0), line("partition", (4, 6), (4, 0.04))], (2, 3))

    assert left.closed
    assert left.area is not None
    assert abs(left.area - 24) < 0.01


def test_the_search_stops_where_too_much_is_drawn(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fill, "MAX_LINES", 3)  # the room's four lines are too many: the
    # first window, as wide as the floor (13 m), is too full to look in

    found = fill_area(room(0), (4, 3))

    assert not found.closed
    assert found.message == (
        "no closed area within 7 m of the click: a gap wider than 5 cm lets it out, "
        "or the area is larger"
    )
