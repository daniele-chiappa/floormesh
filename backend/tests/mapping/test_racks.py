import math
from typing import Any

import pytest
import shapely

from floormesh.mapping.racks import (
    MAX_BAYS,
    CodeSettings,
    PatternError,
    RackStructure,
    _format,
    bays_of,
    level_bottoms,
    location_codes,
    parse_pattern,
    parse_positions,
    run_of_polygon,
    run_of_segment,
    slot_index,
)


def ascii_letters(number: int) -> str:
    return _format(number, "A")


def test_a_segment_s_run_is_centred_on_it() -> None:
    run = run_of_segment((0, 0), (10, 0), 1.0)

    assert run is not None
    assert (run.origin, run.theta, run.length, run.depth) == ((0.0, -0.5), 0.0, 10.0, 1.0)
    assert run.polygon().equals(shapely.box(0, -0.5, 10, 0.5))
    assert run_of_segment((1, 1), (1, 1), 1.0) is None


@pytest.mark.parametrize(
    ("footprint", "origin", "theta"),
    [
        (shapely.box(0, 0, 10, 1), (0.0, 0.0), 0.0),  # along x, left to right
        (shapely.box(0, 0, 1, 10), (1.0, 0.0), math.pi / 2),  # along y, bottom to top
        (shapely.Polygon([(0, 0), (1, 0), (1, 10), (0, 10)]).reverse(), (1.0, 0.0), math.pi / 2),
    ],
)
def test_a_footprint_runs_along_its_longest_edge(
    footprint: shapely.Polygon, origin: tuple[float, float], theta: float
) -> None:
    run = run_of_polygon(footprint)

    assert run is not None
    assert run.origin == origin
    assert run.theta == pytest.approx(theta)
    assert run.polygon().symmetric_difference(footprint).area < 1e-4


def test_a_turned_footprint_keeps_its_turn() -> None:
    footprint = shapely.affinity.rotate(shapely.box(0, 0, 8, 2), 30, origin=(0, 0))

    run = run_of_polygon(footprint)

    assert run is not None
    assert math.degrees(run.theta) == pytest.approx(30)
    assert (run.length, run.depth) == (8.0, 2.0)
    assert run.polygon().symmetric_difference(footprint).area < 0.01


def test_levels_bays_and_their_limits() -> None:
    assert level_bottoms((1.5, 1.2, 1.2)) == ((0.0, 1.5, 2.7), 3.9)
    assert bays_of(28, 2.7) == 10
    assert bays_of(1, 2.7) == 1
    assert bays_of(5000, 1) == MAX_BAYS


STRUCTURE = RackStructure(
    type="pallet",
    origin=(0, 0),
    theta=0,
    length=8.1,
    depth=2.2,
    bays=3,
    slots=2,
    sides=2,
    levels=(0, 1.5),
)


def codes_of(pattern: str, **settings: Any) -> list[str]:
    """The codes alone: patterns here leave parts out on purpose (said by other tests)."""
    codes, _ = location_codes(STRUCTURE, CodeSettings(pattern=pattern, **settings), "R1")
    return list(codes)


class TestCodes:
    def test_parts_formats_and_their_order(self) -> None:
        codes = codes_of("{aisle:02}-{column:02}-{level:A}{slot}", aisle="3", aisle_b="4")

        assert len(codes) == 3 * 2 * 2 * 2
        assert codes[:4] == ["03-01-A1", "03-01-A2", "03-01-B1", "03-01-B2"]
        assert codes[slot_index(STRUCTURE, 2, 1, 0, 0)] == "03-03-B1"
        assert codes[slot_index(STRUCTURE, 0, 0, 0, 1)] == "04-01-A1"  # the other aisle

    def test_numbering_backwards_round_the_rack_odd_and_even(self) -> None:
        reverse = codes_of("{column}{slot}", numbering="reverse", aisle="")
        serpentine = codes_of("{column}{slot}/{side:A}", numbering="serpentine")
        odd = codes_of("{column:02}-{level}-{slot}", first_column=1, column_step=2)
        even = codes_of("{column:02}", first_column=2, column_step=2, first_level=0)

        def at(codes: list[str], bay: int, slot: int, side: int = 0) -> str:
            return codes[slot_index(STRUCTURE, bay, 0, slot, side)]

        assert (at(reverse, 0, 0), at(reverse, 2, 1)) == ("32", "11")
        # The first side along the run (1 to 3), the second back (4 to 6), its slots too.
        assert (at(serpentine, 0, 0), at(serpentine, 2, 1)) == ("11/A", "32/A")
        assert (at(serpentine, 2, 1, 1), at(serpentine, 0, 0, 1)) == ("41/B", "62/B")
        assert [at(odd, bay, 0) for bay in range(3)] == ["01-1-1", "03-1-1", "05-1-1"]
        assert sorted(set(even)) == ["02", "04", "06"]

    def test_optional_parts_and_letters(self) -> None:
        single = STRUCTURE.model_copy(update={"slots": 1, "sides": 1})
        settings = CodeSettings(pattern="{rack}-{bay}{slot?}{side?}{aisle?}")

        codes, _ = location_codes(single, settings, "R1")

        assert codes[:2] == ("R1-1", "R1-1")  # two levels, one code: said below
        assert [ascii_letters(n) for n in (1, 26, 27, 52, 703)] == ["A", "Z", "AA", "AZ", "AAA"]

    def test_codes_set_by_hand_survive_and_empty_ones_are_no_location(self) -> None:
        positions, problems = parse_positions("2/1/2/2=DOCK-7; 1/2/1=; 9/1/1/1=X; bad")
        codes, said = location_codes(
            STRUCTURE,
            CodeSettings(pattern="{column}{level}{slot}{side}", positions=positions),
            "R1",
        )

        assert problems == ["codes: ' bad' is not bay/level/slot/side=code"]
        assert [(p.what, p.values) for p in problems] == [("codeNotSlot", {"item": " bad"})]
        assert codes[slot_index(STRUCTURE, 1, 0, 1, 1)] == "DOCK-7"
        assert codes[slot_index(STRUCTURE, 0, 1, 0, 0)] == ""  # no location there
        assert said == []  # bay 9 is beyond the rack: the generator says it, once

    def test_what_is_wrong_is_said(self) -> None:
        for pattern, wrong in [
            ("", "empty"),
            ("{row}-{level}", "unknown part {row}"),
            ("{level:3}", "a format is"),
            ("{level}}", "a brace outside"),
            ("A-01", "no part"),
        ]:
            with pytest.raises(PatternError, match=wrong):
                parse_pattern(pattern)

        _, problems = location_codes(STRUCTURE, CodeSettings(pattern="{column}"), "R1")
        assert problems == ["codes given to several slots: '1', '2', '3'"]
        assert [(p.what, p.values) for p in problems] == [
            ("codesShared", {"codes": "'1', '2', '3'"})
        ]
        _, problems = location_codes(
            STRUCTURE,
            CodeSettings(pattern="{aisle}{column}{level}{slot}{side}", aisle="X" * 70),
            "R",
        )
        assert problems[0].startswith("code 'XXXXXXXXXXXXXXXXXXXX'... longer than 64")
