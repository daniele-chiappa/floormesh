"""Link widgets and relations (ADR-0021): lines, a link's context, targets from attributes."""

from typing import Any

import pytest
from pydantic import ValidationError

from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity
from floormesh.core.state import EntityStore
from floormesh.widgets.engine import WidgetEngine, resolve_package
from floormesh.widgets.links import end_context, link_context, relation_targets
from floormesh.widgets.models import LineStyle, Variant, WidgetSpec
from floormesh.widgets.package import build_package
from floormesh.widgets.registry import GENERIC_LINK, WidgetRegistry
from tests.support import pos

ICON = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><rect width="1" height="1"/></svg>'
)


def entity_widget(**fields: Any) -> dict[str, Any]:
    return {"id": "thing", "base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}}, **fields}


def link_widget(**fields: Any) -> dict[str, Any]:
    return {"id": "wifi", "type": "link", "base": {"line": {"width": 1}}, **fields}


def package(document: dict[str, Any]) -> Any:
    return build_package(document, {"icon.svg": ICON}, label=document["id"])


def context(**fields: Any) -> dict[str, Any]:
    end = {"id": "x", "kind": "agv", "status": None, "port": None, "port_state": None}
    values: dict[str, Any] = {"id": "l", "kind": "ap", "origin": "relation", "a": end, "b": end}
    return link_context(**{**values, **fields})


def test_link_widgets_draw_lines_and_read_links() -> None:
    spec = WidgetSpec.model_validate(
        link_widget(
            match={"kind": "ap"},
            states=[{"id": "weak", "when": "relation.rssi < -75", "line": {"dash": [1, 3]}}],
            endpoints=["agv", "access_point"],
        )
    )
    assert spec.type == "link"
    assert spec.base.line == LineStyle(width=1)

    problems = {
        "not icons or models": link_widget(base={"view2d": {"icon": "icon.svg", "size": [1, 1]}}),
        "parts": link_widget(parts=["body"]),
        "events": link_widget(events=[{"on": "zone.entered"}]),
        "relations": link_widget(relations=[{"id": "ap", "to": "attributes.ap"}]),
        "interaction": link_widget(interaction={"draggable": True}),
        "position": link_widget(states=[{"id": "far", "when": "position.x > 3"}]),
    }
    for expected, document in problems.items():
        with pytest.raises(ValidationError, match=expected):
            WidgetSpec.model_validate(document)


def test_entity_widgets_keep_their_rules_and_may_declare_relations() -> None:
    spec = WidgetSpec.model_validate(
        entity_widget(
            relations=[
                {"id": "ap", "to": "attributes.ap", "max": 1},
                {"id": "ap_candidates", "to": "attributes.ap_candidates", "max": 2},
            ]
        )
    )
    assert [r.id for r in spec.relations] == ["ap", "ap_candidates"]
    with pytest.raises(ValidationError, match=r"view2d\.icon and view2d\.size"):
        WidgetSpec.model_validate({"id": "thing", "base": {}})
    with pytest.raises(ValidationError, match="`line` is for link widgets"):
        WidgetSpec.model_validate(entity_widget(states=[{"id": "x", "when": "true", "line": {}}]))
    with pytest.raises(ValidationError, match="endpoints"):
        WidgetSpec.model_validate(entity_widget(endpoints=["agv"]))
    with pytest.raises(ValidationError, match="relation"):
        WidgetSpec.model_validate(entity_widget(states=[{"id": "x", "when": "relation.rssi"}]))
    with pytest.raises(ValidationError, match="relation ids must be unique"):
        WidgetSpec.model_validate(
            entity_widget(
                relations=[{"id": "ap", "to": "attributes.a"}, {"id": "ap", "to": "attributes.b"}]
            )
        )


def test_link_widgets_are_matched_by_the_link_never_by_entities() -> None:
    generic = WidgetRegistry.load().get("generic")
    assert generic is not None
    wifi = package(link_widget(match={"kind": "ap"}))
    weak = package(
        link_widget(id="weak-wifi", match={"kind": "ap", "where": "relation.rssi < -75"})
    )
    registry = WidgetRegistry([generic, wifi, weak])

    assert registry.match(Entity(id="ap", kind="ap", source="s")).id == "generic"
    assert registry.match_link(context()).id == "wifi"
    assert registry.match_link(context(relation={"rssi": -80})).id == "weak-wifi"
    assert registry.match_link(context(kind="fiber")).id == GENERIC_LINK  # built in, always
    assert registry.match_link(context(kind="fiber"), widget="wifi").id == "wifi"
    assert registry.match_link(context(), widget="generic").id == "wifi"  # not a link widget


def test_a_link_is_resolved_from_its_base_line_its_states_and_a_view_override() -> None:
    registry = WidgetRegistry.load()
    engine = WidgetEngine(registry, EntityStore(), EventBus())

    plain = engine.resolve_link(context(kind="ethernet", origin="link", status="installed"))
    assert plain.widget == GENERIC_LINK
    assert plain.states == ()
    assert plain.line.model_dump() == {
        "color": "#5d6773",
        "width": 1.5,
        "unit": "px",
        "dash": (),
        "casing": None,
        "opacity": 1.0,
        "arrows": "none",
        "flow": 0.0,
        "effect": "none",
    }
    faulty = engine.resolve_link(context(status="faulty"))
    assert faulty.states == ("faulty",)
    assert (faulty.line.color, faulty.line.effect, faulty.severity) == (
        "#e24b4a",
        "blink",
        "critical",
    )
    planned = engine.resolve_link(
        context(status="planned"),
        overrides={GENERIC_LINK: Variant(line=LineStyle(color="#123456", width=3))},
    )
    assert (planned.line.color, planned.line.width, planned.line.dash) == ("#123456", 3, (6, 4))


def test_entity_states_have_a_severity_the_worst_one_wins() -> None:
    thing = package(
        entity_widget(
            states=[
                {"id": "hot", "when": "attributes.t > 40", "severity": "warning"},
                {"id": "down", "when": "status == 'down'", "severity": "critical", "priority": -1},
                {"id": "note", "when": "true"},
            ]
        )
    )
    down = Entity(id="s", kind="switch", source="s", status="down", attributes={"t": 50})
    assert resolve_package(thing, down).severity == "critical"
    assert resolve_package(thing, down.model_copy(update={"status": "up"})).severity == "warning"
    assert resolve_package(thing, Entity(id="s", kind="switch", source="s")).severity is None


def test_relations_read_ids_lists_and_objects_from_attributes() -> None:
    spec = WidgetSpec.model_validate(
        entity_widget(
            relations=[
                {"id": "ap", "to": "attributes.ap"},
                {"id": "ap_candidates", "to": "attributes.ap_candidates", "max": 2},
            ]
        )
    )
    agv = Entity(
        id="agv-01",
        kind="agv",
        source="sim",
        position=pos(1, 2),
        attributes={
            "ap": "AP-05",
            "ap_candidates": [
                {"id": "AP-02", "rssi": -71},
                {"id": "AP-05", "rssi": -60},  # repeats the associated one: kept, other relation
                {"id": "AP-02", "rssi": -71},  # a repeat
                {"rssi": -80},  # no id
                "agv-01",  # itself
                7,
                {"id": "AP-03", "rssi": -84},
                {"id": "AP-06", "rssi": -88},  # beyond max
            ],
        },
    )
    found = [(t.relation.id, t.target, t.details) for t in relation_targets(spec, agv)]
    assert found == [
        ("ap", "AP-05", {}),
        ("ap_candidates", "AP-02", {"rssi": -71}),
        ("ap_candidates", "AP-05", {"rssi": -60}),
    ]
    alone = agv.model_copy(update={"attributes": {"ap": None, "ap_candidates": []}})
    assert relation_targets(spec, alone) == []


def test_an_end_reads_the_state_of_its_port() -> None:
    switch = Entity(
        id="SW-A1",
        kind="switch",
        source="manual",
        status="online",
        attributes={"ports": {"ge-0/0/12": {"status": "down"}, "ge-0/0/13": "up"}},
    )
    assert end_context(switch, "ge-0/0/12") == {
        "id": "SW-A1",
        "kind": "switch",
        "status": "online",
        "port": "ge-0/0/12",
        "port_state": {"status": "down"},
    }
    assert end_context(switch, "ge-0/0/13")["port_state"] == "up"
    assert end_context(switch)["port_state"] is None
    assert (
        end_context(switch.model_copy(update={"attributes": {"ports": 3}}), "x")["port_state"]
        is None
    )
