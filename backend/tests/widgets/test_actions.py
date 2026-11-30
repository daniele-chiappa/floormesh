"""Widget actions (ADR-0025): declared by widgets, offered while their `when` holds, typed."""

import re
from typing import Any

import pytest
from pydantic import JsonValue, ValidationError

from floormesh.core.entity import Entity
from floormesh.widgets.actions import ActionError, field_values, fill, offered
from floormesh.widgets.models import WidgetAction, WidgetSpec
from tests.support import pos


def spec(**fields: Any) -> WidgetSpec:
    return WidgetSpec.model_validate(
        {"id": "bench", "base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}}, **fields}
    )


BENCH = spec(
    attributes_schema={"phase": "string", "order": "string", "pieces": "number"},
    actions=[
        {
            "id": "start",
            "label": "Start",
            "when": "attributes.phase == 'setup'",
            "fields": [
                {"id": "order", "label": "Order", "required": True},
                {"id": "pieces", "type": "integer", "min": 1, "max": 500, "initial": 10},
            ],
            "set": {"phase": "running", "order": "{order}", "pieces": "{pieces}"},
            "style": "primary",
        },
        {
            "id": "stop",
            "label": "Stop",
            "when": "attributes.phase == 'running'",
            "fields": [{"id": "why", "type": "choice", "options": ["break", "fault"]}],
            "command": {"name": "stop", "args": {"reason": "{why}", "note": "stopped: {why}"}},
            "confirm": "Stop the bench?",
        },
    ],
)


def bench(phase: str) -> Entity:
    return Entity.model_validate(
        {
            "id": "wb-1",
            "kind": "workbench",
            "source": "mes",
            "position": pos(1, 1),
            "attributes": {"phase": phase},
        }
    )


def test_actions_are_offered_while_their_when_holds() -> None:
    [start] = offered(BENCH, bench("setup"))
    assert (start.id, start.effect, start.style) == ("start", "set", "primary")
    assert [f.id for f in start.fields] == ["order", "pieces"]
    [stop] = offered(BENCH, bench("running"))
    assert (stop.id, stop.effect, stop.confirm) == ("stop", "command", "Stop the bench?")
    assert offered(BENCH, bench("done")) == ()
    assert offered(spec(), bench("setup")) == ()


@pytest.mark.parametrize(
    ("fields", "why"),
    [
        ({"id": "a", "label": "A", "set": {"x": 1}, "command": {"name": "go"}}, "one of them"),
        ({"id": "a", "label": "A"}, "one of them"),
        (
            {"id": "a", "label": "A", "command": {"name": "go"}, "call": {"integration": "x"}},
            "one of them",
        ),
        (
            {"id": "a", "label": "A", "set": {}, "fields": [{"id": "f", "type": "choice"}]},
            "options",
        ),
        ({"id": "a", "label": "A", "set": {}, "fields": [{"id": "f", "options": ["x"]}]}, "only a"),
        ({"id": "a", "label": "A", "set": {}, "fields": [{"id": "f"}, {"id": "f"}]}, "unique"),
    ],
)
def test_an_action_does_one_thing_with_well_formed_fields(fields: dict[str, Any], why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        WidgetAction.model_validate(fields)


def test_widgets_check_their_actions() -> None:
    with pytest.raises(ValidationError, match="undeclared attribute"):
        spec(
            attributes_schema={"phase": "string"},
            actions=[{"id": "a", "label": "A", "set": {"x": 1}}],
        )
    with pytest.raises(ValidationError, match="action ids must be unique"):
        spec(actions=[{"id": "a", "label": "A", "set": {}}, {"id": "a", "label": "B", "set": {}}])
    with pytest.raises(ValidationError, match="link widgets have no `actions`"):
        WidgetSpec.model_validate(
            {
                "id": "wire",
                "type": "link",
                "base": {},
                "actions": [{"id": "a", "label": "A", "set": {}}],
            }
        )
    spec(actions=[{"id": "a", "label": "A", "set": {"anything": 1}}])  # no schema: no check


def test_fields_are_typed_checked_and_defaulted() -> None:
    start = BENCH.actions[0]
    assert field_values(start, {"order": " PO-7 ", "pieces": "12"}) == {
        "order": "PO-7",
        "pieces": 12,
    }
    assert field_values(start, {"order": "PO-7"}) == {"order": "PO-7", "pieces": 10}
    cases: list[tuple[dict[str, JsonValue], str]] = [
        ({}, "Order is required"),
        ({"order": "x", "pieces": 0}, "pieces is at least 1"),
        ({"order": "x", "pieces": 2.5}, "pieces is a whole number"),
        ({"order": "x", "pieces": "many"}, "pieces is a number"),
        ({"order": "x", "pieces": True}, "pieces is a number"),
        ({"order": "x" * 501}, "at most 500 characters"),
        ({"order": "x", "colour": "red"}, "unknown field(s) colour"),
    ]
    for raw, why in cases:
        with pytest.raises(ActionError, match=re.escape(why)):
            field_values(start, raw)
    stop = BENCH.actions[1]
    assert field_values(stop, {"why": "fault"}) == {"why": "fault"}
    with pytest.raises(ActionError, match="one of break, fault"):
        field_values(stop, {"why": "boredom"})


def test_effects_are_filled_with_the_fields() -> None:
    values: dict[str, JsonValue] = {"order": "PO-7", "pieces": 12, "ok": True, "none": None}
    assert fill({"order": "{order}", "pieces": "{pieces}"}, values) == {
        "order": "PO-7",
        "pieces": 12,
    }
    assert (
        fill("Order {order}: {pieces} pieces, {ok}{none}", values) == "Order PO-7: 12 pieces, yes"
    )
    assert fill({"list": ["{pieces}", 3], "keep": "{unknown}"}, values) == {
        "list": [12, 3],
        "keep": None,
    }
