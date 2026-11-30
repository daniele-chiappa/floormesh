"""A building moved as one (ADR-0062), as the editor moves it."""

from typing import Any

import pytest

from floormesh.editing.buildings import (
    MadeBuilding,
    building_centre,
    building_group,
    building_of,
    make_building,
    move_building,
)
from tests.editing.vectors import close, vectors

CASES = vectors("buildings")["cases"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["about"][:60])
def test_what_goes_with_a_building_and_where(case: dict[str, Any]) -> None:
    features = case["features"]
    move = case["move"]

    assert building_group(features, case["building"]) == case["group"]
    assert {
        f["properties"]["id"]: building_of(features, f["properties"]["id"]) for f in features
    } == case["of"]
    close(
        move_building(features, case["building"], move["dx"], move["dy"], move["degrees"]),
        case["moved"],
    )


def test_a_quarter_turn_turns_the_group_about_the_building_s_middle() -> None:
    features = CASES[0]["features"]
    moved = {f["properties"]["id"]: f for f in move_building(features, "b1", 0, 0, 90)}

    assert building_centre(features, "b1") == (5, 3)
    close(moved["b1"]["geometry"]["coordinates"][0][:2], [[8, -2], [8, 8]])
    assert moved["lamp"]["properties"]["rotation"] == 30  # 300 + 90, within a turn
    assert not {"agv", "b2", "theirs", "fence"} & moved.keys()


def test_no_building_has_no_group() -> None:
    features = CASES[0]["features"]
    assert building_group(features, "rack") == []
    assert move_building(features, "nowhere", 1, 1) == []
    assert building_of(features, "agv") is None


@pytest.mark.parametrize("case", vectors("make-building")["cases"], ids=lambda c: c["about"][:60])
def test_walls_made_a_building(case: dict[str, Any]) -> None:
    made = make_building(case["features"], case["walls"], case["building"], case["number"])

    if "problem" in case["result"]:
        assert made == case["result"]["problem"]
    else:
        assert isinstance(made, MadeBuilding)
        close({"building": made.building, "walls": made.walls}, case["result"])
