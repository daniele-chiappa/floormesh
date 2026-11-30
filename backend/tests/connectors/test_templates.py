import pytest

from floormesh.connectors.templates import (
    MISSING,
    TemplateError,
    dotted_lookup,
    placeholders,
    render,
    render_value,
)

CONTEXT = {
    "event": {"type": "zone.entered", "zone": {"id": "press-area"}, "n": 3, "ok": True},
    "entity": {"tags": ["a", "b"], "position": {"x": 1.5}},
}
lookup = dotted_lookup(CONTEXT)


def test_placeholders_are_listed_and_braces_checked() -> None:
    assert placeholders("alerts/{event.zone.id}/{ event.type }") == ["event.zone.id", "event.type"]
    assert placeholders("{{literal}} braces") == []
    for bad in ("{", "a}", "{a{b}", "{}"):
        with pytest.raises(TemplateError):
            placeholders(bad)


def test_rendering_text() -> None:
    assert render("alerts/{event.zone.id}", lookup) == "alerts/press-area"
    assert render("{event.n} of {event.ok}", lookup) == "3 of true"
    assert render("{entity.tags}", lookup) == '["a","b"]'
    assert render("{entity.tags.1} {entity.tags.-1} {entity.tags.5}", lookup) == "b b null"
    assert render("{{not}} {event.missing}", lookup) == "{not} null"


def test_a_missing_value_can_make_the_whole_text_missing() -> None:
    def strict(name: str) -> object:
        return {"a": "x"}.get(name, MISSING)

    assert render("{a}-{a}", strict) == "x-x"
    assert render("{a}-{b}", strict) is MISSING


def test_escaping_applies_to_substituted_values_only() -> None:
    def upper(value: str) -> str:
        return value.upper()

    assert render("a/{event.zone.id}", lookup, escape=upper) == "a/PRESS-AREA"


def test_a_lone_placeholder_keeps_its_type() -> None:
    assert render_value("{event.n}", lookup) == 3
    assert render_value(" {entity.position} ", lookup) == {"x": 1.5}
    assert render_value("{event.n}!", lookup) == "3!"
    assert render_value("{{event.n}}", lookup) == "{event.n}"
