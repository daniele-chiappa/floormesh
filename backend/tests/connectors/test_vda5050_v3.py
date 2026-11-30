"""VDA 5050 3.0 messages, read as 2.x's where they say the same (iteration 21): written
here from the 3.0 JSON schemas (github.com/VDA5050/VDA5050, `json_schemas/`)."""

import json
import math
from dataclasses import replace
from typing import Any

import pytest
from pydantic import ValidationError

from floormesh.connectors.vda5050 import (
    Factsheet3,
    State3,
    Vda5050Config,
    Vda5050Connector,
    VdaOrder,
    Visualization3,
    factsheet_to_patch,
    major_of,
    state_to_patch,
    status_of,
    visualization_to_patch,
)
from floormesh.core.entity import Entity
from floormesh.mapping.manifest import Profile
from tests.connectors.support import make_context
from tests.connectors.test_crew import Routes
from tests.support import FakeClock

HEADER: dict[str, Any] = {
    "headerId": 31,
    "timestamp": "2026-11-13T09:30:00.250Z",
    "version": "3.0.0",
    "manufacturer": "Acme Robotics",
    "serialNumber": "AR-0300",
}


def state(**changes: Any) -> dict[str, Any]:
    message: dict[str, Any] = {
        **HEADER,
        "orderId": "order-3",
        "orderUpdateId": 0,
        "lastNodeId": "n4",
        "lastNodeSequenceId": 2,
        "nodeStates": [
            {
                "nodeId": "n6",
                "sequenceId": 4,
                "released": True,
                "nodePosition": {"x": 12.0, "y": 2.0, "mapId": "hall-1"},
            },
        ],
        "edgeStates": [],
        "driving": True,
        "paused": False,
        "operatingMode": "AUTOMATIC",
        "mobileRobotPosition": {
            "x": 10.0,
            "y": 2.0,
            "theta": 0.5,
            "mapId": "hall-1",
            "localized": True,
            "localizationScore": 0.9,
            "deviationRange": 0.05,
        },
        "loads": [{"loadId": "box-1"}],
        "actionStates": [],
        "instantActionStates": [],
        "powerSupply": {
            "stateOfCharge": 71.0,
            "charging": False,
            "batteryVoltage": 24.1,
            "batteryHealth": 96,
            "range": 5400,
        },
        "errors": [],
        "safetyState": {"activeEmergencyStop": "NONE", "fieldViolation": False},
    }
    message.update(changes)
    return message


CONFIG = Vda5050Config.model_validate(
    {"maps": {"hall-1": {"floor": "A1", "offset": [5, 1], "rotation": 90}}}
)


def test_a_3_0_state_is_read_as_a_2_x_one_and_says_what_2_x_does_not() -> None:
    message = State3.model_validate(state())
    patch = state_to_patch(message.common(), CONFIG, "fleet", message.said())

    assert (patch.id, patch.kind, patch.status) == ("Acme_Robotics-AR-0300", "agv", "moving")
    assert patch.position is not None
    assert (patch.position.x, patch.position.y) == pytest.approx((3.0, 11.0))
    assert patch.position.theta == pytest.approx(0.5 + math.pi / 2)
    assert patch.position.floor == "A1"
    assert patch.attributes == {
        "battery": 71.0,
        "charging": False,
        "driving": True,
        "operating_mode": "AUTOMATIC",
        "load": True,
        "loads": ["box-1"],
        "order_id": "order-3",
        "last_node_id": "n4",
        "errors": [],
        "e_stop": "NONE",
        "manufacturer": "Acme Robotics",
        "serial_number": "AR-0300",
        "localization_score": 0.9,
        "route": [[3.0, 13.0, "A1"]],
        "route_horizon": [],
        "protocol_version": "3.0.0",
        "error_level": None,
        "battery_health": 96,
        "range": 5400,
        "deviation_range": 0.05,
    }


def test_an_order_through_an_elevator_says_its_nodes_floors() -> None:
    # Iteration 21: the order goes from hall-1 (A1) to hall-2 (B1), by an elevator.
    config = Vda5050Config.model_validate(
        {"maps": {**CONFIG.model_dump()["maps"], "hall-2": {"floor": "B1"}}}
    )

    def node(sequence: int, x: float, map_id: str, released: bool = True) -> dict[str, Any]:
        where = {"x": x, "y": 2.0, "mapId": map_id}
        return {"nodeId": f"n{sequence}", "sequenceId": sequence, "released": released,
                "nodePosition": where}  # fmt: skip

    nodes = [node(2, 12, "hall-1"), node(4, 12, "hall-2"), node(6, 15, "hall-2", False)]
    message = State3.model_validate(state(nodeStates=nodes))
    patch = state_to_patch(message.common(), config, "fleet", message.said())

    assert patch.attributes is not None
    assert patch.attributes["route"] == [[3.0, 13.0, "A1"], [12.0, 2.0, "B1"]]
    assert patch.attributes["route_horizon"] == [[15.0, 2.0, "B1"]]


def test_a_position_not_localized_is_not_placed() -> None:
    lost = state(mobileRobotPosition={**state()["mobileRobotPosition"], "localized": False})
    message = State3.model_validate(lost)

    assert state_to_patch(message.common(), CONFIG, "fleet", message.said()).position is None


def errors(*levels: str) -> list[dict[str, str]]:
    return [{"errorType": f"e-{level.lower()}", "errorLevel": level} for level in levels]


@pytest.mark.parametrize(
    ("changes", "expected", "level"),
    [
        ({"errors": errors("CRITICAL")}, "error", "CRITICAL"),  # it may not drive on
        ({"errors": errors("WARNING", "FATAL", "URGENT")}, "error", "FATAL"),
        ({"errors": errors("URGENT", "WARNING")}, "moving", "URGENT"),  # it goes on
        ({"safetyState": {"activeEmergencyStop": "REMOTE", "fieldViolation": False}},
         "emergency_stop", None),
        ({"driving": False, "operatingMode": "INTERVENED"}, "manual", None),
        ({"driving": False, "operatingMode": "TEACH_IN"}, "manual", None),
        ({"driving": False, "operatingMode": "STARTUP"}, "starting", None),
        ({"driving": False, "operatingMode": "SEMIAUTOMATIC"}, "idle", None),
    ],
)  # fmt: skip
def test_3_0_s_levels_and_modes(changes: dict[str, Any], expected: str, level: str | None) -> None:
    message = State3.model_validate(state(**changes))

    assert status_of(message.common()) == expected
    assert message.said()["error_level"] == level


def test_a_3_0_visualization_moves_the_vehicle() -> None:
    message = {
        **HEADER,
        "referenceStateHeaderId": 30,
        "mobileRobotPosition": state()["mobileRobotPosition"],
        "velocity": {"vx": 0.8},
    }
    patch = visualization_to_patch(Visualization3.model_validate(message).common(), CONFIG, "f")

    assert patch is not None
    assert patch.position is not None
    assert (patch.position.x, patch.position.y) == pytest.approx((3.0, 11.0))


def test_a_3_0_factsheet_tells_the_vehicle_s_size_and_kind() -> None:
    message = {
        **HEADER,
        "typeSpecification": {
            "seriesName": "Carrier C3",
            "mobileRobotKinematics": "DIFFERENTIAL",
            "mobileRobotClass": "CARRIER",
            "maximumLoadMass": 300,
            "localizationTypes": ["NATURAL"],
            "navigationTypes": ["AUTONOMOUS"],
        },
        "physicalParameters": {
            "minimumSpeed": 0.0,
            "maximumSpeed": 1.2,
            "maximumAcceleration": 0.5,
            "maximumDeceleration": 0.8,
            "minimumHeight": 0.3,
            "maximumHeight": 0.4,
            "width": 0.6,
            "length": 0.9,
        },
    }
    sheet = Factsheet3.model_validate(message)
    patch = factsheet_to_patch(sheet.common(), CONFIG, "fleet", {"protocol_version": "3.0.0"})

    assert patch.attributes == {
        "size": [0.9, 0.6, 0.4],
        "speed_max": 1.2,
        "series": "Carrier C3",
        "kinematic": "DIFFERENTIAL",
        "agv_class": "CARRIER",
        "protocol_version": "3.0.0",
    }


@pytest.mark.parametrize(
    ("topic_major", "version", "major"),
    [
        ("v3", "2.0.0", "v3"),  # the topic says
        ("v2", "3.0.0", "v2"),
        ("2", "3.0.0", "v3"),  # else the message
        (None, "3.1.2", "v3"),
        (None, "2.1.0", "v2"),
        (None, None, "v2"),
    ],
)
def test_which_vda_5050_a_message_is(
    topic_major: str | None, version: str | None, major: str
) -> None:
    assert major_of(topic_major, version) == major


def connector(clock: FakeClock, **config: Any) -> Vda5050Connector:
    settings = Vda5050Config.model_validate({**CONFIG.model_dump(), **config})
    return Vda5050Connector("fleet", settings, make_context(clock), type_name="vda5050")


def test_an_instance_of_both_versions_reads_each_as_its_topic_says(clock: FakeClock) -> None:
    fleet = connector(clock, major_version="any")
    store = fleet.context.ingestor.store
    old = {
        **state(),
        "version": "2.0.0",
        "serialNumber": "AR-0042",
        "agvPosition": {"x": 1, "y": 1, "theta": 0, "mapId": "hall-1", "positionInitialized": True},
        "batteryState": {"batteryCharge": 50, "charging": False},
        "safetyState": {"eStop": "NONE", "fieldViolation": False},
    }  # fmt: skip

    assert set(fleet.topics.values()) >= {"uagv/{major}/{manufacturer}/{serial}/state"}
    fleet.receive("uagv/v3/Acme Robotics/AR-0300/state", json.dumps(state()).encode())
    fleet.receive("uagv/v2/Acme Robotics/AR-0042/state", json.dumps(old).encode())
    hibernating = {**HEADER, "connectionState": "HIBERNATING"}
    fleet.receive("uagv/v3/Acme Robotics/AR-0300/connection", json.dumps(hibernating).encode())

    new_one, old_one = store.get("Acme_Robotics-AR-0300"), store.get("Acme_Robotics-AR-0042")
    assert new_one is not None
    assert old_one is not None
    assert new_one.status == "hibernating"
    assert new_one.attributes["protocol_version"] == "3.0.0"
    assert old_one.attributes["battery"] == 50
    assert "protocol_version" not in old_one.attributes  # a 2.x vehicle as it always was
    assert fleet.health.snapshot().rejected_total == 0


def test_a_3_0_instance_on_its_topics(clock: FakeClock) -> None:
    fleet = connector(clock, interface="vda5050", major_version="v3")
    broken = {**HEADER, "connectionState": "CONNECTION_BROKEN"}

    fleet.receive("vda5050/v3/Acme Robotics/AR-0300/state", json.dumps(state()).encode())
    fleet.receive("vda5050/v3/Acme Robotics/AR-0300/connection", json.dumps(broken).encode())
    two = fleet.receive("vda5050/v2/Acme Robotics/AR-0300/state", json.dumps(state()).encode())

    vehicle = fleet.context.ingestor.store.get("Acme_Robotics-AR-0300")
    assert vehicle is not None
    assert vehicle.status == "offline"
    assert two is None  # not its topics


class Broker:
    """What the connector publishes, as the broker gets it."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []

    async def publish(self, topic: str, payload: bytes, qos: int = 0) -> None:
        self.sent.append((topic, json.loads(payload)))


OLD = {
    **state(),
    "version": "2.0.0",
    "serialNumber": "AR-0042",
    "agvPosition": {"x": 1, "y": 1, "theta": 0, "mapId": "hall-1", "positionInitialized": True},
    "batteryState": {"batteryCharge": 50, "charging": False},
    "safetyState": {"eStop": "NONE", "fieldViolation": False},
}  # fmt: skip
"""A 2.x vehicle's state."""


def fleet_of_both(clock: FakeClock, **changes: Any) -> tuple[Vda5050Connector, Broker]:
    """An instance of both versions, its 3.0 vehicle AR-0300 and its 2.x one AR-0042."""
    fleet = connector(clock, major_version="any", commands=True)
    fleet.receive("uagv/v3/Acme Robotics/AR-0300/state", json.dumps(state(**changes)).encode())
    fleet.receive("uagv/v2/Acme Robotics/AR-0042/state", json.dumps(OLD).encode())
    broker = Broker()
    fleet._mqtt = broker
    return fleet, broker


def vehicle(fleet: Vda5050Connector, serial: str) -> Entity:
    found = fleet.context.ingestor.store.get(f"Acme_Robotics-{serial}")
    assert found is not None
    return found


ORDER: dict[str, Any] = {
    "orderId": "o-3",
    "orderUpdateId": 0,
    "nodes": [
        {"nodeId": "n1", "sequenceId": 0, "released": True},
        {"nodeId": "n2", "sequenceId": 2, "released": True,
         "nodePosition": {"x": 3, "y": 1, "mapId": "hall-1"}},
    ],
    "edges": [{"edgeId": "e1", "sequenceId": 1, "released": True}],
}  # fmt: skip
"""Written once, as 3.0 has it: its edges without the nodes they join, nothing without
actions."""


async def test_each_vehicle_is_told_in_its_own_version(clock: FakeClock) -> None:
    fleet, broker = fleet_of_both(clock)

    for serial in ("AR-0300", "AR-0042"):
        stop = await fleet.command(vehicle(fleet, serial), "stop", {})
        order = await fleet.command(vehicle(fleet, serial), "order", {"order": ORDER})
        assert (stop[0], order) == ("accepted", ("accepted", "order o-3 (0) sent"))

    (new_stop, new_order, old_stop, old_order) = broker.sent
    assert new_stop[0] == "uagv/v3/Acme Robotics/AR-0300/instantActions"
    assert new_stop[1]["version"] == "3.0.0"
    assert new_stop[1]["actions"][0]["blockingType"] == "NONE"  # 3.0's instant actions
    assert new_order[0] == "uagv/v3/Acme Robotics/AR-0300/order"
    assert new_order[1]["version"] == "3.0.0"
    assert new_order[1]["edges"] == [
        {"edgeId": "e1", "sequenceId": 1, "released": True, "actions": []}
    ]
    assert [node["actions"] for node in new_order[1]["nodes"]] == [[], []]
    assert new_order[1]["nodes"][1]["nodePosition"] == {"x": 3, "y": 1, "mapId": "hall-1"}
    # The 2.x vehicle as always: HARD, 2.0.0, and edges saying their nodes.
    assert old_stop[0] == "uagv/v2/Acme Robotics/AR-0042/instantActions"
    assert (old_stop[1]["version"], old_stop[1]["actions"][0]["blockingType"]) == ("2.0.0", "HARD")
    assert old_order[0] == "uagv/v2/Acme Robotics/AR-0042/order"
    assert old_order[1]["version"] == "2.0.0"
    assert old_order[1]["edges"] == [
        {"edgeId": "e1", "sequenceId": 1, "released": True, "startNodeId": "n1",
         "endNodeId": "n2", "actions": []}
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("edge", "problem"),
    [
        ({"startNodeId": "n1"}, None),  # what it says is checked
        ({"startNodeId": "n1", "endNodeId": "n2"}, None),
        ({"endNodeId": "n9"}, "does not join the nodes around it"),
        ({"sequenceId": 3}, "has no node on each side"),
    ],
)
def test_an_order_s_edges_with_or_without_their_nodes(
    edge: dict[str, Any], problem: str | None
) -> None:
    order = {**ORDER, "edges": [{**ORDER["edges"][0], **edge}]}

    if problem is None:
        assert VdaOrder.model_validate(order).written("v3")["edges"][0].keys() == {
            "edgeId", "sequenceId", "released", "actions"
        }  # fmt: skip
    else:
        with pytest.raises(ValidationError, match=problem):
            VdaOrder.model_validate(order)


@pytest.mark.parametrize(
    ("mode", "command", "refused"),
    [
        ("INTERVENED", "cancel_order", None),  # fleet control may still cancel its order
        ("INTERVENED", "stop", "is in INTERVENED mode, where VDA 5050 3.0 takes only cancelOrder"),
        ("INTERVENED", "order", "takes only cancelOrder"),
        ("MANUAL", "cancel_order", "no orders and no instant actions"),
        ("SERVICE", "stop", "is in SERVICE mode"),
        ("TEACH_IN", "order", "is in TEACH_IN mode"),
        ("SEMIAUTOMATIC", "order", None),
        ("STARTUP", "stop", None),
    ],
)
async def test_what_3_0_lets_fleet_control_send_in_each_mode(
    clock: FakeClock, mode: str, command: str, refused: str | None
) -> None:
    fleet, broker = fleet_of_both(clock, operatingMode=mode, driving=False)
    args = {"order": ORDER} if command == "order" else {}

    outcome, said = await fleet.command(vehicle(fleet, "AR-0300"), command, args)

    if refused is None:
        assert outcome == "accepted"
        assert len(broker.sent) == 1
    else:
        assert outcome == "refused"
        assert refused in (said or "")
        assert broker.sent == []


async def test_a_2_x_vehicle_is_sent_its_commands_in_any_mode(clock: FakeClock) -> None:
    fleet = connector(clock, major_version="any", commands=True)
    manual = {**OLD, "operatingMode": "MANUAL"}
    fleet.receive("uagv/v2/Acme Robotics/AR-0042/state", json.dumps(manual).encode())
    fleet._mqtt = Broker()

    assert (await fleet.command(vehicle(fleet, "AR-0042"), "stop", {}))[0] == "accepted"


TUGGER = Profile(id="tugger", width=0.8, length=1.2)


class Maps(Routes):
    """Floor A1's map has the tugger; B1's has no vehicles."""

    def profile(self, floor: str, name: str | None) -> Profile:
        if floor == "A1" and name == "tugger":
            return TUGGER
        raise LookupError(f"no profile {name!r} on floor {floor!r}")


def factsheet(length: float, width: float) -> bytes:
    physical = {
        "minimumSpeed": 0.0, "maximumSpeed": 1.2, "maximumAcceleration": 0.5,
        "maximumDeceleration": 0.8, "minimumHeight": 0.3, "maximumHeight": 0.4,
        "width": width, "length": length,
    }  # fmt: skip
    kind = {"seriesName": "C3", "mobileRobotKinematics": "DIFFERENTIAL",
            "mobileRobotClass": "CARRIER", "maximumLoadMass": 300,
            "localizationTypes": ["NATURAL"], "navigationTypes": ["AUTONOMOUS"]}  # fmt: skip
    message = {**HEADER, "typeSpecification": kind, "physicalParameters": physical}
    return json.dumps(message).encode()


def test_a_fleet_s_profile_and_whether_its_vehicles_fit_it(clock: FakeClock) -> None:
    maps = {**CONFIG.model_dump()["maps"], "hall-2": {"floor": "B1"}}
    settings = Vda5050Config.model_validate(
        {"maps": maps, "major_version": "v3", "profile": "tugger"}
    )
    context = replace(make_context(clock), navigation=Maps())
    fleet = Vda5050Connector("fleet", settings, context, type_name="vda5050")
    base = "uagv/v3/Acme Robotics/AR-0300"

    def attributes() -> dict[str, Any]:
        return dict(vehicle(fleet, "AR-0300").attributes)

    def warnings() -> list[str]:
        return [entry.message for entry in fleet.health.log if entry.level == "warning"]

    fleet.receive(f"{base}/state", json.dumps(state()).encode())
    assert attributes()["profile"] == "tugger"
    assert "fits_profile" not in attributes()  # its size is not known yet

    fleet.receive(f"{base}/factsheet", factsheet(0.9, 0.6))
    assert attributes()["fits_profile"] is True

    fleet.receive(f"{base}/factsheet", factsheet(1.5, 0.6))
    fleet.receive(f"{base}/state", json.dumps(state()).encode())
    assert attributes()["fits_profile"] is False
    [larger] = warnings()  # said once, not at each state
    assert "1.5 m by 0.6 m, larger than its profile 'tugger' on floor 'A1' (1.2 m by 0.8 m)" in (
        larger
    )

    elsewhere = {**state()["mobileRobotPosition"], "mapId": "hall-2"}
    fleet.receive(f"{base}/state", json.dumps(state(mobileRobotPosition=elsewhere)).encode())
    assert "fits_profile" not in attributes()  # B1's map has no tugger
    assert "no profile 'tugger' on floor 'B1'" in warnings()[-1]
