"""Energy indicators (ADR-0048): the site's file, what a place uses and its indicators now."""

import pytest
from pydantic import ValidationError

from floormesh.energy.indicators import (
    EnergyFile,
    IndicatorSpec,
    PlacedMeter,
    counting,
    indicator_value,
    place_energy,
)
from floormesh.energy.meters import Meter, MeterTree

MAIN = Meter("main", "electricity", "energy", "kWh", "power")
LINE = Meter("line", "electricity", "energy", "kWh", "power", parent="main")
OTHER = Meter("other", "electricity", "energy", "kWh", "power")
AIR = Meter("air", "compressed_air", "energy", "Nm3", "power")
TREE = MeterTree([MAIN, LINE, OTHER, AIR])
METERS = [
    PlacedMeter(MAIN, {"power": 50.0, "shift": 200.0}, frozenset({"hall"})),
    PlacedMeter(LINE, {"power": 30.0, "shift": 120.0}, frozenset({"hall", "line-1"})),
    PlacedMeter(OTHER, {"power": None, "shift": 10.0}, frozenset({"hall"})),
    PlacedMeter(AIR, {"power": 12.0}, frozenset({"hall"})),
]


def spec(**fields: object) -> IndicatorSpec:
    return IndicatorSpec.model_validate(
        {
            "id": "kwh_per_piece",
            "place": "hall",
            "energy": {"carrier": "electricity"},
            "per": {"kinds": ["workbench"], "metric": "made", "total": "pieces"},
            **fields,
        }
    )


def test_a_place_counts_a_branch_once() -> None:
    assert [m.meter.id for m in counting(METERS, TREE, "hall")] == ["main", "other", "air"]
    assert [m.meter.id for m in counting(METERS, TREE, "line-1")] == ["line"]
    assert [(e.carrier, e.unit, e.rate, e.meters) for e in place_energy(METERS, TREE, "hall")] == [
        ("compressed_air", "Nm3", 12.0, 1),
        ("electricity", "kWh", 50.0, 2),  # `other` says no power yet
    ]


def test_an_indicator_is_a_ratio_of_sums() -> None:
    made: list[dict[str, float | None]] = [{"made": 400.0}, {"made": 600.0}, {"made": None}]

    value = indicator_value(spec(), METERS, TREE, made)

    assert (value.value, value.energy, value.per) == (0.21, 210.0, 1000.0)
    named = spec(energy={"meters": ["line"]})
    assert indicator_value(named, METERS, TREE, made).energy == 120.0
    assert indicator_value(spec(), METERS, TREE, [{"made": 0.0}]).value is None
    assert indicator_value(spec(), [], TREE, made).value is None


def test_energy_per_good_piece_leaves_the_scrap_out() -> None:
    made: list[dict[str, float | None]] = [
        {"made": 400.0, "scrapped": 20.0},
        {"made": 600.0, "scrapped": None},  # none said: none taken off
    ]
    less = {"less": {"metric": "scrapped", "total": "scrap"}}
    good = spec(per={"kinds": ["workbench"], "metric": "made", "total": "pieces", **less})

    value = indicator_value(good, METERS, TREE, made)

    assert (value.per, value.value) == (980.0, round(210 / 980, 4))


def test_the_energy_file_is_checked() -> None:
    with pytest.raises(ValidationError, match="a `carrier` or `meters`, one of them"):
        spec(energy={"carrier": "gas", "meters": ["m"]})
    with pytest.raises(ValidationError, match="a `carrier` or `meters`, one of them"):
        spec(energy={})
    with pytest.raises(ValidationError):
        spec(per={"kinds": [], "metric": "made", "total": "pieces"})
    with pytest.raises(ValidationError, match="indicator ids must be unique"):
        EnergyFile.model_validate({"indicators": [spec().model_dump()] * 2})


def test_factors_one_a_carrier_with_their_source() -> None:
    factor = {"carrier": "electricity", "toe": 0.000187, "source": "AEEG EEN 3/08"}
    assert EnergyFile.model_validate({"factors": [factor]}).factors[0].toe == 0.000187
    with pytest.raises(ValidationError, match="one factor a carrier"):
        EnergyFile.model_validate({"factors": [factor, factor]})
    with pytest.raises(ValidationError):
        EnergyFile.model_validate({"factors": [{"carrier": "gas", "co2e": 2.0}]})  # no source
    with pytest.raises(ValidationError):
        EnergyFile.model_validate({"factors": [{**factor, "co2e": -1}]})
