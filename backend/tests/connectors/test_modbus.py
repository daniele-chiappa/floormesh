"""The `modbus` connector (ADR-0048): registers read, SunSpec meters found and read."""

import asyncio
import logging
import socket
import struct
from collections.abc import Callable, Iterable
from datetime import timedelta

import pytest
from pydantic import ValidationError
from pymodbus.server import ModbusTcpServer
from pymodbus.simulator import DataType, SimData, SimDevice

from floormesh.connectors.definitions import check_definition
from floormesh.connectors.modbus import (
    SUNSPEC_METER_LENGTH,
    DeviceSpec,
    ModbusConfig,
    ModbusConnector,
    ModbusReadError,
    RegisterSpec,
    Table,
    TcpReader,
    decode,
    find_sunspec_meter,
    read_device,
    requests_for,
    sunspec_meter,
)
from floormesh.connectors.registry import ConnectorRegistry
from tests.connectors.support import make_context
from tests.support import FakeClock


class Registers:
    """A fake device: its registers by table and address, and the requests it got."""

    def __init__(self, unit: int = 1) -> None:
        self.unit = unit
        self.words: dict[tuple[str, int], int] = {}
        self.requests: list[tuple[str, int, int]] = []
        self.down = False

    def put(self, address: int, words: Iterable[int], table: str = "holding") -> None:
        for offset, word in enumerate(words):
            self.words[(table, address + offset)] = word & 0xFFFF

    async def read(self, table: Table, address: int, count: int, unit: int) -> list[int]:
        if self.down:
            raise ConnectionError("no connection")
        if unit != self.unit:
            raise ModbusReadError("no such unit")
        self.requests.append((table, address, count))
        return [self.words.get((table, address + n), 0) for n in range(count)]

    async def close(self) -> None:
        pass


def words(fmt: str, value: float) -> list[int]:
    raw = struct.pack(fmt, value)
    return [int.from_bytes(raw[i : i + 2], "big") for i in range(0, len(raw), 2)]


def test_values_decode_from_their_registers() -> None:
    assert decode([0xFFFE], "int16") == -2
    assert decode([0xFFFE], "uint16") == 65534
    assert decode(words(">I", 123456), "uint32") == 123456
    assert decode(list(reversed(words(">I", 123456))), "uint32", "little") == 123456
    assert decode(words(">f", 1.5), "float32") == 1.5
    assert decode(words(">d", -2.25), "float64") == -2.25
    assert decode(words(">q", -(2**40)), "int64") == -(2**40)


def test_near_registers_are_read_together() -> None:
    registers = [
        RegisterSpec(attribute="a", address=10, type="uint32"),
        RegisterSpec(attribute="b", address=14, type="int16"),  # 2 registers apart: together
        RegisterSpec(attribute="c", address=100, type="float32"),  # far: another request
        RegisterSpec(attribute="d", address=10, table="input"),
        # 16 apart each, near enough, but no request reads more than 125 registers.
        *(RegisterSpec(attribute=f"r{k}", address=400 + 16 * k) for k in range(9)),
    ]

    found = [(r.table, r.address, r.count, len(r.registers)) for r in requests_for(registers)]

    assert found == [
        ("holding", 10, 5, 2),
        ("holding", 100, 2, 1),
        ("holding", 400, 113, 8),
        ("holding", 528, 1, 1),
        ("input", 10, 1, 1),
    ]


async def test_a_device_with_registers() -> None:
    device = DeviceSpec(
        id="M-1",
        host="10.0.0.5",
        registers=(
            RegisterSpec(attribute="energy", address=0, type="uint32", scale=0.01),
            RegisterSpec(attribute="power", address=2, type="int16", scale=0.1),
            RegisterSpec(attribute="temperature", address=5, type="float32", table="input"),
        ),
    )
    fake = Registers()
    fake.put(0, words(">I", 1234567))
    fake.put(2, [0xFF9C])  # -100
    fake.put(5, words(">f", 21.5), table="input")

    values = await read_device(fake, device, {})

    assert values == pytest.approx({"energy": 12345.67, "power": -10.0, "temperature": 21.5})
    assert fake.requests == [("holding", 0, 3), ("input", 5, 2)]


def sunspec_device(fake: Registers, *, base: int = 40000, model: int = 203) -> None:
    """A SunSpec device: the marker, the common model, a meter model, the end."""
    fake.put(base, [0x5375, 0x6E53])
    fake.put(base + 2, [1, 66])  # the common model, 66 registers
    meter = [0x8000] * SUNSPEC_METER_LENGTH  # nothing implemented...
    meter[0], meter[4] = 125, 0xFFFF  # 12.5 A (scale factor -1)
    meter[5], meter[13] = 2301, 0xFFFF  # 230.1 V
    meter[14], meter[15] = 5000, 0xFFFE  # 50.00 Hz
    meter[16], meter[20] = 4321, 1  # 43,210 W
    meter[31], meter[35] = 950, 0xFFFF  # 95.0 %
    meter[36:38] = [0, 0]  # nothing exported: not implemented
    meter[44:46] = words(">I", 1_234_567)  # Wh, scale factor 1: 12,345,670 Wh
    meter[52] = 1
    fake.put(base + 70, [model, SUNSPEC_METER_LENGTH, *meter])
    fake.put(base + 70 + 2 + SUNSPEC_METER_LENGTH, [0xFFFF, 0])


async def test_a_sunspec_meter_is_found_and_read() -> None:
    fake = Registers(unit=3)
    sunspec_device(fake)
    device = DeviceSpec(id="M-1", host="gw", unit=3, sunspec=True)
    found: dict[str, int] = {}

    values = await read_device(fake, device, found)

    assert values == pytest.approx(
        {
            "current": 12.5,
            "voltage": 230.1,
            "frequency": 50.0,
            "power": 43.21,
            "power_factor": 0.95,
            "energy": 12345.67,
        }
    )
    assert found == {"M-1": 40072}
    fake.requests.clear()
    await read_device(fake, device, found)  # found once: one request after
    assert fake.requests == [("holding", 40072, SUNSPEC_METER_LENGTH)]


async def test_not_a_sunspec_meter() -> None:
    fake = Registers()
    with pytest.raises(ModbusReadError, match="no SunSpec marker"):
        await find_sunspec_meter(fake, 40000, 1)
    sunspec_device(fake, model=101)  # an inverter, not a meter
    with pytest.raises(ModbusReadError, match="no SunSpec meter model"):
        await find_sunspec_meter(fake, 40000, 1)


def test_a_meter_says_what_it_implements() -> None:
    nothing = [0x8000] * SUNSPEC_METER_LENGTH
    nothing[36:52] = [0] * 16  # accumulators read 0 when not implemented
    assert sunspec_meter(nothing) == {}
    # A point without its scale factor cannot be read.
    energy = list(nothing)
    energy[44:46] = [0, 1000]
    assert sunspec_meter(energy) == {}
    energy[52] = 0
    assert sunspec_meter(energy) == {"energy": 1.0}


def test_configurations_are_checked() -> None:
    with pytest.raises(ValidationError, match="SunSpec meter or has `registers`"):
        DeviceSpec(id="M-1", host="h")
    with pytest.raises(ValidationError, match="runs past the last register"):
        RegisterSpec(attribute="e", address=65535, type="uint32")
    with pytest.raises(ValidationError, match="`at` and `floor` go together"):
        DeviceSpec(id="M-1", host="h", sunspec=True, at=(1, 2))
    with pytest.raises(ValidationError, match="device ids must be unique"):
        ModbusConfig(devices=(DeviceSpec(id="M-1", host="h", sunspec=True),) * 2)
    with pytest.raises(ValidationError, match="a second at least"):
        ModbusConfig.model_validate(
            {"devices": [{"id": "M-1", "host": "h", "sunspec": True}], "every": 0.5}
        )
    assert ModbusConfig.model_validate(
        {"devices": [{"id": "M-1", "host": "h", "sunspec": True}], "every": "30s"}
    ).every == timedelta(seconds=30)


async def wait_for(condition: Callable[[], bool], seconds: float = 5.0) -> None:
    for _ in range(int(seconds / 0.01)):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the condition was not met in time")


async def test_the_connector_reads_every_device_and_tells_of_those_silent() -> None:
    gateway, meter = Registers(unit=2), Registers(unit=1)
    sunspec_device(meter)
    gateway.put(10, words(">f", 4.5))
    hosts = {"gw": gateway, "meter": meter}

    class Connector(ModbusConnector):
        readers = staticmethod(lambda host, port, timeout: hosts[host])

    config = ModbusConfig.model_validate(
        {
            "every": "1s",
            "devices": [
                {"id": "M-1", "host": "meter", "sunspec": True, "floor": "A1", "at": [3, 4],
                 "attributes": {"carrier": "electricity", "measures": "hall"}},
                {"id": "AIR-1", "host": "gw", "unit": 2,
                 "attributes": {"carrier": "compressed_air"},
                 "registers": [{"attribute": "power", "address": 10, "type": "float32"}]},
                {"id": "LOST", "host": "gw", "unit": 9,
                 "registers": [{"attribute": "x", "address": 0}]},
            ],
        }
    )  # fmt: skip
    connector = Connector("meters", config, make_context(FakeClock()), type_name="modbus")
    store = connector.context.ingestor.store
    await connector.start()
    try:
        await wait_for(lambda: store.get("M-1") is not None and store.get("AIR-1") is not None)
        assert connector.health.snapshot().state == "connected"
    finally:
        await connector.stop()

    meter_entity, air = store.get("M-1"), store.get("AIR-1")
    assert meter_entity is not None
    assert air is not None
    assert meter_entity.kind == "meter"
    assert meter_entity.attributes["energy"] == pytest.approx(12345.67)
    assert meter_entity.attributes["measures"] == "hall"
    assert meter_entity.position is not None
    assert (meter_entity.position.x, meter_entity.position.y) == (3, 4)
    assert air.attributes == {"carrier": "compressed_air", "power": 4.5}
    assert store.get("LOST") is None
    [told] = [e for e in connector.health.log if "did not answer" in e.message]
    assert told.level == "warning"


async def test_no_device_answering_is_an_error() -> None:
    down = Registers()
    down.down = True

    class Connector(ModbusConnector):
        readers = staticmethod(lambda host, port, timeout: down)

    config = ModbusConfig.model_validate(
        {"devices": [{"id": "M-1", "host": "h", "sunspec": True}], "every": "1s"}
    )
    connector = Connector("meters", config, make_context(FakeClock()), type_name="modbus")
    await connector.start()
    try:
        await wait_for(lambda: connector.health.snapshot().state == "error")
        assert connector.health.snapshot().last_error == "no device answered"
    finally:
        await connector.stop()


def test_the_type_is_registered() -> None:
    registry = ConnectorRegistry.discover()
    config = {"devices": [{"id": "M-1", "host": "10.0.0.5", "sunspec": True}]}
    assert check_definition("modbus", config, registry, {}) == []


async def test_over_modbus_tcp_against_a_real_server() -> None:
    """The real protocol: a pymodbus server holding a SunSpec meter at unit 3."""
    logging.getLogger("pymodbus").setLevel(logging.CRITICAL)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    image = Registers()
    sunspec_device(image)
    holding = [SimData(40000, count=200, values=0, datatype=DataType.REGISTERS)]
    bits = [SimData(0, count=1, values=False, datatype=DataType.BITS)]
    server = ModbusTcpServer(
        [SimDevice(3, simdata=(bits, bits, holding, holding))], address=("127.0.0.1", port)
    )
    serving = asyncio.create_task(server.serve_forever())
    try:
        await wait_for(server.is_active)
        words = [image.words.get(("holding", 40000 + n), 0) for n in range(200)]
        await server.async_setValues(3, 3, 40000, words)
        config = ModbusConfig.model_validate(
            {"devices": [{"id": "M-1", "host": "127.0.0.1", "port": port, "unit": 3,
                          "sunspec": True}]}
        )  # fmt: skip
        assert await ModbusConnector.probe(config) == f"127.0.0.1:{port} unit 3: 6 value(s)"
        reader = TcpReader("127.0.0.1", port, 2.0)
        try:
            values = await read_device(reader, config.devices[0], {})
            with pytest.raises(ModbusReadError):
                await reader.read("holding", 40000, 2, 9)  # no such unit
        finally:
            await reader.close()
    finally:
        await server.shutdown()  # type: ignore[no-untyped-call]
        serving.cancel()
    assert values["energy"] == pytest.approx(12345.67)
    assert values["power"] == pytest.approx(43.21)


async def test_a_device_that_never_answers_is_its_own_and_stopping_waits_for_nothing() -> None:
    """A host that takes the connection and answers nothing: the real client gives up after
    its timeout and the device is told of, the instance going on (it used to crash on
    pymodbus's error). Stopped while a request waits, it stops: pymodbus makes the
    cancellation an error of its own, which once restarted the connector for ever."""
    logging.getLogger("pymodbus").setLevel(logging.CRITICAL)

    async def silent(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read()  # takes what it is sent, until the client goes
        writer.close()

    server = await asyncio.start_server(silent, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    config = ModbusConfig.model_validate(
        {"devices": [{"id": "M-1", "host": "127.0.0.1", "port": port, "sunspec": True}],
         "every": "1s", "timeout": 0.5}
    )  # fmt: skip
    connector = ModbusConnector("meters", config, make_context(FakeClock()), type_name="modbus")
    try:
        reader = TcpReader("127.0.0.1", port, 0.5)
        try:
            with pytest.raises(ModbusReadError):
                await reader.read("holding", 40000, 2, 1)
        finally:
            await reader.close()

        await connector.start()
        await wait_for(lambda: connector.health.snapshot().state == "error")
        assert connector.health.snapshot().last_error == "no device answered"  # not a crash
        await asyncio.sleep(0.2)  # a request under way
        await asyncio.wait_for(connector.stop(), 5)
        assert connector.health.snapshot().state == "stopped"
    finally:
        server.close()
