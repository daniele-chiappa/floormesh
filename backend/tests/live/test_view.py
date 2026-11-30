import uuid
from typing import Any

import pytest

from floormesh.core.entity import Entity
from floormesh.live.privacy import (
    anonymize,
    count_people,
    effective_privacy,
    pseudonym,
    pseudonym_key,
)
from floormesh.live.protocol import PersonCount
from floormesh.views.models import PersonsPrivacy
from tests.live.conftest import KEY, World, live_view
from tests.support import pos


def entity(entity_id: str = "agv-01", kind: str = "agv", **fields: Any) -> Entity:
    values: dict[str, Any] = {
        "id": entity_id,
        "kind": kind,
        "source": "sim",
        "position": pos(1, 1),
        "status": "moving",
        **fields,
    }
    return Entity.model_validate(values)


def person(**fields: Any) -> Entity:
    return entity(
        "badge-4711",
        "person",
        attributes={"name": "Ada Lovelace", "badge": "4711", "role": "maintenance"},
        tags=("contractor",),
        **fields,
    )


# --- privacy -------------------------------------------------------------------------------


def test_pseudonyms_are_stable_within_a_view_and_differ_across_views() -> None:
    view_a, view_b = uuid.UUID(int=1), uuid.UUID(int=2)

    first = pseudonym(KEY, view_a, "badge-4711")

    assert first == pseudonym(KEY, view_a, "badge-4711")
    assert first != pseudonym(KEY, view_b, "badge-4711")
    assert first != pseudonym(KEY, view_a, "badge-4712")
    assert first != pseudonym(pseudonym_key(b"another secret"), view_a, "badge-4711")
    assert "4711" not in first
    assert first.startswith("person-")


def test_anonymizing_strips_what_identifies_a_person() -> None:
    anonymous = anonymize(person(), KEY, uuid.UUID(int=1))

    assert anonymous.id != "badge-4711"
    assert (anonymous.attributes, anonymous.tags) == ({}, ())
    assert (anonymous.kind, anonymous.position, anonymous.status) == (
        "person",
        person().position,
        "moving",
    )


def test_people_are_counted_per_floor_and_zone() -> None:
    counts = count_people(
        [
            ("A1", frozenset({"press-area"})),
            ("A1", frozenset({"press-area", "picking-area"})),
            ("A1", frozenset()),
            ("B1", frozenset()),
        ]
    )

    assert counts == (
        PersonCount(floor="A1", zone=None, count=3),
        PersonCount(floor="A1", zone="picking-area", count=1),
        PersonCount(floor="A1", zone="press-area", count=2),
        PersonCount(floor="B1", zone=None, count=1),
    )
    assert count_people([]) == ()


@pytest.mark.parametrize(
    ("requested", "allowed", "expected"),
    [
        ("full", True, "full"),
        ("full", False, "anonymized"),
        ("anonymized", True, "anonymized"),
        ("aggregated", True, "aggregated"),
        ("hidden", True, "hidden"),
    ],
)
def test_full_needs_the_right_to_see_people(
    requested: PersonsPrivacy, allowed: bool, expected: PersonsPrivacy
) -> None:
    assert effective_privacy(requested, may_see_people=allowed) == expected


# --- subjects and filters -------------------------------------------------------------------


def test_only_entities_placed_on_the_views_floors_are_subjects() -> None:
    view = live_view(floors=frozenset({"A1"}))

    assert view.subject(entity()) is not None
    assert view.subject(entity(position=None)) is None
    assert view.subject(entity(position=pos(1, 1, floor="B1"))) is None
    assert live_view(floors=frozenset()).subject(entity()) is None


@pytest.mark.parametrize(
    ("persons", "expected_id"),
    [
        ("hidden", None),
        ("full", "badge-4711"),
        ("anonymized", "pseudonym"),
        ("aggregated", "pseudonym"),
    ],
)
def test_how_people_become_subjects(persons: PersonsPrivacy, expected_id: str | None) -> None:
    view = live_view(persons)

    subject = view.subject(person())

    if expected_id is None:
        assert subject is None
    elif expected_id == "pseudonym":
        assert subject is not None
        assert subject.id == pseudonym(KEY, view.view_id, "badge-4711")
        assert subject.attributes == {}
    else:
        assert subject is not None
        assert subject == person()


def test_privacy_never_touches_other_entities() -> None:
    agv = entity(attributes={"battery": 50}, tags=("line-3",))

    assert live_view("anonymized").subject(agv) == agv


def test_filters() -> None:
    agv = entity(tags=("line-3",), attributes={"battery": 15})
    view = live_view(
        filters={
            "kinds": ["agv"],
            "tags_any": ["line-3", "line-4"],
            "where": "attributes.battery < 20",
            "zones": ["press-area"],
        }
    )

    assert view.admits(agv, frozenset({"press-area"}))
    assert not view.admits(agv, frozenset({"picking-area"}))
    assert not view.admits(agv.model_copy(update={"kind": "forklift"}), frozenset({"press-area"}))
    assert not view.admits(agv.model_copy(update={"tags": ("line-1",)}), frozenset({"press-area"}))
    assert not view.admits(
        agv.model_copy(update={"attributes": {"battery": 80}}), frozenset({"press-area"})
    )
    assert live_view().admits(agv, frozenset())  # no filters: everything on the floors


def test_filters_cannot_single_out_an_anonymized_person() -> None:
    by_name = live_view(filters={"where": "attributes.name == 'Ada Lovelace'"})
    by_id = live_view(filters={"where": "id == 'badge-4711'"})
    by_tag = live_view(filters={"tags_any": ["contractor"]})

    for view in (by_name, by_id, by_tag):
        subject = view.subject(person())
        assert subject is not None
        assert not view.admits(subject, frozenset())
    full = live_view("full", filters={"where": "attributes.name == 'Ada Lovelace'"})
    assert full.admits(person(), frozenset())


# --- presentation ---------------------------------------------------------------------------


async def test_payloads_carry_no_connector_id_and_the_resolved_look(world: World) -> None:
    view = live_view()
    agv = entity(attributes={"battery": 10, "load": False, "lift_height": 0.0})

    payload = view.present(agv, agv.id, world.widgets)

    assert "source" not in payload.model_dump()
    assert payload.widget.widget == "agv-generic"
    assert payload.widget.states == ("low-battery",)


async def test_widget_states_are_resolved_on_the_anonymized_person(world: World) -> None:
    anonymized, full = live_view("anonymized"), live_view("full")
    subject = anonymized.subject(person())
    assert subject is not None

    hidden_role = anonymized.present(subject, "badge-4711", world.widgets)
    shown_role = full.present(person(), "badge-4711", world.widgets)

    assert hidden_role.widget.states == ()  # the role would otherwise leak through the state
    assert shown_role.widget.states == ("maintenance",)


async def test_view_widget_overrides_apply_to_their_widget_only(world: World) -> None:
    view = live_view(widget_overrides={"agv-generic": {"base": {"view2d": {"trail": "60s"}}}})
    sensor = entity("temp-01", "sensor", attributes={"temperature": 21.5})

    agv_look = view.present(entity(), "agv-01", world.widgets).widget
    sensor_look = view.present(sensor, "temp-01", world.widgets).widget

    assert agv_look.view2d.trail == 60
    assert sensor_look.view2d.trail != 60
