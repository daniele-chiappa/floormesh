"""The Modbus emulator (ADR-0048): what the `modbus` connector reads from it."""

import asyncio
import socket
from datetime import UTC, datetime
from pathlib import Path

import pytest

from floormesh.connectors.modbus import (
    DeviceSpec,
    ModbusConfig,
    ModbusConnector,
    RegisterSpec,
    TcpReader,
    read_device,
)
from floormesh.emulators.modbus import (
    Emulation,
    ModbusEmulator,
    emulate,
    register_image,
    sunspec_image,
)
from tests.connectors.test_modbus import Registers
from tests.support import FakeClock

SHIFTS = """
timezone: UTC
calendars:
  - id: plant
    shifts: [{ id: day, start: "06:00", end: "14:00" }]
    stops: [{ id: break, start: "10:00", end: "10:15" }]
"""


async def test_the_connector_reads_both_maps() -> None:
    fake = Registers()
    fake.put(40000, sunspec_image(12345.678, 43.21))
    fake.put(0, register_image(987.65, 6.5))

    sunspec = await read_device(fake, DeviceSpec(id="E", host="h", sunspec=True), {})
    own = await read_device(
        fake,
        DeviceSpec(
            id="A",
            host="h",
            registers=(
                RegisterSpec(attribute="energy", address=0, type="uint32", scale=0.01),
                RegisterSpec(attribute="power", address=2, type="float32"),
            ),
        ),
        {},
    )

    assert sunspec["energy"] == pytest.approx(12345.678)
    assert sunspec["power"] == pytest.approx(43.21)
    assert sunspec["voltage"] == pytest.approx(230)
    assert own == pytest.approx({"energy": 987.65, "power": 6.5})


@pytest.mark.parametrize(
    ("hour", "minute", "power"),
    [(8, 0, 2 + 10), (10, 5, 2 + 4), (20, 0, 2 + 1)],  # in a shift, in a stop, out of shifts
)
def test_meters_follow_the_shifts(tmp_path: Path, hour: int, minute: int, power: float) -> None:
    (tmp_path / "shifts.yaml").write_text(SHIFTS)
    (tmp_path / "emulator.yaml").write_text(
        "shifts: shifts.yaml\nmeters:\n"
        "  - { id: M-1, unit: 1, sunspec: false, base: 2, running: 10, paused: 4, off: 1,"
        " noise: 0 }\n"
    )
    config = ModbusEmulator.load(tmp_path / "emulator.yaml")
    clock = FakeClock(datetime(2026, 10, 7, hour, minute, tzinfo=UTC))

    [(unit, address, words)] = Emulation(config, clock=clock).step(5)

    assert (unit, address) == (1, 0)
    fake = Registers()
    fake.put(0, words)
    device = DeviceSpec(
        id="M-1", host="h", registers=(RegisterSpec(attribute="power", address=2, type="float32"),)
    )
    assert asyncio.run(read_device(fake, device, {})) == {"power": power}


def test_units_and_ids_are_unique() -> None:
    with pytest.raises(ValueError, match="meter units must be unique"):
        ModbusEmulator.model_validate({"meters": [{"id": "A", "unit": 1}, {"id": "B", "unit": 1}]})


async def test_served_over_modbus_tcp() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = ModbusEmulator.model_validate(
        {
            "host": "127.0.0.1",
            "port": port,
            "meters": [
                {"id": "M-1", "unit": 1, "base": 30, "start": 1000, "noise": 0},
                {"id": "A-1", "unit": 2, "sunspec": False, "base": 6, "noise": 0},
            ],
        }
    )
    started = asyncio.Event()
    serving = asyncio.create_task(emulate(config, tick=0.1, started=started))
    try:
        await asyncio.wait_for(started.wait(), 10)
        reader = TcpReader("127.0.0.1", port, 2.0)
        try:
            meter = await read_device(
                reader, DeviceSpec(id="M-1", host="127.0.0.1", unit=1, sunspec=True), {}
            )
            air = await reader.read("holding", 0, 4, 2)
        finally:
            await reader.close()
        probed = await ModbusConnector.probe(
            ModbusConfig.model_validate(
                {"devices": [{"id": "M-1", "host": "127.0.0.1", "port": port, "sunspec": True}]}
            )
        )
    finally:
        serving.cancel()
        with pytest.raises(asyncio.CancelledError):
            await serving
    assert meter["energy"] == pytest.approx(1000 + 30 * 5 / 3600, abs=0.01)
    assert meter["power"] == pytest.approx(30, abs=0.01)
    assert air[:2] != [0, 0]
    assert probed == f"127.0.0.1:{port} unit 1: 6 value(s)"
