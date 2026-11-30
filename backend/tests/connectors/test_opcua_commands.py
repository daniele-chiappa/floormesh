"""Commands to an OPC UA server's devices (ADR-0054): the methods and writes an instance
declares, nothing else."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
import pytest_asyncio
from asyncua import ua
from pydantic import ValidationError

from floormesh.connectors.base import ConnectorContext
from floormesh.connectors.opcua.certificates import MemoryCertificates
from floormesh.connectors.opcua.commands import variant
from floormesh.connectors.opcua.config import OpcUaConfig
from floormesh.connectors.opcua.connector import OpcUaConnector
from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.core.types import utc_now
from floormesh.emulators.opcua import OWN, Emulation, OpcUaEmulator
from tests.connectors.opcua_support import free_port
from tests.support import FakeClock

MODULE_LOOP = pytest.mark.asyncio(loop_scope="module")
"""The emulator is the module's: its tests share its loop."""

PRESS = {
    "id": "PR-1",
    "manufacturer": "Demo Machine Works",
    "model": "PR-250 hydraulic press",
    "serial": "PR2-0201",
    "product_instance_uri": "urn:floormesh:demo:asset:pr250-0201",
    "stops": 0,
}


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def emulation() -> AsyncIterator[Emulation]:
    config = OpcUaEmulator.model_validate(
        {"host": "127.0.0.1", "port": free_port(), "security": ["none"], "machines": [PRESS]}
    )
    running = Emulation(config, clock=FakeClock(datetime(2026, 10, 12, 8, tzinfo=UTC)))
    await running.start()
    try:
        yield running
    finally:
        await running.stop()


def connector(endpoint: str, **fields: Any) -> OpcUaConnector:
    bus = EventBus()
    context = ConnectorContext(
        ingestor=Ingestor(store=EntityStore(), bus=bus, clock=utc_now),
        bus=bus,
        clock=utc_now,
        certificates=MemoryCertificates("test"),
    )
    config = OpcUaConfig.model_validate({"endpoint": endpoint, "security": "none"} | fields)
    return OpcUaConnector("presses", config, context, type_name="opcua")


async def connected(running: OpcUaConnector) -> None:
    await running.start()
    for _ in range(200):
        if running.health.state == "connected" and running._session is not None:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("not connected")


def entity(entity_id: str) -> Entity:
    return Entity.model_validate({"id": entity_id, "kind": "machine", "source": "presses"})


def test_commands_call_or_write() -> None:
    def refused(**command: Any) -> str:
        with pytest.raises(ValidationError) as caught:
            OpcUaConfig.model_validate(
                {
                    "endpoint": "opc.tcp://plc:4840",
                    "devices": [{"id": "P", "status": {"path": "S"}, "commands": [command]}],
                }
            )
        return str(caught.value)

    assert "one" in refused(name="reset")
    assert "one" in refused(name="reset", method="Reset", write="Program")
    assert "a write has `value`" in refused(name="load", write="Program", args=["program"])
    with pytest.raises(ValidationError, match="same name"):
        OpcUaConfig.model_validate(
            {
                "endpoint": "opc.tcp://plc:4840",
                "machinery": {"commands": [{"name": "r", "method": "A"}] * 2},
            }
        )


def test_values_take_the_servers_types() -> None:
    assert variant(7.0, ua.VariantType.Int32) == ua.Variant(7, ua.VariantType.Int32)
    assert variant(3, ua.VariantType.Double) == ua.Variant(3.0, ua.VariantType.Double)
    assert variant(12, ua.VariantType.String) == ua.Variant("12", ua.VariantType.String)
    assert variant("ok", None) == ua.Variant("ok")


@MODULE_LOOP
async def test_a_declared_method_is_called_and_nothing_else(emulation: Emulation) -> None:
    machinery = {"commands": [{"name": "reset", "method": "ResetCounters"}]}
    running = connector(emulation.config.endpoint, machinery=machinery)
    assert await running.command(entity("PR-1"), "reset", {}) == (
        "refused",
        "the server is not connected",
    )
    await connected(running)
    try:
        emulation.machines["PR-1"].doing.pieces = 30
        assert await running.command(entity("PR-1"), "reset", {}) == ("done", None)
        assert emulation.machines["PR-1"].doing.pieces == 0
        outcome, told = await running.command(entity("PR-1"), "shutdown", {})
        assert (outcome, told) == ("refused", "no command 'shutdown' is declared for PR-1")
        outcome, _ = await running.command(entity("PR-9"), "reset", {})
        assert outcome == "refused"
    finally:
        await running.stop()


@MODULE_LOOP
async def test_a_declared_variable_is_written(emulation: Emulation) -> None:
    devices = [
        {
            "id": "PR-1",
            "root": f"nsu={OWN};s=PR-1",
            "nodes": [{"attribute": "program", "path": "Program"}],
            "commands": [
                {"name": "load", "write": "Program", "value": "program"},
                {"name": "count", "write": "Pieces"},
                {"name": "wrong", "method": "Nothing"},
            ],
        }
    ]
    running = connector(emulation.config.endpoint, devices=devices)
    await connected(running)
    try:
        assert await running.command(entity("PR-1"), "load", {"program": "P-4499"}) == (
            "done",
            None,
        )
        assert emulation.server is not None
        own = await emulation.server.get_namespace_index(OWN)
        program = emulation.server.get_node(f"ns={own};s=PR-1.Program")
        assert await program.read_value() == "P-4499"
        outcome, told = await running.command(entity("PR-1"), "count", {"value": 12.0})
        assert (outcome, told) == ("refused", "the server answered BadUserAccessDenied")
        outcome, told = await running.command(entity("PR-1"), "wrong", {})
        assert outcome == "refused"
        assert told is not None
        assert "no 'Nothing' under" in told
    finally:
        await running.stop()
