"""What an `opcua` instance follows (ADR-0054): nodes found by NodeId or path, values by
subscription or read every `every`, patched into entities."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from asyncua import ua
from asyncua.ua.status_codes import StatusCodes

from floormesh.connectors.base import ConnectorContext
from floormesh.connectors.opcua.certificates import MemoryCertificates
from floormesh.connectors.opcua.config import OpcUaConfig
from floormesh.connectors.opcua.connector import OpcUaConnector
from floormesh.connectors.probe import probe
from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity
from floormesh.core.events import EntityUpdated
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.core.types import utc_now
from tests.connectors.opcua_support import PLANT_NS, Press, UaServer, add_press, opcua_server

pytestmark = pytest.mark.asyncio(loop_scope="module")

CERTIFICATES = MemoryCertificates("floormesh-test")


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def server() -> AsyncIterator[UaServer]:
    async with opcua_server() as running:
        yield running


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def press(server: UaServer) -> Press:
    return await add_press(server, "Press1")


def context() -> ConnectorContext:
    bus = EventBus()
    return ConnectorContext(
        ingestor=Ingestor(store=EntityStore(), bus=bus, clock=utc_now),
        bus=bus,
        clock=utc_now,
        certificates=CERTIFICATES,
    )


def press_device(**fields: Any) -> dict[str, Any]:
    return {
        "id": "PRESS-1",
        "kind": "press",
        "attributes": {"asset_id": "urn:maker:press:1"},
        "nodes": [
            {"attribute": "pieces", "node": f"nsu={PLANT_NS};s=Press1.Pieces"},
            {"attribute": "temperature", "path": "Press1/Temperature", "deadband": 1},
            {"attribute": "energy", "path": "Press1/Energy", "scale": 0.001},
            {"attribute": "program", "path": "Press1/Program"},
        ],
        "status": {"path": "Press1/State", "values": {0: "idle", 1: "running", 2: "fault"}},
    } | fields


class Running:
    def __init__(self, server: UaServer, *devices: dict[str, Any], **fields: Any) -> None:
        config = OpcUaConfig.model_validate(
            {"endpoint": server.endpoint, "security": "none", "devices": list(devices)}
            | {"sampling": "100ms", "publishing": "100ms"}
            | fields
        )
        self.context = context()
        self.connector = OpcUaConnector("plant", config, self.context, type_name="opcua")
        self.updates = self.context.bus.subscribe(EntityUpdated)

    @property
    def store(self) -> EntityStore:
        return self.context.ingestor.store

    def entity(self, entity_id: str) -> Entity | None:
        return self.store.get(entity_id)

    async def __aenter__(self) -> "Running":
        await self.connector.start()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.connector.stop()


async def until(condition: Any, seconds: float = 10) -> None:
    for _ in range(int(seconds / 0.02)):
        if condition():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("not in time")


def attribute(running: Running, entity_id: str, name: str) -> Any:
    entity = running.entity(entity_id)
    return None if entity is None else entity.attributes.get(name)


async def test_values_come_by_subscription(server: UaServer, press: Press) -> None:
    async with Running(server, press_device()) as running:
        await until(lambda: attribute(running, "PRESS-1", "pieces") == 0)
        entity = running.entity("PRESS-1")
        assert entity is not None
        assert entity.kind == "press"
        assert entity.attributes["asset_id"] == "urn:maker:press:1"
        assert entity.attributes["temperature"] == 20.0
        assert entity.attributes["energy"] == pytest.approx(1.5)  # 1500 Wh as kWh
        assert entity.attributes["program"] == "P-100"
        assert entity.status == "idle"

        await press.pieces.write_value(ua.Variant(7, ua.VariantType.Int32))
        await press.state.write_value(ua.Variant(1, ua.VariantType.Int32))
        await until(lambda: attribute(running, "PRESS-1", "pieces") == 7)
        await until(lambda: (running.entity("PRESS-1") or entity).status == "running")

        await press.temperature.write_value(20.4)  # within the deadband: not sent
        await press.temperature.write_value(25.0)
        await until(lambda: attribute(running, "PRESS-1", "temperature") == 25.0)
        temperatures = [
            e.entity.attributes.get("temperature")
            for e in running.updates.drain()
            if isinstance(e, EntityUpdated)
        ]
        assert 20.4 not in temperatures

        await press.state.write_value(ua.Variant(9, ua.VariantType.Int32))  # not in `values`
        await until(lambda: (running.entity("PRESS-1") or entity).status == "9")
    await press.reset()


async def test_a_bad_value_removes_its_attribute(server: UaServer, press: Press) -> None:
    async with Running(server, press_device()) as running:
        await until(lambda: attribute(running, "PRESS-1", "program") == "P-100")
        failed = ua.StatusCode(ua.UInt32(StatusCodes.BadSensorFailure))
        bad = ua.DataValue(ua.Variant("P-100"), StatusCode=failed)
        await press.program.write_value(bad)
        await until(lambda: attribute(running, "PRESS-1", "program") is None)
    await press.reset()


async def test_nodes_not_found_are_told_and_the_others_followed(
    server: UaServer, press: Press
) -> None:
    device = press_device(
        nodes=[
            {"attribute": "pieces", "path": "Press1/Pieces"},
            {"attribute": "lost", "path": "Press1/Nothing"},
            {"attribute": "elsewhere", "node": "nsu=urn:nowhere;s=X"},
            {"attribute": "unknown", "node": f"nsu={PLANT_NS};s=No.Such.Node"},
        ]
    )
    async with Running(server, device) as running:
        await until(lambda: attribute(running, "PRESS-1", "pieces") == 0)
        log = " ".join(e.message for e in running.connector.health.log)
        assert "no 'Nothing' under" in log
        assert "the server has no namespace 'urn:nowhere'" in log
        await until(
            lambda: "BadNodeIdUnknown" in " ".join(e.message for e in running.connector.health.log)
        )
        assert running.connector.health.state == "connected"


async def test_read_every_every_instead(server: UaServer, press: Press) -> None:
    async with Running(server, press_device(), every="1s") as running:
        await until(lambda: attribute(running, "PRESS-1", "pieces") == 0)
        await press.pieces.write_value(ua.Variant(3, ua.VariantType.Int32))
        await until(lambda: attribute(running, "PRESS-1", "pieces") == 3, seconds=3)
    await press.reset()


async def test_the_probe_counts_the_nodes_found(server: UaServer, press: Press) -> None:
    config = OpcUaConfig.model_validate(
        {
            "endpoint": server.endpoint,
            "security": "none",
            "devices": [
                press_device(
                    nodes=[
                        {"attribute": "pieces", "path": "Press1/Pieces"},
                        {"attribute": "lost", "path": "Press1/Nothing"},
                    ]
                )
            ],
        }
    )
    reached = await probe(OpcUaConnector, config, context())
    assert reached.ok, reached.message
    assert "2 of 3 nodes found" in reached.message
    assert "no 'Nothing' under" in reached.message


async def test_devices_are_heard_of_while_connected(
    server: UaServer, press: Press, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import timedelta

    from floormesh.connectors.opcua import connector

    monkeypatch.setattr(connector, "ALIVE_EVERY", timedelta(milliseconds=100))
    async with Running(server, press_device()) as running:
        await until(lambda: attribute(running, "PRESS-1", "pieces") == 0)
        heard = running.connector.health.messages_total
        await until(lambda: running.connector.health.messages_total >= heard + 3)
        assert running.connector.health.rejected_total == 0


async def test_browsing_the_server(server: UaServer, press: Press) -> None:
    from floormesh.connectors.opcua.browse import browse

    config = OpcUaConfig(endpoint=server.endpoint, security="none")
    root = await browse(config, CERTIFICATES, None)
    assert root.node == "i=85"  # the Objects folder
    machine = next(child for child in root.children if child.browse_name == "Press1")
    assert (machine.node, machine.node_class) == (f"nsu={PLANT_NS};s=Press1", "Object")
    inside = await browse(config, CERTIFICATES, machine.node)
    by_name = {child.browse_name: child for child in inside.children}
    assert by_name["Pieces"].node == f"nsu={PLANT_NS};s=Press1.Pieces"
    assert (by_name["Pieces"].node_class, by_name["Pieces"].data_type) == ("Variable", "Int32")
    assert (by_name["Temperature"].data_type, by_name["Temperature"].value) == ("Double", 20.0)
    assert by_name["Pieces"].writable is True
    assert not inside.truncated
