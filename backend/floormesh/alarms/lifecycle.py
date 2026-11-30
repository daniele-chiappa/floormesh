"""What people do with alarms, through a view, and with their rules (ADR-0027).

A view shows the alarms of what it shows: an entity's, when it shows the
entity as itself; a place's, when the place is on its floors (and within its
`zones` filter). An alarm about an entity gone since is found where the entity
was when it was raised. People never see an alarm their view does not show.

- **Acknowledging** an alarm takes it in charge (who, when, a note); a returned
  one closes. Commenting and assigning it need the same permission,
  `alarms:ack` on the view.
- **Shelving** silences it until a time (at most a day), still recorded; it
  comes back when the shelf ends (`alarms:shelve`).
- **Rules** are read by anyone signed in, and written with `alarms:manage`.

Every change is journaled, audited, published on the bus (`alarm.*`) and told
to the engine, under its lock: the engine never decides on an occurrence
someone is changing.
"""

import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Annotated, Any, Final, Literal

import yaml
from pydantic import StringConstraints, ValidationError

from floormesh.alarms.engine import AlarmEngine, event_of
from floormesh.alarms.models import (
    AlarmNotification,
    AlarmOccurrence,
    AlarmRuleInfo,
    AlarmRuleSpec,
    JournalEntry,
)
from floormesh.alarms.store import AlarmStore
from floormesh.auth.access import Principal, can_manage_alarms
from floormesh.core.bus import EventBus
from floormesh.core.containment import anchor
from floormesh.core.events import (
    AlarmAcknowledged,
    AlarmAssigned,
    AlarmClosed,
    AlarmEvent,
    AlarmShelved,
    AlarmSilenced,
    AlarmUnshelved,
)
from floormesh.core.model import ContractModel
from floormesh.core.places import PlaceTree
from floormesh.core.state import EntityStore
from floormesh.core.types import Duration, utc_now
from floormesh.core.zones import ZoneEngine
from floormesh.live.access import Grant, ViewAccess
from floormesh.live.moves import RateLimit
from floormesh.live.protocol import LiveEntity
from floormesh.storage import audit
from floormesh.views.errors import ConflictError, ForbiddenError, InvalidError, NotFoundError
from floormesh.widgets.engine import WidgetEngine

MAX_SHELVE: Final = timedelta(hours=24)
CHANGES_A_MINUTE: Final = 60

Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]


type AlarmMove = Literal["acknowledge", "silence", "shelve", "unshelve"]
"""What people do to an open alarm from a view's Alarms panel (and the agent proposes)."""


class Acknowledge(ContractModel):
    note: Note | None = None
    """What is being done about it."""


class Shelve(ContractModel):
    duration: Duration
    """How long it stays silent (at most a day)."""

    note: Note | None = None
    """Why."""


class Unshelve(ContractModel):
    note: Note | None = None


class Assign(ContractModel):
    to: str | None
    """The username of who takes care of it; `null`: nobody."""

    note: Note | None = None


class Comment(ContractModel):
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class ViewAlarms(ContractModel):
    alarms: tuple[AlarmOccurrence, ...]
    """The open alarms the view shows, most pressing first, then oldest first."""

    can_acknowledge: bool
    """You may acknowledge, comment on and assign them (`alarms:ack`)."""

    can_shelve: bool
    """You may shelve them (`alarms:shelve`)."""


class AlarmDetail(ContractModel):
    alarm: AlarmOccurrence
    journal: tuple[JournalEntry, ...]
    """Everything that happened to it, oldest first."""

    notifications: tuple[AlarmNotification, ...] = ()
    """Where it was told, and how that went (ADR-0027)."""


class AlarmRuleCheck(ContractModel):
    valid: bool
    problems: tuple[str, ...]


PRIORITY_ORDER: Final = {"urgent": 0, "high": 1, "medium": 2, "low": 3}


def parse_rule(document: Any) -> AlarmRuleSpec:
    try:
        return AlarmRuleSpec.model_validate(document)
    except ValidationError as error:
        raise InvalidError(f"invalid alarm rule: {error}") from None


def rule_to_yaml(spec: AlarmRuleSpec) -> str:
    data = spec.model_dump(mode="json", exclude_defaults=True)
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


def _ready(occurrence: AlarmOccurrence, move: AlarmMove, now: datetime) -> None:
    """Whether the open alarm is in a state the move applies to."""
    if move == "acknowledge" and occurrence.acknowledged:
        raise ConflictError(f"already acknowledged by {occurrence.acknowledged_by or 'someone'}")
    if move == "silence" and (occurrence.acknowledged or occurrence.silenced_at is not None):
        raise ConflictError("its sirens are silent already")
    if move == "unshelve" and (occurrence.shelved_until is None or occurrence.shelved_until <= now):
        raise ConflictError("the alarm is not shelved")


class AlarmService:
    def __init__(
        self,
        access: ViewAccess,
        store: AlarmStore,
        engine: AlarmEngine,
        bus: EventBus,
        entities: EntityStore,
        zones: ZoneEngine,
        widgets: WidgetEngine,
        places: Callable[[], PlaceTree],
        *,
        clock: Callable[[], datetime] = utc_now,
        rate: RateLimit | None = None,
    ) -> None:
        self._access = access
        self._store = store
        self._engine = engine
        self._bus = bus
        self._entities = entities
        self._zones = zones
        self._widgets = widgets
        self._places = places
        self._clock = clock
        self._rate = rate or RateLimit(limit=CHANGES_A_MINUTE, window=60.0)

    # --- a view's alarms -----------------------------------------------------------------

    @property
    def open(self) -> list[AlarmOccurrence]:
        """Every alarm not closed yet, oldest first."""
        return self._engine.open

    def occurrence(self, rule: str, subject: str) -> AlarmOccurrence | None:
        """A rule's open alarm about a subject, as it is now."""
        return self._engine.occurrence(rule, subject)

    def shown(self, grant: Grant, occurrence: AlarmOccurrence) -> bool:
        """Whether the view shows the alarm: it shows what the alarm is about."""
        view = grant.view
        zones = view.zone_filter or frozenset(view.spec.filters.zones)
        tree = self._places()
        subject = occurrence.subject
        if occurrence.subject_type == "place":
            floor = (
                tree.zone(subject).floor if subject in tree.places else occurrence.data.get("floor")
            )
            on_floor = isinstance(floor, str) and floor in view.floors
            return on_floor and (not view.spec.filters.zones or subject in zones)
        entity = self._entities.get(subject)
        if entity is None:  # gone: where it was
            floor, was_in = occurrence.data.get("floor"), occurrence.data.get("zones")
            places = (
                {z for z in was_in if isinstance(z, str)} if isinstance(was_in, list) else set()
            )
            on_floor = isinstance(floor, str) and floor in view.floors
            return on_floor and (not view.spec.filters.zones or bool(places & zones))
        where = (anchor(self._entities, entity) if entity.position is None else entity) or entity
        outcome = view.evaluate(
            entity,
            self._zones.membership(where.id),
            self._widgets,
            where.position if where is not entity else None,
        )
        return isinstance(outcome, LiveEntity) and outcome.id == entity.id

    async def alarms(self, principal: Principal, view: str) -> ViewAlarms:
        return self.alarms_of(await self._access.for_user(principal, view))

    def alarms_of(self, grant: Grant) -> ViewAlarms:
        shown = [o for o in self._engine.open if self.shown(grant, o)]
        shown.sort(key=lambda o: (PRIORITY_ORDER[o.priority], o.raised_at))
        return ViewAlarms(
            alarms=tuple(shown),
            can_acknowledge=grant.view.can_acknowledge_alarms,
            can_shelve=grant.view.can_shelve_alarms,
        )

    async def detail(self, principal: Principal, view: str, alarm_id: uuid.UUID) -> AlarmDetail:
        return await self.detail_of(await self._access.for_user(principal, view), alarm_id)

    async def detail_of(self, grant: Grant, alarm_id: uuid.UUID) -> AlarmDetail:
        return await self._detail(await self._reach(grant, alarm_id, open_only=False))

    async def _detail(self, occurrence: AlarmOccurrence) -> AlarmDetail:
        return AlarmDetail(
            alarm=occurrence,
            journal=tuple(await self._store.journal(occurrence.id)),
            notifications=tuple(await self._store.outbox(occurrence.id)),
        )

    async def _reach(
        self, grant: Grant, alarm_id: uuid.UUID, *, open_only: bool = True
    ) -> AlarmOccurrence:
        try:
            occurrence = await self._store.occurrence(alarm_id)
        except NotFoundError:
            occurrence = None
        if occurrence is None or not self.shown(grant, occurrence):
            raise NotFoundError(f"no alarm {alarm_id} in this view")
        if open_only and occurrence.closed_at is not None:
            raise ConflictError("the alarm is closed")
        return occurrence

    # --- what people do ------------------------------------------------------------------

    async def acknowledge(
        self, principal: Principal, view: str, alarm_id: uuid.UUID, body: Acknowledge
    ) -> AlarmOccurrence:
        """Take it in charge; a returned alarm closes."""
        grant = await self._allowed(principal, view, ack=True)
        async with self._engine.lock:
            occurrence = await self._reach(grant, alarm_id)
            now = self._clock()
            _ready(occurrence, "acknowledge", now)
            changes: dict[str, Any] = {
                "acknowledged": True,
                "acknowledged_at": now,
                "acknowledged_by": principal.user_id,
            }
            closes = not occurrence.active
            if closes:
                changes["closed_at"] = now
            changed = await self._store.change(
                occurrence.id, "acknowledged", now, actor=principal.user_id, note=body.note,
                **changes,
            )  # fmt: skip
            self._told(AlarmAcknowledged, changed, principal, now, note=body.note)
            if closes:
                self._told(AlarmClosed, changed, principal, now)
        await self._audit(principal, grant, "alarm.acknowledged", changed, {"note": body.note})
        return changed

    async def shelve(
        self, principal: Principal, view: str, alarm_id: uuid.UUID, body: Shelve
    ) -> AlarmOccurrence:
        """Silence it for a while (again: until another time)."""
        if not timedelta(0) < body.duration <= MAX_SHELVE:
            raise InvalidError("an alarm is shelved for more than nothing and at most a day")
        grant = await self._allowed(principal, view, shelve=True)
        async with self._engine.lock:
            occurrence = await self._reach(grant, alarm_id)
            now = self._clock()
            until = now + body.duration
            changed = await self._store.change(
                occurrence.id, "shelved", now, actor=principal.user_id, note=body.note,
                data={"until": until.isoformat()}, shelved_until=until,
            )  # fmt: skip
            self._told(AlarmShelved, changed, principal, now, note=body.note)
        details = {"until": until.isoformat(), "note": body.note}
        await self._audit(principal, grant, "alarm.shelved", changed, details)
        return changed

    async def unshelve(
        self, principal: Principal, view: str, alarm_id: uuid.UUID, body: Unshelve
    ) -> AlarmOccurrence:
        grant = await self._allowed(principal, view, shelve=True)
        async with self._engine.lock:
            occurrence = await self._reach(grant, alarm_id)
            now = self._clock()
            _ready(occurrence, "unshelve", now)
            changed = await self._store.change(
                occurrence.id, "unshelved", now, actor=principal.user_id, note=body.note,
                shelved_until=None,
            )  # fmt: skip
            self._told(AlarmUnshelved, changed, principal, now, note=body.note)
        await self._audit(principal, grant, "alarm.unshelved", changed, {"note": body.note})
        return changed

    async def silence(
        self, principal: Principal, view: str, alarm_id: uuid.UUID, body: Unshelve
    ) -> AlarmOccurrence:
        """Silence its sirens, still waiting to be taken in charge (until active again)."""
        grant = await self._allowed(principal, view, ack=True)
        async with self._engine.lock:
            occurrence = await self._reach(grant, alarm_id)
            now = self._clock()
            _ready(occurrence, "silence", now)
            changed = await self._store.change(
                occurrence.id, "silenced", now, actor=principal.user_id, note=body.note,
                silenced_at=now,
            )  # fmt: skip
            self._told(AlarmSilenced, changed, principal, now, note=body.note)
        await self._audit(principal, grant, "alarm.silenced", changed, {"note": body.note})
        return changed

    async def assign(
        self, principal: Principal, view: str, alarm_id: uuid.UUID, body: Assign
    ) -> AlarmOccurrence:
        """Give it to someone to take care of, or to nobody."""
        grant = await self._allowed(principal, view, ack=True)
        assignee = await self._store.user_named(body.to) if body.to else None
        if body.to and assignee is None:
            raise InvalidError(f"no user {body.to!r} to assign the alarm to")
        async with self._engine.lock:
            occurrence = await self._reach(grant, alarm_id)
            now = self._clock()
            name = assignee[1] if assignee else None
            changed = await self._store.change(
                occurrence.id, "assigned", now, actor=principal.user_id, note=body.note,
                data={"to": name}, assigned_to=assignee[0] if assignee else None,
            )  # fmt: skip
            self._told(AlarmAssigned, changed, principal, now, note=body.note, assignee=name)
        await self._audit(principal, grant, "alarm.assigned", changed, {"to": body.to})
        return changed

    async def comment(
        self, principal: Principal, view: str, alarm_id: uuid.UUID, body: Comment
    ) -> AlarmDetail:
        """A note in its journal, open or closed."""
        grant = await self._allowed(principal, view, ack=True)
        occurrence = await self._reach(grant, alarm_id, open_only=False)
        await self._store.change(
            occurrence.id, "commented", self._clock(), actor=principal.user_id, note=body.note
        )
        await self._audit(principal, grant, "alarm.commented", occurrence, {"note": body.note})
        return await self._detail(occurrence)

    async def check(
        self, principal: Principal, view: str, alarm_id: uuid.UUID, move: AlarmMove
    ) -> AlarmOccurrence:
        """The alarm, if `principal` may make this move on it now, as the move itself
        checks; the reason why not otherwise (an agent's proposal, ADR-0073)."""
        ack, shelve = move in ("acknowledge", "silence"), move in ("shelve", "unshelve")
        grant = await self._allowed(principal, view, ack=ack, shelve=shelve, counted=False)
        occurrence = await self._reach(grant, alarm_id)
        _ready(occurrence, move, self._clock())
        return occurrence

    async def _allowed(
        self,
        principal: Principal,
        view: str,
        *,
        ack: bool = False,
        shelve: bool = False,
        counted: bool = True,
    ) -> Grant:
        grant = await self._access.for_user(principal, view)
        if ack and not grant.view.can_acknowledge_alarms:
            raise ForbiddenError(
                "taking care of alarms in this view needs the permission alarms:ack"
            )
        if shelve and not grant.view.can_shelve_alarms:
            raise ForbiddenError("shelving alarms in this view needs the permission alarms:shelve")
        if counted:
            self._rate.check(str(principal.user_id))
        return grant

    def _told(
        self,
        kind: type[AlarmEvent],
        occurrence: AlarmOccurrence,
        principal: Principal,
        now: datetime,
        **fields: Any,
    ) -> None:
        """Published, and the engine told (under its lock)."""
        self._engine.changed(occurrence)
        actor = principal.display_name or principal.username
        self._bus.publish(event_of(kind, occurrence, now, actor=actor, **fields))

    async def _audit(
        self,
        principal: Principal,
        grant: Grant,
        action: str,
        occurrence: AlarmOccurrence,
        details: dict[str, Any],
    ) -> None:
        async with self._store.sessions.begin() as session:
            audit.record(
                session,
                workspace_id=self._store.workspace_id,
                actor_id=principal.user_id,
                action=action,
                resource_type="alarm",
                resource_id=occurrence.id,
                details={"view": grant.view.spec.id, "rule": occurrence.rule, **details},
            )

    # --- rules ---------------------------------------------------------------------------

    async def rules(self, principal: Principal) -> list[AlarmRuleInfo]:
        """Every rule: anyone signed in reads them (they name no one)."""
        del principal
        return await self._store.rules()

    async def rule(self, principal: Principal, rule_id: str) -> AlarmRuleInfo:
        del principal
        return await self._store.rule(rule_id)

    async def check_rule(self, principal: Principal, spec: AlarmRuleSpec) -> None:
        """What saving would check beyond the rule itself: the places it names exist."""
        self._may_manage(principal)
        tree = self._places()
        if unknown := [p for p in spec.places if p not in tree.places]:
            raise InvalidError(f"unknown places {', '.join(unknown)}: none of the maps has them")

    async def create_rule(self, principal: Principal, spec: AlarmRuleSpec) -> AlarmRuleInfo:
        await self.check_rule(principal, spec)
        created = await self._store.create_rule(spec, principal.user_id)
        await self._rules_changed(principal, "alarm_rule.created", created.id)
        return created

    async def update_rule(
        self,
        principal: Principal,
        rule_id: str,
        spec: AlarmRuleSpec,
        *,
        revision: int | None = None,
    ) -> AlarmRuleInfo:
        await self.check_rule(principal, spec)
        updated = await self._store.update_rule(rule_id, spec, principal.user_id, revision=revision)
        await self._rules_changed(principal, "alarm_rule.updated", rule_id)
        return updated

    async def delete_rule(self, principal: Principal, rule_id: str) -> None:
        self._may_manage(principal)
        await self._store.delete_rule(rule_id)
        await self._rules_changed(principal, "alarm_rule.deleted", rule_id)

    @staticmethod
    def _may_manage(principal: Principal) -> None:
        if not can_manage_alarms(principal):
            raise ForbiddenError("writing alarm rules needs the permission alarms:manage")

    async def _rules_changed(self, principal: Principal, action: str, rule_id: str) -> None:
        async with self._engine.lock:
            self._engine.set_rules(await self._store.rules())
        async with self._store.sessions.begin() as session:
            audit.record(
                session,
                workspace_id=self._store.workspace_id,
                actor_id=principal.user_id,
                action=action,
                resource_type="alarm_rule",
                resource_id=rule_id,
            )
