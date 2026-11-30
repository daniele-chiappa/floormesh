"""Presence (ADR-0037): entities whose widget says how often their source speaks of them.

Every few seconds the watcher looks at each entity whose widget has a `presence`:

- silent for its `offline_after` (since the ingestor last heard of it, or since the
  server started): its status becomes `offline`, `presence.offline_since` says when, and
  `presence.status_before` keeps the status it had. Its source's next patch gives that
  status back (`Ingestor.ingest`), unless the patch says another;
- `presence.expected` follows its widget's `expected`: always, or during its place's
  shifts (between shifts, an offline device is no problem).

It works for every connector, and for nothing else: an entity whose widget has no
`presence` is never touched.
"""

import asyncio
from collections.abc import Callable
from datetime import datetime
from typing import Final

from floormesh.core.entity import Entity, EntityPresence
from floormesh.core.ingest import Ingestor
from floormesh.core.shifts import Schedule, working
from floormesh.core.state import EntityStore
from floormesh.core.types import utc_now
from floormesh.widgets.models import PresenceSpec

INTERVAL: Final = 5.0
"""Seconds between two looks: an entity is offline at most this late."""


class PresenceWatcher:
    def __init__(
        self,
        store: EntityStore,
        ingestor: Ingestor,
        presence_of: Callable[[Entity], PresenceSpec | None],
        schedule_of: Callable[[str], Schedule | None],
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._store = store
        self._ingestor = ingestor
        self._presence_of = presence_of
        self._schedule_of = schedule_of
        self._clock = clock
        self.started = clock()
        """Entities not heard of since the start count from then."""

    async def run(self, interval: float = INTERVAL) -> None:
        while True:
            await asyncio.sleep(interval)
            self.check()

    def check(self) -> list[str]:
        """Look at every watched entity now; the ids whose presence changed."""
        now = self._clock()
        changed = []
        for entity in self._store.snapshot():
            spec = self._presence_of(entity)
            current = entity.presence
            if spec is None:
                if current is not None:  # its widget stopped watching it
                    self._forget(entity)
                    changed.append(entity.id)
                continue
            expected = spec.expected == "always" or (
                spec.expected == "in_shift" and working(self._schedule_of(entity.id), now)
            )
            seen = self._ingestor.last_seen.get(entity.id, self.started)
            silent = now - seen >= spec.offline_after
            if silent and (current is None or current.offline_since is None):
                presence = EntityPresence(
                    offline_since=now, expected=expected, status_before=entity.status
                )
                self._ingestor.set_presence(entity.id, presence, offline=True)
            elif current is None or current.expected != expected:
                presence = (current or EntityPresence()).model_copy(update={"expected": expected})
                self._ingestor.set_presence(entity.id, presence)
            else:
                continue
            changed.append(entity.id)
        return changed

    def _forget(self, entity: Entity) -> None:
        # Offline by its old presence: given back the status it had.
        self._ingestor.set_presence(entity.id, None, back=True)
