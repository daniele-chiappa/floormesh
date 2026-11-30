"""The MQTT connectors against a real broker (Mosquitto in the dev stack and in CI)."""

import asyncio
import json
import secrets
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest

from floormesh.connectors.base import Connector
from floormesh.connectors.mqtt import BrokerConfig, client
from floormesh.connectors.mqtt_generic import (
    MqttInboundConfig,
    MqttInboundConnector,
    MqttOutboundConfig,
    MqttOutboundConnector,
)
from floormesh.connectors.vda5050 import Vda5050Config, Vda5050Connector
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.events import ZoneEntered, ZoneRef
from floormesh.core.state import EntityStore
from tests.connectors.support import make_context
from tests.connectors.test_vda5050 import state
from tests.connectors.test_webhook_out import MemoryOutbox
from tests.support import FakeClock, pos


@pytest.fixture
def run() -> str:
    """A topic prefix of this test's own."""
    return f"test-{secrets.token_hex(4)}"


async def wait_for(condition: Callable[[], bool], seconds: float = 5.0) -> None:
    for _ in range(int(seconds / 0.02)):
        if condition():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("the condition was not met in time")


async def publish(broker: BrokerConfig, topic: str, payload: str | bytes) -> None:
    async with client(broker, f"publisher-{secrets.token_hex(4)}") as mqtt:
        await mqtt.publish(topic, payload, qos=1)


def get(store: EntityStore, entity_id: str) -> Entity:
    entity = store.get(entity_id)
    assert entity is not None, entity_id
    return entity


def moved_to(store: EntityStore, entity_id: str, x: float) -> bool:
    entity = store.get(entity_id)
    return entity is not None and entity.position is not None and entity.position.x == x


async def started(connector: Connector[Any]) -> None:
    await connector.start()
    await wait_for(lambda: connector.health.state == "connected")


async def test_a_message_published_by_hand_creates_an_entity(
    mqtt_broker: BrokerConfig, run: str, clock: FakeClock
) -> None:
    """Criterion 5: `mosquitto_pub` on the entity topic puts the entity on the map."""
    config = MqttInboundConfig.model_validate(
        {
            "broker": mqtt_broker,
            "subscriptions": [
                {
                    "topic": f"{run}/entities/{{kind}}/{{id}}",
                    "qos": 1,
                    "mapping": {
                        "id": "{id}",
                        "kind": "{kind}",
                        "position": {"x": "$.x", "y": "$.y", "floor": "A1"},
                        "status": "$.status",
                    },
                }
            ],
        }
    )
    connector = MqttInboundConnector(
        f"in-{run}", config, make_context(clock), type_name="mqtt-generic"
    )
    store = connector.context.ingestor.store
    await started(connector)
    try:
        await publish(
            mqtt_broker,
            f"{run}/entities/forklift/fork-01",
            '{"x": 20, "y": 12, "status": "moving"}',
        )
        await wait_for(lambda: store.get("fork-01") is not None)
        await publish(mqtt_broker, f"{run}/entities/forklift/fork-01", '{"x": 22, "y": 12}')
        await wait_for(lambda: moved_to(store, "fork-01", 22))
    finally:
        await connector.stop()

    entity = get(store, "fork-01")
    assert (entity.kind, entity.status, entity.source) == ("forklift", "moving", f"in-{run}")
    assert connector.health.snapshot().messages_total == 2


async def test_zone_events_are_republished(
    mqtt_broker: BrokerConfig, run: str, clock: FakeClock
) -> None:
    """Criterion 6: an AGV entering a danger zone is announced on MQTT."""
    config = MqttOutboundConfig.model_validate(
        {
            "broker": mqtt_broker,
            "events": ["zone.entered"],
            "publications": [
                {
                    "when": "event.zone.type == 'danger'",
                    "topic": f"{run}/alerts/{{event.zone.id}}/{{event.entity_id}}",
                    "payload": {
                        "entity": "{event.entity_id}",
                        "kind": "{entity.kind}",
                        "x": "{entity.position.x}",
                    },
                    "qos": 1,
                }
            ],
        }
    )
    connector = MqttOutboundConnector(
        f"out-{run}", config, make_context(clock), type_name="mqtt-generic-out"
    )
    context = connector.context
    context.ingestor.ingest(EntityPatch(id="agv-05", source="sim", kind="agv", position=pos(15, 5)))
    async with client(mqtt_broker, f"listener-{run}") as listener:
        await listener.subscribe(f"{run}/alerts/#", qos=1)
        await started(connector)
        try:
            safe = ZoneRef(id="picking-area", type="picking")
            danger = ZoneRef(id="press-area", type="danger", name="Press area")
            context.bus.publish(ZoneEntered(ts=clock(), entity_id="agv-05", zone=safe))
            context.bus.publish(ZoneEntered(ts=clock(), entity_id="agv-05", zone=danger))
            async with asyncio.timeout(5):
                message = await anext(aiter(listener.messages))
        finally:
            await connector.stop()

    assert str(message.topic) == f"{run}/alerts/press-area/agv-05"
    assert json.loads(bytes(message.payload)) == {"entity": "agv-05", "kind": "agv", "x": 15}
    assert connector.health.snapshot().messages_total == 2  # both handled, one published


async def test_at_least_once_a_publication_waits_in_the_outbox_for_the_broker(
    mqtt_broker: BrokerConfig, run: str, clock: FakeClock
) -> None:
    """Events other than alarms' notifications, delivered at least once."""
    config = MqttOutboundConfig.model_validate(
        {
            "broker": mqtt_broker,
            "events": ["zone.entered"],
            "delivery": "at-least-once",
            "publications": [
                {"topic": f"{run}/in/{{event.zone.id}}", "payload": {"who": "{event.entity_id}"}}
            ],
        }
    )
    outbox = MemoryOutbox(clock)
    connector = MqttOutboundConnector(
        f"out-{run}", config, replace(make_context(clock), outbox=outbox),
        type_name="mqtt-generic-out",
    )  # fmt: skip
    send = connector.send
    away = [ConnectionError("not connected to the broker")]

    async def flaky(message: dict[str, Any], delivery: str, event_type: str) -> None:
        if away:  # the broker away for the first try
            raise away.pop()
        await send(message, delivery, event_type)

    connector.send = flaky  # type: ignore[method-assign]
    async with client(mqtt_broker, f"listener-{run}") as listener:
        await listener.subscribe(f"{run}/in/#", qos=1)
        await started(connector)
        try:
            zone = ZoneRef(id="press-area", type="danger")
            connector.context.bus.publish(ZoneEntered(ts=clock(), entity_id="agv-05", zone=zone))
            await wait_for(lambda: bool(outbox.rows) and outbox.rows[0].get("error") is not None)
            [row] = outbox.rows
            assert (row["state"], row["attempts"]) == ("pending", 1)
            assert row["message"]["topic"] == f"{run}/in/press-area"  # as the event left it

            clock.now = row["due"]  # the retry, when due
            connector._wake.set()
            async with asyncio.timeout(5):
                message = await anext(aiter(listener.messages))
            await wait_for(lambda: row["state"] == "delivered")
        finally:
            await connector.stop()

    assert str(message.topic) == f"{run}/in/press-area"
    assert json.loads(bytes(message.payload)) == {"who": "agv-05"}
    assert row["attempts"] == 2


async def test_vda5050_states_over_mqtt(
    mqtt_broker: BrokerConfig, run: str, clock: FakeClock
) -> None:
    config = Vda5050Config.model_validate(
        {"broker": mqtt_broker, "interface": run, "maps": {"hall-1": {"floor": "A1"}}}
    )
    connector = Vda5050Connector(f"fleet-{run}", config, make_context(clock), type_name="vda5050")
    store = connector.context.ingestor.store
    await started(connector)
    try:
        await publish(
            mqtt_broker, f"{run}/v2/Acme/AR-0042/state", json.dumps(state(manufacturer="Acme"))
        )
        await wait_for(lambda: store.get("Acme-AR-0042") is not None)
    finally:
        await connector.stop()

    agv = get(store, "Acme-AR-0042")
    assert (agv.kind, agv.status, agv.attributes["battery"]) == ("agv", "moving", 64.5)


async def test_an_unreachable_broker_is_reported_and_retried(clock: FakeClock) -> None:
    broker = BrokerConfig(host="127.0.0.1", port=1)
    inbound = MqttInboundConnector(
        "in",
        MqttInboundConfig.model_validate(
            {"broker": broker, "subscriptions": [{"topic": "x/{id}", "mapping": {"id": "{id}"}}]}
        ),
        make_context(clock),
        type_name="mqtt-generic",
    )
    outbound = MqttOutboundConnector(
        "out",
        MqttOutboundConfig.model_validate(
            {"broker": broker, "events": ["zone.entered"], "publications": [{"topic": "x"}]}
        ),
        make_context(clock),
        type_name="mqtt-generic-out",
    )
    inbound.restart_delay = 60
    await inbound.start()
    await outbound.start()
    try:
        await wait_for(lambda: inbound.health.state == outbound.health.state == "error")
    finally:
        await inbound.stop()
        await outbound.stop()

    assert inbound.health.last_error is not None
    assert outbound.health.last_error is not None
    assert "MqttError" in outbound.health.last_error
