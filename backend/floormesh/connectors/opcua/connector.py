"""The `opcua` connector: an OPC UA server's values as entities (ADR-0054).

An instance keeps a session with one server, as its config says (security, user,
trusted certificates), and follows the nodes of its devices: each device an entity,
each node an attribute (or its status). A lost connection ends `run()`: the connector
is started again with every connector's backoff, its session anew, its server's
certificate checked again, its nodes found and followed again.
"""

import asyncio
import contextlib
import socket
from collections.abc import Coroutine, Sequence
from datetime import timedelta
from typing import Any, ClassVar, Final
from urllib.parse import urlsplit

from asyncua.client.ua_client import UaClientState
from asyncua.ua.object_ids import ObjectIds
from asyncua.ua.uaerrors import UaStatusCodeError
from pydantic import JsonValue

from floormesh.connectors.base import CommandOutcome, ConnectorContext, InboundConnector
from floormesh.connectors.opcua.certificates import CertificateStore, MemoryCertificates
from floormesh.connectors.opcua.commands import carry_out
from floormesh.connectors.opcua.config import DeviceSpec, OpcUaConfig
from floormesh.connectors.opcua.follow import (
    FALLBACK_EVERY,
    Followed,
    Gathered,
    SubscriptionRefusedError,
    read_every,
    resolve,
    subscribe,
)
from floormesh.connectors.opcua.nodes import NodeNotFoundError, Resolver
from floormesh.connectors.opcua.session import Opened, open_session
from floormesh.core.entity import Entity

ALIVE_EVERY: Final = timedelta(seconds=30)
"""How often each device is heard of while connected, changed or not."""

SERVER_STATES: Final = {
    0: "running",
    1: "failed",
    2: "no configuration",
    3: "suspended",
    4: "shutting down",
    5: "test",
    6: "communication fault",
    7: "unknown",
}


class OpcUaConnector(InboundConnector[OpcUaConfig]):
    """A session with an OPC UA server, its devices' nodes followed (ADR-0054)."""

    config_model = OpcUaConfig

    fallback: ClassVar[CertificateStore | None] = None
    """FloorMesh's certificate when the runtime gives none (tests, a CLI): made once."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._placed: set[str] = set()
        self._gathered = Gathered()
        self._session: tuple[Opened, Resolver, dict[str, DeviceSpec]] | None = None
        """While connected: the session, what it found, and the devices by entity id."""

    @classmethod
    def certificates(cls, context: ConnectorContext | None) -> CertificateStore:
        if context is not None and context.certificates is not None:
            return context.certificates
        if cls.fallback is None:
            cls.fallback = MemoryCertificates(socket.gethostname())
        return cls.fallback

    @classmethod
    async def probe(cls, config: OpcUaConfig, context: ConnectorContext | None = None) -> str:
        opened = await open_session(config, cls.certificates(context), name="probe")
        missing: list[str] = []
        try:
            about = await describe_server(opened)
            if config.devices or config.machinery is not None:
                devices, found = await resolve(
                    opened.client, config, lambda event, **values: missing.append(values["why"])
                )
        finally:
            await opened.client.disconnect()
        reached = f"{urlsplit(config.endpoint).netloc}: {about}"
        if not config.devices and config.machinery is None:
            return reached
        total = sum(len(d.nodes) + (d.status is not None) for d in devices)
        if config.machinery is not None:
            machines = len(devices) - len(config.devices)
            reached += f"; {machines} machine{'s' if machines != 1 else ''}"
        reached += f"; {len(found)} of {total} nodes found"
        return reached + (f" ({missing[0]})" if missing else "")

    async def run(self) -> None:
        opened = await open_session(self.config, self.certificates(self.context), name=self.id)
        try:
            self._connected(opened, await describe_server(opened))
            devices, followed = await resolve(opened.client, self.config, self.log.warning)
            self._session = (opened, Resolver(opened.client), {d.id: d for d in devices})
            self._announce(devices)
            await first_of(self._lost(opened), self._follow(opened, followed), self._alive(devices))
        finally:
            self._session = None
            await opened.client.disconnect()

    async def command(
        self, entity: Entity, name: str, args: dict[str, JsonValue]
    ) -> tuple[CommandOutcome, str | None]:
        """Call the method, or write the variable, the entity's device declares as `name`;
        nothing it does not declare (ADR-0054)."""
        session = self._session
        if session is None:
            machinery = self.config.machinery
            declared = [c for d in self.config.devices if d.id == entity.id for c in d.commands]
            declared += list(machinery.commands) if machinery is not None else []
            if any(command.name == name for command in declared):
                return "refused", "the server is not connected"
            return "refused", f"no command {name!r} is declared for {entity.id}"
        device = session[2].get(entity.id)
        spec = (
            None if device is None else next((c for c in device.commands if c.name == name), None)
        )
        if device is None or spec is None:
            return "refused", f"no command {name!r} is declared for {entity.id}"
        opened, resolver, _ = session
        try:
            root = await resolver.node(device.root) if device.root is not None else None
            async with asyncio.timeout(spec.timeout):
                outcome = await carry_out(opened.client, resolver, root, spec, args)
        except TimeoutError:
            return "timed_out", f"no answer within {spec.timeout:g} s"
        except NodeNotFoundError as error:
            return "refused", str(error)
        except UaStatusCodeError as error:
            return "refused", f"the server answered {type(error).__name__}"
        self.log.info("command carried out", entity=entity.id, command=name, outcome=outcome[0])
        return outcome

    async def _alive(self, devices: Sequence[DeviceSpec]) -> None:
        """Each device heard of now and then while the server is connected: one whose
        values do not change is not silent to its widget's presence (ADR-0037)."""
        while True:
            await asyncio.sleep(ALIVE_EVERY.total_seconds())
            for device in devices:
                self.emit(self.patch(device.id))

    async def _lost(self, opened: Opened) -> None:
        async with opened.client.subscribe_state() as states:
            await states.wait_for_state(UaClientState.DISCONNECTED)
        raise ConnectionError("the connection to the server was lost")

    async def _follow(self, opened: Opened, followed: list[Followed]) -> None:
        if not followed:
            await asyncio.Event().wait()
        client, clock = opened.client, self.context.clock
        if self.config.every is not None:
            await read_every(
                client, self.config.every, followed, self._gathered, self._flush, clock
            )
            return
        try:
            await subscribe(
                client, self.config, followed, self._gathered, self._flush, self.log.warning
            )
        except SubscriptionRefusedError as error:
            self.log.warning(
                "the server takes no subscription: its nodes are read every 10 s", why=str(error)
            )
            await read_every(client, FALLBACK_EVERY, followed, self._gathered, self._flush, clock)

    def _announce(self, devices: Sequence[DeviceSpec]) -> None:
        """Each device's entity, as the config (or the machine's nameplate) says it: its
        kind, its attributes, its place; `ok` until its status node says otherwise."""
        for device in devices:
            fields: dict[str, Any] = {"kind": device.kind}
            if device.attributes:
                fields["attributes"] = device.attributes
            if device.status is None:
                fields["status"] = "ok"
            if device.at is not None and device.id not in self._placed:
                self._placed.add(device.id)
                fields["position"] = {
                    "x": device.at[0],
                    "y": device.at[1],
                    "floor": device.floor,
                    "ts_source": self.context.clock(),
                }
            self.emit(self.patch(device.id, **fields))

    def _flush(self) -> None:
        for device, fields in self._gathered.drain():
            self.emit(self.patch(device, **fields))

    def _connected(self, opened: Opened, about: str) -> None:
        self.health.connected()
        self.log.info("connected", server=about)
        now = self.context.clock()
        if opened.security == "none":
            self.log.warning(
                "connected without security: messages are neither signed nor encrypted"
            )
        if opened.own is not None and opened.own.ending(now):
            self.log.warning(
                "FloorMesh's certificate ends soon: renew it, and have the servers trust "
                "the new one",
                ends=f"{opened.own.x509.not_valid_after_utc:%Y-%m-%d}",
            )
        if opened.server_certificate_ends is not None and opened.server_certificate_ends <= now:
            self.log.warning(
                "the server's certificate has ended (it is trusted all the same)",
                ended=f"{opened.server_certificate_ends:%Y-%m-%d}",
            )


async def first_of(*work: Coroutine[Any, Any, None]) -> None:
    """Run them side by side until one ends; the others are cancelled, and what ended the
    first (its error) is raised."""
    tasks = [asyncio.create_task(each) for each in work]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
    for task in done:
        task.result()


async def describe_server(opened: Opened) -> str:
    """The server's product, version and state, and the connection's security."""
    status: Any = await opened.client.get_node(ObjectIds.Server_ServerStatus).read_value()
    build = status.BuildInfo
    product = " ".join(part for part in (build.ProductName, build.SoftwareVersion) if part)
    state = SERVER_STATES.get(int(status.State), str(status.State))
    return f"{product or 'a server'}, {state}, security {opened.security}"
