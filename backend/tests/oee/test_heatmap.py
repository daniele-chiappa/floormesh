"""Places and the entities that produce coloured by their OEE (ADR-0055)."""

from datetime import UTC, datetime

from floormesh.live.heatmap import Heatmap
from floormesh.mapping.scene import Bounds
from floormesh.oee.figures import Figures
from floormesh.oee.heatmap import figures_of, oee_heatmap
from floormesh.oee.report import Producer
from floormesh.widgets.totals import TotalRow
from tests.energy.test_heatmap import PLACES
from tests.oee.test_report import OEE

AT = datetime(2026, 10, 7, 8, tzinfo=UTC)
FLOOR = Bounds(min=(0, 0), max=(20, 10))


def producer(entity_id: str, *places: str) -> Producer:
    return Producer(entity_id, "workbench", OEE, "pieces", "scrap", frozenset(places))


def made(planned: float, run: float) -> Figures:
    return Figures(planned=planned, run=run, ideal=run, pieces=run / 60)


def at(heatmap: Heatmap, x: float, y: float) -> float | None:
    column = int((x - heatmap.origin[0]) // heatmap.cell)
    row = int((y - heatmap.origin[1]) // heatmap.cell)
    return heatmap.values[row * heatmap.columns + column]


def test_places_by_the_sums_of_their_entities_and_each_entity_by_its_own() -> None:
    producers = [
        producer("wb-1", "cell", "hall"),
        producer("wb-4", "cell", "hall"),  # not on the floor: no disc
        producer("wb-2", "dark", "hall"),
        producer("wb-3", "hall"),  # nothing planned: no disc, nothing in the hall's
    ]
    figures = {
        "wb-1": made(3600, 1800),
        "wb-4": made(3600, 3600),
        "wb-2": made(3600, 3600),
        "wb-3": Figures(),
    }
    positions = {"wb-1": (2.5, 5.0), "wb-2": (12.5, 5.0), "wb-3": (17.5, 5.0)}
    heatmap = oee_heatmap("A1", FLOOR, AT, AT, producers, figures, positions, PLACES)

    assert (heatmap.metric, heatmap.unit, heatmap.positions) == ("oee", "share", 0)
    assert at(heatmap, 0.5, 0.5) == 0.75  # the cell: 1.5 h run of 2
    assert at(heatmap, 2.5, 5.5) == 0.5  # wb-1, where it stands
    assert at(heatmap, 12.5, 0.5) == 1.0  # the dark cell: wb-2's
    assert at(heatmap, 7.5, 0.5) == 0.8333  # the hall: 2.5 h run of 3
    assert at(heatmap, 17.5, 5.5) == 0.8333  # wb-3 had nothing planned
    assert (heatmap.low, heatmap.high) == (0.5, 1.0)
    # A disc smaller than a cell still colours the cell it is in.
    coarse = oee_heatmap("A1", FLOOR, AT, AT, producers, figures, positions, PLACES, cell=5)
    assert at(coarse, 2.5, 5.5) == 0.5
    elsewhere = oee_heatmap("B1", FLOOR, AT, AT, producers, figures, {}, PLACES)
    assert set(elsewhere.values) == {None}


def test_the_figures_of_each_entity() -> None:
    rows = [
        TotalRow("wb-1", "oee.planned", AT, "workbench", 3600, 0, 3600),
        TotalRow("wb-1", "oee.run", AT, "workbench", 1800, 0, 3600),
        TotalRow("wb-1", "pieces", AT, "workbench", 30, 0, 3600),
        TotalRow("cart-1", "oee.run", AT, "cart", 60, 0, 3600),  # it does not produce
    ]
    found = figures_of(rows, [producer("wb-1", "hall"), producer("wb-2", "hall")])
    assert (found["wb-1"].planned, found["wb-1"].run, found["wb-1"].pieces) == (3600, 1800, 30)
    assert found["wb-2"] == Figures()
