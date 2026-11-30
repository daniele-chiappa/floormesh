"""VDA 5050 v2 `state` and `connection` messages, as the specification's examples write them."""

import json
import math
from datetime import UTC, datetime
from typing import Any

import pytest

from floormesh.connectors.vda5050 import (
    Connection,
    Factsheet,
    State,
    Vda5050Config,
    Vda5050Connector,
    Visualization,
    factsheet_to_patch,
    state_to_patch,
    status_of,
    visualization_to_patch,
)
from tests.connectors.support import make_context
from tests.support import FakeClock


def state(**changes: Any) -> dict[str, Any]:
    message: dict[str, Any] = {
        "headerId": 1204,
        "timestamp": "2026-09-26T12:00:03.120Z",
        "version": "2.0.0",
        "manufacturer": "Acme Robotics",
        "serialNumber": "AR-0042",
        "orderId": "order-17",
        "orderUpdateId": 0,
        "lastNodeId": "n12",
        "lastNodeSequenceId": 4,
        "nodeStates": [],
        "edgeStates": [],
        "driving": True,
        "paused": False,
        "operatingMode": "AUTOMATIC",
        "agvPosition": {
            "x": 10.0,
            "y": 2.0,
            "theta": 0.5,
            "mapId": "hall-1",
            "positionInitialized": True,
            "localizationScore": 0.92,
        },
        "velocity": {"vx": 1.1, "vy": 0.0, "omega": 0.0},
        "loads": [{"loadId": "pallet-9", "loadType": "EUR"}],
        "actionStates": [],
        "batteryState": {"batteryCharge": 64.5, "charging": False, "batteryVoltage": 48.2},
        "errors": [],
        "information": [],
        "safetyState": {"eStop": "NONE", "fieldViolation": False},
    }
    message.update(changes)
    return message


CONFIG = Vda5050Config.model_validate(
    {
        "maps": {"hall-1": {"floor": "A1", "offset": [5, 1], "rotation": 90}},
        "tags": ["fleet-acme"],
    }
)


def test_a_state_becomes_an_agv() -> None:
    patch = state_to_patch(State.model_validate(state()), CONFIG, "fleet")

    assert (patch.id, patch.kind, patch.status, patch.tags) == (
        "Acme_Robotics-AR-0042",
        "agv",
        "moving",
        ("fleet-acme",),
    )
    assert patch.position is not None
    # Map frame turned 90° and moved to (5, 1): (10, 2) → (5 - 2, 1 + 10).
    assert (patch.position.x, patch.position.y) == pytest.approx((3.0, 11.0))
    assert patch.position.theta == pytest.approx(0.5 + math.pi / 2)
    assert patch.position.floor == "A1"
    assert patch.position.ts_source == datetime(2026, 9, 26, 12, 0, 3, 120000, tzinfo=UTC)
    assert patch.attributes == {
        "battery": 64.5,
        "charging": False,
        "driving": True,
        "operating_mode": "AUTOMATIC",
        "load": True,
        "loads": ["pallet-9"],
        "order_id": "order-17",
        "last_node_id": "n12",
        "errors": [],
        "e_stop": "NONE",
        "manufacturer": "Acme Robotics",
        "serial_number": "AR-0042",
        "localization_score": 0.92,
        "route": [],
        "route_horizon": [],
    }


def test_the_order_s_nodes_ahead_are_its_route() -> None:
    # ADR-0047: the released nodes, then those on the horizon, as points of the site.
    def node(
        node_id: str, sequence: int, released: bool, x: float | None, map_id: str = "hall-1"
    ) -> dict[str, Any]:
        where = {"x": x, "y": 0.0, "mapId": map_id} if x is not None else None
        return {"nodeId": node_id, "sequenceId": sequence, "released": released,
                "nodePosition": where}  # fmt: skip

    nodes = [
        node("n16", 6, False, 4.0),
        node("n12", 2, True, 1.0),
        node("n14", 4, True, 2.0),
        node("n15", 5, True, None),  # no position: left out
        node("n99", 3, True, 9.0, map_id="hall-9"),  # a map not placed
    ]
    patch = state_to_patch(State.model_validate(state(nodeStates=nodes)), CONFIG, "fleet")

    assert patch.attributes is not None
    # hall-1: offset (5, 1), turned 90°: the map's x is the site's y; on its floor.
    assert patch.attributes["route"] == [[5.0, 2.0, "A1"], [5.0, 3.0, "A1"]]
    assert patch.attributes["route_horizon"] == [[5.0, 5.0, "A1"]]


def test_a_visualization_moves_the_vehicle_only() -> None:
    message = {k: state()[k] for k in ("headerId", "timestamp", "version", "manufacturer",
                                        "serialNumber", "agvPosition")}  # fmt: skip
    patch = visualization_to_patch(Visualization.model_validate(message), CONFIG, "fleet")

    assert patch is not None
    assert patch.position is not None
    assert (patch.position.x, patch.position.y) == pytest.approx((3.0, 11.0))
    assert patch.model_fields_set == {"id", "source", "kind", "position"}  # status kept
    lost = {**message, "agvPosition": {**message["agvPosition"], "positionInitialized": False}}
    assert visualization_to_patch(Visualization.model_validate(lost), CONFIG, "fleet") is None


def test_a_factsheet_tells_the_vehicle_s_size() -> None:
    message = {
        **{
            k: state()[k]
            for k in ("headerId", "timestamp", "version", "manufacturer", "serialNumber")
        },
        "typeSpecification": {
            "seriesName": "Tugger T2",
            "agvKinematic": "DIFF",
            "agvClass": "TUGGER",
            "maxLoadMass": 800,
        },
        "physicalParameters": {
            "speedMin": 0.0,
            "speedMax": 1.5,
            "length": 1.9,
            "width": 0.8,
            "heightMin": 0.3,
            "heightMax": 1.4,
        },
    }
    patch = factsheet_to_patch(Factsheet.model_validate(message), CONFIG, "fleet")

    assert patch.attributes == {
        "size": [1.9, 0.8, 1.4],
        "speed_max": 1.5,
        "series": "Tugger T2",
        "kinematic": "DIFF",
        "agv_class": "TUGGER",
    }
    assert patch.position is None


def test_positions_need_an_initialized_localization_on_a_known_map() -> None:
    lost = state(agvPosition={**state()["agvPosition"], "positionInitialized": False})
    elsewhere = state(agvPosition={**state()["agvPosition"], "mapId": "hall-9"})
    fallback = Vda5050Config.model_validate({"default_floor": "B1"})

    assert state_to_patch(State.model_validate(lost), CONFIG, "fleet").position is None
    assert state_to_patch(State.model_validate(elsewhere), CONFIG, "fleet").position is None
    placed = state_to_patch(State.model_validate(elsewhere), fallback, "fleet").position
    assert placed is not None
    assert (placed.x, placed.y, placed.floor) == (10.0, 2.0, "B1")
    assert (
        state_to_patch(State.model_validate(state(agvPosition=None)), CONFIG, "f").position is None
    )


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"errors": [{"errorType": "noRoute", "errorLevel": "FATAL"}]}, "error"),
        ({"errors": [{"errorType": "lowBattery", "errorLevel": "WARNING"}]}, "moving"),
        ({"safetyState": {"eStop": "MANUAL", "fieldViolation": False}}, "emergency_stop"),
        ({"safetyState": {"eStop": "NONE", "fieldViolation": True}}, "field_violation"),
        ({"paused": True}, "paused"),
        ({"driving": False, "batteryState": {"batteryCharge": 30, "charging": True}}, "charging"),
        ({"driving": False, "operatingMode": "MANUAL"}, "manual"),
        ({"driving": False}, "idle"),
    ],
)
def test_status(changes: dict[str, Any], expected: str) -> None:
    assert status_of(State.model_validate(state(**changes))) == expected


def test_naive_timestamps_are_read_as_utc() -> None:
    parsed = State.model_validate(state(timestamp="2026-09-26T12:00:03"))

    assert parsed.timestamp == datetime(2026, 9, 26, 12, 0, 3, tzinfo=UTC)


def connector(clock: FakeClock) -> Vda5050Connector:
    return Vda5050Connector("fleet", CONFIG, make_context(clock), type_name="vda5050")


def test_the_connector_reads_state_and_connection_topics(clock: FakeClock) -> None:
    fleet = connector(clock)
    store = fleet.context.ingestor.store
    offline = {
        k: v
        for k, v in state().items()
        if k in ("headerId", "timestamp", "version", "manufacturer", "serialNumber")
    }

    fleet.receive("uagv/v2/Acme Robotics/AR-0042/state", json.dumps(state()).encode())
    before = store.get("Acme_Robotics-AR-0042")
    assert before is not None
    moving = before.status
    fleet.receive(
        "uagv/v2/Acme Robotics/AR-0042/connection",
        json.dumps({**offline, "connectionState": "CONNECTIONBROKEN"}).encode(),
    )
    ignored = fleet.receive("uagv/v2/Acme Robotics/AR-0042/order", b"{}")

    after = store.get("Acme_Robotics-AR-0042")
    assert after is not None
    assert (moving, after.status) == ("moving", "offline")
    assert ignored is None
    assert (
        Connection.model_validate({**offline, "connectionState": "ONLINE"}).connectionState
        == "ONLINE"
    )


def test_invalid_states_are_refused_and_counted(clock: FakeClock) -> None:
    fleet = connector(clock)
    broken = state()
    del broken["batteryState"]

    fleet.receive("uagv/v2/Acme/1/state", json.dumps(broken).encode())
    fleet.receive("uagv/v2/Acme/1/state", b"not json")

    health = fleet.health.snapshot()
    assert (health.messages_total, health.rejected_total) == (2, 2)
    assert (
        "batteryState" in (health.last_error or "") or "json" in (health.last_error or "").lower()
    )


def test_the_entity_id_template() -> None:
    custom = Vda5050Config.model_validate({"id": "agv:{serial_number}"})

    assert custom.entity_id("Acme", "AR/42 #1") == "agv:AR_42__1"


class Broker:
    """What the connector publishes, as the broker gets it."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any], int]] = []

    async def publish(self, topic: str, payload: bytes, qos: int = 0) -> None:
        self.sent.append((topic, json.loads(payload), qos))


def vehicle(clock: FakeClock, **config: Any) -> tuple[Vda5050Connector, Any]:
    settings = CONFIG.model_copy(update=config)
    connector = Vda5050Connector("fleet", settings, make_context(clock), type_name="vda5050")
    connector.receive("uagv/v2/Acme Robotics/AR-0042/state", json.dumps(state()).encode())
    entity = connector.context.ingestor.store.get("Acme_Robotics-AR-0042")
    assert entity is not None
    return connector, entity


ORDER: dict[str, Any] = {
    "orderId": "o-1",
    "orderUpdateId": 0,
    "nodes": [
        {"nodeId": "n1", "sequenceId": 0, "released": True, "actions": []},
        {"nodeId": "n2", "sequenceId": 2, "released": True, "actions": [],
         "nodePosition": {"x": 3, "y": 1, "mapId": "hall-1"}},
    ],
    "edges": [{"edgeId": "e1", "sequenceId": 1, "released": True, "startNodeId": "n1",
               "endNodeId": "n2", "actions": []}],
}  # fmt: skip


async def test_commands_are_refused_unless_the_instance_allows_them(clock: FakeClock) -> None:
    connector, entity = vehicle(clock)
    connector._mqtt = Broker()

    outcome, said = await connector.command(entity, "stop", {})

    assert outcome == "refused"
    assert "commands: true" in (said or "")
    assert connector._mqtt.sent == []


async def test_instant_actions_go_to_the_vehicle(clock: FakeClock) -> None:
    # ADR-0047: the sample widget's Stop, Resume and Cancel its order.
    connector, entity = vehicle(clock, commands=True)
    broker = connector._mqtt = Broker()

    results = [
        await connector.command(entity, name, {}) for name in ("stop", "resume", "cancel_order")
    ]

    assert [outcome for outcome, _ in results] == ["accepted"] * 3
    topics = {topic for topic, _, _ in broker.sent}
    assert topics == {"uagv/v2/Acme Robotics/AR-0042/instantActions"}
    actions = [message["actions"][0] for _, message, _ in broker.sent]
    assert [a["actionType"] for a in actions] == ["startPause", "stopPause", "cancelOrder"]
    assert all(a["blockingType"] == "HARD" for a in actions)
    headers = [(m["headerId"], m["manufacturer"], m["serialNumber"]) for _, m, _ in broker.sent]
    assert headers == [(1, "Acme Robotics", "AR-0042"), (2, "Acme Robotics", "AR-0042"),
                       (3, "Acme Robotics", "AR-0042")]  # fmt: skip
    assert all(qos == 1 for _, _, qos in broker.sent)


async def test_an_order_is_checked_then_sent(clock: FakeClock) -> None:
    connector, entity = vehicle(clock, commands=True)
    broker = connector._mqtt = Broker()
    astray = {**ORDER, "edges": [{**ORDER["edges"][0], "endNodeId": "n9"}]}

    refused = await connector.command(entity, "order", {"order": astray})
    sent = await connector.command(entity, "order", {"order": ORDER})
    unknown = await connector.command(entity, "dance", {})

    assert refused[0] == "refused"
    assert "does not join the nodes around it" in (refused[1] or "")
    assert sent == ("accepted", "order o-1 (0) sent")
    [(topic, message, _)] = broker.sent
    assert topic == "uagv/v2/Acme Robotics/AR-0042/order"
    assert message["orderId"] == "o-1"
    assert message["nodes"][1]["nodePosition"] == {"x": 3, "y": 1, "mapId": "hall-1"}  # as given
    assert unknown == ("refused", "no VDA 5050 command 'dance'")


async def test_without_the_broker_nothing_is_sent(clock: FakeClock) -> None:
    connector, entity = vehicle(clock, commands=True)

    assert await connector.command(entity, "stop", {}) == (
        "refused",
        "not connected to the broker",
    )
