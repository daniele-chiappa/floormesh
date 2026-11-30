"""Meters over Modbus TCP, emulated for demos and tests (ADR-0048).

`floormesh emulate modbus FILE` serves simulated meters (`connectors.meters`)
over Modbus TCP, each at a unit of its own, for the `modbus` connector to read
as it would read a real one:

- `sunspec: true`: a SunSpec device at the base 40000: the marker, the common
  model (1) and an AC meter model (203, wye), with its energy, power, current,
  voltage, frequency and power factor;
- otherwise the emulator's own map, from holding register 0: the counter as a
  `uint32` in hundredths of the unit (0-1), the rate as a `float32` (2-3), both
  with the most significant register first.

What each meter draws follows the site's shifts (`shifts`, a `shifts.yaml`):
`running` in a shift, `paused` in a planned stop, `off` out of shifts.
"""

import asyncio
import logging
import math
import random
import struct
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final, Self

import structlog
from pydantic import Field, NonNegativeFloat, model_validator

from floormesh.connectors.base import ConnectorConfig
from floormesh.connectors.meters import (
    BenchLoad,
    Intervention,
    Meters,
    MeterSimulation,
    SimulatedMeter,
)
from floormesh.core.shifts import ShiftCalendar, ShiftsFile
from floormesh.core.types import Duration, Identifier, utc_now
from floormesh.widgets.models import Carrier
from floormesh.yamlio import load_yaml

log = structlog.get_logger(__name__)

SUNSPEC_BASE: Final = 40000
SUNSPEC_SIZE: Final = 2 + 2 + 66 + 2 + 105 + 2
"""The marker, the common model, the meter model and the end marker."""

SHIFT: Final = "shift"
"""The emulated meters' one load: what the site does now."""


class EmulatedMeter(ConnectorConfig):
    id: Identifier
    unit: int = Field(ge=1, le=247)
    sunspec: bool = True
    carrier: Carrier = "electricity"
    base: NonNegativeFloat = 0.0
    """Its load whatever happens, the unit an hour."""

    running: NonNegativeFloat = 0.0
    """More, in a shift."""

    paused: NonNegativeFloat = 0.0
    """More, in a planned stop."""

    off: NonNegativeFloat = 0.0
    """More, out of shifts."""

    noise: float = Field(default=0.03, ge=0, le=0.5)
    start: NonNegativeFloat = 0.0
    """Its counter when the emulator starts."""

    def simulated(self) -> SimulatedMeter:
        return SimulatedMeter(
            id=self.id,
            carrier=self.carrier,
            at=(0.0, 0.0),
            base=self.base,
            benches=(
                BenchLoad(bench=SHIFT, running=self.running, paused=self.paused, off=self.off),
            ),
            noise=self.noise,
            start=self.start,
        )


class ModbusEmulator(ConnectorConfig):
    """An emulator's file."""

    host: str = "0.0.0.0"  # noqa: S104 (a container's port)
    port: int = Field(default=5020, ge=1, le=65535)
    every: Duration = timedelta(seconds=5)
    """How often the registers change."""

    shifts: Path | None = None
    """The site's `shifts.yaml`, relative to this file."""

    meters: tuple[EmulatedMeter, ...] = Field(min_length=1, max_length=247)
    intervention: Intervention | None = None
    """What the loads draw now, of what they are given as (`connectors.meters`)."""

    @model_validator(mode="after")
    def _unique(self) -> Self:
        for field in ("id", "unit"):
            values = [getattr(meter, field) for meter in self.meters]
            if len(set(values)) != len(values):
                raise ValueError(f"meter {field}s must be unique")
        return self

    @classmethod
    def load(cls, path: Path) -> Self:
        config = cls.model_validate(load_yaml(path.read_text(encoding="utf-8")) or {})
        if config.shifts is not None and not config.shifts.is_absolute():
            config = config.model_copy(update={"shifts": path.parent / config.shifts})
        return config


def _text(value: str, registers: int) -> list[int]:
    raw = value.encode("ascii")[: registers * 2].ljust(registers * 2, b"\0")
    return [int.from_bytes(raw[i : i + 2], "big") for i in range(0, len(raw), 2)]


def _int16(value: float) -> int:
    return round(max(-32767, min(32767, value))) & 0xFFFF


def sunspec_image(energy: float, power: float) -> list[int]:
    """A SunSpec meter's registers from the base: `energy` in kWh, `power` in kW."""
    common = [0] * 66
    common[0:16] = _text("FloorMesh", 16)
    common[16:32] = _text("Emulated meter", 16)
    meter = [0x8000] * 105  # not implemented, but what is set below
    meter[36:52] = [0] * 16  # accumulators: 0 when not implemented
    watts = power * 1000
    amps = watts / (3 * 230 * 0.95)
    meter[0], meter[4] = _int16(amps * 10), _int16(-1)  # current, 0.1 A
    meter[5], meter[13] = _int16(230 * 10), _int16(-1)  # voltage, 0.1 V
    meter[14], meter[15] = _int16(50 * 100), _int16(-2)  # frequency, 0.01 Hz
    meter[16], meter[20] = _int16(watts / 10), _int16(1)  # power, 10 W
    meter[31], meter[35] = _int16(950), _int16(-1)  # power factor, 0.1 %
    wh = int(energy * 1000) & 0xFFFFFFFF
    meter[44], meter[45], meter[52] = wh >> 16, wh & 0xFFFF, 0  # imported energy, Wh
    return [0x5375, 0x6E53, 1, 66, *common, 203, 105, *meter, 0xFFFF, 0]


def register_image(energy: float, power: float) -> list[int]:
    """The emulator's own map from register 0: counter (hundredths), rate (float32)."""
    hundredths = round(energy * 100) & 0xFFFFFFFF
    rate = struct.pack(">f", power if math.isfinite(power) else 0.0)
    return [
        hundredths >> 16,
        hundredths & 0xFFFF,
        int.from_bytes(rate[:2], "big"),
        int.from_bytes(rate[2:], "big"),
    ]


def shift_phase(
    shifts: ShiftCalendar, clock: Callable[[], datetime]
) -> Callable[[str], str | None]:
    """What the site does now, by its default calendar: `running` in a shift, `paused`
    in a planned stop, `None` out of shifts."""
    schedule = shifts.schedule(())

    def phase(_: str) -> str | None:
        now = clock()
        if schedule is None:
            return "running"  # no calendar: the site works all the time
        if schedule.shift_at(now) is None:
            return None
        return "paused" if schedule.stop_at(now) is not None else "running"

    return phase


class Emulation:
    """The meters and their registers: `step` them, and what changed, as register writes."""

    def __init__(
        self,
        config: ModbusEmulator,
        *,
        clock: Callable[[], datetime] = utc_now,
        rng: random.Random | None = None,
    ) -> None:
        self.config = config
        shifts = (
            ShiftCalendar(ShiftsFile.load(config.shifts))
            if config.shifts is not None
            else ShiftCalendar()
        )
        self.meters = {meter.id: meter for meter in config.meters}
        self.simulation = MeterSimulation(
            Meters(
                meters=tuple(m.simulated() for m in config.meters),
                every=config.every,
                intervention=config.intervention,
            ),
            rng or random.Random(0),  # noqa: S311 (a simulation)
            doing=shift_phase(shifts, clock),
        )

    def step(self, seconds: float) -> list[tuple[int, int, list[int]]]:
        """Advance; the writes to make: (unit, address, registers)."""
        writes = []
        for reading in self.simulation.step(seconds):
            meter = self.meters[reading.entity_id]
            energy, power = reading.attributes["energy"], reading.attributes["power"]
            if meter.sunspec:
                writes.append((meter.unit, SUNSPEC_BASE, sunspec_image(energy, power)))
            else:
                writes.append((meter.unit, 0, register_image(energy, power)))
        return writes


def devices(meters: Sequence[EmulatedMeter]) -> list[object]:
    """The server's devices: one a meter, its holding registers where its map is."""
    from pymodbus.simulator import DataType, SimData, SimDevice

    bits = [SimData(0, count=1, values=False, datatype=DataType.BITS)]
    found: list[object] = []
    for meter in meters:
        start, size = (SUNSPEC_BASE, SUNSPEC_SIZE) if meter.sunspec else (0, 8)
        registers = [SimData(start, count=size, values=0, datatype=DataType.REGISTERS)]
        found.append(SimDevice(meter.unit, simdata=(bits, bits, registers, registers)))
    return found


async def emulate(
    config: ModbusEmulator,
    *,
    clock: Callable[[], datetime] = utc_now,
    tick: float = 1.0,
    started: asyncio.Event | None = None,
) -> None:
    """Serve the meters until cancelled."""
    from pymodbus.server import ModbusTcpServer

    logging.getLogger("pymodbus").setLevel(logging.ERROR)
    emulation = Emulation(config, clock=clock)
    server = ModbusTcpServer(devices(config.meters), address=(config.host, config.port))  # type: ignore[arg-type]
    serving = asyncio.create_task(server.serve_forever())
    try:
        for _ in range(200):  # a moment to listen
            if server.is_active():
                break
            await asyncio.sleep(0.05)
        for unit, address, words in emulation.step(config.every.total_seconds()):
            await server.async_setValues(unit, 3, address, words)
        log.info(
            "modbus emulator serving",
            port=config.port,
            meters={m.id: m.unit for m in config.meters},
        )
        if started is not None:
            started.set()
        while True:
            await asyncio.sleep(tick)
            for unit, address, words in emulation.step(tick):
                await server.async_setValues(unit, 3, address, words)
    finally:
        await server.shutdown()  # type: ignore[no-untyped-call]
        serving.cancel()
