"""Current state of every entity.

The in-memory store is authoritative for the live state of a single backend
process. An optional Redis mirror (for other processes, and for restarts) is a
bus subscriber that copies updates asynchronously; it never sits on the
ingestion path.
"""

from floormesh.core.entity import Entity


class EntityStore:
    def __init__(self) -> None:
        self._entities: dict[str, Entity] = {}
        self._children: dict[str, set[str]] = {}
        """Ids of the entities naming each one as their `parent`."""

    def get(self, entity_id: str) -> Entity | None:
        return self._entities.get(entity_id)

    def put(self, entity: Entity) -> None:
        previous = self._entities.get(entity.id)
        if previous is not None and previous.parent != entity.parent:
            self._unlink(previous)
        self._entities[entity.id] = entity
        if entity.parent is not None:
            self._children.setdefault(entity.parent, set()).add(entity.id)

    def remove(self, entity_id: str) -> Entity | None:
        entity = self._entities.pop(entity_id, None)
        if entity is not None:
            self._unlink(entity)
        return entity

    def children(self, parent_id: str) -> list[str]:
        """The entities directly inside `parent_id` (ADR-0021), sorted."""
        return sorted(self._children.get(parent_id, ()))

    def _unlink(self, entity: Entity) -> None:
        if entity.parent is None:
            return
        siblings = self._children.get(entity.parent)
        if siblings is not None:
            siblings.discard(entity.id)
            if not siblings:
                del self._children[entity.parent]

    def snapshot(self) -> list[Entity]:
        """All current entities. The list is a copy; entities are immutable."""
        return list(self._entities.values())

    def by_source(self, source: str) -> list[Entity]:
        return [entity for entity in self._entities.values() if entity.source == source]

    def __len__(self) -> int:
        return len(self._entities)

    def __contains__(self, entity_id: object) -> bool:
        return entity_id in self._entities
