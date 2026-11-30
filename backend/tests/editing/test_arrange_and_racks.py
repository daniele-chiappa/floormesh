"""Copies, rows of racks, and the racks' runs and codes, as the editor's engine has them."""

from types import SimpleNamespace
from typing import Any, cast

import pytest
import shapely

from floormesh.editing.arrange import Ids, duplicate, rack_row, rectangle_of, series
from floormesh.mapping.racks import (
    CodeSettings,
    RackStructure,
    bays_of,
    level_bottoms,
    location_codes,
    parse_positions,
    run_of_polygon,
    run_of_segment,
)
from tests.editing.vectors import close, vectors

ARRANGE = vectors("arrange")
RACKS = vectors("racks")


@pytest.mark.parametrize("case", ARRANGE["operations"], ids=lambda c: c["about"])
def test_copies(case: dict[str, Any]) -> None:
    sketch = {f["id"]: f for f in ARRANGE["sketch"]}
    ids = Ids(list(sketch), ARRANGE["drawings"])
    items = [sketch[i] for i in case["ids"]]
    options = case["options"]
    if case["op"] == "series":
        close(series(items, ids, **options), case["added"])
    elif case["op"] == "duplicate":
        close(duplicate(items, ids, tuple(options["offset"])), case["added"])
    else:
        row = rack_row(items[0], ids, **options)
        close(None if row is None else {"kept": row[0], "added": row[1]}, case["row"])


@pytest.mark.parametrize("case", ARRANGE["rectangles"])
def test_rectangles(case: dict[str, Any]) -> None:
    close(rectangle_of(case["geometry"]), case["corners"])


def run(found: Any) -> Any:
    return None if found is None else found.model_dump(mode="json")


@pytest.mark.parametrize("case", RACKS["runs_of_segment"])
def test_a_run_of_a_centre_line(case: dict[str, Any]) -> None:
    close(run(run_of_segment(tuple(case["start"]), tuple(case["end"]), case["depth"])), case["run"])


@pytest.mark.parametrize("case", RACKS["runs_of_ring"], ids=lambda c: c["about"])
def test_a_run_of_a_footprint(case: dict[str, Any]) -> None:
    close(run(run_of_polygon(shapely.Polygon(case["ring"]))), case["run"])


@pytest.mark.parametrize("case", RACKS["bays"])
def test_bays(case: dict[str, Any]) -> None:
    assert bays_of(case["length"], case["width"]) == case["bays"]


@pytest.mark.parametrize("case", RACKS["level_bottoms"])
def test_levels(case: dict[str, Any]) -> None:
    close(level_bottoms(tuple(case["heights"])), (case["bottoms"], case["height"]))


@pytest.mark.parametrize("case", RACKS["codes"], ids=lambda c: c["about"])
def test_location_codes(case: dict[str, Any]) -> None:
    given = case["settings"]
    positions, problems = parse_positions(given.get("codes", []))
    settings = CodeSettings(
        pattern=given["pattern"], aisle=given.get("aisle", ""), aisle_b=given.get("aisle_b"),
        numbering=given.get("numbering", "forward"), first_column=given.get("first_column", 1),
        column_step=given.get("column_step", 1), first_level=given.get("first_level", 1),
        first_slot=given.get("first_slot", 1), positions=positions,
    )  # fmt: skip
    shape = case["structure"]
    structure = SimpleNamespace(**{**shape, "levels": [0.0] * shape["levels"]})
    codes, found = location_codes(
        cast(RackStructure, structure), settings, case["rack"], case.get("start", 0),
        case.get("total"),
    )  # fmt: skip
    assert list(codes) == case["codes"]
    assert problems + found == case["problems"]
