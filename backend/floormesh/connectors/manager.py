"""Connector instances: their definitions, lifecycle and health.

Instances are kept in the database (ADR 0032, `floormesh.connectors.store`), and may
come from a YAML file:

    connectors:
      - id: sim              # instance id, the `source` of its entities
        type: simulator      # connector type (entry point name)
        lost_after: 10s      # optional: silence after which it counts as lost
        config: { ... }      # validated by the type's config model

An instance is kept as written. Its `config` may read environment variables,
`${MQTT_HOST:-localhost}`, and its secrets are references (`env:MQTT_PASSWORD`,
`file:/run/secrets/mqtt_password`): both are resolved when the connector is built
(`floormesh.connectors.definitions`).
"""

import asyncio
import os
from collections import deque
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, Self

import structlog
from pydantic import Field, JsonValue, model_validator

from floormesh.connectors.base import (
    AssignmentSink,
    CommandOutcome,
    CommandsUnsupportedError,
    Connector,
    ConnectorContext,
    LocationSink,
    Navigation,
    Outbox,
    ShellSink,
)
from floormesh.connectors.definitions import DefinitionError, build_config
from floormesh.connectors.elevators import SharedLifts
from floormesh.connectors.envsubst import substitute
from floormesh.connectors.health import ConnectorHealth, ConnectorLogEntry, new_log
from floormesh.connectors.opcua.certificates import CertificateStore
from floormesh.connectors.registry import ConnectorRegistry, UnknownConnectorTypeError
from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity
from floormesh.core.ingest import Ingestor
from floormesh.core.model import ContractModel
from floormesh.core.types import Duration, SourceId, utc_now
from floormesh.yamlio import load_yaml

log = structlog.get_logger(__name__)


class ConnectorInstance(ContractModel):
    """A connector instance as written: secrets are references (ADR 0032)."""

    id: SourceId
    type: str
    enabled: bool = True
    lost_after: Duration | None = None
    manual_positions: bool = False
    """People may place this connector's entities in views (assets it knows but cannot
    locate, ADR-0017). The connector stays their owner."""

    config: dict[str, Any] = Field(default_factory=dict)


class ConnectorsFile(ContractModel):
    connectors: tuple[ConnectorInstance, ...] = ()

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        ids = [instance.id for instance in self.connectors]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"duplicate connector id(s): {', '.join(duplicates)}")
        return self

    @classmethod
    def load(cls, path: Path, environ: Mapping[str, str] | None = None) -> Self:
        """The file's instances. Their own fields (`id`, `type`, ...) read the
        environment now; their `config` is kept as written, for `build_config`."""
        data = load_yaml(path.read_text(encoding="utf-8")) or {}
        environ = os.environ if environ is None else environ
        if isinstance(data, dict) and isinstance(data.get("connectors"), list):
            data = {**data, "connectors": [_own_fields(i, environ) for i in data["connectors"]]}
        return cls.model_validate(data)


def _own_fields(instance: Any, environ: Mapping[str, str]) -> Any:
    if not isinstance(instance, dict):
        return instance
    own = substitute({k: v for k, v in instance.items() if k != "config"}, environ)
    return own | ({"config": instance["config"]} if "config" in instance else {})


class ConnectorConfigError(ValueError):
    """One or more connector instances are misconfigured; the message lists them all."""


class ConnectorManager:
    def __init__(
        self,
        registry: ConnectorRegistry,
        *,
        ingestor: Ingestor,
        bus: EventBus,
        clock: Callable[[], datetime] = utc_now,
        navigation: Navigation | None = None,
        locations: LocationSink | None = None,
        outbox: Outbox | None = None,
        assignments: AssignmentSink | None = None,
        shells: ShellSink | None = None,
        certificates: CertificateStore | None = None,
        lifts: SharedLifts | None = None,
    ) -> None:
        self.registry = registry
        self._context = ConnectorContext(
            ingestor=ingestor,
            bus=bus,
            clock=clock,
            navigation=navigation,
            locations=locations,
            outbox=outbox,
            assignments=assignments,
            shells=shells,
            certificates=certificates,
            lifts=lifts,
        )
        self._instances: dict[str, tuple[ConnectorInstance, Connector[Any]]] = {}
        self._broken: dict[str, tuple[ConnectorInstance, str]] = {}
        """Enabled instances that could not be built, and why."""

        self._changing = asyncio.Lock()
        """One change of the running instances at a time."""

        self._logs: dict[str, deque[ConnectorLogEntry]] = {}
        """Each instance's log, kept across its restarts (not across the backend's)."""

    @property
    def context(self) -> ConnectorContext:
        """What the running instances are given; a probe gets it too."""
        return self._context

    @property
    def connectors(self) -> list[Connector[Any]]:
        return [connector for _, connector in self._instances.values()]

    def running(self, instance_id: str) -> Connector[Any] | None:
        """The running connector of an instance, if it runs."""
        found = self._instances.get(instance_id)
        return found[1] if found is not None else None

    def configure(
        self,
        file: ConnectorsFile,
        environ: Mapping[str, str] | None = None,
        *,
        strict: bool = True,
    ) -> None:
        """Build every enabled instance. `strict` (a file): fail listing every problem at
        once. Otherwise an instance that cannot be built is left out, its health saying
        why, and the others run."""
        environ = os.environ if environ is None else environ
        built: dict[str, tuple[ConnectorInstance, Connector[Any]]] = {}
        broken: dict[str, tuple[ConnectorInstance, str]] = {}
        problems: list[str] = []
        for instance in file.connectors:
            if not instance.enabled:
                continue
            try:
                config = build_config(instance.type, instance.config, self.registry, environ)
            except DefinitionError as error:
                problems.extend(f"{instance.id}: {problem}" for problem in error.problems)
                broken[instance.id] = (instance, "; ".join(error.problems))
                continue
            built[instance.id] = (instance, self._build(instance, config))
        if problems and strict:
            raise ConnectorConfigError("\n".join(problems))
        for instance_id, (_, reason) in broken.items():
            log.warning("connector instance left out", connector=instance_id, reason=reason)
        self._instances = built
        self._broken = broken
        for instance_id, (_, reason) in broken.items():
            self._note(instance_id, "error", f"cannot be built: {reason}")

    async def start(self) -> None:
        for connector in self.connectors:
            await self._start(connector)

    async def stop(self) -> None:
        for connector in reversed(self.connectors):
            await self._stop(connector)

    # --- one instance at a time, while running (DC2) --------------------------------------

    async def apply(
        self,
        instance: ConnectorInstance,
        environ: Mapping[str, str] | None = None,
        *,
        restart: bool = False,
    ) -> None:
        """Run the instance as it is defined now: started, restarted with its new
        definition (or with `restart`), stopped when disabled; the others untouched.
        Stopping on purpose is no loss: its entities stay, and are not offline."""
        environ = os.environ if environ is None else environ
        async with self._changing:
            running = self._instances.get(instance.id)
            if running is not None and running[0] == instance and not restart:
                return
            # What was asked first, in the instance's log; what came of it after.
            if not instance.enabled:
                asked = "disabled"
            elif running is None:
                asked = "made" if instance.id not in self._broken else "definition changed"
            else:
                asked = "restart asked" if running[0] == instance else "definition changed"
            self._note(instance.id, "info", asked)
            if running is not None:
                await self._stop(running[1])
            self._broken.pop(instance.id, None)
            if not instance.enabled:
                self._instances.pop(instance.id, None)
                log.info("connector disabled", connector=instance.id)
                return
            try:
                config = build_config(instance.type, instance.config, self.registry, environ)
            except DefinitionError as error:
                self._instances.pop(instance.id, None)
                reason = "; ".join(error.problems)
                self._broken[instance.id] = (instance, reason)
                self._note(instance.id, "error", f"cannot be built: {reason}")
                log.warning("connector instance left out", connector=instance.id, reason=reason)
                return
            connector = self._build(instance, config)
            if running is not None:
                connector.health.inherit(running[1].health)
            self._instances[instance.id] = (instance, connector)
            await self._start(connector)
            log.info("connector applied", connector=instance.id, restarted=running is not None)

    async def restart(self, instance_id: str, environ: Mapping[str, str] | None = None) -> bool:
        """Start the instance again as it is; `False` when it does not run."""
        running = self._instances.get(instance_id) or self._broken.get(instance_id)
        if running is None:
            return False
        await self.apply(running[0], environ, restart=True)
        return True

    async def restart_type(
        self, type_name: str, environ: Mapping[str, str] | None = None
    ) -> list[str]:
        """Start again every instance of a type that runs (a new certificate): their ids."""
        ids = [i.id for i, _ in list(self._instances.values()) if i.type == type_name]
        for instance_id in ids:
            await self.restart(instance_id, environ)
        return ids

    async def remove(self, instance_id: str) -> int:
        """Stop the instance for good and forget its entities: the source is gone, as it
        would be after a restart. How many entities went."""
        async with self._changing:
            running = self._instances.pop(instance_id, None)
            self._broken.pop(instance_id, None)
            self._logs.pop(instance_id, None)
            if running is not None:
                await self._stop(running[1])
            ingestor = self._context.ingestor
            gone = [e.id for e in ingestor.store.snapshot() if e.source == instance_id]
            for entity_id in gone:
                ingestor.remove(entity_id, source=instance_id)
        log.info("connector removed", connector=instance_id, entities=len(gone))
        return len(gone)

    def owner_of(self, entity_id: str) -> str | None:
        """The source of an entity there is now, if there is one."""
        entity = self._context.ingestor.store.get(entity_id)
        return entity.source if entity is not None else None

    def knows_location(self, map_slug: str, code: str) -> bool | None:
        """Whether a published map has this storage location; `None`: no database to say."""
        locations = self._context.locations
        return locations.known(map_slug, code) if locations is not None else None

    def log(self, instance_id: str) -> list[ConnectorLogEntry]:
        """The instance's log, oldest first: what happened to it since the backend started."""
        return list(self._logs.get(instance_id, ()))

    def _note(self, instance_id: str, level: Any, message: str) -> None:
        running = self._instances.get(instance_id)
        if running is not None:
            running[1].health.note(level, message)
            return
        entry = ConnectorLogEntry(at=self._context.clock(), level=level, message=message)
        self._logs.setdefault(instance_id, new_log()).append(entry)

    def _build(self, instance: ConnectorInstance, config: Any) -> Connector[Any]:
        connector_type = self.registry.get(instance.type)
        connector = connector_type(instance.id, config, self._context, type_name=instance.type)
        connector.health.log = self._logs.setdefault(instance.id, new_log())
        return connector

    @staticmethod
    async def _start(connector: Connector[Any]) -> None:
        try:
            await connector.start()
        except Exception:
            # A connector that cannot start must not keep the others down.
            log.exception("connector failed to start", connector=connector.id)

    @staticmethod
    async def _stop(connector: Connector[Any]) -> None:
        try:
            await connector.stop()
        except Exception:
            log.exception("connector failed to stop cleanly", connector=connector.id)

    def check(self) -> None:
        """Mark connectors that stayed silent longer than their `lost_after` as stale."""
        for instance, connector in self._instances.values():
            connector.health.check(instance.lost_after)

    async def watch(self, interval: float = 1.0) -> None:
        """Run `check` periodically until cancelled."""
        while True:
            self.check()
            await asyncio.sleep(interval)

    async def command(
        self, entity: Entity, name: str, args: dict[str, JsonValue]
    ) -> tuple[CommandOutcome, str | None]:
        """Send a command to an entity's device, through the connector it comes from."""
        for connector in self.connectors:
            if connector.id == entity.source:
                return await connector.command(entity, name, args)
        raise CommandsUnsupportedError(f"no connector {entity.source!r} to send it through")

    def accepts_manual_positions(self, source: str) -> bool:
        """Whether people may place the entities of this source by hand."""
        return any(i.id == source and i.manual_positions for i, _ in self._instances.values())

    def health(self) -> list[ConnectorHealth]:
        running = [connector.health.snapshot() for connector in self.connectors]
        return running + [self._broken_health(i, reason) for i, reason in self._broken.values()]

    def _broken_health(self, instance: ConnectorInstance, reason: str) -> ConnectorHealth:
        try:
            direction = self.registry.get(instance.type).direction
        except UnknownConnectorTypeError:
            direction = "inbound"
        return ConnectorHealth(
            id=instance.id,
            type=instance.type,
            direction=direction,
            state="error",
            last_error=f"cannot be built: {reason}",
            last_message_at=None,
            messages_total=0,
            rejected_total=0,
            dropped_total=0,
            messages_per_second=0.0,
        )
