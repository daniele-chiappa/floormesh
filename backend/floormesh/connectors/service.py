"""Who may write connector instances, and what may be written (ADR 0032).

Anyone signed in reads the instances (the definitions hold no secret); writing them
needs `connectors:manage`. A definition is checked as building it would: its type,
its config, its secrets as references that lead somewhere. Once saved, the change is
applied to the running backend, to that instance only (DC2).
"""

import asyncio
import os
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Final

from pydantic import JsonValue, ValidationError

from floormesh.auth.access import Principal, can_manage_connectors
from floormesh.connectors.definitions import (
    ConfigProblem,
    DefinitionError,
    build_config,
    check_problems,
    describe,
)
from floormesh.connectors.envsubst import MissingVariablesError, substitute
from floormesh.connectors.health import ConnectorLogEntry
from floormesh.connectors.manager import ConnectorInstance, ConnectorManager
from floormesh.connectors.mqtt_generic import MqttInboundConfig, map_route
from floormesh.connectors.opcua.browse import OpcUaBrowse, browse
from floormesh.connectors.opcua.config import OpcUaConfig
from floormesh.connectors.opcua.connector import OpcUaConnector
from floormesh.connectors.opcua.nodes import NodeNotFoundError
from floormesh.connectors.opcua.session import OpcUaError
from floormesh.connectors.outbox import ConnectorDeliveries, ConnectorOutbox
from floormesh.connectors.probe import ConnectorProbe, probe
from floormesh.connectors.registry import ConnectorRegistry
from floormesh.connectors.store import ConnectorInstanceInfo, ConnectorStore
from floormesh.connectors.webhook_in import WebhookInConfig
from floormesh.core.model import ContractModel
from floormesh.core.types import utc_now
from floormesh.views.errors import ForbiddenError, InvalidError

RESERVED_IDS: Final = frozenset({"manual"})
"""Sources of the system: `manual` owns the entities people create (ADR-0017)."""

BROWSE_TIMEOUT: Final = 20.0
"""Seconds a browse may take: a session, a node's children, their values."""


class MappingTrialRequest(ContractModel):
    """A message to map as an MQTT connector would, without saving or sending anything."""

    definition: ConnectorInstance
    topic: str
    payload: str
    """The message as text (usually JSON); empty: a cleared retained message."""


class MappingTrial(ContractModel):
    """What the message would become (DC3)."""

    subscription: int | None
    """The index of the subscription whose topic pattern matched first; `None`: none."""

    captures: dict[str, str]
    """What the pattern's `{name}`s captured in the topic."""

    patches: tuple[dict[str, JsonValue], ...]
    """Each patch as it is set: the fields it does not list are left as they are."""

    removes: str | None
    """The entity the message would remove (`remove_on_empty`)."""

    locations: tuple[dict[str, JsonValue], ...] = ()
    """The states of storage locations it would write (ADR-0040), each with its `map`."""

    clears: dict[str, str] | None = None
    """The location whose state it would forget (`remove_on_empty`): `map` and `code`."""

    assignments: tuple[dict[str, JsonValue], ...] = ()
    """The assignments it would write (ADR-0041): each `external_id`, and its fields or
    `ended`."""

    problems: tuple[str, ...]
    notes: tuple[str, ...]
    """What ingestion would make of the patches, from the entities there are now; whether
    the published maps have the locations."""


class OpcUaBrowseRequest(ContractModel):
    """A node of the server an `opcua` definition names, to list the children of."""

    definition: ConnectorInstance
    node: str | None = None
    """Its NodeId as an instance writes it; the Objects folder without one."""


class ConnectorService:
    def __init__(
        self,
        store: ConnectorStore,
        registry: ConnectorRegistry,
        *,
        environ: Mapping[str, str] | None = None,
        manager: ConnectorManager | None = None,
        outbox: ConnectorOutbox | None = None,
    ) -> None:
        self.store = store
        self.registry = registry
        self._environ = environ
        self.manager = manager
        self.outbox = outbox
        """What outbound instances deliver at least once (ADR-0042)."""
        """The running instances, changed as their definitions are (none: at next start)."""

    @property
    def environ(self) -> Mapping[str, str]:
        return os.environ if self._environ is None else self._environ

    def check(self, definition: ConnectorInstance) -> list[str]:
        """What stops the instance from being saved (`[]`: nothing)."""
        return self.problems(definition)[0]

    def problems(self, definition: ConnectorInstance) -> tuple[list[str], list[ConfigProblem]]:
        """What stops the instance from being saved, in English and each where it is."""
        if definition.id in RESERVED_IDS:
            message = f"{definition.id!r} is the id of a source of FloorMesh itself"
            reserved = ConfigProblem(
                path=("id",), type="id_reserved", params={"id": definition.id}, message=message
            )
            return [message], [reserved]
        return check_problems(definition.type, definition.config, self.registry, self.environ)

    async def test(self, principal: Principal, definition: ConnectorInstance) -> ConnectorProbe:
        """Try the connection the definition describes, without saving or starting it
        (`connectors:manage`: it has the server reach where the definition says)."""
        self._may_manage(principal)
        try:
            config = build_config(definition.type, definition.config, self.registry, self.environ)
        except DefinitionError as error:
            return ConnectorProbe(ok=False, message="; ".join(error.problems))
        context = self.manager.context if self.manager is not None else None
        return await probe(self.registry.get(definition.type), config, context)

    async def browse_opcua(self, principal: Principal, request: OpcUaBrowseRequest) -> OpcUaBrowse:
        """The children of a node of the server an `opcua` definition names, reached as it
        says (`connectors:manage`: the server connects where the definition says)."""
        self._may_manage(principal)
        definition = request.definition
        if definition.type != "opcua":
            raise InvalidError(f"a {definition.type} connector browses no OPC UA server")
        try:
            config = build_config(definition.type, definition.config, self.registry, self.environ)
        except DefinitionError as error:
            raise InvalidError("; ".join(error.problems)) from error
        if not isinstance(config, OpcUaConfig):
            raise InvalidError("not an opcua connector's config")
        context = self.manager.context if self.manager is not None else None
        try:
            async with asyncio.timeout(BROWSE_TIMEOUT):
                return await browse(config, OpcUaConnector.certificates(context), request.node)
        except NodeNotFoundError as error:
            raise InvalidError(str(error)) from error
        except TimeoutError as error:
            raise InvalidError(f"no answer within {BROWSE_TIMEOUT:g} s") from error
        except OpcUaError as error:
            raise InvalidError(str(error)) from error

    def try_mapping(self, request: MappingTrialRequest) -> MappingTrial:
        """The patches a message would become with this definition (an `mqtt-generic`
        one), and what ingestion would make of them. Nothing is saved nor connected."""
        definition = request.definition
        model = self.registry.get(definition.type).config_model
        if not issubclass(model, MqttInboundConfig | WebhookInConfig):
            raise InvalidError(f"a {definition.type} connector maps no messages")
        try:
            config = model.model_validate(substitute(dict(definition.config), self.environ))
        except ValidationError as error:
            return _refused(describe(error))
        except MissingVariablesError as error:
            return _refused([str(error)])
        source = definition.id or "trial"
        routes = config.routes if isinstance(config, WebhookInConfig) else config.subscriptions
        mapped = map_route(
            routes, config.max_payload, source, request.topic, request.payload.encode(), utc_now()
        )
        problems = [mapped.problem] if mapped.problem else []
        if mapped.subscription is None:
            # A webhook's routes, a broker's subscriptions: each says which it is.
            what = "route" if isinstance(config, WebhookInConfig) else "subscription"
            problems.append(f"no {what}'s pattern matches {request.topic!r}")
        notes = [self._owned(patch.id, source) for patch in mapped.patches]
        written = [(m, entry.code) for m, entry in mapped.locations]
        notes += [self._located(m, code) for m, code in [*written, *filter(None, [mapped.clears])]]
        return MappingTrial(
            subscription=mapped.subscription,
            captures=mapped.captures,
            patches=tuple(p.model_dump(mode="json", exclude_unset=True) for p in mapped.patches),
            removes=mapped.removes,
            locations=tuple(
                {"map": m, **entry.model_dump(mode="json", exclude_none=True)}
                for m, entry in mapped.locations
            ),
            clears=dict(zip(("map", "code"), mapped.clears, strict=True))
            if mapped.clears
            else None,
            assignments=tuple(
                {"external_id": a.external_id, "ended": a.ended, **_json(a.fields)}
                for a in mapped.assignments
            ),
            problems=tuple(problems),
            notes=tuple(note for note in notes if note),
        )

    def _located(self, map_slug: str, code: str) -> str | None:
        known = self.manager.knows_location(map_slug, code) if self.manager is not None else None
        if known is None or known:
            return None
        return f"{code} is not a location of the published map {map_slug}: it would be dropped"

    def _owned(self, entity_id: str, source: str) -> str | None:
        owner = self.manager.owner_of(entity_id) if self.manager is not None else None
        if owner is None:
            return None
        if owner != source:
            return f"{entity_id} belongs to the source {owner}: this patch would be refused"
        return f"{entity_id} is there: it would be updated"

    async def log(self, principal: Principal, instance_id: str) -> list[ConnectorLogEntry]:
        """What happened to the instance since the backend started, oldest first."""
        await self.instance(principal, instance_id)  # known, or NotFoundError
        return self.manager.log(instance_id) if self.manager is not None else []

    async def deliveries(self, principal: Principal, instance_id: str) -> ConnectorDeliveries:
        """An outbound instance's latest deliveries through the outbox (ADR-0042)."""
        await self.instance(principal, instance_id)  # known, or NotFoundError
        if self.outbox is None:
            return ConnectorDeliveries(deliveries=(), pending=0, failed=0)
        return await self.outbox.recent(instance_id)

    async def instances(self, principal: Principal) -> list[ConnectorInstanceInfo]:
        del principal  # any signed-in user
        return await self.store.list_instances()

    async def instance(self, principal: Principal, instance_id: str) -> ConnectorInstanceInfo:
        del principal
        return await self.store.get(instance_id)

    async def create(
        self, principal: Principal, definition: ConnectorInstance
    ) -> ConnectorInstanceInfo:
        self._may_manage(principal)
        self._valid(definition)
        made = await self.store.create(definition, principal.user_id)
        await self._apply(made)
        return made

    async def update(
        self, principal: Principal, definition: ConnectorInstance, *, revision: int | None = None
    ) -> ConnectorInstanceInfo:
        self._may_manage(principal)
        self._valid(definition)
        updated = await self.store.update(definition, principal.user_id, revision=revision)
        await self._apply(updated)
        return updated

    async def set_enabled(
        self,
        principal: Principal,
        instance_id: str,
        enabled: bool,
        *,
        revision: int | None = None,
    ) -> ConnectorInstanceInfo:
        """Start or stop the instance, for good (its definition says so)."""
        current = await self.store.get(instance_id)
        changed = current.definition.model_copy(update={"enabled": enabled})
        return await self.update(principal, changed, revision=revision)

    async def restart(self, principal: Principal, instance_id: str) -> ConnectorInstanceInfo:
        """Start the instance again as it is (after its broker came back, say): the
        file's too, since nothing it says changes."""
        self._may_manage(principal)
        info = await self.store.get(instance_id)
        if not info.definition.enabled:
            raise InvalidError(f"the connector {instance_id!r} is disabled: enable it")
        if self.manager is not None:
            await self.manager.apply(info.definition, self.environ, restart=True)
        return info

    async def delete(
        self, principal: Principal, instance_id: str, *, revision: int | None = None
    ) -> None:
        """The instance goes, and the entities of its source with it."""
        self._may_manage(principal)
        await self.store.delete(instance_id, principal.user_id, revision=revision)
        if self.manager is not None:
            await self.manager.remove(instance_id)

    async def take_over(self, principal: Principal, instance_id: str) -> ConnectorInstanceInfo:
        self._may_manage(principal)
        return await self.store.take_over(instance_id, principal.user_id)

    async def _apply(self, info: ConnectorInstanceInfo) -> None:
        if self.manager is not None:
            await self.manager.apply(info.definition, self.environ)

    @staticmethod
    def _may_manage(principal: Principal) -> None:
        if not can_manage_connectors(principal):
            raise ForbiddenError("writing connectors needs the permission connectors:manage")

    def _valid(self, definition: ConnectorInstance) -> None:
        if problems := self.check(definition):
            raise InvalidError("\n".join(problems))


def _refused(problems: list[str]) -> MappingTrial:
    return MappingTrial(
        subscription=None, captures={}, patches=(), removes=None, problems=tuple(problems), notes=()
    )


def _json(fields: dict[str, Any]) -> dict[str, JsonValue]:
    """Fields as JSON (times as ISO 8601)."""
    return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in fields.items()}
