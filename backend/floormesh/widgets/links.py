"""What link widgets see (ADR-0021): a link's context, and relations read from entities.

A link widget's conditions read the link and its two ends (`LINK_ROOTS`):

```yaml
when: "b.status == 'offline'"            # the access point at the end is offline
when: "a.port_state.status == 'down'"    # the switch reports its port down
when: "relation.rssi < -75"              # a weak candidate (relations only)
```

An end's `port_state` is what the entity's `attributes.ports` holds for the
link's port. Relations come from an entity widget's `relations`: `to` gives
the other entities as an id, a list of ids, or objects with an `id`, whose
other fields become the link's `relation.*`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import JsonValue

from floormesh.core.entity import Entity
from floormesh.core.expressions import entity_context
from floormesh.widgets.models import Relation, WidgetSpec


def end_context(entity: Entity, port: str | None = None) -> dict[str, Any]:
    """One end of a link, as its widget's conditions read it."""
    ports = entity.attributes.get("ports")
    state = ports.get(port) if isinstance(ports, dict) and port is not None else None
    return {
        "id": entity.id,
        "kind": entity.kind,
        "status": entity.status,
        "port": port,
        "port_state": state,
    }


def link_context(
    *,
    id: str,
    kind: str,
    origin: str,
    a: Mapping[str, Any],
    b: Mapping[str, Any],
    status: str | None = None,
    length: float = 0.0,
    attributes: Mapping[str, JsonValue] | None = None,
    tags: Sequence[str] = (),
    relation: Mapping[str, JsonValue] | None = None,
) -> dict[str, Any]:
    """A link as its widget's conditions read it (`LINK_ROOTS`)."""
    return {
        "id": id,
        "kind": kind,
        "origin": origin,
        "status": status,
        "length": length,
        "a": dict(a),
        "b": dict(b),
        "attributes": dict(attributes or {}),
        "tags": list(tags),
        "relation": dict(relation or {}),
    }


@dataclass(frozen=True, slots=True)
class RelationTarget:
    relation: Relation
    target: str
    """The other entity's id."""

    details: dict[str, JsonValue]
    """What the attribute says of it besides its id (`rssi`): the link's `relation.*`."""


def relation_targets(spec: WidgetSpec, entity: Entity) -> list[RelationTarget]:
    """The entities `entity` is related to, as its widget's `relations` say.

    Values that are not ids (numbers, empty strings, objects without an `id`)
    are skipped, as are the entity itself and repeats; each relation keeps at
    most `max` targets, in the attribute's order.
    """
    if not spec.relations:
        return []
    context = entity_context(entity)
    targets: list[RelationTarget] = []
    for relation in spec.relations:
        value = relation.to.evaluate(context)
        items = value if isinstance(value, list) else [value]
        seen: set[str] = set()
        for item in items:
            if len(seen) >= relation.max:
                break
            details: dict[str, JsonValue] = {}
            if isinstance(item, dict):
                details = {k: v for k, v in item.items() if k != "id"}
                item = item.get("id")
            if not isinstance(item, str) or not item or item == entity.id or item in seen:
                continue
            seen.add(item)
            targets.append(RelationTarget(relation=relation, target=item, details=details))
    return targets
