"""What outbound connectors share (ADR-0012, ADR-0042): the view of an event their
conditions and templates read, and the rendering of a JSON or text template."""

import json
from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import JsonValue

from floormesh.connectors.base import ConnectorContext
from floormesh.connectors.templates import (
    TemplateError,
    dotted_lookup,
    placeholders,
    render,
    render_value,
)
from floormesh.core.events import BaseEvent
from floormesh.core.expressions import Expression, allowed_roots, entity_context, event_context

EventCondition = Annotated[Expression, allowed_roots("event", "entity")]
"""A condition over `event` and `entity` (the entity's current state)."""


def check_template(template: str) -> None:
    try:
        placeholders(template)
    except TemplateError as error:
        raise ValueError(str(error)) from None


def strings_in(tree: Any) -> list[str]:
    """The strings of a JSON template, keys included: those that may hold placeholders."""
    if isinstance(tree, str):
        return [tree]
    if isinstance(tree, dict):
        return [*tree.keys(), *(s for v in tree.values() for s in strings_in(v))]
    if isinstance(tree, list):
        return [s for v in tree for s in strings_in(v)]
    return []


def event_view(context: ConnectorContext, connector: str, event: BaseEvent) -> dict[str, Any]:
    """What placeholders and conditions see: the event, its entity's current state, and
    the connector's id."""
    data = event_context(event)
    entity_id = data.get("entity_id") or (data.get("entity") or {}).get("id")
    entity = context.ingestor.store.get(entity_id) if entity_id else None
    if entity is None and isinstance(data.get("entity"), Mapping):
        entity_data = data["entity"]
    else:
        entity_data = entity_context(entity) if entity is not None else None
    return {"event": data, "entity": entity_data, "connector": connector}


def render_payload(template: JsonValue, context: dict[str, Any]) -> bytes:
    """Bytes to send: the event as JSON, a rendered text, or a rendered JSON tree."""
    lookup = dotted_lookup(context)
    if template is None:
        return json.dumps(context["event"], separators=(",", ":")).encode()
    if isinstance(template, str):
        return str(render(template, lookup)).encode()

    def build(node: Any) -> Any:
        if isinstance(node, str):
            return render_value(node, lookup)
        if isinstance(node, dict):
            return {str(render(key, lookup)): build(value) for key, value in node.items()}
        if isinstance(node, list):
            return [build(value) for value in node]
        return node

    return json.dumps(build(template), separators=(",", ":"), default=str).encode()
