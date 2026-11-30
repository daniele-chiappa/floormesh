from floormesh.core.entity import Entity
from floormesh.core.state import EntityStore


def test_store_keeps_the_latest_entity_per_id() -> None:
    store = EntityStore()
    store.put(Entity(id="a", kind="agv", source="sim", status="idle"))
    store.put(Entity(id="a", kind="agv", source="sim", status="error"))
    store.put(Entity(id="p", kind="person", source="badge"))

    entity = store.get("a")
    assert entity is not None
    assert entity.status == "error"
    assert len(store) == 2
    assert "p" in store
    assert [e.id for e in store.by_source("sim")] == ["a"]


def test_snapshot_is_a_copy_and_remove_returns_the_entity() -> None:
    store = EntityStore()
    store.put(Entity(id="a", kind="agv", source="sim"))
    snapshot = store.snapshot()

    removed = store.remove("a")

    assert removed is not None
    assert removed.id == "a"
    assert [e.id for e in snapshot] == ["a"]
    assert store.get("a") is None
    assert store.remove("a") is None
