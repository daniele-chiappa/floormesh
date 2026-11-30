"""The OPC UA emulator (ADR-0054): machines as Machinery has them, living by the shifts,
read by the `opcua` connector."""

import asyncio
import random
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from asyncua.client.client import Client

from floormesh.connectors.base import ConnectorContext
from floormesh.connectors.opcua.certificates import MemoryCertificates, thumbprint
from floormesh.connectors.opcua.config import OpcUaConfig
from floormesh.connectors.opcua.connector import OpcUaConnector
from floormesh.connectors.opcua.session import open_session
from floormesh.core.bus import EventBus
from floormesh.core.ingest import Ingestor
from floormesh.core.shifts import ShiftCalendar, ShiftsFile
from floormesh.core.state import EntityStore
from floormesh.core.types import utc_now
from floormesh.emulators.opcua import (
    DI,
    MACHINERY,
    OWN,
    EmulatedMachine,
    Emulation,
    Machine,
    OpcUaEmulator,
    server_key,
)
from floormesh.yamlio import load_yaml
from tests.connectors.opcua_support import free_port
from tests.support import FakeClock

MODULE_LOOP = pytest.mark.asyncio(loop_scope="module")
"""The server is the module's: its tests share its loop."""

SHIFTS = """
timezone: UTC
calendars:
  - id: plant
    shifts: [{ id: day, start: "06:00", end: "14:00" }]
    stops: [{ id: break, start: "10:00", end: "10:15" }]
"""
PRESS = {
    "id": "PR-1",
    "manufacturer": "Demo Machine Works",
    "model": "PR-250 press",
    "serial": "PR2-0201",
    "product_instance_uri": "urn:floormesh:demo:asset:pr250-0201",
    "year": 2023,
    "cycle": "20s",
    "stops": 0,
}


def schedule() -> Any:
    return ShiftCalendar(ShiftsFile.model_validate(load_yaml(SHIFTS))).schedule(())


def machine(**fields: Any) -> Machine:
    return Machine(EmulatedMachine.model_validate(PRESS | fields), random.Random(1))  # noqa: S311


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, 12, hour, minute, tzinfo=UTC)


def test_a_machine_lives_by_the_shifts() -> None:
    press, plan = machine(), schedule()
    press.step(at(5), 1, plan)
    assert (press.doing.state, press.doing.mode) == ("NotExecuting", "None")  # before the shift
    press.step(at(6, 5), 1, plan)
    assert (press.doing.state, press.doing.mode, press.doing.reason) == (
        "NotExecuting",
        "Setup",
        "setup",
    )
    for second in range(600):
        press.step(at(7) + timedelta(seconds=second), 1, plan)
    assert (press.doing.state, press.doing.mode) == ("Executing", "Processing")
    assert 26 <= press.doing.pieces <= 32  # a piece every 20 s, or so
    press.step(at(10, 5), 1, plan)
    assert (press.doing.state, press.doing.mode) == ("NotExecuting", "None")  # the break
    press.reset()
    assert (press.doing.pieces, press.doing.scrap) == (0, 0)


def test_stops_nobody_planned_say_why() -> None:
    press, plan = machine(stops=30, stop_for="2m", scrap=0.5), schedule()
    seen: set[tuple[str, str]] = set()
    for second in range(4 * 3600):
        press.step(at(6, 10) + timedelta(seconds=second), 1, plan)
        if press.doing.reason not in ("", "setup"):
            seen.add((press.doing.state, press.doing.reason))
    assert ("OutOfService", "breakdown") in seen
    assert {reason for _, reason in seen} >= {"material", "tooling", "quality", "breakdown"}
    assert all(state == "NotExecuting" for state, reason in seen if reason != "breakdown")
    assert 0 < press.doing.scrap < press.doing.pieces


def test_the_server_keeps_its_certificate(tmp_path: Path) -> None:
    first = server_key(tmp_path / "pki")
    assert server_key(tmp_path / "pki") == first
    assert (tmp_path / "pki" / "server.pem").stat().st_mode & 0o777 == 0o600
    assert server_key(None) != first


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def emulation() -> AsyncIterator[Emulation]:
    config = OpcUaEmulator.model_validate(
        {
            "host": "127.0.0.1",
            "port": free_port(),
            "users": {"floormesh": "s3cret"},
            "machines": [PRESS, PRESS | {"id": "PR-2", "serial": "PR2-0202", "ideal": "18s"}],
        }
    )
    clock = FakeClock(at(8))
    running = Emulation(config, clock=clock)
    await running.start()
    try:
        yield running
    finally:
        await running.stop()


@MODULE_LOOP
async def test_machines_as_machinery_has_them(emulation: Emulation) -> None:
    async with Client(endpoint(emulation)) as client:
        namespaces = await client.get_namespace_array()
        machinery = namespaces.index(MACHINERY)
        machines = client.get_node(f"ns={machinery};i=1001")
        assert (await machines.read_browse_name()).Name == "Machines"
        names = [(await m.read_browse_name()).Name for m in await machines.get_children()]
        assert names == ["PR-1", "PR-2"]
        press = (await machines.get_children())[0]
        identification = await press.get_child(f"{namespaces.index(DI)}:Identification")
        values: dict[str, Any] = {
            str((await p.read_browse_name()).Name): await p.read_value()
            for p in await identification.get_properties()
        }
        assert values["ProductInstanceUri"] == "urn:floormesh:demo:asset:pr250-0201"
        assert values["SerialNumber"] == "PR2-0201"
        assert values["Manufacturer"].Text == "Demo Machine Works"
        assert values["YearOfConstruction"] == 2023
        state = await press.get_child(
            [
                f"{machinery}:MachineryBuildingBlocks",
                f"{machinery}:MachineryItemState",
                "0:CurrentState",
            ]
        )
        identifier = await (await state.get_child("0:Id")).read_value()
        assert (await client.get_node(identifier).read_browse_name()).Name == (
            await state.read_value()
        ).Text


def endpoint(emulation: Emulation) -> str:
    return emulation.config.endpoint


def context() -> ConnectorContext:
    bus = EventBus()
    return ConnectorContext(
        ingestor=Ingestor(store=EntityStore(), bus=bus, clock=utc_now),
        bus=bus,
        clock=utc_now,
        certificates=MemoryCertificates("test"),
    )


@MODULE_LOOP
async def test_the_connector_follows_the_emulator(emulation: Emulation) -> None:
    config = OpcUaConfig.model_validate(
        {
            "endpoint": endpoint(emulation),
            "security": "none",
            "sampling": "100ms",
            "publishing": "100ms",
            "devices": [
                {
                    "id": "PR-1",
                    "nodes": [
                        {"attribute": "pieces", "node": f"nsu={OWN};s=PR-1.Pieces"},
                        {"attribute": "reason", "node": f"nsu={OWN};s=PR-1.StopReason"},
                    ],
                }
            ],
        }
    )
    running = context()
    connector = OpcUaConnector("presses", config, running, type_name="opcua")
    store = running.ingestor.store
    await connector.start()
    try:
        await until(lambda: "pieces" in getattr(store.get("PR-1"), "attributes", {}))
        emulation.machines["PR-1"].doing.pieces = 41
        emulation.machines["PR-1"].doing.changed = {"pieces"}
        await emulation.step_one("PR-1")
        await until(lambda: getattr(store.get("PR-1"), "attributes", {}).get("pieces") == 41)
    finally:
        await connector.stop()


@MODULE_LOOP
async def test_signed_and_encrypted_with_a_user(emulation: Emulation) -> None:
    assert emulation.certificate is not None
    config = OpcUaConfig.model_validate(
        {
            "endpoint": endpoint(emulation),
            "trusted": [thumbprint(emulation.certificate)],
            "username": "floormesh",
            "password": "s3cret",
        }
    )
    opened = await open_session(config, MemoryCertificates("test"), name="test")
    try:
        assert opened.security == "sign_and_encrypt Aes128_Sha256_RsaOaep"
    finally:
        await opened.client.disconnect()


@MODULE_LOOP
async def test_counters_are_reset_by_their_method(emulation: Emulation) -> None:
    emulation.machines["PR-2"].doing.pieces = 12
    async with Client(endpoint(emulation)) as client:
        own = (await client.get_namespace_array()).index(OWN)
        press = client.get_node(f"ns={own};s=PR-2")
        await press.call_method(f"{own}:ResetCounters")
        assert await client.get_node(f"ns={own};s=PR-2.Pieces").read_value() == 0
    assert emulation.machines["PR-2"].doing.pieces == 0


@MODULE_LOOP
async def test_the_ideal_cycle_a_program_says(emulation: Emulation) -> None:
    async with Client(endpoint(emulation)) as client:
        own = (await client.get_namespace_array()).index(OWN)
        cycles = [
            await client.get_node(f"ns={own};s={press}.IdealCycle").read_value()
            for press in ("PR-1", "PR-2")
        ]
    assert cycles == [20.0, 18.0]  # its `cycle`, unless it says another


async def until(condition: Any, seconds: float = 10) -> None:
    for _ in range(int(seconds / 0.05)):
        if condition():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("not in time")
