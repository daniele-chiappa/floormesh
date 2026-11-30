"""Energy on the map (ADR-0048): places coloured by their electricity a square metre."""

from datetime import UTC, datetime

import pytest

from floormesh.core.places import PlaceTree
from floormesh.core.zones import Zone
from floormesh.energy.heatmap import energy_heatmap, place_values
from floormesh.energy.indicators import PlacedMeter
from floormesh.energy.meters import Meter, MeterTree
from floormesh.mapping.scene import Bounds
from floormesh.widgets.totals import TotalRow

AT = datetime(2026, 10, 7, 8, tzinfo=UTC)


def square(id: str, x0: float, x1: float, **fields: object) -> Zone:
    return Zone.model_validate(
        {"id": id, "floor": "A1", "type": "area",
         "shape": ((x0, 0), (x1, 0), (x1, 10), (x0, 10)), **fields}
    )  # fmt: skip


PLACES = PlaceTree(
    [
        square("hall", 0, 20, level="department"),
        square("cell", 0, 5, level="work_centre", parent="hall"),
        square("dark", 10, 15, level="work_centre", parent="hall"),  # no meter of its own
    ]
)
HALL = Meter("M-HALL", "electricity", "energy", "kWh", "power", measures="hall")
CELL = Meter("M-CELL", "electricity", "energy", "kWh", "power", measures="cell", parent="M-HALL")
GAS = Meter("M-GAS", "gas", "energy", "Sm3", "power", measures="hall")
METERS = [
    PlacedMeter(HALL, {"power": 40.0}, frozenset({"hall"})),
    PlacedMeter(CELL, {"power": 10.0}, frozenset({"cell", "hall"})),
    PlacedMeter(GAS, {"power": 3.0}, frozenset({"hall"})),
]
TREE = MeterTree([HALL, CELL, GAS])


def test_each_place_its_electricity_a_square_metre() -> None:
    rows = [
        TotalRow("M-HALL", "energy", AT, "meter", 400.0, 360, 3600.0),
        TotalRow("M-CELL", "energy", AT, "meter", 100.0, 360, 3600.0),
        TotalRow("M-GAS", "energy", AT, "meter", 50.0, 360, 3600.0),
    ]

    used = place_values(METERS, TREE, PLACES, "A1", rows=rows)
    now = place_values(METERS, TREE, PLACES, "A1")

    assert used == {"hall": 400 / 200, "cell": 100 / 50}  # gas is not electricity
    assert now == {"hall": 40_000 / 200, "cell": 10_000 / 50}  # W
    assert place_values(METERS, TREE, PLACES, "B2") == {}


def test_a_cell_takes_the_deepest_place_with_a_value() -> None:
    heatmap = energy_heatmap(
        "energy",
        "A1",
        Bounds(min=(0, 0), max=(20, 10)),
        AT,
        AT,
        {"hall": 2.0, "cell": 4.0},
        PLACES,
        cell=5,
    )

    assert (heatmap.columns, heatmap.rows, heatmap.unit) == (4, 2, "kWh/m²")
    # A row of cells: in the cell, in the hall, in the dark cell (the hall's), in the hall.
    assert heatmap.values[:4] == (4.0, 2.0, 2.0, 2.0)
    assert (heatmap.low, heatmap.high) == (2.0, 4.0)
    empty = energy_heatmap("power", "A1", Bounds(min=(30, 0), max=(40, 10)), AT, AT, {}, PLACES)
    assert set(empty.values) == {None}
    assert empty.unit == "W/m²"
    with pytest.raises(ValueError, match="too many cells"):
        energy_heatmap("energy", "A1", Bounds(min=(0, 0), max=(1e4, 1e4)), AT, AT, {}, PLACES)
