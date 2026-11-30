"""The openings of the published maps as live entities (ADR-0022).

When maps are published, every `opening` primitive becomes an entity of
source `map`, with the primitive's id and kind, standing at its centre and
turned along it. Its status and attributes come from the devices linked to it
(`floormesh.core.openings.derive`): they are derived again whenever one of
them changes, and while a command is running out of time. A change of status
publishes `door.opened`, `door.closed`, `door.forced` or `door.fault`.
Openings gone from the maps are removed.

An elevator's landing doors with no device of their own follow its car
(`floormesh.openings.elevators`): the one of the floor the car is level with is as open
as the car's doors. Ids are the primitives': should two floors have an opening of the
same id, only the first is an entity (the map's checks say so, `opening-id-taken`).
"""

import asyncio
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from typing import Final

import structlog

from floormesh.core.bus import EventBus, Subscription
from floormesh.core.entity import Entity, EntityPatch, Position
from floormesh.core.events import (
    DoorClosed,
    DoorEvent,
    DoorFault,
    DoorForced,
    DoorOpened,
    EntityRemoved,
    EntityUpdated,
)
from floormesh.core.ingest import Ingestor
from floormesh.core.openings import OpeningRole, OpeningState, derive
from floormesh.core.types import utc_now
from floormesh.mapping.primitives import OpeningPrimitive
from floormesh.openings.elevators import ElevatorService

log = structlog.get_logger(__name__)

SOURCE: Final = "map"
"""The source of the entities of openings: they belong to the maps."""

EVENTS: Final[dict[str, Callable[..., DoorEvent]]] = {
    "open": DoorOpened,
    "closed": DoorClosed,
    "forced": DoorForced,
    "fault": DoorFault,
}


class OpeningService:
    def __init__(
        self,
        ingestor: Ingestor,
        bus: EventBus,
        *,
        clock: Callable[[], datetime] = utc_now,
        every: float = 0.5,
        elevators: ElevatorService | None = None,
    ) -> None:
        self._ingestor = ingestor
        self._elevators = elevators
        self._store = ingestor.store
        self._bus = bus
        self._clock = clock
        self._every = every
        self._openings: dict[str, OpeningPrimitive] = {}
        self._placed: dict[str, Position] = {}
        self._states: dict[str, OpeningState] = {}
        self._by_device: dict[str, set[str]] = {}
        self._events: Subscription | None = None

    def set_openings(self, openings: Iterable[OpeningPrimitive]) -> list[str]:
        """The openings of the published maps now: entities made, changed or removed.
        Returns the ids of the entities removed."""
        if self._events is None:
            self._events = self._bus.subscribe(EntityUpdated, EntityRemoved, name="openings")
        fresh: dict[str, OpeningPrimitive] = {}
        for opening in openings:
            if (first := fresh.setdefault(opening.id, opening)) is not opening:
                log.warning(
                    "opening id taken", opening=opening.id, floor=opening.floor, by=first.floor
                )
        removed = []
        for opening_id in sorted(set(self._openings) - set(fresh)):
            self._openings.pop(opening_id)
            self._placed.pop(opening_id, None)
            self._states.pop(opening_id, None)
            result = self._ingestor.remove(opening_id, source=SOURCE)
            if result.outcome != "rejected":
                removed.append(opening_id)
        now = self._clock()
        for opening_id, opening in fresh.items():
            before = self._openings.get(opening_id)
            if before is None or before.center != opening.center or before.theta != opening.theta:
                self._placed[opening_id] = Position(
                    x=opening.center[0],
                    y=opening.center[1],
                    floor=opening.floor,
                    theta=opening.theta,
                    ts_source=now,
                    ts_received=now,
                )
            self._openings[opening_id] = opening
        self._by_device = {}
        for opening in fresh.values():
            for source in opening.sources:
                self._by_device.setdefault(source.entity, set()).add(opening.id)
        self.evaluate(fresh)
        return removed

    def touch(self, event: object) -> set[str]:
        """The openings an entity event may change (those its entity is linked to)."""
        if not isinstance(event, EntityUpdated | EntityRemoved):
            return set()
        touched = set(self._by_device.get(event.entity.id, ()))
        if self._elevators is not None:
            touched |= self._elevators.doors_of(event.entity)
        return touched

    def evaluate(self, ids: Iterable[str]) -> None:
        """Derive these openings' state again, and ingest what changed."""
        now = self._clock()
        for opening_id in sorted(set(ids)):
            opening = self._openings.get(opening_id)
            if opening is None:
                continue
            devices: dict[OpeningRole, Entity | None] = {
                source.role: self._store.get(source.entity) for source in opening.sources
            }
            if not devices and self._elevators is not None:
                car = self._elevators.actuator(opening)
                devices = {"actuator": car} if car is not None else {}
            previous = self._states.get(opening_id)
            state = derive(devices, previous, now, timedelta(seconds=opening.timeout))
            self._states[opening_id] = state
            result = self._ingestor.ingest(
                EntityPatch(
                    id=opening_id,
                    source=SOURCE,
                    kind=opening.kind,
                    position=self._placed[opening_id],
                    status=state.status,
                    attributes={
                        **state.attributes(),
                        "width": opening.width,
                        "head": opening.head,
                    },
                )
            )
            if result.outcome == "rejected":
                log.warning("opening not ingested", opening=opening_id, reason=result.reason)
                continue
            before = previous.status if previous is not None else None
            if state.status != before and (kind := EVENTS.get(state.status or "")) is not None:
                self._bus.publish(
                    kind(
                        ts=now,
                        entity_id=opening_id,
                        kind=opening.kind,
                        status=state.status or "",
                        previous=before,
                    )
                )

    def pending(self) -> set[str]:
        """Openings whose state time alone may still change (a command running out)."""
        now = self._clock()
        return {
            opening_id
            for opening_id, state in self._states.items()
            if state.pending(now, timedelta(seconds=self._openings[opening_id].timeout))
        }

    def step(self) -> None:
        """Derive again the openings whose devices changed, or whose time runs."""
        events = self._events
        dirty = set().union(*(self.touch(e) for e in events.drain())) if events else set()
        # A command just run out needs one more look after its time: keep those pending;
        # and one moving needs another once its devices go quiet, to see it stopped.
        moving = {opening_id for opening_id, state in self._states.items() if state.moving}
        self.evaluate(dirty | self.pending() | self._expiring() | moving)

    def _expiring(self) -> set[str]:
        now = self._clock()
        return {
            opening_id
            for opening_id, state in self._states.items()
            if state.commanded_at is not None
            and not state.done
            and state.status not in ("fault", "forced")
            and now - state.commanded_at >= timedelta(seconds=self._openings[opening_id].timeout)
        }

    async def follow(self) -> None:
        """Keep the openings' state current until cancelled."""
        while True:
            await asyncio.sleep(self._every)
            try:
                self.step()
            except Exception:
                log.exception("openings not evaluated")
