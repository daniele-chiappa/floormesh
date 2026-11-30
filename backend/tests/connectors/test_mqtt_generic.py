import asyncio
import json
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from floormesh.connectors.base import AssignmentEntry
from floormesh.connectors.mapping import MessageMapping
from floormesh.connectors.mqtt_generic import (
    MqttInboundConfig,
    MqttInboundConnector,
    MqttOutboundConfig,
    MqttOutboundConnector,
)
from floormesh.core.entity import EntityPatch
from floormesh.core.events import ConnectorLost, EntityMessage, ZoneEntered, ZoneRef
from floormesh.core.locations import LocationState, LocationStateEntry
from tests.connectors.support import make_context
from tests.support import FakeClock, pos

DANGER = ZoneRef(id="press-area", type="danger", name="Press area")


def inbound(clock: FakeClock, **config: Any) -> MqttInboundConnector:
    settings = MqttInboundConfig.model_validate(
        {
            "subscriptions": [
                {
                    "topic": "plant/{kind}/{id}",
                    "mapping": {
                        "id": "{id}",
                        "kind": "{kind}",
                        "position": {
                            "x": "$.x",
                            "y": "$.y",
                            "floor": {"path": "$.floor", "default": "A1"},
                        },
                        "status": "$.status",
                    },
                },
                {
                    "topic": "gateway/{gw}/readings",
                    "each": "$.readings[*]",
                    "mapping": {
                        "id": "{gw}-{$.id}",
                        "kind": "sensor",
                        "attributes": {"value": "$.v"},
                    },
                },
                {
                    "topic": "retained/{id}",
                    "remove_on_empty": True,
                    "mapping": {"id": "{id}", "kind": "sensor", "status": "$"},
                    "format": "text",
                },
            ],
            **config,
        }
    )
    return MqttInboundConnector("mqtt-in", settings, make_context(clock), type_name="mqtt-generic")


def store_of(connector: MqttInboundConnector | MqttOutboundConnector) -> Any:
    return connector.context.ingestor.store


# --- inbound ---------------------------------------------------------------------------------


def test_a_message_creates_and_then_moves_an_entity(clock: FakeClock) -> None:
    connector = inbound(clock)

    connector.receive("plant/forklift/fork-01", b'{"x": 20, "y": 12, "status": "moving"}')
    connector.receive("plant/forklift/fork-01", b'{"x": 21, "y": 12}')

    entity = store_of(connector).get("fork-01")
    assert (entity.kind, entity.source, entity.status) == ("forklift", "mqtt-in", "moving")
    assert (entity.position.x, entity.position.floor) == (21, "A1")
    assert connector.health.messages_total == 2


def test_each_match_becomes_an_entity(clock: FakeClock) -> None:
    connector = inbound(clock)
    payload = {"readings": [{"id": "t1", "v": 21.5}, {"id": "t2", "v": 22.0}]}

    results = connector.receive("gateway/gw7/readings", json.dumps(payload).encode())

    assert [r.outcome for r in results] == ["created", "created"]
    assert store_of(connector).get("gw7-t2").attributes == {"value": 22.0}


def test_an_empty_payload_removes_the_entity(clock: FakeClock) -> None:
    connector = inbound(clock)
    connector.receive("retained/temp-01", b"ok")

    connector.receive("retained/temp-01", b"")
    ignored = connector.receive("plant/agv/agv-01", b"")

    assert store_of(connector).get("temp-01") is None
    assert ignored == []


def test_bad_messages_are_counted_not_fatal(clock: FakeClock) -> None:
    connector = inbound(clock, max_payload=100)

    connector.receive("plant/agv/agv-01", b"{not json")
    connector.receive("plant/agv/agv-01", b'{"x": 1, "y": 2, "floor": "' + b"x" * 200 + b'"}')
    connector.receive("plant/agv/bad id", b'{"status": "ok"}')
    connector.receive("unrelated/topic", b"{}")

    health = connector.health.snapshot()
    assert (health.messages_total, health.rejected_total) == (3, 3)
    assert health.last_error is not None
    assert "bad id" in health.last_error


def test_a_message_may_also_say_something_for_the_entitys_journal(clock: FakeClock) -> None:
    connector = inbound(clock)
    settings = connector.config.model_copy(
        update={
            "subscriptions": (
                connector.config.subscriptions[0].model_copy(
                    update={
                        "message": MessageMapping.model_validate(
                            {
                                "text": "$.message",
                                "severity": {"path": "$.severity", "default": "info"},
                                "code": "$.code",
                                "data": {"lot": "$.lot"},
                            }
                        )
                    }
                ),
            )
        }
    )
    connector.config = settings
    heard = connector.context.bus.subscribe(EntityMessage, name="test")
    topic = "plant/bench/bench-07"

    connector.receive(topic, b'{"status": "ok"}')  # nothing to tell
    connector.receive(
        topic,
        b'{"status": "error", "message": "Bench offline", "code": "E42",'
        b' "severity": "ERROR", "lot": 7}',
    )
    connector.receive(topic, b'{"message": "Calibrated"}')
    connector.receive(topic, b'{"message": "?", "severity": "panic"}')

    told = [m for m in heard.drain() if isinstance(m, EntityMessage)]
    assert [(m.entity_id, m.severity, m.code, m.text, m.data) for m in told] == [
        ("bench-07", "error", "E42", "Bench offline", {"lot": 7}),
        ("bench-07", "info", None, "Calibrated", {}),
    ]
    assert all(m.source == "mqtt-in" for m in told)
    assert store_of(connector).get("bench-07").status == "error"
    assert "severity 'panic' is not one of" in (connector.health.snapshot().last_error or "")


def test_a_connector_speaks_only_of_its_own_entities(clock: FakeClock) -> None:
    connector = inbound(clock)
    connector.receive("plant/agv/agv-01", b'{"x": 1, "y": 1}')
    store_of(connector).put(
        store_of(connector).get("agv-01").model_copy(update={"id": "x", "source": "sim"})
    )

    assert connector.message("agv-01", "Low battery", severity="warning") is not None
    assert connector.message("x", "Not mine") is None
    assert connector.message("nobody", "Not there") is None
    assert connector.health.snapshot().rejected_total == 2


def test_templates_may_only_use_the_topics_captures() -> None:
    with pytest.raises(ValidationError, match="badge are not captures"):
        MqttInboundConfig.model_validate(
            {"subscriptions": [{"topic": "rtls/{tag}", "mapping": {"id": "{badge}"}}]}
        )


# --- storage locations (ADR-0040) ------------------------------------------------------------


class Sink:
    """Takes states as the location service would: of the codes it knows."""

    def __init__(self, *codes: str) -> None:
        self.known_codes = {("wh", code) for code in codes}
        self.written: list[tuple[str, list[LocationStateEntry], str]] = []
        self.cleared: list[tuple[str, str, str]] = []

    def known(self, map_slug: str, code: str) -> bool:
        return (map_slug, code) in self.known_codes

    def codes(self, map_slug: str) -> list[str]:
        return sorted(code for m, code in self.known_codes if m == map_slug)

    def state(self, map_slug: str, code: str) -> LocationState | None:
        return None

    def submit(
        self, map_slug: str, entries: Sequence[LocationStateEntry], source: str
    ) -> str | None:
        known = [e for e in entries if self.known(map_slug, e.code)]
        self.written.append((map_slug, known, source))
        return None if len(known) == len(entries) else "unknown codes"

    def submit_clear(self, map_slug: str, code: str, source: str) -> str | None:
        self.cleared.append((map_slug, code, source))
        return None


def locations_in(clock: FakeClock, sink: Sink | None) -> MqttInboundConnector:
    settings = MqttInboundConfig.model_validate(
        {
            "subscriptions": [
                {
                    "topic": "wms/{map}/slots/{code}",
                    "remove_on_empty": True,
                    "location": {
                        "map": "{map}",
                        "code": "{code}",
                        "occupancy": "$.state",
                        "items": "$.items",
                    },
                },
                {
                    "topic": "wms/{map}/batch",
                    "each": "$.slots[*]",
                    "location": {"map": "{map}", "code": "$.code", "occupancy": "$.state"},
                },
            ]
        }
    )
    context = replace(make_context(clock), locations=sink)
    return MqttInboundConnector("wms", settings, context, type_name="mqtt-generic")


def test_messages_write_the_state_of_storage_locations(clock: FakeClock) -> None:
    sink = Sink("A-1", "A-2")
    connector = locations_in(clock, sink)

    connector.receive("wms/wh/slots/A-1", b'{"state": "full", "items": [{"article": "SKU-7"}]}')
    connector.receive(
        "wms/wh/batch", b'{"slots": [{"code": "A-2", "state": "empty"}, {"code": "Z-9"}]}'
    )
    connector.receive("wms/wh/slots/A-1", b"")  # a cleared retained message

    (one, two) = sink.written
    assert (one[0], [e.code for e in one[1]], one[1][0].items[0].article, one[2]) == (
        "wh",
        ["A-1"],
        "SKU-7",
        "wms",
    )
    assert [(e.code, e.occupancy) for e in two[1]] == [("A-2", "empty")]
    assert sink.cleared == [("wh", "A-1", "wms")]
    health = connector.health.snapshot()
    assert (health.messages_total, health.rejected_total) == (3, 1)  # Z-9 is no location
    assert store_of(connector).get("A-1") is None  # no entity


def test_without_a_database_locations_are_refused(clock: FakeClock) -> None:
    connector = locations_in(clock, None)
    connector.receive("wms/wh/slots/A-1", b'{"state": "full"}')
    assert connector.health.snapshot().rejected_total == 1


def test_a_bad_location_message_is_refused(clock: FakeClock) -> None:
    sink = Sink("A-1")
    connector = locations_in(clock, sink)
    connector.receive("wms/wh/slots/A-1", b'{"state": "crowded"}')
    assert sink.written == []
    assert connector.health.snapshot().rejected_total == 1


@pytest.mark.parametrize(
    ("subscription", "message"),
    [
        ({"mapping": {"id": "x"}, "location": {"map": "m", "code": "c"}}, "give one of"),
        ({}, "give one of"),
        (
            {"location": {"map": "m", "code": "c"}, "message": {"text": "$.t"}},
            "only with an entity",
        ),
        ({"location": {"map": "m", "code": "{slot}"}}, "slot are not captures"),
        (
            {"assignment": {"external_id": "$.id", "person": "$.p"}, "remove_on_empty": True},
            "not for assignments",
        ),
    ],
)
def test_a_subscription_maps_to_an_entity_or_a_location(
    subscription: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        MqttInboundConfig.model_validate({"subscriptions": [{"topic": "t/{a}", **subscription}]})


class Assignments:
    """Where assignments go: what the connector wrote, as whom."""

    def __init__(self) -> None:
        self.written: list[tuple[str, list[AssignmentEntry]]] = []

    async def push(self, source: str, entries: Sequence[AssignmentEntry]) -> list[str]:
        self.written.append((source, list(entries)))
        return ["S-9: no wb-9 to assign to"] if any(e.external_id == "S-9" for e in entries) else []


async def test_messages_write_assignments_in_order(clock: FakeClock) -> None:
    """ADR-0041: a planning system tells who works where, on its topics."""
    settings = MqttInboundConfig.model_validate(
        {
            "subscriptions": [
                {
                    "topic": "mes/shifts/{bench}",
                    "each": "$.crew[*]",
                    "assignment": {
                        "external_id": "$.id",
                        "person": "$.person",
                        "target": "{bench}",
                        "shift": "$.shift",
                        "date": "$.date",
                        "start": {"path": "$.from", "unit": "ms"},
                        "ended": "$.cancelled",
                    },
                }
            ]
        }
    )
    sink = Assignments()
    context = replace(make_context(clock), assignments=sink)
    connector = MqttInboundConnector("mes", settings, context, type_name="mqtt-generic")
    crew = [
        {"id": "S-1", "person": "HR-21", "shift": "morning", "date": "2026-10-05"},
        {"id": "S-2", "person": "HR-22", "from": 1791108000000},
        {"id": "S-3", "cancelled": True},
    ]
    connector.receive("mes/shifts/wb-a1", json.dumps({"crew": crew}).encode())
    assert await connector.write_assignments() == []
    [(source, entries)] = sink.written
    assert source == "mes"
    assert [(e.external_id, e.ended) for e in entries] == [
        ("S-1", False), ("S-2", False), ("S-3", True)
    ]  # fmt: skip
    assert entries[0].fields == {
        "person_external_id": "HR-21",
        "target": {"kind": "entity", "id": "wb-a1"},
        "shift": "morning",
        "date": "2026-10-05",
    }
    assert entries[1].fields["start"] == datetime(2026, 10, 4, 10, tzinfo=UTC)

    connector.receive(
        "mes/shifts/wb-9", json.dumps({"crew": [{"id": "S-9", "person": "x"}]}).encode()
    )
    assert await connector.write_assignments() == ["S-9: no wb-9 to assign to"]
    assert connector.health.snapshot().rejected_total == 1


# --- outbound --------------------------------------------------------------------------------


def outbound(clock: FakeClock, **config: Any) -> MqttOutboundConnector:
    settings = MqttOutboundConfig.model_validate(
        {
            "events": ["zone.entered", "connector.lost"],
            "publications": [
                {
                    "on": ["zone.entered"],
                    "when": "event.zone.type == 'danger' and entity.kind == 'agv'",
                    "topic": "alerts/{event.zone.id}/{event.entity_id}",
                    "payload": {
                        "entity": "{event.entity_id}",
                        "kind": "{entity.kind}",
                        "battery": "{entity.attributes.battery}",
                        "position": ["{entity.position.x}", "{entity.position.y}"],
                        "text": "{event.entity_id} entered {event.zone.name}",
                    },
                    "qos": 1,
                },
                {
                    "on": ["connector.lost"],
                    "topic": "status/{event.source}/{event.reason}",
                    "retain": True,
                },
                {"topic": "log/{event.type}", "payload": "{event.type} at {event.ts}"},
            ],
            **config,
        }
    )
    return MqttOutboundConnector(
        "mqtt-out", settings, make_context(clock), type_name="mqtt-generic-out"
    )


def put(connector: MqttOutboundConnector, entity_id: str, kind: str) -> None:
    connector.context.ingestor.ingest(
        EntityPatch.model_validate(
            {
                "id": entity_id,
                "source": "sim",
                "kind": kind,
                "position": pos(15, 5),
                "attributes": {"battery": 18},
            }
        )
    )


def test_events_become_topics_and_payloads(clock: FakeClock) -> None:
    connector = outbound(clock)
    put(connector, "agv-05", "agv")
    event = ZoneEntered(ts=clock(), entity_id="agv-05", zone=DANGER)

    [(topic, payload, publication), (log_topic, log_payload, _)] = connector.messages(event)

    assert topic == "alerts/press-area/agv-05"
    assert json.loads(payload) == {
        "entity": "agv-05",
        "kind": "agv",
        "battery": 18,
        "position": [15, 5],
        "text": "agv-05 entered Press area",
    }
    assert (publication.qos, publication.retain) == (1, False)
    assert log_topic == "log/zone.entered"
    assert log_payload == b"zone.entered at 2026-09-26T12:00:00Z"


def test_conditions_filter_publications(clock: FakeClock) -> None:
    connector = outbound(clock)
    put(connector, "person-01", "person")

    produced = connector.messages(ZoneEntered(ts=clock(), entity_id="person-01", zone=DANGER))

    assert [topic for topic, _, _ in produced] == ["log/zone.entered"]


def test_without_a_payload_template_the_event_is_sent_as_json(clock: FakeClock) -> None:
    connector = outbound(clock)
    event = ConnectorLost(ts=clock(), source="sim", reason="down/for+#now")

    [(topic, payload, publication), _] = connector.messages(event)

    assert topic == "status/sim/down_for__now"  # values cannot add levels or wildcards
    assert json.loads(payload) == json.loads(event.model_dump_json())
    assert publication.retain


class FakeClient:
    def __init__(self) -> None:
        self.published: list[tuple[str, bytes, int, bool]] = []

    async def publish(self, topic: str, payload: bytes, *, qos: int, retain: bool) -> None:
        self.published.append((topic, payload, qos, retain))


async def test_handling_publishes_on_the_connection(clock: FakeClock) -> None:
    connector = outbound(clock)
    fake = FakeClient()
    connector._client = fake  # type: ignore[assignment]
    connector._ready = asyncio.Event()
    connector._ready.set()
    put(connector, "agv-05", "agv")

    await connector.handle(ZoneEntered(ts=clock(), entity_id="agv-05", zone=DANGER))

    assert [(t, q) for t, _, q, _ in fake.published] == [
        ("alerts/press-area/agv-05", 1),
        ("log/zone.entered", 0),
    ]


async def test_events_fail_when_the_broker_stays_away(clock: FakeClock) -> None:
    connector = outbound(clock, publish_timeout="10ms")
    connector._ready = asyncio.Event()

    with pytest.raises(ConnectionError, match="not connected"):
        await connector.handle(ConnectorLost(ts=clock(), source="sim"))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"publications": [{"on": ["zone.exited"], "topic": "x"}]}, "add them to the connector"),
        ({"publications": [{"topic": "alerts/#"}]}, "wildcards"),
        ({"publications": [{"topic": "alerts/{event.zone.id"}]}, "unbalanced"),
        ({"publications": [{"topic": "x", "when": "zone.type == 'danger'"}]}, "zone"),
        ({"publications": []}, "at least 1"),
    ],
)
def test_bad_publications_are_refused(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        MqttOutboundConfig.model_validate({"events": ["zone.entered"], **change})


def test_messages_the_client_discards_are_counted_and_told_of_once_a_minute(
    clock: FakeClock,
) -> None:
    connector = inbound(clock)
    for _ in range(3):
        connector.discarded()
    told = [e.message for e in connector.health.log if "discarded" in e.message]
    assert connector.health.snapshot().dropped_total == 3
    assert told == ["messages discarded: the backend cannot keep up (discarded=1)"]
    clock.advance(61)
    connector.discarded()
    told = [e.message for e in connector.health.log if "discarded" in e.message]
    assert told[-1] == "messages discarded: the backend cannot keep up (discarded=4)"
    assert len(told) == 2
