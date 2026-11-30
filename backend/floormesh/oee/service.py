"""An entity's stops through a view (ADR-0055): reading them, and giving one a reason.

Anyone the view shows the entity to reads its stops of the last day, with the reasons
its widget lists. Giving a stop its reason needs `entities:operate` on the view: the
stop's time moves to the reason given, hour by hour, and the journal says who gave it.
A stop of the last 7 days may be given one; a stop shorter than the widget's
`micro_stop` too, though its time is run time and stays so.
"""

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Annotated, Final

import structlog
from pydantic import StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.auth.access import Principal
from floormesh.core.entity import Entity
from floormesh.core.model import ContractModel
from floormesh.core.state import EntityStore
from floormesh.core.types import utc_now
from floormesh.core.zones import ZoneEngine
from floormesh.live.access import ViewAccess
from floormesh.live.actions import reach
from floormesh.oee.engine import OeeEngine
from floormesh.oee.names import reason_key, stop_total
from floormesh.oee.stops import Stop, StopNote, StopsSink
from floormesh.storage import audit
from floormesh.views.errors import ForbiddenError, InvalidError, NotFoundError
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.models import LossCategory, OeeSpec, ReasonSpec

log = structlog.get_logger(__name__)

SHOWN: Final = timedelta(days=1)
"""How far back the stops are listed by default."""

MAX_AGE: Final = timedelta(days=7)
"""How old a stop may be given its reason."""

MAX_STOPS: Final = 500


class StopInfo(ContractModel):
    """A stop, as its entity's window shows it."""

    id: uuid.UUID
    started_at: datetime
    ended_at: datetime | None
    """`null` while it lasts."""

    seconds: float
    """How long it lasted, or has lasted until now."""

    reason: str | None
    label: str | None
    category: LossCategory | None
    given_by: str | None
    """`source` (its device said it), or the username of who gave it afterwards."""

    short: bool
    """Shorter than the widget's `micro_stop`: run time, lost to performance."""


class StopJournal(ContractModel):
    """An entity's stops, the latest first, and the reasons its widget lists."""

    stops: tuple[StopInfo, ...]
    reasons: tuple[ReasonSpec, ...]
    can_give: bool
    """The reader may give a stop its reason (`entities:operate`)."""


class ReasonGiven(ContractModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


@dataclass(frozen=True, slots=True)
class ReasonChecked:
    """A stop that may be given this reason now: its entity, the entity's OEE settings, the
    stop as it is, and the reason, by key and as people read it."""

    entity: Entity
    oee: OeeSpec
    stop: Stop
    reason: str
    label: str


class OeeService:
    def __init__(
        self,
        access: ViewAccess,
        store: EntityStore,
        zones: ZoneEngine,
        widgets: WidgetEngine,
        engine: OeeEngine,
        stops: StopsSink,
        *,
        clock: Callable[[], datetime] = utc_now,
        sessions: async_sessionmaker[AsyncSession] | None = None,
        workspace_id: str = "default",
    ) -> None:
        self._access = access
        self._store = store
        self._zones = zones
        self._widgets = widgets
        self._engine = engine
        self._stops = stops
        self._clock = clock
        self._sessions = sessions
        """Where the reasons people give are audited; `None` in tests without a database."""
        self._workspace_id = workspace_id

    async def stops(
        self, principal: Principal, view: str, entity_id: str, since: datetime | None = None
    ) -> StopJournal:
        grant = await self._access.for_user(principal, view)
        entity, _ = reach(grant, self._store, self._zones, self._widgets, entity_id)
        oee = self._oee(entity.id)
        now = self._clock()
        kept = await self._stops.of(entity.id, since or now - SHOWN, MAX_STOPS)
        found = noted(kept, self._engine.pending(entity.id))[:MAX_STOPS]
        return StopJournal(
            stops=tuple(self._info(stop, oee, now) for stop in found),
            reasons=oee.reasons,
            can_give=grant.view.can_operate,
        )

    async def check_reason(
        self, principal: Principal, view: str, entity_id: str, stop_id: uuid.UUID, body: ReasonGiven
    ) -> ReasonChecked:
        """The stop and the reason, if `principal` may give it now, as `give_reason`
        checks; the reason why not otherwise (an agent's proposal, ADR-0073)."""
        grant = await self._access.for_user(principal, view)
        if not grant.view.can_operate:
            raise ForbiddenError(
                "giving a stop its reason in this view needs the permission entities:operate"
            )
        entity, _ = reach(grant, self._store, self._zones, self._widgets, entity_id)
        oee = self._oee(entity.id)
        reason = reason_key(body.reason)
        listed = {r.id for r in oee.reasons}
        if reason is None or (listed and reason not in listed):
            raise InvalidError(
                f"{body.reason!r} is not a reason of {entity.id}: {', '.join(sorted(listed))}"
            )
        kept = await self._stops.get(stop_id)
        pending = self._engine.pending(entity.id)
        stop = next((s for s in noted([kept] if kept else [], pending) if s.id == stop_id), None)
        if stop is None or stop.entity_id != entity.id:
            raise NotFoundError(f"no stop {stop_id} of {entity.id}")
        if self._clock() - stop.started_at > MAX_AGE:
            raise InvalidError("a stop older than 7 days keeps its reason")
        label = next((r.label for r in oee.reasons if r.id == reason), reason)
        return ReasonChecked(entity, oee, stop, reason, label)

    async def give_reason(
        self, principal: Principal, view: str, entity_id: str, stop_id: uuid.UUID, body: ReasonGiven
    ) -> StopInfo:
        checked = await self.check_reason(principal, view, entity_id, stop_id, body)
        entity, oee, stop, reason = checked.entity, checked.oee, checked.stop, checked.reason
        now = self._clock()
        by = principal.username
        if stop.ended_at is None:
            if not self._engine.give_reason(entity.id, stop.id, reason, by, now):
                raise InvalidError("that stop is not going on now: ask again in a moment")
        else:
            if stop.ended_at - stop.started_at >= oee.micro_stop:
                self._engine.move(
                    entity.id,
                    entity.kind,
                    stop.started_at,
                    stop.ended_at,
                    stop_total(stop.reason),
                    stop_total(reason),
                )
            self._engine.note_reason(entity.id, stop.id, reason, by, now)
        await self._audit(principal, view, entity.id, stop, reason)
        given = Stop(stop.id, stop.entity_id, stop.started_at, stop.ended_at, reason, by, now)
        return self._info(given, oee, now)

    async def _audit(
        self, principal: Principal, view: str, entity_id: str, stop: Stop, reason: str
    ) -> None:
        """The reason given, in its own transaction: the engine writes it later with the
        stop's notes. A failure here leaves the reason given, and is logged (ADR-0073)."""
        if self._sessions is None:
            return
        try:
            async with self._sessions.begin() as session:
                audit.record(
                    session,
                    workspace_id=self._workspace_id,
                    actor_id=principal.user_id,
                    action="stop.reason_given",
                    resource_type="entity",
                    resource_id=entity_id,
                    details={
                        "view": view,
                        "stop": str(stop.id),
                        "reason": reason,
                        "before": stop.reason,
                    },
                )
        except Exception:
            log.exception("a stop's reason not audited", entity=entity_id, stop=str(stop.id))

    def _oee(self, entity_id: str) -> OeeSpec:
        entity = self._store.get(entity_id)
        oee = self._widgets.registry.match(entity).spec.oee if entity is not None else None
        if oee is None:
            raise InvalidError(f"{entity_id} does not produce: its widget has no `oee`")
        return oee

    @staticmethod
    def _info(stop: Stop, oee: OeeSpec, now: datetime) -> StopInfo:
        listed = {r.id: r for r in oee.reasons}
        known = listed.get(stop.reason) if stop.reason is not None else None
        seconds = ((stop.ended_at or now) - stop.started_at).total_seconds()
        return StopInfo(
            id=stop.id,
            started_at=stop.started_at,
            ended_at=stop.ended_at,
            seconds=max(0.0, seconds),
            reason=stop.reason,
            label=known.label if known is not None else stop.reason,
            category=known.category if known is not None else ("other" if stop.reason else None),
            given_by=stop.given_by,
            short=stop.ended_at is not None and seconds < oee.micro_stop.total_seconds(),
        )


def noted(stops: Iterable[Stop], notes: Iterable[StopNote]) -> list[Stop]:
    """The stops as the notes not written yet leave them (a stop that just began, a reason
    just given, an end), the latest first: the journal says at once what happened."""
    found = {stop.id: stop for stop in stops}
    for note in notes:
        stop = found.get(note.stop)
        if note.what == "began":
            if stop is None:
                said = note.reason is not None
                found[note.stop] = Stop(
                    note.stop, note.entity_id, note.at, None, note.reason,
                    "source" if said else None, note.at if said else None,
                )  # fmt: skip
        elif stop is not None and note.what == "ended":
            found[note.stop] = replace(stop, ended_at=note.at)
        elif stop is not None:
            found[note.stop] = replace(
                stop, reason=note.reason, given_by=note.given_by, given_at=note.at
            )
    return sorted(found.values(), key=lambda s: s.started_at, reverse=True)
