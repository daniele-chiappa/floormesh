from typing import Any

import pytest

from floormesh.core.bus import EventBus, Subscription
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.events import (
    BaseEvent,
    EntityRemoved,
    EntityUpdated,
    ZoneEntered,
    ZoneExited,
)
from floormesh.core.expressions import Expression
from floormesh.core.history import HistoryPolicy, HistoryRecorder, InMemoryHistorySink
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.core.zones import Zone, ZoneEngine
from tests.support import FakeClock, at, pos

DANGER = Zone(
    id="press",
    floor="A1",
    type="danger",
    name="Press",
    shape=((10, 0), (20, 0), (20, 10), (10, 10)),
)


class Harness:
    def __init__(self, clock: FakeClock) -> None:
        self.bus = EventBus()
        self.events: Subscription = self.bus.subscribe()
        self.store = EntityStore()
        self.sink = InMemoryHistorySink()
        self.history = HistoryRecorder(self.sink, HistoryPolicy(min_interval=at(0) - at(0)))
        self.ingestor = Ingestor(
            store=self.store,
            bus=self.bus,
            zones=ZoneEngine([DANGER]),
            history=self.history,
            clock=clock,
        )

    def patch(self, **fields: Any) -> EntityPatch:
        return EntityPatch.model_validate({"id": "agv-1", "source": "sim", **fields})

    def drain(self) -> list[BaseEvent]:
        return self.events.drain()


@pytest.fixture
def h(clock: FakeClock) -> Harness:
    return Harness(clock)


def types(events: list[BaseEvent]) -> list[str]:
    return [event.type for event in events]


class TestCreateAndUpdate:
    def test_first_patch_creates_the_entity(self, h: Harness, clock: FakeClock) -> None:
        result = h.ingestor.ingest(h.patch(kind="agv", status="idle", position=pos(1, 1)))

        assert result.outcome == "created"
        assert h.store.get("agv-1") == result.entity
        [event] = h.drain()
        assert isinstance(event, EntityUpdated)
        assert event.previous is None
        assert event.ts == clock.now
        assert event.changed == (
            "alarm", "attributes", "id", "kind", "metrics", "parent", "position", "presence",
            "source", "status", "tags", "values",
        )  # fmt: skip

    def test_updates_report_the_changed_fields(self, h: Harness, clock: FakeClock) -> None:
        h.ingestor.ingest(h.patch(kind="agv", status="idle", attributes={"battery": 80}))
        h.drain()
        clock.advance(1)

        result = h.ingestor.ingest(h.patch(status="error", attributes={"battery": 15}))

        assert result.outcome == "updated"
        [event] = h.drain()
        assert isinstance(event, EntityUpdated)
        assert event.changed == ("attributes", "status")
        assert event.previous is not None
        assert event.previous.status == "idle"
        assert event.entity.attributes == {"battery": 15}

    def test_patches_without_effect_publish_nothing(self, h: Harness) -> None:
        h.ingestor.ingest(h.patch(kind="agv", status="idle"))
        h.drain()

        result = h.ingestor.ingest(h.patch(status="idle"))

        assert result.outcome == "unchanged"
        assert h.drain() == []

    def test_creation_without_kind_is_rejected(self, h: Harness) -> None:
        result = h.ingestor.ingest(h.patch(status="idle"))

        assert result.outcome == "rejected"
        assert result.reason is not None
        assert "kind is missing" in result.reason
        assert len(h.store) == 0
        assert h.drain() == []


class TestOwnership:
    def test_another_source_cannot_update_an_entity(self, h: Harness) -> None:
        h.ingestor.ingest(h.patch(kind="agv", status="idle"))
        h.drain()

        result = h.ingestor.ingest(
            EntityPatch(id="agv-1", source="mqtt", kind="agv", status="error")
        )

        assert result.outcome == "rejected"
        assert result.reason == "entity 'agv-1' is owned by source 'sim'"
        assert result.entity is not None
        assert result.entity.status == "idle"
        assert h.drain() == []

    def test_another_source_cannot_remove_an_entity(self, h: Harness) -> None:
        h.ingestor.ingest(h.patch(kind="agv"))

        result = h.ingestor.remove("agv-1", source="mqtt")

        assert result.outcome == "rejected"
        assert "agv-1" in h.store


class TestPositions:
    def test_ts_received_is_stamped_at_ingestion(self, h: Harness, clock: FakeClock) -> None:
        clock.advance(0.25)

        result = h.ingestor.ingest(h.patch(kind="agv", position=pos(1, 1, t=0)))

        assert result.entity is not None
        assert result.entity.position is not None
        assert result.entity.position.ts_source == at(0)
        assert result.entity.position.ts_received == at(0.25)

    def test_out_of_order_positions_are_ignored(self, h: Harness) -> None:
        h.ingestor.ingest(h.patch(kind="agv", position=pos(5, 5, t=10)))
        h.drain()

        result = h.ingestor.ingest(h.patch(position=pos(1, 1, t=9), status="moving"))

        assert result.outcome == "updated"
        assert result.reason == "stale position ignored"
        assert result.entity is not None
        assert result.entity.position is not None
        assert (result.entity.position.x, result.entity.status) == (5, "moving")
        [event] = h.drain()
        assert isinstance(event, EntityUpdated)
        assert event.changed == ("status",)

    def test_duplicate_deliveries_are_ignored(self, h: Harness, clock: FakeClock) -> None:
        h.ingestor.ingest(h.patch(kind="agv", position=pos(5, 5, t=10)))
        h.drain()
        clock.advance(1)

        result = h.ingestor.ingest(h.patch(position=pos(5, 5, t=10)))

        assert result.outcome == "unchanged"
        assert result.reason == "duplicate position ignored"
        assert h.drain() == []

    def test_clearing_the_position_is_an_update(self, h: Harness) -> None:
        h.ingestor.ingest(h.patch(kind="agv", position=pos(5, 5)))

        result = h.ingestor.ingest(h.patch(position=None))

        assert result.outcome == "updated"
        assert result.entity is not None
        assert result.entity.position is None


class TestZones:
    def test_entering_a_danger_zone_publishes_zone_entered_after_the_update(
        self, h: Harness
    ) -> None:
        h.ingestor.ingest(h.patch(kind="agv", position=pos(5, 5, t=0)))
        h.drain()

        h.ingestor.ingest(h.patch(position=pos(12, 5, t=1)))

        updated, entered = h.drain()
        assert isinstance(updated, EntityUpdated)
        assert isinstance(entered, ZoneEntered)
        assert entered.entity_id == "agv-1"
        assert entered.ts == at(1)
        assert entered.zone.model_dump() == {"id": "press", "type": "danger", "name": "Press"}
        # The widget condition from the spec matches the event as published.
        assert Expression("event.zone.type == 'danger'").matches(
            {"event": entered.model_dump(mode="json")}
        )

    def test_leaving_the_zone_publishes_zone_exited(self, h: Harness) -> None:
        h.ingestor.ingest(h.patch(kind="agv", position=pos(12, 5, t=0)))
        h.drain()

        h.ingestor.ingest(h.patch(position=pos(30, 5, t=1)))

        assert types(h.drain()) == ["entity.updated", "zone.exited"]

    def test_moving_within_the_zone_publishes_only_the_update(self, h: Harness) -> None:
        h.ingestor.ingest(h.patch(kind="agv", position=pos(12, 5, t=0)))
        h.drain()

        h.ingestor.ingest(h.patch(position=pos(13, 5, t=1)))

        assert types(h.drain()) == ["entity.updated"]

    def test_removal_leaves_zones_then_removes(self, h: Harness, clock: FakeClock) -> None:
        h.ingestor.ingest(h.patch(kind="agv", position=pos(12, 5, t=0)))
        h.drain()
        clock.advance(5)

        result = h.ingestor.remove("agv-1", source="sim")

        assert result.outcome == "removed"
        exited, removed = h.drain()
        assert isinstance(exited, ZoneExited)
        assert exited.ts == clock.now
        assert isinstance(removed, EntityRemoved)
        assert removed.entity.id == "agv-1"
        assert "agv-1" not in h.store
        assert h.ingestor.zones.membership("agv-1") == set()

    def test_removing_an_unknown_entity_has_no_effect(self, h: Harness) -> None:
        result = h.ingestor.remove("ghost", source="sim")

        assert result.outcome == "unchanged"
        assert h.drain() == []


class TestHistory:
    async def test_position_changes_are_offered_to_history(self, h: Harness) -> None:
        h.ingestor.ingest(h.patch(kind="agv", position=pos(0, 0, t=0)))
        h.ingestor.ingest(h.patch(status="idle"))  # no position change: not offered
        h.ingestor.ingest(h.patch(position=pos(3, 0, t=2)))

        await h.history.flush()

        assert [s.position.x for s in h.sink.samples] == [0, 3]

    def test_removal_resets_sampling(self, h: Harness) -> None:
        h.ingestor.ingest(h.patch(kind="agv", position=pos(0, 0, t=0)))
        h.ingestor.remove("agv-1", source="sim")

        h.ingestor.ingest(h.patch(kind="agv", position=pos(0, 0, t=0.1)))

        assert h.history.pending == 2


def test_ingestor_defaults_to_no_zones_and_no_history(clock: FakeClock) -> None:
    ingestor = Ingestor(store=EntityStore(), bus=EventBus(), clock=clock)

    result = ingestor.ingest(EntityPatch(id="p", source="sim", kind="person", position=pos(1, 1)))

    assert result.outcome == "created"
    assert ingestor.zones.zones == ()
    assert isinstance(result.entity, Entity)
