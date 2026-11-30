"""Machines found as OPC 40001-1 Machinery has them (ADR-0054): identified, their states
followed, against the emulator."""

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
from floormesh.connectors.opcua.config import OpcUaConfig
from floormesh.connectors.opcua.connector import OpcUaConnector
from floormesh.connectors.opcua.machinery import entity_id
from floormesh.connectors.probe import probe
from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.core.types import utc_now
from floormesh.emulators.opcua import Emulation, OpcUaEmulator
from tests.connectors.opcua_support import free_port, opcua_server
from tests.support import FakeClock

MODULE_LOOP = pytest.mark.asyncio(loop_scope="module")
"""The emulator is the module's: its tests share its loop."""

PRESS = {
    "id": "PR-1",
    "manufacturer": "Demo Machine Works",
    "model": "PR-250 hydraulic press",
    "serial": "PR2-0201",
    "product_instance_uri": "urn:floormesh:demo:asset:pr250-0201",
    "year": 2023,
    "stops": 0,
}


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def emulation() -> AsyncIterator[Emulation]:
    config = OpcUaEmulator.model_validate(
        {
            "host": "127.0.0.1",
            "port": free_port(),
            "security": ["none"],
            "machines": [
                PRESS,
                PRESS | {"id": "PR-2", "serial": "PR2-0202", "product_instance_uri": "urn:x:2"},
            ],
        }
    )
    running = Emulation(config, clock=FakeClock(datetime(2026, 10, 12, 8, tzinfo=UTC)))
    await running.start()
    try:
        yield running
    finally:
        await running.stop()


class Following:
    def __init__(self, endpoint: str, **fields: Any) -> None:
        bus = EventBus()
        self.context = ConnectorContext(
            ingestor=Ingestor(store=EntityStore(), bus=bus, clock=utc_now),
            bus=bus,
            clock=utc_now,
            certificates=MemoryCertificates("test"),
        )
        config = OpcUaConfig.model_validate(
            {"endpoint": endpoint, "security": "none", "sampling": "100ms", "publishing": "100ms"}
            | fields
        )
        self.connector = OpcUaConnector("presses", config, self.context, type_name="opcua")

    def entity(self, entity_id: str) -> Entity | None:
        return self.context.ingestor.store.get(entity_id)

    async def __aenter__(self) -> "Following":
        await self.connector.start()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.connector.stop()


async def until(condition: Any, seconds: float = 10) -> None:
    for _ in range(int(seconds / 0.05)):
        if condition():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("not in time")


def test_machinery_is_switched_on_and_says_paths() -> None:
    def config(machinery: Any) -> OpcUaConfig:
        return OpcUaConfig.model_validate(
            {"endpoint": "opc.tcp://plc:4840", "machinery": machinery}
        )

    assert config(True).machinery is not None
    assert config(False).machinery is None
    assert config({"prefix": "line1:"}).machinery is not None
    with pytest.raises(ValidationError, match="paths from it"):
        config({"nodes": [{"attribute": "pieces", "node": "i=1"}]})
    assert entity_id("", "Press 2") == "Press-2"
    assert entity_id("line1:", "/Press/") == "line1:Press"


@MODULE_LOOP
async def test_machines_identified_and_their_states_followed(emulation: Emulation) -> None:
    machinery = {
        "nodes": [{"attribute": "pieces", "path": "Pieces"}],
        "positions": {"PR-1": {"floor": "A1", "at": [12, 4]}},
    }
    async with Following(emulation.config.endpoint, machinery=machinery) as following:
        await until(lambda: getattr(following.entity("PR-1"), "status", None) == "executing")
        press = following.entity("PR-1")
        assert press is not None
        assert press.kind == "machine"
        assert press.position is not None
        assert (press.position.x, press.position.y, press.position.floor) == (12, 4, "A1")
        assert {
            name: press.attributes.get(name)
            for name in (
                "asset_id",
                "manufacturer",
                "model",
                "serial_number",
                "year_of_construction",
            )
        } == {
            "asset_id": "urn:floormesh:demo:asset:pr250-0201",  # its Asset Administration Shell's
            "manufacturer": "Demo Machine Works",
            "model": "PR-250 hydraulic press",
            "serial_number": "PR2-0201",
            "year_of_construction": 2023,
        }
        await until(
            lambda: getattr(following.entity("PR-1"), "attributes", {}).get("phase") == "processing"
        )
        assert "pieces" in getattr(following.entity("PR-1"), "attributes", {})
        assert following.entity("PR-2") is not None

        machine = emulation.machines["PR-1"]
        machine._set("OutOfService", "Maintenance", "breakdown")
        await emulation.step_one("PR-1")
        await until(lambda: getattr(following.entity("PR-1"), "status", None) == "out_of_service")
        await until(
            lambda: (
                getattr(following.entity("PR-1"), "attributes", {}).get("phase") == "maintenance"
            )
        )


@MODULE_LOOP
async def test_the_probe_counts_the_machines(emulation: Emulation) -> None:
    config = OpcUaConfig.model_validate(
        {"endpoint": emulation.config.endpoint, "security": "none", "machinery": True}
    )
    bus = EventBus()
    context = ConnectorContext(
        ingestor=Ingestor(store=EntityStore(), bus=bus, clock=utc_now), bus=bus, clock=utc_now
    )
    reached = await probe(OpcUaConnector, config, context)
    assert reached.ok, reached.message
    assert "2 machines; 4 of 4 nodes found" in reached.message


@MODULE_LOOP
async def test_a_server_without_machinery() -> None:
    async with opcua_server(policies=[ua.SecurityPolicyType.NoSecurity]) as server:
        following = Following(server.endpoint, machinery=True)
        async with following:
            await until(lambda: following.connector.health.state == "connected")
            await until(
                lambda: any(
                    "no Machinery namespace" in entry.message
                    for entry in following.connector.health.log
                )
            )
