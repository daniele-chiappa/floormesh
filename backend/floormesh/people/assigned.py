"""Who is assigned to what now (ADR-0041): the `assigned` attribute of the entities that
assignments name, and the people assigned to each place.

The attribute holds the registry's ids of the people assigned to the entity now, sorted;
views show it as they show people (`LiveView.assigned`). It is worked out again when an
assignment is written or ended, and when one starts or ends by itself: at the next of
those times, an hour later at most. An entity that comes back (a connector restarted)
gets it again.
"""

import asyncio
import contextlib
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Final

import structlog

from floormesh.core.bus import EventBus
from floormesh.core.entity import ASSIGNED
from floormesh.core.events import EntityUpdated
from floormesh.core.ingest import Ingestor
from floormesh.people.assignment_store import AssignmentStore

log = structlog.get_logger(__name__)

LONGEST_WAIT: Final = timedelta(hours=1)
SHORTEST_WAIT: Final = timedelta(milliseconds=50)
AFTER_FAILURE: Final = timedelta(minutes=1)


class AssignedNow:
    def __init__(
        self,
        store: AssignmentStore,
        ingestor: Ingestor,
        bus: EventBus,
        *,
        clock: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._ingestor = ingestor
        self._bus = bus
        self._clock = clock
        self.entities: dict[str, tuple[str, ...]] = {}
        """Entity id → the people assigned to it now (the registry's ids)."""

        self.places: dict[str, tuple[str, ...]] = {}
        """Place id → the people assigned to it now."""

        self._wake = asyncio.Event()

    def changed(self) -> None:
        """Assignments changed: work it out again now."""
        self._wake.set()

    async def refresh(self) -> datetime | None:
        """Work out who is assigned to what now, and set the entities' attribute; when the
        next assignment starts or ends."""
        now = self._clock()
        entities: dict[str, set[str]] = defaultdict(set)
        places: dict[str, set[str]] = defaultdict(set)
        for stored in await self._store.running(now):
            planned = stored.planned
            held = entities if planned.target_kind == "entity" else places
            held[planned.target_id].add(str(planned.person_id))
        wanted = {target: tuple(sorted(people)) for target, people in entities.items()}
        for entity_id in self.entities.keys() | wanted.keys():
            self._set(entity_id, wanted.get(entity_id))
        self.entities = wanted
        self.places = {target: tuple(sorted(people)) for target, people in places.items()}
        return await self._store.next_change(now)

    async def run(self) -> None:
        """Keep it up to date, until cancelled."""
        while True:
            self._wake.clear()
            try:
                upcoming = await self.refresh()
                wait = LONGEST_WAIT if upcoming is None else upcoming - self._clock()
            except Exception:  # the database away for a while: try again
                log.exception("who is assigned could not be worked out")
                wait = AFTER_FAILURE
            wait = min(max(wait, SHORTEST_WAIT), LONGEST_WAIT)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), wait.total_seconds())

    async def follow(self) -> None:
        """Give an entity that comes back the people assigned to it."""
        with self._bus.subscribe(EntityUpdated, name="assigned") as events:
            async for event in events:
                if (
                    isinstance(event, EntityUpdated)
                    and event.previous is None
                    and (people := self.entities.get(event.entity.id))
                ):
                    self._set(event.entity.id, people)

    def _set(self, entity_id: str, people: tuple[str, ...] | None) -> None:
        self._ingestor.set_attribute(entity_id, ASSIGNED, list(people) if people else None)
