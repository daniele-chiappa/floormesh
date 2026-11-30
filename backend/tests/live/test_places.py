"""A view's places: what it shows in each, summed up the tree, as its privacy allows."""

from dataclasses import replace
from typing import Any

import pytest

from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity
from floormesh.core.places import PlaceTree
from floormesh.core.state import EntityStore
from floormesh.core.zones import Zone, ZoneEngine
from floormesh.live.places import ViewPlaces, view_places
from floormesh.views.models import PersonsPrivacy
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.registry import WidgetRegistry
from tests.live.conftest import EXAMPLES, live_view
from tests.support import pos


def square(id: str, x0: float, x1: float, **fields: Any) -> Zone:
    return Zone.model_validate(
        {
            "id": id,
            "floor": "A1",
            "type": "area",
            "shape": ((x0, 0), (x1, 0), (x1, 20), (x0, 20)),
            **fields,
        }
    )


ZONES = [
    square("hall", 0, 40, level="department", name="Hall"),
    square("wc-1", 0, 10, level="work_centre", parent="hall"),
    square("wc-2", 20, 30, level="work_centre", parent="hall"),
    square("porch", 50, 60, level="work_centre", parent="hall"),  # outside the hall
]


def entity(id: str, kind: str, x: float, **fields: Any) -> Entity:
    return Entity.model_validate(
        {"id": id, "kind": kind, "source": "sim", "position": pos(x, 5), **fields}
    )


ENTITIES = [
    entity("agv-1", "agv", 5),
    entity("agv-2", "agv", 25),
    entity("cart-1", "cart", 5),
    entity("fork-1", "forklift", 55),  # in the porch only, a place of the hall all the same
    entity("fork-2", "forklift", 35),  # in the hall, in no work centre
    *(entity(f"p-{i}", "person", 5) for i in range(3)),
    entity("p-9", "person", 25),
]


def places(persons: PersonsPrivacy = "anonymized", **view: Any) -> dict[str, Any]:
    engine = ZoneEngine(ZONES)
    for e in ENTITIES:
        engine.update(e.id, e.position)
    widgets = WidgetEngine(WidgetRegistry.load([EXAMPLES]), EntityStore(), EventBus())
    tree = PlaceTree(ZONES)
    lv = live_view(persons, **view)
    if lv.spec.filters.zones:
        lv = replace(lv, zone_filter=tree.with_descendants(lv.spec.filters.zones))
    result: ViewPlaces = view_places(lv, tree, ENTITIES, engine.membership, widgets)
    return {p.id: (p.depth, p.parent, p.entities, p.people) for p in result.places}


def test_what_the_view_shows_in_each_place_summed_up_the_tree() -> None:
    assert places() == {
        "hall": (0, None, {"agv": 2, "cart": 1, "forklift": 2}, 4),
        "porch": (1, "hall", {"forklift": 1}, 0),
        "wc-1": (1, "hall", {"agv": 1, "cart": 1}, 3),
        "wc-2": (1, "hall", {"agv": 1}, None),  # one person: fewer than min_count
    }


@pytest.mark.parametrize(
    ("persons", "hall", "wc_2"),
    [("hidden", None, None), ("aggregated", 4, None), ("full", 4, 1)],
)
def test_head_counts_as_the_view_may_tell_them(
    persons: PersonsPrivacy, hall: int | None, wc_2: int | None
) -> None:
    shown = places(persons)
    assert (shown["hall"][3], shown["wc-2"][3]) == (hall, wc_2)
    assert "person" not in shown["hall"][2]


def test_filters_decide_what_is_counted_and_zones_take_in_the_places_under_them() -> None:
    agvs = places(filters={"kinds": ["agv", "person"]})
    assert agvs["hall"][2] == {"agv": 2}
    # The porch is outside the hall: without the tree a `zones: [hall]` filter would miss it.
    hall = places(filters={"zones": ["hall"]})
    assert hall["porch"][2] == {"forklift": 1}
    only = places(filters={"zones": ["wc-2"]})
    assert only == {"wc-2": (0, None, {"agv": 1}, None)}


def test_places_add_up_rates_and_average_means() -> None:
    from floormesh.widgets.registry import WidgetRegistry as Registry
    from tests.widgets.test_metrics import BENCH

    generic = Registry.load().get("generic")
    assert generic is not None
    benches = [
        entity("wb-1", "workbench", 5, metrics={"rate": 100.0, "running": 0.8}),
        entity("wb-2", "workbench", 6, metrics={"rate": 50.0, "running": 0.6}),
        entity("wb-3", "workbench", 25, metrics={"rate": None, "running": 1.0}),
    ]
    engine = ZoneEngine(ZONES)
    for e in benches:
        engine.update(e.id, e.position)
    widgets = WidgetEngine(Registry([generic, BENCH]), EntityStore(), EventBus())
    result = view_places(live_view(), PlaceTree(ZONES), benches, engine.membership, widgets)
    got = {p.id: p.metrics for p in result.places}
    assert got["wc-1"] == {"rate": 150.0, "running": 0.7}
    assert got["wc-2"] == {"rate": None, "running": 1.0}
    assert got["hall"] == {"rate": 150.0, "running": 0.8}
    assert got["porch"] == {}


@pytest.mark.parametrize(
    ("persons", "hall", "wc_1", "wc_2"),
    [("anonymized", 4, 3, None), ("full", 4, 3, 1), ("hidden", None, None, None)],
)
def test_people_present_by_their_time_clocks(
    persons: PersonsPrivacy, hall: int | None, wc_1: int | None, wc_2: int | None
) -> None:
    widgets = WidgetEngine(WidgetRegistry.load([EXAMPLES]), EntityStore(), EventBus())
    present = {"hall": 4, "wc-1": 3, "wc-2": 1}  # wc-2: one, fewer than min_count
    result = view_places(
        live_view(persons), PlaceTree(ZONES), [], ZoneEngine(ZONES).membership, widgets,
        present=present,
    )  # fmt: skip
    got = {p.id: p.present for p in result.places}
    assert (got["hall"], got["wc-1"], got["wc-2"]) == (hall, wc_1, wc_2)
    assert got["porch"] is None  # no time clock there


def test_a_ratio_of_summed_metrics_is_the_ratio_of_their_sums() -> None:
    from floormesh.widgets.registry import WidgetRegistry as Registry
    from tests.widgets.test_metrics import BENCH

    generic = Registry.load().get("generic")
    assert generic is not None
    benches = [
        entity("wb-1", "workbench", 5, metrics={"rate": 100.0, "hour": 50.0, "vs_hour": 2.0}),
        entity("wb-2", "workbench", 6, metrics={"rate": 50.0, "hour": 100.0, "vs_hour": 0.5}),
    ]
    engine = ZoneEngine(ZONES)
    for e in benches:
        engine.update(e.id, e.position)
    widgets = WidgetEngine(Registry([generic, BENCH]), EntityStore(), EventBus())
    result = view_places(live_view(), PlaceTree(ZONES), benches, engine.membership, widgets)
    got = {p.id: p.metrics for p in result.places}
    # 150 pieces an hour now over 150 in the hour: 1, not the mean of 2 and 0.5.
    assert got["wc-1"]["vs_hour"] == 1.0


def test_places_count_their_meters_once_and_tell_their_indicators() -> None:
    from floormesh.energy.indicators import EnergyFile

    seen = [
        entity(
            "M-HALL",
            "meter",
            45,
            attributes={"measures": "hall", "energy": 9000},
            metrics={"power": 30.0, "shift": 120.0},
        ),
        entity(
            "M-WC1",
            "meter",
            46,
            attributes={"measures": "wc-1", "parent_meter": "M-HALL", "energy": 5000},
            metrics={"power": 20.0, "shift": 80.0},
        ),
        entity(
            "M-GAS",
            "meter",
            35,
            attributes={"carrier": "gas", "energy": 300},
            metrics={"power": 4.0},
        ),
        entity("wb-1", "workbench", 5, metrics={"made": 400.0}),
        entity("wb-2", "workbench", 6, metrics={"made": 600.0}),
    ]
    engine = ZoneEngine(ZONES)
    for e in seen:
        engine.update(e.id, e.position)
    widgets = WidgetEngine(WidgetRegistry.load([EXAMPLES]), EntityStore(), EventBus())
    energy = EnergyFile.model_validate(
        {
            "indicators": [
                {
                    "id": "kwh_per_piece",
                    "name": "Energy per piece",
                    "place": "hall",
                    "energy": {"carrier": "electricity"},
                    "per": {"kinds": ["workbench"], "metric": "made", "total": "pieces"},
                    "unit": "kWh/piece",
                }
            ]
        }
    )

    result = view_places(
        live_view(), PlaceTree(ZONES), seen, engine.membership, widgets, energy=energy
    )

    got = {p.id: p for p in result.places}
    hall = got["hall"]
    # The hall's main meter counts, its branch for work centre 1 is in it already; the gas
    # meter, with nothing to say what it measures, counts where it stands.
    assert [(e.carrier, e.unit, e.rate, e.meters) for e in hall.energy] == [
        ("electricity", "kWh", 30.0, 1),
        ("gas", "Sm3", 4.0, 1),
    ]
    assert [(e.carrier, e.rate) for e in got["wc-1"].energy] == [("electricity", 20.0)]
    assert got["wc-2"].energy == ()
    # Meters' metrics are not added up with the rest.
    assert "power" not in hall.metrics
    [indicator] = hall.indicators
    assert (indicator.id, indicator.value, indicator.energy, indicator.per, indicator.unit) == (
        "kwh_per_piece",
        0.12,
        120.0,
        1000.0,
        "kWh/piece",
    )
    assert got["wc-1"].indicators == ()
