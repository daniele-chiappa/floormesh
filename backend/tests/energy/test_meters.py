"""Meters (ADR-0048): what a widget makes of an entity, and the tree of branches."""

from typing import Any

import pytest
from pydantic import ValidationError

from floormesh.core.entity import Entity
from floormesh.energy.meters import Meter, MeterTree, meter_of, meter_tree
from floormesh.widgets.models import WidgetSpec
from floormesh.widgets.registry import WidgetRegistry
from tests.widgets.test_packages import EXAMPLES

BASE = {"base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}}}
METER = WidgetSpec.model_validate(
    {
        **BASE,
        "id": "m",
        "totals": [{"id": "energy", "of": "attributes.energy", "unit": "kWh"}],
        "meter": {"carrier": "electricity", "total": "energy"},
    }
)


def entity(id: str, **attributes: Any) -> Entity:
    return Entity.model_validate(
        {"id": id, "source": "t", "kind": "meter", "attributes": attributes}
    )


def test_a_widget_makes_its_entities_meters() -> None:
    meter = meter_of(entity("M-1", measures="press-1", parent_meter="M-0", energy=3), METER)
    assert meter == Meter("M-1", "electricity", "energy", "kWh", measures="press-1", parent="M-0")
    assert meter_of(entity("M-2", measures=4), METER) == Meter(
        "M-2", "electricity", "energy", "kWh"
    )
    assert METER.meter is not None
    rated = METER.model_copy(update={"meter": METER.meter.model_copy(update={"rate": "power"})})
    assert meter_of(entity("M-3"), rated) == Meter("M-3", "electricity", "energy", "kWh", "power")
    plain = WidgetSpec.model_validate({**BASE, "id": "s"})
    assert meter_of(entity("S-1"), plain) is None


def test_a_meter_reads_one_of_its_totals_with_a_unit() -> None:
    totals = [{"id": "energy", "of": "attributes.energy"}]
    with pytest.raises(ValidationError, match="a meter reads one of the widget's totals"):
        WidgetSpec.model_validate(
            {**BASE, "id": "m", "totals": totals, "meter": {"carrier": "gas", "total": "gas"}}
        )
    with pytest.raises(ValidationError, match="needs a unit"):
        WidgetSpec.model_validate(
            {**BASE, "id": "m", "totals": totals, "meter": {"carrier": "gas", "total": "energy"}}
        )
    with pytest.raises(ValidationError):
        WidgetSpec.model_validate(
            {**BASE, "id": "m", "totals": totals, "meter": {"carrier": "steam", "total": "energy"}}
        )


def test_branches_of_the_same_carrier_without_loops() -> None:
    tree = MeterTree(
        [
            Meter("main", "electricity", "energy", "kWh"),
            Meter("line-1", "electricity", "energy", "kWh", parent="main"),
            Meter("line-2", "electricity", "energy", "kWh", parent="main"),
            Meter("press", "electricity", "energy", "kWh", parent="line-1"),
            Meter("gas", "gas", "energy", "Sm3", parent="main"),
            Meter("lost", "electricity", "energy", "kWh", parent="nowhere"),
            Meter("a", "electricity", "energy", "kWh", parent="b"),
            Meter("b", "electricity", "energy", "kWh", parent="a"),
        ]
    )

    assert [m.id for m in tree.children("main")] == ["line-1", "line-2"]
    assert tree.parent("press") == tree.meters["line-1"]
    assert tree.problems == {
        "gas": "'main' measures electricity",
        "lost": "'nowhere' is not a meter",
        "a": "its branches make a loop",
        "b": "its branches make a loop",
    }
    assert [m.id for m in tree.roots()] == ["a", "b", "gas", "lost", "main"]


def test_the_unmetered_share_is_a_meter_less_its_branches() -> None:
    tree = MeterTree(
        [
            Meter("main", "electricity", "energy", "kWh"),
            Meter("line-1", "electricity", "energy", "kWh", parent="main"),
            Meter("line-2", "electricity", "energy", "kWh", parent="main"),
            Meter("press", "electricity", "energy", "kWh", parent="line-1"),
        ]
    )
    values = {"main": 100.0, "line-1": 60.0, "line-2": 30.0, "press": 70.0}

    assert tree.unmetered("main", values) == 10  # the press is inside line 1
    assert tree.unmetered("line-1", values) == -10  # meters that disagree say so
    assert tree.unmetered("press", values) is None  # no branches
    assert tree.unmetered("main", {**values, "line-2": None}) is None


def test_the_example_meters() -> None:
    registry = WidgetRegistry.load([EXAMPLES])
    entities = [
        entity("E-1", energy=1),
        entity("E-2", carrier="electricity", parent_meter="E-1"),
        entity("G-1", carrier="gas"),
        entity("W-1", carrier="water"),
        entity("A-1", carrier="compressed_air", measures="compressor-1"),
    ]

    tree = meter_tree(entities, lambda e: registry.match(e).spec)

    assert {m.id: (m.carrier, m.unit) for m in tree.meters.values()} == {
        "E-1": ("electricity", "kWh"),
        "E-2": ("electricity", "kWh"),
        "G-1": ("gas", "Sm3"),
        "W-1": ("water", "m3"),
        "A-1": ("compressed_air", "Nm3"),
    }
    assert [m.id for m in tree.children("E-1")] == ["E-2"]
