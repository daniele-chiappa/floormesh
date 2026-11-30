"""Modbus TCP devices, polled (ADR-0048): meters, counters, sensors.

The `modbus` connector reads registers of devices over Modbus TCP every `every`
and sets what it read as their entities' attributes. It only reads: nothing is
ever written to a device.

A device's registers are declared (`registers`): address, table (holding or
input registers), type, word order and scale. Or the device is a SunSpec meter
(`sunspec: true`): its registers are found by walking its models from the SunSpec
base (40000), and the meter models 201 to 204 give `energy` (imported, kWh),
`energy_exported` (kWh), `power` (kW), `current` (A), `voltage` (V), `frequency`
(Hz) and `power_factor` (0 to 1).

Devices on one host (a gateway to serial lines, a meter of several units) are
read one request at a time, as gateways answer one at a time, and at most 125
registers a request. A device that does not answer is told of in the instance's
log, at most once a minute; its entity goes offline as its widget's presence says
(ADR-0037).
"""

import asyncio
import math
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol, Self

from pydantic import Field, JsonValue, field_validator, model_validator

from floormesh.connectors.base import ConnectorConfig, ConnectorContext, InboundConnector
from floormesh.core.aio import cancelling
from floormesh.core.geometry import Vec2
from floormesh.core.types import Duration, FloorId, Identifier, Kind

type Table = Literal["holding", "input"]
type RegisterType = Literal[
    "int16", "uint16", "int32", "uint32", "int64", "uint64", "float32", "float64"
]

SIZES: Final[dict[str, int]] = {
    "int16": 1,
    "uint16": 1,
    "int32": 2,
    "uint32": 2,
    "int64": 4,
    "uint64": 4,
    "float32": 2,
    "float64": 4,
}
_FORMATS: Final[dict[str, str]] = {
    "int16": ">h",
    "uint16": ">H",
    "int32": ">i",
    "uint32": ">I",
    "int64": ">q",
    "uint64": ">Q",
    "float32": ">f",
    "float64": ">d",
}

MAX_REGISTERS: Final = 125
"""The most a Modbus request may read."""

MAX_GAP: Final = 16
"""Registers apart that one request still reads together, rather than two."""

TOLD_EVERY: Final = timedelta(minutes=1)

SUNSPEC_MARKER: Final = (0x5375, 0x6E53)  # "SunS"
SUNSPEC_END: Final = 0xFFFF
SUNSPEC_METERS: Final = frozenset({201, 202, 203, 204})
SUNSPEC_METER_LENGTH: Final = 105
MAX_MODELS: Final = 64


class RegisterSpec(ConnectorConfig):
    """A value of a device: where it is and how to read it."""

    attribute: Identifier
    address: int = Field(ge=0, le=65535)
    """The register's address as the request says it (0-based)."""

    table: Table = "holding"
    type: RegisterType = "uint16"
    word_order: Literal["big", "little"] = "big"
    """Which register of a value of several holds its most significant part."""

    scale: float = 1.0
    """What the value read is multiplied by (`0.001` for Wh read as kWh)."""

    @model_validator(mode="after")
    def _fits(self) -> Self:
        if self.address + SIZES[self.type] - 1 > 65535:
            raise ValueError(f"{self.attribute!r} runs past the last register")
        if not math.isfinite(self.scale) or self.scale == 0:
            raise ValueError(f"{self.attribute!r}: `scale` is a number other than 0")
        return self


class DeviceSpec(ConnectorConfig):
    id: Identifier
    """Its entity's id."""

    kind: Kind = "meter"
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(default=502, ge=1, le=65535)
    unit: int = Field(default=1, ge=0, le=255)
    """The Modbus unit (slave) id: which device behind the host."""

    registers: tuple[RegisterSpec, ...] = ()
    sunspec: bool = False
    sunspec_base: int = Field(default=40000, ge=0, le=65000)

    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    """Set as they are: `carrier`, `measures`, `parent_meter`."""

    floor: FloorId | None = None
    at: Vec2 | None = None
    """Where it is on `floor`; without it, people place it (`manual_positions`)."""

    @model_validator(mode="after")
    def _one_way(self) -> Self:
        if self.sunspec == bool(self.registers):
            raise ValueError(
                f"device {self.id!r} is a SunSpec meter or has `registers`, one of them"
            )
        names = [r.attribute for r in self.registers]
        if len(set(names)) != len(names):
            raise ValueError(f"device {self.id!r}: attributes read twice")
        if (self.at is None) != (self.floor is None):
            raise ValueError(f"device {self.id!r}: `at` and `floor` go together")
        return self


class ModbusConfig(ConnectorConfig):
    devices: tuple[DeviceSpec, ...] = Field(min_length=1, max_length=2000)
    every: Duration = timedelta(seconds=10)
    timeout: float = Field(default=3.0, gt=0, le=60)
    """Seconds to connect, and for each request."""

    @field_validator("every")
    @classmethod
    def _often_enough(cls, every: timedelta) -> timedelta:
        if every < timedelta(seconds=1):
            raise ValueError("`every` is a second at least")
        return every

    @model_validator(mode="after")
    def _unique(self) -> Self:
        ids = [device.id for device in self.devices]
        if len(set(ids)) != len(ids):
            raise ValueError("device ids must be unique")
        return self


class ModbusReadError(Exception):
    """A device answered with an exception, or not as asked."""


class RegisterReader(Protocol):
    async def read(self, table: Table, address: int, count: int, unit: int) -> list[int]: ...

    async def close(self) -> None: ...


def decode(words: Sequence[int], type_: RegisterType, word_order: str = "big") -> float:
    """A value from its registers (each big-endian, as Modbus has them)."""
    ordered = list(words) if word_order == "big" else list(reversed(words))
    raw = b"".join(struct.pack(">H", w & 0xFFFF) for w in ordered)
    (value,) = struct.unpack(_FORMATS[type_], raw)
    return float(value)


@dataclass(frozen=True, slots=True)
class Request:
    table: Table
    address: int
    count: int
    registers: tuple[RegisterSpec, ...]


def requests_for(registers: Sequence[RegisterSpec]) -> list[Request]:
    """The fewest requests reading these registers: by table, near ones together, at most
    `MAX_REGISTERS` each."""
    found: list[Request] = []
    for table in ("holding", "input"):
        ordered = sorted((r for r in registers if r.table == table), key=lambda r: r.address)
        group: list[RegisterSpec] = []
        for register in ordered:
            end = register.address + SIZES[register.type]
            if group:
                start = group[0].address
                last = max(r.address + SIZES[r.type] for r in group)
                if register.address - last > MAX_GAP or end - start > MAX_REGISTERS:
                    found.append(_request(table, group))
                    group = []
            group.append(register)
        if group:
            found.append(_request(table, group))
    return found


def _request(table: Table, group: list[RegisterSpec]) -> Request:
    start = group[0].address
    end = max(r.address + SIZES[r.type] for r in group)
    return Request(table, start, end - start, tuple(group))


async def read_registers(reader: RegisterReader, device: DeviceSpec) -> dict[str, float]:
    values = {}
    for request in requests_for(device.registers):
        words = await reader.read(request.table, request.address, request.count, device.unit)
        if len(words) != request.count:
            raise ModbusReadError(f"{len(words)} registers for {request.count} asked")
        for register in request.registers:
            at = register.address - request.address
            raw = decode(words[at : at + SIZES[register.type]], register.type, register.word_order)
            if math.isfinite(raw):
                values[register.attribute] = raw * register.scale
    return values


async def find_sunspec_meter(reader: RegisterReader, base: int, unit: int) -> int:
    """The address of a SunSpec meter model's data (models 201 to 204), walking the
    models from `base`."""
    if tuple(await reader.read("holding", base, 2, unit)) != SUNSPEC_MARKER:
        raise ModbusReadError(f"no SunSpec marker at {base}")
    address = base + 2
    for _ in range(MAX_MODELS):
        model, length = await reader.read("holding", address, 2, unit)
        if model == SUNSPEC_END:
            break
        if model in SUNSPEC_METERS:
            if length < SUNSPEC_METER_LENGTH:
                raise ModbusReadError(f"SunSpec model {model} is {length} registers long")
            return address + 2
        address += 2 + length
    raise ModbusReadError("no SunSpec meter model (201 to 204)")


def _int16(word: int) -> int:
    return word - 0x10000 if word & 0x8000 else word


def _scaled(value: int | None, factor: int | None, unit: float = 1.0) -> float | None:
    """A point times ten to its scale factor, in `unit`; `None` when either is not
    implemented, or the factor is out of SunSpec's range."""
    if value is None or factor is None or not -10 <= factor <= 10:
        return None
    return value * 10.0**factor * unit


def sunspec_meter(words: Sequence[int]) -> dict[str, float]:
    """What a SunSpec meter model's data says (int and scale factor models 201 to 204):
    the points a meter does not implement are left out."""

    def signed(offset: int) -> int | None:
        word = words[offset]
        return None if word == 0x8000 else _int16(word)  # 0x8000: not implemented

    def acc32(offset: int) -> int | None:
        value = (words[offset] << 16) | words[offset + 1]
        return value or None  # 0: not implemented (an accumulator never reads 0 in use)

    voltage = signed(5) if signed(5) is not None else signed(9)  # phase to neutral, or to phase
    found = {
        "current": _scaled(signed(0), signed(4)),
        "voltage": _scaled(voltage, signed(13)),
        "frequency": _scaled(signed(14), signed(15)),
        "power": _scaled(signed(16), signed(20), 0.001),  # W → kW
        "power_factor": _scaled(signed(31), signed(35), 0.01),  # percent → 0 to 1
        "energy_exported": _scaled(acc32(36), signed(52), 0.001),  # Wh → kWh
        "energy": _scaled(acc32(44), signed(52), 0.001),
    }
    return {name: round(value, 6) for name, value in found.items() if value is not None}


class TcpReader:
    """Requests to one host, one at a time (pymodbus)."""

    def __init__(self, host: str, port: int, timeout: float) -> None:
        from pymodbus.client import AsyncModbusTcpClient

        # No reconnecting of its own: the next poll connects again.
        self._client = AsyncModbusTcpClient(
            host, port=port, timeout=timeout, retries=0, reconnect_delay=0
        )
        self._lock = asyncio.Lock()

    async def read(self, table: Table, address: int, count: int, unit: int) -> list[int]:
        from pymodbus.exceptions import ModbusException

        async with self._lock:
            if not self._client.connected and not await self._client.connect():
                raise ConnectionError("no connection")
            call = (
                self._client.read_holding_registers
                if table == "holding"
                else self._client.read_input_registers
            )
            try:
                response = await call(address, count=count, device_id=unit)
            except ModbusException as error:
                if cancelling():  # pymodbus makes a cancellation one of its errors
                    raise asyncio.CancelledError from error
                raise ModbusReadError(str(error)) from error  # no answer: this device's
            if response.isError():
                raise ModbusReadError(str(response))
            return list(response.registers)

    async def close(self) -> None:
        self._client.close()


class ModbusConnector(InboundConnector[ModbusConfig]):
    """Registers of Modbus TCP devices, as entities' attributes (ADR-0048)."""

    config_model = ModbusConfig

    @staticmethod
    def readers(host: str, port: int, timeout: float) -> RegisterReader:
        """How a host is reached (tests give their own)."""
        return TcpReader(host, port, timeout)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._meters: dict[str, int] = {}
        """Where each SunSpec meter's model was found."""
        self._told: dict[str, datetime] = {}
        self._placed: set[str] = set()

    @classmethod
    async def probe(
        cls, config: ModbusConfig, context: ConnectorContext | None = None
    ) -> str | None:
        del context
        device = config.devices[0]
        reader = cls.readers(device.host, device.port, config.timeout)
        try:
            values = await read_device(reader, device, {})
        finally:
            await reader.close()
        return f"{device.host}:{device.port} unit {device.unit}: {len(values)} value(s)"

    async def run(self) -> None:
        hosts: dict[tuple[str, int], list[DeviceSpec]] = {}
        for device in self.config.devices:
            hosts.setdefault((device.host, device.port), []).append(device)
        make = type(self).readers
        readers = {key: make(key[0], key[1], self.config.timeout) for key in hosts}
        try:
            while True:
                began = self.context.clock()
                answered = await asyncio.gather(
                    *(self._poll(readers[key], devices) for key, devices in hosts.items())
                )
                if any(answered):
                    self.health.connected()
                else:
                    self.health.error("no device answered")
                spent = (self.context.clock() - began).total_seconds()
                await asyncio.sleep(max(0.0, self.config.every.total_seconds() - spent))
        finally:
            for reader in readers.values():
                await reader.close()

    async def _poll(self, reader: RegisterReader, devices: Sequence[DeviceSpec]) -> int:
        answered = 0
        for device in devices:
            try:
                values = await read_device(reader, device, self._meters)
            except (ModbusReadError, ConnectionError, TimeoutError, OSError) as error:
                if cancelling():
                    raise asyncio.CancelledError from error
                self._meters.pop(device.id, None)  # found again next time
                self._failed(device, error)
                continue
            answered += 1
            self._told.pop(device.id, None)
            self.emit(self._patch(device, values))
        return answered

    def _patch(self, device: DeviceSpec, values: dict[str, float]) -> Any:
        fields: dict[str, Any] = {
            "kind": device.kind,
            "status": "ok",
            "attributes": {**device.attributes, **values},
        }
        if device.at is not None and device.id not in self._placed:
            self._placed.add(device.id)
            fields["position"] = {
                "x": device.at[0],
                "y": device.at[1],
                "floor": device.floor,
                "ts_source": self.context.clock(),
            }
        return self.patch(device.id, **fields)

    def _failed(self, device: DeviceSpec, error: Exception) -> None:
        now = self.context.clock()
        told = self._told.get(device.id)
        if told is None or now - told >= TOLD_EVERY:
            self._told[device.id] = now
            self.log.warning(
                "device did not answer",
                device=device.id,
                host=f"{device.host}:{device.port}",
                unit=device.unit,
                error=f"{type(error).__name__}: {error}",
            )


async def read_device(
    reader: RegisterReader, device: DeviceSpec, found: dict[str, int]
) -> dict[str, float]:
    """What a device says now: its registers, or a SunSpec meter's points."""
    if not device.sunspec:
        return await read_registers(reader, device)
    address = found.get(device.id)
    if address is None:
        address = found[device.id] = await find_sunspec_meter(
            reader, device.sunspec_base, device.unit
        )
    words = await reader.read("holding", address, SUNSPEC_METER_LENGTH, device.unit)
    if len(words) != SUNSPEC_METER_LENGTH:
        raise ModbusReadError(f"{len(words)} registers for {SUNSPEC_METER_LENGTH} asked")
    return sunspec_meter(words)
