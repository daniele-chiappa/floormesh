"""Search in a view (ADR-0040): its locations, the entities it shows, the articles its
locations hold, each as the view allows."""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import JsonValue

from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity
from floormesh.core.locations import Location, LocationIndex, LocationState
from floormesh.core.state import EntityStore
from floormesh.core.zones import ZoneEngine
from floormesh.integrations.models import IntegrationResult
from floormesh.live.privacy import pseudonym
from floormesh.live.search import (
    Found,
    ask_for_articles,
    find_articles,
    find_entities,
    find_locations,
    results,
)
from floormesh.live.view import LiveView
from floormesh.views.models import ArticleSearch, PersonsPrivacy
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.registry import WidgetRegistry
from tests.live.conftest import EXAMPLES, KEY, live_view
from tests.support import pos

T0 = datetime(2026, 10, 3, 12, tzinfo=UTC)
SQUARE = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0))


def location(code: str, floor: str = "A1", map_slug: str = "plant", **fields: Any) -> Location:
    return Location.model_validate(
        {
            "code": code,
            "map": map_slug,
            "floor": floor,
            "source": "rack-a",
            "footprint": SQUARE,
            "base": 0,
            "height": 1,
            **fields,
        }
    )


INDEX = LocationIndex()
INDEX.replace(
    [
        location("A-01-1", bay=1, level=1, slot=1, side=1),
        location("A-01-2", bay=1, level=2, slot=1, side=2),
        location("a-02-1", bay=2, level=1, slot=1, side=1),
        location("B-01-1", floor="B1"),  # a floor the view does not show
        location("DOCK 1"),
        location("A-01-1", map_slug="yard"),  # another map's
    ]
)


def state(code: str, *items: dict[str, Any]) -> LocationState:
    return LocationState.model_validate(
        {"code": code, "items": items, "updated_at": T0, "source": "wms"}
    )


STATES = {
    "plant": [
        state("A-01-1", {"article": "SKU-7", "description": "Bolts M8", "qty": 12, "unit": "pc"}),
        state("A-01-2", {"article": "SKU-70", "qty": 3, "lot": "L42"}, {"article": "NUT-1"}),
        state("B-01-1", {"article": "SKU-7", "qty": 1}),
        state("DOCK 1", {"article": "PAL-9", "description": "Empty pallets"}),
    ]
}


def view(**fields: Any) -> LiveView:
    return live_view(**fields)


def test_location_codes_by_prefix_on_the_view_s_floors() -> None:
    found = find_locations(view(), INDEX, "a-01", 20)
    assert [(h.code, h.map, h.floor, h.detail) for h in found.hits] == [
        ("A-01-1", "plant", "A1", "rack-a · bay 1, level 1, slot 1"),
        ("A-01-2", "plant", "A1", "rack-a · bay 1, level 2, slot 1, side B"),
    ]
    assert [h.code for h in find_locations(view(), INDEX, "B", 20).hits] == []
    assert find_locations(view(), INDEX, "dock", 20).hits[0].detail == "rack-a"

    few = find_locations(view(), INDEX, "a", 2)
    assert (len(few.hits), few.more) == (2, True)


def entity(id: str, kind: str, **fields: Any) -> Entity:
    return Entity.model_validate(
        {"id": id, "kind": kind, "source": "sim", "position": pos(5, 5), **fields}
    )


ENTITIES = [
    entity("agv-1", "agv", status="moving"),
    entity("agv-10", "agv"),
    entity("x-agv", "forklift", attributes={"name": "Old AGV"}),
    entity("person-1", "person", attributes={"name": "Ada"}),
    entity("far-1", "agv", position=pos(5, 5, floor="B1")),
]


def entities(query: str, persons: PersonsPrivacy = "anonymized", **fields: Any) -> Found:
    zones = ZoneEngine([])
    widgets = WidgetEngine(WidgetRegistry.load([EXAMPLES]), EntityStore(), EventBus())
    lv = view(persons=persons, **fields)
    return find_entities(lv, ENTITIES, zones.membership, widgets, query, 20)


def test_entities_the_view_shows_by_id_or_name() -> None:
    found = entities("AGV")
    assert [(h.label, h.detail) for h in found.hits] == [
        ("agv-1", "agv · moving"),  # those starting with it first
        ("agv-10", "agv"),
        ("x-agv", "Old AGV · forklift"),
    ]
    assert [h.label for h in entities("agv-1").hits] == ["agv-1", "agv-10"]  # the same id first
    assert entities("far").hits == []  # on a floor the view does not show
    assert [h.label for h in entities("agv", filters={"kinds": ["forklift"]}).hits] == ["x-agv"]


def test_people_are_found_only_as_the_view_shows_them() -> None:
    alias = pseudonym(KEY, view().view_id, "person-1")
    assert entities("Ada").hits == []  # their name is not shown: nor found
    assert [h.entity for h in entities(alias[:6]).hits] == [alias]
    assert [h.detail for h in entities("Ada", persons="full").hits] == ["Ada · person"]
    assert entities("person", persons="hidden").hits == []
    assert entities(alias, persons="aggregated").hits == []


def test_articles_from_the_locations_state() -> None:
    def states(map_slug: str) -> list[LocationState]:
        return STATES.get(map_slug, [])

    found = find_articles(view(), INDEX, states, "sku-7", 20)
    assert [(h.label, h.code, h.detail) for h in found.hits] == [
        ("SKU-7", "A-01-1", "Bolts M8 · 12 pc"),  # not B-01-1: another floor
        ("SKU-70", "A-01-2", "3 · lot L42"),
    ]
    assert [h.code for h in find_articles(view(), INDEX, states, "pallet", 20).hits] == ["DOCK 1"]
    assert find_articles(view(), INDEX, states, "pa", 20).hits[0].label == "PAL-9"
    assert find_articles(view(), INDEX, states, "bo", 20).hits == []  # descriptions from 3


class Wms:
    """An integration that answers with what it is given."""

    def __init__(self, answer: JsonValue, outcome: str = "ok") -> None:
        self.answer, self.outcome = answer, outcome
        self.calls: list[tuple[str, Mapping[str, JsonValue], str | None, str]] = []

    async def __call__(
        self, name: str, values: Mapping[str, JsonValue], entity: str | None, by: str
    ) -> IntegrationResult:
        self.calls.append((name, values, entity, by))
        return IntegrationResult.model_validate(
            {
                "integration": name,
                "outcome": self.outcome,
                "values": {"codes": self.answer},
                "error": "boom" if self.outcome != "ok" else None,
            }
        )


ASKED = ArticleSearch(integration="wms-find", param="sku")


async def test_articles_an_integration_says_where_they_are() -> None:
    wms = Wms(
        [
            "A-01-2",
            {"code": "A-01-1", "article": "SKU-7", "qty": 4, "unit": "box", "map": "yard"},
            {"code": "B-01-1"},  # another floor
            {"code": "Z-9"},  # no such location
            {"article": "no code"},
            7,
        ]
    )
    found = await ask_for_articles(view(), INDEX, "wms-find", ASKED, wms, "SKU-7", 20)
    assert wms.calls == [("wms-find", {"sku": "SKU-7"}, None, "search:test-view")]
    assert [(h.label, h.code, h.map, h.detail) for h in found.hits] == [
        ("SKU-7", "A-01-2", "plant", None),
        ("SKU-7", "A-01-1", "plant", "4 box"),  # `yard` is no map of the view
    ]
    assert found.problem is None


@pytest.mark.parametrize(
    ("wms", "problem"),
    [
        (Wms([], outcome="timed_out"), "the integration wms-find timed out: boom"),
        (Wms({"code": "A-01-1"}), "the integration wms-find gave no list as codes"),
        (None, "integrations need a database"),
    ],
)
async def test_what_goes_wrong_asking_an_integration_is_said(wms: Wms | None, problem: str) -> None:
    found = await ask_for_articles(view(), INDEX, "wms-find", ASKED, wms, "SKU-7", 20)
    assert found.hits == []
    assert found.problem is not None
    assert problem in found.problem


def test_results_go_by_provider() -> None:
    one = find_locations(view(), INDEX, "a", 1)
    answer = results(
        "a", {"entities": entities("agv-1"), "locations": one, "articles": Found(problem="x")}
    )
    assert [h.provider for h in answer.hits] == ["locations", "entities", "entities"]
    assert (answer.more, answer.problems) == (("locations",), ("x",))
