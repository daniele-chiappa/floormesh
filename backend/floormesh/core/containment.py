"""Entities inside others (ADR-0021): a switch in its cabinet, a module in a rack.

`Entity.parent` names the container. A contained entity without a position of
its own is where its parent is: links start from the cabinet, and move with
it. Containment is at most `MAX_DEPTH` levels deep, never goes round in a
circle, and never contains people (who are tracked, not stored away).
"""

from typing import Final, Protocol

from floormesh.core.entity import Entity

MAX_DEPTH: Final = 4
"""Containers above an entity, at most (a module in a switch in a rack in a room)."""

PERSON_KINDS: Final = frozenset({"person"})


class Entities(Protocol):
    def get(self, entity_id: str) -> Entity | None: ...


def ancestors(entities: Entities, entity: Entity) -> list[Entity]:
    """The containers of `entity`, nearest first, as far as they exist (and at most
    `MAX_DEPTH`, stopping at a cycle)."""
    chain: list[Entity] = []
    seen = {entity.id}
    parent = entity.parent
    while parent is not None and len(chain) < MAX_DEPTH and parent not in seen:
        container = entities.get(parent)
        if container is None:
            break
        chain.append(container)
        seen.add(container.id)
        parent = container.parent
    return chain


def anchor(entities: Entities, entity: Entity) -> Entity | None:
    """The entity whose position `entity` has: itself, or its nearest container with one."""
    if entity.position is not None:
        return entity
    return next((c for c in ancestors(entities, entity) if c.position is not None), None)


def containment_problem(entities: Entities, entity: Entity) -> str | None:
    """Why `entity` cannot be in its parent, if it cannot."""
    if entity.parent is None:
        return None
    if entity.kind in PERSON_KINDS:
        return "people cannot be inside another entity"
    if entity.parent == entity.id:
        return "an entity cannot contain itself"
    depth = 0
    seen = {entity.id}
    parent: str | None = entity.parent
    while parent is not None:
        if parent in seen:
            return f"{entity.id!r} would end up inside itself"
        depth += 1
        if depth > MAX_DEPTH:
            return f"containers are at most {MAX_DEPTH} levels deep"
        seen.add(parent)
        container = entities.get(parent)
        if container is None:
            return None  # the container may come later: until then, no inherited position
        if container.kind in PERSON_KINDS:
            return "people cannot contain other entities"
        parent = container.parent
    return None
