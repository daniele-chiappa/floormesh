"""The demo's doors (ADR-0022): their devices published by hand, and alarms announced on MQTT."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from floormesh.connectors.envsubst import substitute
from floormesh.connectors.manager import ConnectorsFile
from floormesh.connectors.mapping import EntityMapping, MessageContext
from floormesh.connectors.mqtt_generic import MqttOutboundConfig, MqttOutboundConnector
from floormesh.core.events import DoorClosed, DoorFault, DoorForced
from tests.connectors.support import make_context
from tests.support import FakeClock

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"
AT = datetime(2026, 9, 28, 10, 0, tzinfo=UTC)


def demo_instance(connector_id: str) -> dict[str, object]:
    file = ConnectorsFile.load(DEMO / "connectors.yaml", environ={})
    instance = next(i for i in file.connectors if i.id == connector_id)
    config: dict[str, object] = substitute(instance.config, {})  # the defaults of ${...}
    return config


def test_forced_and_stuck_doors_are_announced_and_nothing_else(clock: FakeClock) -> None:
    config = MqttOutboundConfig.model_validate(demo_instance("mqtt-doors"))
    connector = MqttOutboundConnector("mqtt-doors", config, make_context(clock), type_name="x")
    bay = {"entity_id": "bay-1", "kind": "sectional_door", "ts": AT}

    forced = connector.messages(
        DoorForced.model_validate({**bay, "status": "forced", "previous": "closed"})
    )
    fault = connector.messages(
        DoorFault.model_validate({**bay, "status": "fault", "previous": "opening"})
    )

    assert [topic for topic, _, _ in forced + fault] == [
        "floormesh/demo-plant/doors/bay-1/door.forced",
        "floormesh/demo-plant/doors/bay-1/door.fault",
    ]
    assert json.loads(forced[0][1]) == {
        "event": "door.forced",
        "door": "bay-1",
        "kind": "sectional_door",
        "status": "forced",
        "previous": "closed",
        "at": "2026-09-28T10:00:00Z",
    }
    assert set(config.events) == {"door.forced", "door.fault"}  # not every opening and closing
    assert DoorClosed.model_fields["type"].default not in config.events


def test_door_devices_publish_their_readings_by_hand() -> None:
    subscriptions: Any = demo_instance("mqtt-in")["subscriptions"]
    mapping = EntityMapping.model_validate(subscriptions[0]["mapping"])
    captures = {"kind": "actuator", "id": "BAY-PISTON"}
    message = {"x": 59, "y": 22, "position": 0.4, "moving": "opening"}

    patch = mapping.patch(
        MessageContext(message, captures, "floormesh/demo-plant/entities/actuator/BAY-PISTON"),
        source="mqtt-in",
        now=AT,
    )

    assert patch.attributes == {"position": 0.4, "moving": "opening"}
    stopped = mapping.patch(
        MessageContext({"moving": None}, captures, "t"), source="mqtt-in", now=AT
    )
    assert stopped.attributes == {"moving": None}  # an explicit null clears it
