"""Widget actions (ADR-0025): which are offered for an entity, and what one run of them does.

An action's fields are checked against their types; its effect is filled
with their values: `"{order}"` stands for the field `order` as it was typed
(a number stays a number), and `"Order {order}"` for its text.
"""

import json
import math
import re
from collections.abc import Mapping
from typing import Final

from pydantic import JsonValue

from floormesh.core.entity import Entity
from floormesh.core.events import MESSAGE_SEVERITIES, EntityMessage, MessageSeverity
from floormesh.core.expressions import entity_context
from floormesh.core.types import utc_now
from floormesh.widgets.models import (
    ActionEffect,
    ActionField,
    MessageTemplate,
    ResolvedAction,
    WidgetAction,
    WidgetSpec,
)

MAX_TEXT: Final = 500
_WHOLE = re.compile(r"^\{([a-z][a-z0-9_-]*)\}$")
_PART = re.compile(r"\{([a-z][a-z0-9_-]*)\}")


class ActionError(ValueError):
    """The fields of a run are not what the action takes."""


def offered(spec: WidgetSpec, subject: Entity) -> tuple[ResolvedAction, ...]:
    """The actions of the widget whose `when` holds for the entity now."""
    if not spec.actions:
        return ()
    context = entity_context(subject)
    return tuple(
        ResolvedAction(
            id=action.id,
            label=action.label,
            fields=action.fields,
            effect=effect_of(action),
            confirm=action.confirm,
            style=action.style,
        )
        for action in spec.actions
        if action.when is None or action.when.matches(context)
    )


def effect_of(action: WidgetAction) -> ActionEffect:
    if action.set is not None:
        return "set"
    return "command" if action.command is not None else "call"


def field_values(action: WidgetAction, raw: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """The run's fields, checked and typed; defaults for those not given."""
    if unknown := sorted(set(raw) - {f.id for f in action.fields}):
        raise ActionError(f"unknown field(s) {', '.join(unknown)}")
    values: dict[str, JsonValue] = {}
    for field in action.fields:
        value = raw.get(field.id, field.initial)
        if value is None or value == "":
            if field.required:
                raise ActionError(f"{field.label or field.id} is required")
            values[field.id] = None
            continue
        values[field.id] = _typed(field, value)
    return values


def _typed(field: ActionField, value: JsonValue) -> JsonValue:
    name = field.label or field.id
    match field.type:
        case "boolean":
            if not isinstance(value, bool):
                raise ActionError(f"{name} is yes or no")
            return value
        case "integer" | "number":
            number: float
            if isinstance(value, bool) or not isinstance(value, int | float | str):
                raise ActionError(f"{name} is a number")
            try:
                number = float(value)
            except ValueError:
                raise ActionError(f"{name} is a number") from None
            if not math.isfinite(number):
                raise ActionError(f"{name} is a number")
            if field.type == "integer" and not number.is_integer():
                raise ActionError(f"{name} is a whole number")
            if field.min is not None and number < field.min:
                raise ActionError(f"{name} is at least {field.min:g}")
            if field.max is not None and number > field.max:
                raise ActionError(f"{name} is at most {field.max:g}")
            return int(number) if field.type == "integer" else number
        case "choice":
            if value not in field.options:
                raise ActionError(f"{name} is one of {', '.join(field.options)}")
            return value
        case _:
            if not isinstance(value, str | int | float):
                raise ActionError(f"{name} is a text")
            text = str(value).strip()
            if len(text) > MAX_TEXT:
                raise ActionError(f"{name} is at most {MAX_TEXT} characters")
            return text


def fill(template: JsonValue, values: Mapping[str, JsonValue]) -> JsonValue:
    """The effect with the fields' values in place of their `{names}`."""
    if isinstance(template, str):
        if whole := _WHOLE.match(template):
            return values.get(whole.group(1))
        return _PART.sub(lambda m: _text(values.get(m.group(1))), template)
    if isinstance(template, dict):
        return {key: fill(value, values) for key, value in template.items()}
    if isinstance(template, list):
        return [fill(value, values) for value in template]
    return template


def fill_text(template: str, values: Mapping[str, JsonValue]) -> str:
    """A text with the values' text in place of their `{names}`."""
    return _PART.sub(lambda m: _text(values.get(m.group(1))), template)


def _text(value: JsonValue) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def message_of(
    template: MessageTemplate, values: Mapping[str, JsonValue], entity_id: str, source: str
) -> EntityMessage:
    """The message a template makes of an integration's results."""
    told = fill_text(template.severity, values).strip().lower()
    severity: MessageSeverity = next((s for s in MESSAGE_SEVERITIES if s == told), "info")
    code = fill_text(template.code, values)[:64] if template.code else ""
    return EntityMessage(
        ts=utc_now(),
        entity_id=entity_id,
        severity=severity,
        code=code or None,
        text=fill_text(template.text, values)[:500].strip() or template.text,
        source=source,
        data=dict(values),
    )
