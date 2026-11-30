"""People named in other entities' attributes: shown as the view shows people."""

from dataclasses import replace
from typing import Any

import pytest

from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity
from floormesh.core.state import EntityStore
from floormesh.live.privacy import pseudonym
from floormesh.live.protocol import LiveEntity
from floormesh.views.models import PersonsPrivacy
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.package import build_package
from floormesh.widgets.registry import WidgetRegistry
from tests.live.conftest import KEY, live_view
from tests.live.test_links import ICON
from tests.support import pos

BENCH = build_package(
    {
        "id": "bench",
        "match": {"kind": "workbench"},
        "attributes_schema": {"operator": "person", "helpers": "person", "order": "string"},
        "base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}},
    },
    {"icon.svg": ICON},
    label="bench",
)


def bench(**attributes: Any) -> Entity:
    return Entity.model_validate(
        {
            "id": "wb-1",
            "kind": "workbench",
            "source": "mes",
            "position": pos(1, 1),
            "attributes": {"order": "PO-7", **attributes},
        }
    )


def shown(persons: PersonsPrivacy, entity: Entity, **view: Any) -> LiveEntity | None:
    generic = WidgetRegistry.load().get("generic")
    assert generic is not None
    widgets = WidgetEngine(WidgetRegistry([generic, BENCH]), EntityStore(), EventBus())
    outcome = live_view(persons, **view).evaluate(entity, frozenset(), widgets)
    assert not isinstance(outcome, tuple)
    return outcome


def test_people_are_named_as_the_view_shows_people() -> None:
    entity = bench(operator="badge-17", helpers=["badge-3", "badge-4"])
    full = shown("full", entity)
    assert full is not None
    assert full.attributes["operator"] == "badge-17"
    anonymized = shown("anonymized", entity)
    assert anonymized is not None
    view_id = live_view().view_id
    # The pseudonym the person's own entity has in this view: the two are linked, unnamed.
    assert anonymized.attributes["operator"] == pseudonym(KEY, view_id, "badge-17")
    assert anonymized.attributes["helpers"] == [
        pseudonym(KEY, view_id, "badge-3"),
        pseudonym(KEY, view_id, "badge-4"),
    ]
    assert anonymized.attributes["order"] == "PO-7"
    for persons in ("hidden", "aggregated"):
        hidden = shown(persons, entity)
        assert hidden is not None
        assert hidden.attributes == {"order": "PO-7"}


def test_filters_cannot_single_out_people_through_attributes() -> None:
    entity = bench(operator="badge-17")
    where = {"filters": {"where": "attributes.operator == 'badge-17'"}}
    assert shown("full", entity, **where) is not None
    assert shown("anonymized", entity, **where) is None
    assert shown("hidden", entity, **where) is None


@pytest.mark.parametrize("value", [None, "", 17])
def test_odd_values(value: object) -> None:
    anonymized = shown("anonymized", bench(operator=value))
    assert anonymized is not None
    assert (anonymized.attributes["operator"] is None) == (value in (None, ""))


def test_the_history_does_not_keep_who_worked_where() -> None:
    assert BENCH.spec.recorded_attributes() == frozenset({"order"})
    assert BENCH.spec.attribute_problems({"operator": 17}) == ["operator should be a person"]


def test_who_is_assigned_is_shown_as_the_view_shows_people() -> None:
    """`assigned` (ADR-0041), on any entity: the registry's ids become names in `full`,
    pseudonyms of their own when `anonymized` (never a tracked person's), nothing else."""
    ada, bob = "0f6c5f0e-1111-4000-8000-000000000001", "0f6c5f0e-2222-4000-8000-000000000002"
    entity = bench(assigned=[bob, ada])
    names = {ada: "Ada Lovelace", bob: "Bob"}
    generic = WidgetRegistry.load().get("generic")
    assert generic is not None
    widgets = WidgetEngine(WidgetRegistry([generic, BENCH]), EntityStore(), EventBus())

    full = replace(live_view("full"), people_names=names.get).evaluate(entity, frozenset(), widgets)
    assert isinstance(full, LiveEntity)
    assert full.attributes["assigned"] == ["Ada Lovelace", "Bob"]
    anonymized = shown("anonymized", entity)
    assert anonymized is not None
    view_id = live_view().view_id
    assert anonymized.attributes["assigned"] == sorted(
        pseudonym(KEY, view_id, f"assigned:{person}") for person in (ada, bob)
    )
    assert pseudonym(KEY, view_id, ada) not in anonymized.attributes["assigned"]
    for persons in ("hidden", "aggregated"):
        hidden = shown(persons, entity)
        assert hidden is not None
        assert "assigned" not in hidden.attributes
