"""Entities inside others (ADR-0021): inherited positions, and what cannot contain what."""

from datetime import UTC, datetime

from floormesh.core.bus import EventBus
from floormesh.core.containment import MAX_DEPTH, ancestors, anchor, containment_problem
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.core.zones import ZoneEngine
from tests.support import pos

NOW = datetime(2026, 9, 27, 12, tzinfo=UTC)


def world(*entities: Entity) -> EntityStore:
    store = EntityStore()
    for entity in entities:
        store.put(entity)
    return store


def thing(
    entity_id: str, parent: str | None = None, kind: str = "switch", **fields: object
) -> Entity:
    return Entity.model_validate(
        {"id": entity_id, "kind": kind, "source": "manual", "parent": parent, **fields}
    )


def test_a_contained_entity_is_where_its_nearest_placed_container_is() -> None:
    cabinet = thing("CAB-A", kind="cabinet", position=pos(2, 3))
    rack = thing("RACK-1", "CAB-A", kind="rack")
    switch = thing("SW-1", "RACK-1")
    store = world(cabinet, rack, switch)

    assert [c.id for c in ancestors(store, switch)] == ["RACK-1", "CAB-A"]
    assert anchor(store, switch) == cabinet
    assert anchor(store, cabinet) == cabinet
    assert anchor(store, thing("SW-2", "nowhere")) is None  # a missing container: no position
    placed = thing("SW-3", "CAB-A", position=pos(9, 9))
    assert anchor(store, placed) == placed  # its own position wins


def test_containment_has_limits() -> None:
    store = world(
        thing("CAB-A", kind="cabinet", position=pos(2, 3)),
        thing("p-1", kind="person", position=pos(1, 1)),
        thing("SW-1", "SW-2"),
        thing("SW-2", "SW-1"),
    )
    assert containment_problem(store, thing("SW-9", "CAB-A")) is None
    assert containment_problem(store, thing("SW-9", "later")) is None  # may come later
    assert "people cannot be inside" in (
        containment_problem(store, thing("p-2", "CAB-A", kind="person")) or ""
    )
    assert "people cannot contain" in (containment_problem(store, thing("SW-9", "p-1")) or "")
    assert "inside itself" in (containment_problem(store, thing("SW-1", "SW-2")) or "")
    deep = [thing(f"L{i}", f"L{i + 1}") for i in range(MAX_DEPTH + 1)]
    assert "levels deep" in (containment_problem(world(*deep), deep[0]) or "")
    assert ancestors(world(thing("SW-1", "SW-2"), thing("SW-2", "SW-1")), thing("SW-1", "SW-2"))


def test_the_ingestor_refuses_impossible_containers() -> None:
    store = EntityStore()
    ingestor = Ingestor(store=store, bus=EventBus(), zones=ZoneEngine(), clock=lambda: NOW)

    def patch(**fields: object) -> EntityPatch:
        return EntityPatch.model_validate({"source": "manual", **fields})

    assert (
        ingestor.ingest(patch(id="CAB-A", kind="cabinet", position=pos(2, 3))).outcome == "created"
    )
    assert ingestor.ingest(patch(id="SW-1", kind="switch", parent="CAB-A")).outcome == "created"
    assert store.get("SW-1").parent == "CAB-A"  # type: ignore[union-attr]
    refused = ingestor.ingest(patch(id="CAB-A", parent="SW-1"))
    assert (refused.outcome, refused.reason) == (
        "rejected",
        "'CAB-A' would end up inside itself",
    )
    assert ingestor.ingest(patch(id="p-1", kind="person", parent="CAB-A")).outcome == "rejected"
    assert ingestor.ingest(patch(id="SW-1", parent=None)).outcome == "updated"  # taken out
    assert store.get("SW-1").parent is None  # type: ignore[union-attr]
