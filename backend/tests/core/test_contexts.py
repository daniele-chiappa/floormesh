"""One JSON view per entity and per event, shared by whoever reads them (DL3)."""

import gc
from datetime import UTC, datetime

from floormesh.core.entity import Entity
from floormesh.core.events import EntityRemoved, EntityUpdated, ZoneEntered, ZoneRef
from floormesh.core.expressions import JsonViews, entity_context, event_context
from tests.support import pos

T0 = datetime(2026, 9, 29, 12, 0, tzinfo=UTC)


def agv(**fields: object) -> Entity:
    return Entity.model_validate(
        {"id": "agv-1", "kind": "agv", "source": "sim", "position": pos(1, 2), **fields}
    )


def test_an_entity_is_viewed_once_until_it_changes() -> None:
    entity = agv(attributes={"battery": 80})
    view = entity_context(entity)
    assert view == entity.model_dump(mode="json")
    assert entity_context(entity) is view
    changed = entity.model_copy(update={"status": "error"})
    assert entity_context(changed) is not view
    assert entity_context(changed)["status"] == "error"
    assert view["status"] != "error"


def test_events_are_viewed_as_they_dump_with_their_entities_views() -> None:
    before = agv(attributes={"battery": 80})
    after = before.model_copy(update={"attributes": {"battery": 79}})
    updated = EntityUpdated(ts=T0, entity=after, previous=before, changed=("attributes",))
    created = EntityUpdated(ts=T0, entity=before, previous=None, changed=("position",))
    removed = EntityRemoved(ts=T0, entity=after)
    entered = ZoneEntered(
        ts=T0, entity_id="agv-1", zone=ZoneRef(id="z1", type="danger", name="Danger")
    )
    for event in (updated, created, removed, entered):
        view = event_context(event)
        assert view == event.model_dump(mode="json")
        assert list(view) == list(event.model_dump(mode="json"))
        assert event_context(event) is view
    assert event_context(updated)["entity"] is entity_context(after)
    assert event_context(updated)["previous"] is entity_context(before)


def test_only_the_last_objects_are_kept() -> None:
    made: list[str] = []

    def make(entity: Entity) -> dict[str, object]:
        made.append(entity.id)
        return {"id": entity.id}

    views = JsonViews(make, size=2)
    a, b, c = agv(id="a"), agv(id="b"), agv(id="c")
    views.of(a)
    views.of(b)
    views.of(a)
    assert made == ["a", "b"]
    views.of(c)  # a, the oldest made, goes
    views.of(b)
    views.of(a)
    assert made == ["a", "b", "c", "a"]


def test_a_view_is_never_given_to_another_object() -> None:
    views = JsonViews(lambda entity: {"id": entity.id}, size=1)
    for n in range(50):  # objects made and dropped: their ids come back
        entity = agv(id=f"e-{n}")
        assert views.of(entity) == {"id": f"e-{n}"}
        del entity
        gc.collect()
