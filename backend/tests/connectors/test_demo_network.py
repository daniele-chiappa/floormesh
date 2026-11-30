"""The demo's network: moves by hand announced on MQTT, WiFi from the demo's access points."""

import json
from pathlib import Path

from floormesh.connectors.envsubst import substitute
from floormesh.connectors.manager import ConnectorsFile
from floormesh.connectors.mqtt_generic import MqttOutboundConfig, MqttOutboundConnector
from floormesh.core.entity import EntityPatch
from floormesh.core.events import EntityUpdated
from tests.connectors.support import make_context
from tests.support import FakeClock, pos

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


def demo_instance(connector_id: str) -> dict[str, object]:
    file = ConnectorsFile.load(DEMO / "connectors.yaml", environ={})
    instance = next(i for i in file.connectors if i.id == connector_id)
    config: dict[str, object] = substitute(instance.config, {})  # the defaults of ${...}
    return config


def test_moves_by_hand_are_announced_and_nothing_else(clock: FakeClock) -> None:
    config = MqttOutboundConfig.model_validate(demo_instance("mqtt-moves"))
    connector = MqttOutboundConnector("mqtt-moves", config, make_context(clock), type_name="x")
    ingestor = connector.context.ingestor
    subscription = ingestor.bus.subscribe(EntityUpdated)
    ingestor.ingest(
        EntityPatch.model_validate(
            {"id": "AP-01", "source": "manual", "kind": "access_point", "position": pos(10, 8)}
        )
    )
    ingestor.ingest(
        EntityPatch.model_validate(
            {
                "id": "AP-01",
                "source": "manual",
                "position": pos(12, 8, t=2),
                "attributes": {"moved_by": "Operator"},
            }
        )
    )
    ingestor.ingest(
        EntityPatch.model_validate({"id": "AP-01", "source": "manual", "status": "offline"})
    )
    ingestor.ingest(
        EntityPatch.model_validate(
            {"id": "agv-01", "source": "sim", "kind": "agv", "position": pos(1, 1)}
        )
    )
    events = subscription.drain()

    produced = [m for event in events for m in connector.messages(event)]

    # The creation and the move (both change the position), not the status nor the AGV.
    assert [topic for topic, _, _ in produced] == [
        "floormesh/demo-plant/moves/access_point/AP-01",
        "floormesh/demo-plant/moves/access_point/AP-01",
    ]
    payload = json.loads(produced[1][1])
    assert payload["x"] == 12.0
    assert payload["moved_by"] == "Operator"


def test_the_demo_agvs_hear_the_demo_access_points() -> None:
    sim = demo_instance("sim")
    assert sim["wifi"] == {
        "access_points": "access_point",
        "hysteresis": 6,
        "candidates": 3,
        "every": "1s",
    }
