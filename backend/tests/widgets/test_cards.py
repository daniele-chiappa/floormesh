"""Cards (ADR-0038): their values, worked out by the server from their sources."""

from collections.abc import Mapping
from typing import Any

import pytest
from pydantic import JsonValue

from floormesh.core.bus import EventBus
from floormesh.core.entity import EntityPatch
from floormesh.core.events import EntityRemoved, EntityUpdated
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.integrations.models import IntegrationResult
from floormesh.widgets.cards import CardEngine, card_problems
from tests.support import FakeClock

SOURCES = {
    "temperature": {"entity": "sensor-04", "path": "attributes.temperature"},
    "state": {"entity": "sensor-04", "path": "status"},
    "who": {"entity": "badge-1", "path": "attributes.name"},
    "gone": {"entity": "nobody", "path": "status"},
    "line": {"value": "Line 3"},
    "queue": {"integration": "wms", "args": {"line": "{attributes.line}"}, "result": "count"},
}


class Site:
    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.store = EntityStore()
        self.bus = EventBus()
        self.events = self.bus.subscribe(EntityUpdated, EntityRemoved, name="test")
        self.ingestor = Ingestor(store=self.store, bus=self.bus, clock=clock)
        self.calls: list[tuple[str, Mapping[str, JsonValue], str, str]] = []
        self.count = 7

        async def call(
            integration: str, values: Mapping[str, JsonValue], entity: str, by: str
        ) -> IntegrationResult:
            self.calls.append((integration, values, entity, by))
            return IntegrationResult(
                integration=integration, outcome="ok", status=200, values={"count": self.count}
            )

        self.engine = CardEngine(self.store, self.bus, self.ingestor, call, clock=clock)

    def put(self, entity_id: str, kind: str, source: str = "sim", **fields: Any) -> None:
        patch = {"id": entity_id, "source": source, "kind": kind, **fields}
        self.ingestor.ingest(EntityPatch.model_validate(patch))
        self.settle()

    def settle(self) -> None:
        """Hand the bus's events to the engine, as its loop would."""
        for event in self.events.drain():
            if isinstance(event, EntityUpdated | EntityRemoved):
                self.engine.changed(event)

    def values(self) -> dict[str, Any]:
        card = self.store.get("card-1")
        assert card is not None
        return dict(card.values)


async def test_a_card_shows_its_sources_values(clock: FakeClock) -> None:
    site = Site(clock)
    site.put("sensor-04", "sensor", status="ok", attributes={"temperature": 21.5})
    site.put("badge-1", "person", attributes={"name": "Ada"})
    site.put(
        "card-1", "card", "manual", attributes={"title": "Line 3", "line": 3, "sources": SOURCES}
    )

    assert site.values() == {
        "temperature": 21.5,
        "state": "ok",
        "who": None,  # never people
        "gone": None,
        "line": "Line 3",
        "queue": None,  # not asked yet
    }
    site.put("sensor-04", "sensor", attributes={"temperature": 23.0})
    assert site.values()["temperature"] == 23.0

    assert site.engine.ask_due() == [("card-1", "queue")]
    await site.engine.wait()
    site.settle()
    assert site.values()["queue"] == 7
    assert site.calls == [("wms", {"line": 3}, "card-1", "card:card-1")]

    site.count = 8
    clock.advance(30)
    assert site.engine.ask_due() == []  # every minute
    clock.advance(31)
    assert site.engine.ask_due() == [("card-1", "queue")]
    await site.engine.wait()
    assert site.values()["queue"] == 8


async def test_a_changed_card_asks_its_integrations_again_at_once(clock: FakeClock) -> None:
    site = Site(clock)
    site.put("card-1", "card", "manual", attributes={"sources": SOURCES})
    site.engine.ask_due()
    await site.engine.wait()
    site.settle()

    site.put("card-1", "card", "manual", attributes={"title": "Renamed"})
    assert site.engine.ask_due() == [("card-1", "queue")]
    await site.engine.wait()

    sources = {"line": {"value": "Line 4"}}
    site.put("card-1", "card", "manual", attributes={"sources": sources})
    assert site.values() == {"line": "Line 4"}
    assert site.engine.ask_due() == []  # its integration is no source of it any more

    site.ingestor.remove("card-1", source="manual")
    site.settle()
    site.put("sensor-04", "sensor", attributes={"temperature": 1})  # nothing to refresh


@pytest.mark.parametrize(
    ("attributes", "problem"),
    [
        ({"sources": {"q": {"integration": "wms", "result": "count", "every": "10s"}}}, "every"),
        ({"sources": {"q": {"path": "status"}}}, "sources.q"),
        ({"sources": {"Bad": {"value": 1}}}, "sources.Bad"),
        ({"title": "x" * 200}, "title"),
        ({"buttons": [{"entity": "agv-01", "action": "stop"}] * 9}, "buttons"),
        ({"buttons": [{"entity": "agv-01"}]}, "buttons.0.action"),
    ],
)
def test_card_content_is_checked(attributes: dict[str, Any], problem: str) -> None:
    problems = card_problems(attributes)
    assert problems
    assert problem in "; ".join(problems)
    assert card_problems({"title": "Line 3", "sources": {"line": {"value": 3}}}) == []
