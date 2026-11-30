from typing import Any

import pytest

from floormesh.connectors.log import LogConnector
from floormesh.connectors.registry import ConnectorRegistry, UnknownConnectorTypeError
from floormesh.connectors.simulator import SimulatorConnector
from tests.connectors.support import EchoConnector


def test_built_in_types_are_discovered_through_entry_points() -> None:
    registry = ConnectorRegistry.discover()

    assert registry.get("simulator") is SimulatorConnector
    assert registry.get("log") is LogConnector
    assert registry.broken == {}


def test_unknown_types_list_what_is_available() -> None:
    registry = ConnectorRegistry()
    registry.register("echo", EchoConnector)

    with pytest.raises(UnknownConnectorTypeError, match=r"unknown connector type 'mqtt'.*echo"):
        registry.get("mqtt")


def test_broken_plugins_are_reported_on_lookup() -> None:
    registry = ConnectorRegistry()
    registry.broken["opcua"] = "ModuleNotFoundError: No module named 'asyncua'"

    with pytest.raises(UnknownConnectorTypeError, match="failed to load: ModuleNotFoundError"):
        registry.get("opcua")


def test_only_connector_classes_can_be_registered() -> None:
    registry = ConnectorRegistry()
    not_a_connector: Any = dict

    with pytest.raises(TypeError, match="must be a Connector subclass"):
        registry.register("bad", not_a_connector)


def test_names_cannot_be_taken_twice() -> None:
    registry = ConnectorRegistry()
    registry.register("echo", EchoConnector)
    registry.register("echo", EchoConnector)  # same class: fine

    with pytest.raises(ValueError, match="already registered"):
        registry.register("echo", LogConnector)


def test_describe_exposes_config_schemas_for_generated_forms() -> None:
    types = {info.type: info for info in ConnectorRegistry.discover().describe()}
    log, simulator = types["log"], types["simulator"]

    assert {name: info.direction for name, info in types.items()} == {
        "aas": "inbound",
        "log": "outbound",
        "modbus": "inbound",
        "mqtt-generic": "inbound",
        "mqtt-generic-out": "outbound",
        "omlox": "inbound",
        "opcua": "inbound",
        "simulator": "inbound",
        "vda5050": "inbound",
        "webhook-in": "inbound",
        "webhook-out": "outbound",
    }
    assert (log.type, log.direction) == ("log", "outbound")
    assert "events" in log.config_schema["properties"]
    assert (simulator.type, simulator.direction) == ("simulator", "inbound")
    assert {"floor", "agvs", "people", "sensors"} <= set(simulator.config_schema["properties"])


def test_secrets_are_not_part_of_the_published_schemas() -> None:
    schema = ConnectorRegistry.discover().get("mqtt-generic").config_model.model_json_schema()

    broker = schema["$defs"]["BrokerConfig"]["properties"]
    assert broker["password"]["anyOf"][0] == {
        "format": "password",
        "type": "string",
        "writeOnly": True,
    }
