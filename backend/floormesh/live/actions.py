"""Running a widget's actions on an entity, through a view (ADR-0025).

The view decides what the operator may reach, as for moves (ADR-0017): an
entity it does not show as itself is not found, and people are never acted
on. The operator needs `entities:operate` on the view; share links never
can. The action must be one the widget offers now (its `when`), with fields
of the right types. Then it sets attributes (in the live state, and stored
for entities placed by hand), sends the entity's device a command through
its connector, or calls an HTTP integration about the entity (ADR-0036), whose
results the window shows and may set attributes. Every run is audited and rate
limited per user.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Final, Literal, Protocol

from pydantic import Field, JsonValue
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.auth.access import Principal
from floormesh.core.containment import anchor
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.events import EntityMessage
from floormesh.core.ingest import Ingestor
from floormesh.core.model import ContractModel
from floormesh.core.state import EntityStore
from floormesh.core.zones import ZoneEngine
from floormesh.integrations.service import IntegrationService
from floormesh.live.access import Grant, ViewAccess
from floormesh.live.moves import RateLimit
from floormesh.live.privacy import is_person
from floormesh.live.protocol import LiveEntity
from floormesh.storage import audit
from floormesh.views.errors import ConflictError, ForbiddenError, InvalidError, NotFoundError
from floormesh.views.manual import MANUAL_SOURCE, ManualEntityService
from floormesh.widgets.actions import (
    ActionError,
    effect_of,
    field_values,
    fill,
    fill_text,
    message_of,
)
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.models import ActionEffect, WidgetAction

type Outcome = Literal["done", "accepted", "refused", "timed_out"]

ACTIONS_A_MINUTE: Final = 60


class ActionRun(ContractModel):
    fields: dict[str, JsonValue] = Field(default_factory=dict)
    """The action's fields, by id."""


@dataclass(frozen=True, slots=True)
class CheckedAction:
    """An action that may run now: on what, as the view shows it, and with which values."""

    entity: Entity
    shown: LiveEntity
    action: WidgetAction
    values: dict[str, JsonValue]


class ActionOutcome(ContractModel):
    action: str
    effect: ActionEffect
    outcome: Outcome
    """`done`: set, carried out by the device, or answered by the integration;
    `accepted`: the device has it, not yet done; `refused` and `timed_out`: not carried
    out."""

    attributes: dict[str, JsonValue] | None = None
    """What was set."""

    values: dict[str, JsonValue] | None = None
    """What the integration gave (`call`): its results."""

    message: str | None = None


class CommandSender(Protocol):
    """Sends a command to an entity's device, through the connector it comes from; a
    station's, to its device of that `role`."""

    def __call__(
        self, entity: Entity, name: str, args: dict[str, JsonValue], role: str | None = None
    ) -> Awaitable[tuple[Outcome, str | None]]: ...


def reach(
    grant: Grant, store: EntityStore, zones: ZoneEngine, widgets: WidgetEngine, entity_id: str
) -> tuple[Entity, LiveEntity]:
    """The entity, if the view shows it as itself (never a person); otherwise as if it did
    not exist."""
    entity = store.get(entity_id)
    if entity is None or is_person(entity):
        raise NotFoundError(f"no entity {entity_id!r} in this view")
    where = (anchor(store, entity) if entity.position is None else entity) or entity
    shown = grant.view.evaluate(
        entity,
        zones.membership(where.id),
        widgets,
        where.position if where is not entity else None,
    )
    if not isinstance(shown, LiveEntity) or shown.id != entity.id:
        raise NotFoundError(f"no entity {entity_id!r} in this view")
    return entity, shown


class ActionService:
    def __init__(
        self,
        access: ViewAccess,
        store: EntityStore,
        zones: ZoneEngine,
        widgets: WidgetEngine,
        ingestor: Ingestor,
        *,
        manual: ManualEntityService | None = None,
        commands: CommandSender | None = None,
        integrations: IntegrationService | None = None,
        post: Callable[[EntityMessage], None] | None = None,
        sessions: async_sessionmaker[AsyncSession] | None = None,
        workspace_id: str = "default",
        rate: RateLimit | None = None,
    ) -> None:
        self._access = access
        self._store = store
        self._zones = zones
        self._widgets = widgets
        self._ingestor = ingestor
        self._manual = manual
        self.commands = commands
        self.integrations = integrations
        self._post = post
        self._sessions = sessions
        self._workspace_id = workspace_id
        self._rate = rate or RateLimit(limit=ACTIONS_A_MINUTE, window=60.0)

    async def check(
        self, principal: Principal, view: str, entity_id: str, action_id: str, body: ActionRun
    ) -> CheckedAction:
        """The action, if `principal` may run it on the entity now with these fields, as
        `run` checks; the reason why not otherwise (an agent's proposal, ADR-0073)."""
        grant = await self._operating(principal, view)
        return self._checked(grant, entity_id, action_id, body)

    async def offered(
        self, principal: Principal, view: str, entity_id: str
    ) -> tuple[WidgetAction, ...]:
        """The actions `principal` may run on the entity now, as its widget declares them;
        none without `entities:operate`."""
        grant = await self._access.for_user(principal, view)
        if not grant.view.can_operate:
            return ()
        entity, shown = self._reach(grant, entity_id)
        offered = {a.id for a in shown.widget.actions}
        spec = self._widgets.registry.match(entity).spec
        return tuple(a for a in spec.actions if a.id in offered)

    async def run(
        self, principal: Principal, view: str, entity_id: str, action_id: str, body: ActionRun
    ) -> ActionOutcome:
        grant = await self._operating(principal, view)
        self._rate.check(str(principal.user_id))
        checked = self._checked(grant, entity_id, action_id, body)
        entity, action, values = checked.entity, checked.action, checked.values
        match effect_of(action):
            case "set":
                outcome = await self._set(principal.user_id, entity, action, values)
            case "command":
                outcome = await self._command(entity, action, values)
            case "call":
                outcome = await self._call(principal, entity, action, values)
        await self._audit(principal, grant, entity, action, values, outcome)
        return outcome

    async def send(
        self,
        principal: Principal,
        view: str,
        entity_id: str,
        name: str,
        args: dict[str, JsonValue],
    ) -> ActionOutcome:
        """A command to an entity's device that no widget action offers, as an endpoint of
        its own sends it (a VDA 5050 order, ADR-0047): the same permission, pace and
        audit as an action's."""
        grant = await self._access.for_user(principal, view)
        if not grant.view.can_operate:
            raise ForbiddenError(f"commands need the permission entities:operate on {view!r}")
        self._rate.check(str(principal.user_id))
        entity, _ = self._reach(grant, entity_id)
        if self.commands is None:
            raise ConflictError(f"the source of {entity.id!r} takes no commands")
        outcome, message = await self.commands(entity, name, args, None)
        done = ActionOutcome(action=name, effect="command", outcome=outcome, message=message)
        if self._sessions is not None:
            async with self._sessions.begin() as session:
                audit.record(
                    session,
                    workspace_id=self._workspace_id,
                    actor_id=principal.user_id,
                    action="entity.command",
                    resource_type="entity",
                    resource_id=entity.id,
                    details={"view": grant.view.spec.id, "command": name, "outcome": outcome},
                )
        return done

    async def _operating(self, principal: Principal, view: str) -> Grant:
        grant = await self._access.for_user(principal, view)
        if not grant.view.can_operate:
            raise ForbiddenError(
                "acting on entities in this view needs the permission entities:operate"
            )
        return grant

    def _checked(
        self, grant: Grant, entity_id: str, action_id: str, body: ActionRun
    ) -> CheckedAction:
        entity, shown = self._reach(grant, entity_id)
        action = self._action(entity, shown, action_id)
        try:
            values = field_values(action, body.fields)
        except ActionError as error:
            raise InvalidError(str(error)) from None
        return CheckedAction(entity, shown, action, values)

    def _reach(self, grant: Grant, entity_id: str) -> tuple[Entity, LiveEntity]:
        return reach(grant, self._store, self._zones, self._widgets, entity_id)

    def _action(self, entity: Entity, shown: LiveEntity, action_id: str) -> WidgetAction:
        spec = self._widgets.registry.match(entity).spec
        action = next((a for a in spec.actions if a.id == action_id), None)
        if action is None:
            raise NotFoundError(f"{entity.id!r} has no action {action_id!r}")
        if action_id not in {a.id for a in shown.widget.actions}:
            raise ConflictError(f"{action.label!r} is not possible on {entity.id!r} now")
        return action

    async def _set(
        self,
        actor: uuid.UUID,
        entity: Entity,
        action: WidgetAction,
        values: dict[str, JsonValue],
    ) -> ActionOutcome:
        filled = fill(action.set, values)
        attributes = filled if isinstance(filled, dict) else {}
        await self.apply(actor, entity, attributes)
        return ActionOutcome(action=action.id, effect="set", outcome="done", attributes=attributes)

    async def apply(
        self, actor: uuid.UUID | None, entity: Entity, attributes: dict[str, JsonValue]
    ) -> None:
        """Set the entity's attributes, as its widget declares them (`actor`: who, if a
        person; a probe's are the server's)."""
        spec = self._widgets.registry.match(entity).spec
        present = {k: v for k, v in attributes.items() if v is not None}
        if problems := spec.attribute_problems(present):
            raise InvalidError("; ".join(problems))
        if entity.source == MANUAL_SOURCE and self._manual is not None:
            await self._manual.update(actor, entity.id, attributes=attributes)
        else:
            result = self._ingestor.ingest(
                EntityPatch(id=entity.id, source=entity.source, attributes=attributes)
            )
            if result.outcome == "rejected":
                raise ConflictError(result.reason or f"{entity.id!r} was not changed")

    async def _command(
        self, entity: Entity, action: WidgetAction, values: dict[str, JsonValue]
    ) -> ActionOutcome:
        command = action.command
        if command is None:  # an action sets, or commands: never both, never neither
            raise ConflictError(f"{action.id!r} sends no command")
        if self.commands is None:
            raise ConflictError(f"the source of {entity.id!r} takes no commands")
        args = fill(command.args, values)
        outcome, message = await self.commands(
            entity, command.name, args if isinstance(args, dict) else {}, command.role
        )
        return ActionOutcome(action=action.id, effect="command", outcome=outcome, message=message)

    async def _call(
        self,
        principal: Principal,
        entity: Entity,
        action: WidgetAction,
        values: dict[str, JsonValue],
    ) -> ActionOutcome:
        call = action.call
        if call is None:  # an action has one effect, never none
            raise ConflictError(f"{action.id!r} calls no integration")
        if self.integrations is None:
            raise ConflictError("integrations need a database")
        args = fill(call.args, values)
        try:
            result = await self.integrations.call(
                call.integration,
                args if isinstance(args, dict) else {},
                entity=entity.id,
                by=principal.username,
            )
        except NotFoundError:
            raise ConflictError(
                f"{action.label!r} calls the integration {call.integration!r}, which is gone"
            ) from None
        if result.outcome not in ("ok", "cached"):
            outcome: Outcome = "timed_out" if result.outcome == "timed_out" else "refused"
            return ActionOutcome(
                action=action.id, effect="call", outcome=outcome, message=result.error
            )
        attributes = None
        if call.attributes:
            filled = fill(call.attributes, result.values)
            attributes = filled if isinstance(filled, dict) else {}
            await self.apply(principal.user_id, entity, attributes)
        if call.post is not None and self._post is not None:
            self._post(message_of(call.post, result.values, entity.id, f"action:{action.id}"))
        return ActionOutcome(
            action=action.id,
            effect="call",
            outcome="done",
            attributes=attributes,
            values=result.values,
            message=fill_text(call.message, result.values) if call.message else None,
        )

    async def _audit(
        self,
        principal: Principal,
        grant: Grant,
        entity: Entity,
        action: WidgetAction,
        values: dict[str, JsonValue],
        outcome: ActionOutcome,
    ) -> None:
        if self._sessions is None:
            return
        async with self._sessions.begin() as session:
            audit.record(
                session,
                workspace_id=self._workspace_id,
                actor_id=principal.user_id,
                action="entity.action",
                resource_type="entity",
                resource_id=entity.id,
                details={
                    "view": grant.view.spec.id,
                    "action": action.id,
                    "fields": values,
                    "outcome": outcome.outcome,
                },
            )
