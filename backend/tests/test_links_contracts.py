"""The contracts of links (ADR-0021): cables' intent, events, WebSocket fields, views."""

import pytest
from pydantic import ValidationError

from floormesh.auth.access import KNOWN_PERMISSIONS, LINKS_EDIT
from floormesh.core.bus import EventBus
from floormesh.core.events import EVENT_TYPES, LinkRemoved, LinkUpdated
from floormesh.core.links import LinkEndpoint, LinkSegment, LinkSpec, RoutePolicy, Waypoint
from floormesh.core.state import EntityStore
from floormesh.core.types import utc_now
from floormesh.live.protocol import LiveLink, LiveLinkEnd, WsDelta, WsMessage, WsRemoved
from floormesh.views.models import ViewLinks, ViewSpec
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.links import link_context
from floormesh.widgets.registry import WidgetRegistry


def cable(**changes: object) -> LinkSpec:
    data: dict[str, object] = {
        "id": "cab-a-ap-05",
        "a": {"entity": "switch-a1", "port": "ge-0/0/12"},
        "b": {"entity": "ap-05"},
        "kind": "ethernet",
    }
    return LinkSpec.model_validate({**data, **changes})


def test_a_cable_joins_two_different_entities() -> None:
    link = cable()
    assert link.status == "installed"
    assert link.route == RoutePolicy(mode="straight", prefer="trays", clearance=0.1)
    with pytest.raises(ValidationError, match="two different ends"):
        cable(b={"entity": "switch-a1", "port": "ge-0/0/12"})
    # The same device on two ports is fine: a patch between two of its ports.
    assert cable(b={"entity": "switch-a1", "port": "ge-0/0/13"}).b.port == "ge-0/0/13"


def test_an_end_is_an_entity_fixtures_are_reserved() -> None:
    with pytest.raises(ValidationError, match="either entity or fixture"):
        LinkEndpoint.model_validate({"port": "1"})
    with pytest.raises(ValidationError, match="not supported yet"):
        LinkEndpoint.model_validate({"fixture": "rack-7"})
    with pytest.raises(ValidationError, match="either entity or fixture"):
        LinkEndpoint.model_validate({"entity": "ap-05", "fixture": "rack-7"})


def test_routes_are_intent_waypoints_and_a_policy() -> None:
    route = RoutePolicy.model_validate(
        {
            "mode": "auto",
            "orthogonal": True,
            "waypoints": [{"at": [10, 4, 2.8]}, {"at": [10, 20, 2.8], "leg": "straight"}],
        }
    )
    assert route.waypoints == (
        Waypoint(at=(10, 4, 2.8)),
        Waypoint(at=(10, 20, 2.8), leg="straight"),
    )
    with pytest.raises(ValidationError):
        RoutePolicy.model_validate({"clearance": -1})
    with pytest.raises(ValidationError):
        RoutePolicy.model_validate({"waypoints": [{"at": [0, 0, 0]}] * 201})
    with pytest.raises(ValidationError):
        LinkSegment(floor="A1", points=((0, 0, 0),))  # a single point is no route


def test_link_events_are_on_the_bus() -> None:
    now = utc_now()
    segment = LinkSegment(floor="A1", points=((0, 0, 2.5), (10, 0, 2.5)))
    updated = LinkUpdated(ts=now, link=cable(), previous=None, segments=(segment,), length=10)
    assert EVENT_TYPES["link.updated"] is LinkUpdated
    assert EVENT_TYPES["link.removed"] is LinkRemoved
    assert updated.model_dump(mode="json")["link"]["a"] == {
        "entity": "switch-a1",
        "fixture": None,
        "port": "ge-0/0/12",
    }


def test_links_are_additive_fields_of_websocket_v1() -> None:
    end = LiveLinkEnd(id="agv-01", anchor=(3, 4, 0), floor="A1")
    ap = LiveLinkEnd(id="ap-05", anchor=(10, 4, 3), floor="A1")
    link = LiveLink(
        id="ap:agv-01:ap-05",
        origin="relation",
        kind="ap",
        a=end,
        b=ap,
        segments=(LinkSegment(floor="A1", points=((3, 4, 0), (10, 4, 3))),),
        length=7.6,
        widget=WidgetEngine(WidgetRegistry.load(), EntityStore(), EventBus()).resolve_link(
            link_context(id="ap:agv-01:ap-05", kind="ap", origin="relation", a={}, b={})
        ),
    )
    delta = WsDelta(seq=4, entities=(), links=(link,))
    parsed = WsMessage.model_validate_json(delta.model_dump_json()).root
    assert parsed == delta
    # A message of before links still reads: every link field has a default.
    old = WsMessage.model_validate({"type": "removed", "seq": 5, "ids": ["agv-03"]}).root
    assert isinstance(old, WsRemoved)
    assert old.links == ()


def test_views_choose_the_links_they_draw_and_the_permission_is_known() -> None:
    spec = ViewSpec.model_validate(
        {
            "id": "network",
            "title": "Network",
            "maps": ["demo-plant"],
            "links": {"hide": ["ap_candidates"]},
        }
    )
    assert spec.links == ViewLinks(show=(), hide=("ap_candidates",))
    assert spec.links.draws("ethernet")
    assert not spec.links.draws("ap_candidates")
    only_ap = ViewLinks(show=("ap",))
    assert only_ap.draws("ap")
    assert not only_ap.draws("fiber")
    assert LINKS_EDIT == "links:edit"
    assert LINKS_EDIT in KNOWN_PERMISSIONS
