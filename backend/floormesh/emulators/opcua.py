"""Machines over OPC UA, emulated for demos and tests (ADR-0054).

`floormesh emulate opcua FILE` serves machines as a server following OPC 40001-1
Machinery does: under `Machines` (at its standard NodeId), each machine with its
`Identification` (manufacturer, model, serial number, `ProductInstanceUri`) and, in its
`MachineryBuildingBlocks`, its `MachineryItemState` and `MachineryOperationMode`, whose
`CurrentState` says the state by its name and, in `Id`, by the node of that state. In
the emulator's own namespace (`urn:floormesh:emulator`) each machine also has its
counters (`Pieces`, `Scrap`), its `Program` and the `IdealCycle` it says (in seconds),
the `StopReason` of a stop, and a method, `ResetCounters`.

What a machine does follows the site's shifts (`shifts`, a `shifts.yaml`): out of
shifts and in planned stops it does not execute; in a shift it is set up first
(`setup`), then executes, a piece every `cycle` or so, `scrap` of them scrapped, but for
stops that come `stops` times an hour of work and last `stop_for` or so: waiting for
material or tooling, or broken down (out of service), with their reason. What happens
is drawn from a seed: the same file does the same.
"""

import asyncio
import logging
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Final, Literal, Self

import structlog
from pydantic import Field, model_validator

from floormesh.connectors.base import ConnectorConfig
from floormesh.connectors.crew import likelier_first
from floormesh.core.shifts import Schedule, ShiftCalendar, ShiftsFile
from floormesh.core.types import Duration, Identifier, utc_now
from floormesh.yamlio import load_yaml

log = structlog.get_logger(__name__)

DI: Final = "http://opcfoundation.org/UA/DI/"
MACHINERY: Final = "http://opcfoundation.org/UA/Machinery/"
OWN: Final = "urn:floormesh:emulator"
MACHINES: Final = 1001
"""`Machines`' NodeId in the Machinery namespace (OPC 40001-1, 9.2)."""

ITEM_STATES: Final = ("NotAvailable", "OutOfService", "NotExecuting", "Executing")
OPERATION_MODES: Final = ("None", "Maintenance", "Setup", "Processing")
REASONS: Final = ("material", "tooling", "quality", "breakdown")
"""Why a machine stops when nobody planned it, the first the most often; a breakdown puts
it out of service."""

type Security = Literal["none", "sign", "sign_and_encrypt"]


class EmulatedMachine(ConnectorConfig):
    id: Identifier
    """Its browse name, and its NodeIds' (`ns=…;s=<id>.Pieces`)."""

    manufacturer: str = Field(min_length=1, max_length=200)
    model: str = Field(min_length=1, max_length=200)
    serial: str = Field(min_length=1, max_length=100)
    product_instance_uri: str = Field(min_length=1, max_length=2048)
    """Its asset's global id: an AAS shell's `globalAssetId` (ADR-0049)."""

    year: int | None = Field(default=None, ge=1900, le=2200)
    program: str = "P-100"
    cycle: Duration = timedelta(seconds=30)
    """A piece takes this long, or so."""

    ideal: Duration | None = None
    """How long its program says a piece should take (`IdealCycle`): `cycle` by default;
    a machine slower than its program shows a performance under 100 %."""

    scrap: float = Field(default=0.02, ge=0, le=0.5)
    setup: Duration = timedelta(minutes=10)
    """At the start of a shift, before it executes."""

    stops: float = Field(default=1.0, ge=0, le=60)
    """Stops nobody planned, an hour of work."""

    stop_for: Duration = timedelta(minutes=4)
    """A stop lasts this long, or so."""

    @model_validator(mode="after")
    def _cycle(self) -> Self:
        if self.cycle < timedelta(seconds=1):
            raise ValueError(f"machine {self.id!r}: `cycle` is a second at least")
        if self.ideal is not None and self.ideal <= timedelta(0):
            raise ValueError(f"machine {self.id!r}: `ideal` is positive")
        return self


class OpcUaEmulator(ConnectorConfig):
    """An emulator's file."""

    host: str = "0.0.0.0"  # noqa: S104 (a container's port)
    port: int = Field(default=4840, ge=1, le=65535)
    path: str = "/floormesh/"
    every: Duration = timedelta(seconds=1)
    """How often the machines move on."""

    shifts: Path | None = None
    """The site's `shifts.yaml`, relative to this file."""

    security: tuple[Security, ...] = ("none", "sign_and_encrypt")
    """The endpoints offered (with `Basic256Sha256` and `Aes128_Sha256_RsaOaep`)."""

    users: dict[str, str] = Field(default_factory=dict)
    """Users and their passwords; anonymous is welcome all the same."""

    pki: Path | None = None
    """Where its certificate is kept, relative to this file; made at each start without."""

    seed: int = 0
    machines: tuple[EmulatedMachine, ...] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def _unique(self) -> Self:
        ids = [machine.id for machine in self.machines]
        if len(set(ids)) != len(ids):
            raise ValueError("machine ids must be unique")
        if not self.security:
            raise ValueError("`security` offers one endpoint at least")
        return self

    @classmethod
    def load(cls, path: Path) -> Self:
        config = cls.model_validate(load_yaml(path.read_text(encoding="utf-8")) or {})
        updates: dict[str, Path] = {}
        for name in ("shifts", "pki"):
            value = getattr(config, name)
            if value is not None and not value.is_absolute():
                updates[name] = path.parent / value
        return config.model_copy(update=updates)

    @property
    def endpoint(self) -> str:
        return f"opc.tcp://{self.host}:{self.port}{self.path}"


@dataclass
class Doing:
    """What a machine does now, and has done."""

    state: str = "NotExecuting"
    mode: str = "None"
    reason: str = ""
    pieces: int = 0
    scrap: int = 0
    made: float = 0.0
    """The piece in the making, as a share."""

    stopped_until: datetime | None = None
    stopped_why: str = ""
    shift_started: datetime | None = None
    changed: set[str] = field(default_factory=set)


class Machine:
    """A machine's life, moved on by `step`."""

    def __init__(self, spec: EmulatedMachine, rng: random.Random) -> None:
        self.spec = spec
        self.rng = rng
        self.doing = Doing()

    def step(self, now: datetime, seconds: float, schedule: Schedule | None) -> set[str]:
        """Move on by `seconds` to `now`; what changed (`state`, `mode`, `reason`,
        `pieces`, `scrap`)."""
        doing, spec = self.doing, self.spec
        doing.changed = set()
        shift = schedule.shift_at(now) if schedule is not None else None
        planned_stop = schedule.stop_at(now) if schedule is not None else None
        if schedule is not None and shift is None:
            self._set("NotExecuting", "None", "")
            doing.stopped_until = None
            return doing.changed
        if planned_stop is not None:
            self._set("NotExecuting", "None", "")
            return doing.changed
        began = shift.start if shift is not None else None
        if began is not None and now - began < spec.setup:
            self._set("NotExecuting", "Setup", "setup")
            return doing.changed
        if doing.stopped_until is not None and now < doing.stopped_until:
            out = doing.stopped_why == "breakdown"
            self._set("OutOfService" if out else "NotExecuting", "Processing", doing.stopped_why)
            return doing.changed
        doing.stopped_until = None
        if self.rng.random() < spec.stops * seconds / 3600:
            doing.stopped_why = likelier_first(self.rng, REASONS)
            lasts = spec.stop_for.total_seconds() * self.rng.uniform(0.5, 1.5)
            doing.stopped_until = now + timedelta(seconds=lasts)
            out = doing.stopped_why == "breakdown"
            self._set("OutOfService" if out else "NotExecuting", "Processing", doing.stopped_why)
            return doing.changed
        self._set("Executing", "Processing", "")
        doing.made += seconds / spec.cycle.total_seconds() * self.rng.uniform(0.85, 1.05)
        while doing.made >= 1:
            doing.made -= 1
            doing.pieces += 1
            doing.changed.add("pieces")
            if self.rng.random() < spec.scrap:
                doing.scrap += 1
                doing.changed.add("scrap")
        return doing.changed

    def reset(self) -> None:
        self.doing.pieces = self.doing.scrap = 0
        self.doing.made = 0.0
        self.doing.changed |= {"pieces", "scrap"}

    def _set(self, state: str, mode: str, reason: str) -> None:
        doing = self.doing
        for name, value in (("state", state), ("mode", mode), ("reason", reason)):
            if getattr(doing, name) != value:
                setattr(doing, name, value)
                doing.changed.add(name)


def schedule_of(config: OpcUaEmulator) -> Schedule | None:
    calendar = (
        ShiftCalendar(ShiftsFile.load(config.shifts))
        if config.shifts is not None
        else ShiftCalendar()
    )
    return calendar.schedule(())


@dataclass
class Served:
    """A machine's nodes on the server."""

    item_state: Any
    item_state_id: Any
    mode: Any
    mode_id: Any
    pieces: Any
    scrap: Any
    reason: Any


class Emulation:
    """The server and its machines."""

    def __init__(self, config: OpcUaEmulator, *, clock: Callable[[], datetime] = utc_now) -> None:
        self.config = config
        self.clock = clock
        rng = random.Random(config.seed)  # noqa: S311 (a simulation)
        self.machines = {
            spec.id: Machine(spec, random.Random(rng.getrandbits(64)))  # noqa: S311
            for spec in config.machines
        }
        self.schedule = schedule_of(config)
        self.server: Any = None
        self.certificate: bytes | None = None
        """Its certificate (DER), with security."""

        self._served: dict[str, Served] = {}
        self._states: dict[str, Any] = {}

    async def start(self) -> None:
        from asyncua import ua
        from asyncua.server.server import Server
        from asyncua.server.user_managers import UserManager

        users = self.config.users

        class Users(UserManager):
            def get_user(
                self,
                iserver: Any,
                username: str | None = None,
                password: str | None = None,
                certificate: Any = None,
            ) -> Any:
                from asyncua.crypto.permission_rules import User, UserRole

                del iserver, certificate
                if username is None:
                    return User(role=UserRole.User, name="anonymous")
                if users.get(username) == password:
                    return User(role=UserRole.User, name=username)
                return None

        server = Server(user_manager=Users())
        await server.init()
        server.set_endpoint(self.config.endpoint)
        server.set_server_name("FloorMesh OPC UA emulator")
        await server.set_application_uri("urn:floormesh:emulator:server")
        policies = []
        for security in self.config.security:
            if security == "none":
                policies.append(ua.SecurityPolicyType.NoSecurity)
            elif security == "sign":
                policies += [
                    ua.SecurityPolicyType.Basic256Sha256_Sign,
                    ua.SecurityPolicyType.Aes128Sha256RsaOaep_Sign,
                ]
            else:
                policies += [
                    ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt,
                    ua.SecurityPolicyType.Aes128Sha256RsaOaep_SignAndEncrypt,
                ]
        server.set_security_policy(policies)
        if any(security != "none" for security in self.config.security):
            certificate, key = await asyncio.to_thread(server_key, self.config.pki)
            self.certificate = certificate
            await server.load_certificate(certificate, format="der")
            await server.load_private_key(key, format="pem")
        await self._build(server)
        await server.start()
        self.server = server
        await self.step(0.0)

    async def stop(self) -> None:
        if self.server is not None:
            await self.server.stop()
            self.server = None

    async def _build(self, server: Any) -> None:
        from asyncua import ua
        from asyncua.ua.object_ids import ObjectIds

        di = await server.register_namespace(DI)
        machinery = await server.register_namespace(MACHINERY)
        own = await server.register_namespace(OWN)
        objects = server.get_objects_node()
        folder = await objects.add_folder(f"ns={machinery};i={MACHINES}", f"{machinery}:Machines")
        states = await objects.add_folder(f"ns={own};s=States", f"{own}:States")
        for name in ITEM_STATES:
            self._states[f"item.{name}"] = (
                await states.add_object(f"ns={own};s=States.Item.{name}", f"{machinery}:{name}")
            ).nodeid
        for name in OPERATION_MODES:
            self._states[f"mode.{name}"] = (
                await states.add_object(f"ns={own};s=States.Mode.{name}", f"{machinery}:{name}")
            ).nodeid
        for spec in self.config.machines:
            at = f"ns={own};s={spec.id}"
            machine = await folder.add_object(at, f"{own}:{spec.id}")
            identification = await machine.add_object(
                f"{at}.Identification", f"{di}:Identification"
            )
            properties: list[tuple[str, Any]] = [
                ("Manufacturer", ua.LocalizedText(spec.manufacturer, "en")),
                ("Model", ua.LocalizedText(spec.model, "en")),
                ("SerialNumber", spec.serial),
                ("ProductInstanceUri", spec.product_instance_uri),
            ]
            for name, value in properties:
                await identification.add_property(
                    f"{at}.Identification.{name}", f"{di}:{name}", value
                )
            if spec.year is not None:
                await identification.add_property(
                    f"{at}.Identification.YearOfConstruction",
                    f"{machinery}:YearOfConstruction",
                    ua.Variant(spec.year, ua.VariantType.UInt16),
                )
            blocks = await machine.add_folder(
                f"{at}.MachineryBuildingBlocks", f"{machinery}:MachineryBuildingBlocks"
            )
            await blocks.add_reference(identification, ObjectIds.HasComponent)
            item_state, item_id = await self._state_machine(
                blocks,
                f"{at}.MachineryItemState",
                f"{machinery}:MachineryItemState",
                "item.NotExecuting",
            )
            mode, mode_id = await self._state_machine(
                blocks,
                f"{at}.MachineryOperationMode",
                f"{machinery}:MachineryOperationMode",
                "mode.None",
            )
            pieces = await machine.add_variable(
                f"{at}.Pieces", f"{own}:Pieces", ua.Variant(0, ua.VariantType.UInt32)
            )
            scrap = await machine.add_variable(
                f"{at}.Scrap", f"{own}:Scrap", ua.Variant(0, ua.VariantType.UInt32)
            )
            program = await machine.add_variable(f"{at}.Program", f"{own}:Program", spec.program)
            await program.set_writable()  # a client may load another
            reason = await machine.add_variable(f"{at}.StopReason", f"{own}:StopReason", "")
            ideal = (spec.ideal or spec.cycle).total_seconds()
            await machine.add_variable(
                f"{at}.IdealCycle", f"{own}:IdealCycle", ua.Variant(ideal, ua.VariantType.Double)
            )
            await machine.add_method(
                f"{at}.ResetCounters", f"{own}:ResetCounters", self._resetter(spec.id), [], []
            )
            self._served[spec.id] = Served(
                item_state, item_id, mode, mode_id, pieces, scrap, reason
            )

    async def _state_machine(
        self, parent: Any, at: str, name: str, initial: str
    ) -> tuple[Any, Any]:
        from asyncua import ua

        machine = await parent.add_object(at, name)
        current = await machine.add_variable(
            f"{at}.CurrentState",
            "0:CurrentState",
            ua.LocalizedText(initial.partition(".")[2], "en"),
        )
        identifier = await current.add_property(
            f"{at}.CurrentState.Id", "0:Id", self._states[initial]
        )
        return current, identifier

    def _resetter(self, machine_id: str) -> Callable[..., Any]:
        async def reset(parent: Any) -> list[Any]:
            del parent
            self.machines[machine_id].reset()
            await self.step_one(machine_id)
            log.info("counters reset", machine=machine_id)
            return []

        return reset

    async def step(self, seconds: float) -> None:
        """Move every machine on by `seconds`, and write what changed (all at first)."""
        now = self.clock()
        for machine_id, machine in self.machines.items():
            if machine.step(now, seconds, self.schedule) or seconds == 0:
                await self.step_one(machine_id)

    async def step_one(self, machine_id: str) -> None:
        """Write what changed of a machine (everything, when nothing did)."""
        from asyncua import ua

        doing = self.machines[machine_id].doing
        served = self._served[machine_id]
        changed = doing.changed or {"state", "mode", "reason", "pieces", "scrap"}
        if "state" in changed:
            await served.item_state.write_value(ua.LocalizedText(doing.state, "en"))
            await served.item_state_id.write_value(self._states[f"item.{doing.state}"])
        if "mode" in changed:
            await served.mode.write_value(ua.LocalizedText(doing.mode, "en"))
            await served.mode_id.write_value(self._states[f"mode.{doing.mode}"])
        if "reason" in changed:
            await served.reason.write_value(doing.reason)
        if "pieces" in changed:
            await served.pieces.write_value(ua.Variant(doing.pieces, ua.VariantType.UInt32))
        if "scrap" in changed:
            await served.scrap.write_value(ua.Variant(doing.scrap, ua.VariantType.UInt32))
        doing.changed = set()


def server_key(pki: Path | None) -> tuple[bytes, bytes]:
    """The emulator's certificate (DER) and key (PEM): kept in `pki` when there is one."""
    from asyncua.crypto import cert_gen
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    from cryptography.x509.oid import ExtendedKeyUsageOID

    if pki is not None and (pki / "server.der").exists() and (pki / "server.pem").exists():
        return (pki / "server.der").read_bytes(), (pki / "server.pem").read_bytes()
    key = cert_gen.generate_private_key()
    certificate = cert_gen.generate_self_signed_app_certificate(
        key,
        "FloorMesh OPC UA emulator",
        {},
        [
            x509.UniformResourceIdentifier("urn:floormesh:emulator:server"),
            x509.DNSName("opcua-emulator"),
            x509.DNSName("localhost"),
        ],
        [ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH],
        days=10 * 365,
    )
    der = certificate.public_bytes(serialization.Encoding.DER)
    pem = cert_gen.dump_private_key_as_pem(key)
    if pki is not None:
        pki.mkdir(parents=True, exist_ok=True)
        (pki / "server.der").write_bytes(der)
        (pki / "server.pem").write_bytes(pem)
        (pki / "server.pem").chmod(0o600)
    return der, pem


async def emulate(
    config: OpcUaEmulator,
    *,
    clock: Callable[[], datetime] = utc_now,
    started: asyncio.Event | None = None,
) -> None:
    """Serve the machines until cancelled."""
    logging.getLogger("asyncua").setLevel(logging.WARNING)
    emulation = Emulation(config, clock=clock)
    await emulation.start()
    try:
        log.info("opcua emulator serving", endpoint=config.endpoint, machines=len(config.machines))
        if started is not None:
            started.set()
        tick = config.every.total_seconds()
        while True:
            await asyncio.sleep(tick)
            await emulation.step(tick)
    finally:
        await emulation.stop()
