"""Position history: which positions to keep, and handing them to storage.

Live updates arrive at 1-10 Hz per entity; history keeps a sampled subset,
decided by a `HistoryPolicy`, and writes it in batches to a `HistorySink`
(PostgreSQL in production, memory in tests). How long history is kept is a
`HistoryRetention` (ADR-0023): with PostgreSQL, the storage's maintenance
applies it; in memory, the recorder prunes its sink.
"""

import asyncio
import math
from collections import deque
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal, Protocol

import structlog

from floormesh.core.aio import finish
from floormesh.core.entity import Entity, Position
from floormesh.core.model import ContractModel
from floormesh.core.types import EntityId, Kind, utc_now

log = structlog.get_logger(__name__)


class HistorySample(ContractModel):
    entity_id: EntityId
    kind: Kind
    position: Position


@dataclass(frozen=True, slots=True)
class HistoryPolicy:
    """When a position update is worth keeping.

    A sample is recorded when it is the entity's first, when the floor changed,
    or when at least `min_interval` has passed since the last recorded sample
    **and** the entity moved at least `min_distance` meters. When
    `max_interval` is set, a stationary entity is still recorded that often.
    Intervals are measured on source timestamps.
    """

    min_interval: timedelta = timedelta(seconds=1)
    min_distance: float = 0.1
    max_interval: timedelta | None = timedelta(minutes=5)
    retention: timedelta = timedelta(days=30)

    def should_record(self, last: Position | None, current: Position) -> bool:
        if last is None or last.floor != current.floor:
            return True
        elapsed = current.ts_source - last.ts_source
        if elapsed < self.min_interval:
            return False
        moved = math.dist((last.x, last.y, last.z), (current.x, current.y, current.z))
        if moved >= self.min_distance:
            return True
        return self.max_interval is not None and elapsed >= self.max_interval


type HistoryTable = Literal["positions", "states", "events", "totals"]


def _short_kinds() -> dict[str, timedelta]:
    return {"person": timedelta(days=7)}


@dataclass(frozen=True, slots=True)
class HistoryRetention:
    """How long history is kept (ADR-0023): positions, states and events, hourly totals
    (ADR-0048), and less for some kinds (people). A kind's retention only shortens its
    table's."""

    positions: timedelta = timedelta(days=30)
    states: timedelta = timedelta(days=90)
    events: timedelta = timedelta(days=90)
    totals: timedelta = timedelta(days=1095)
    kinds: Mapping[str, timedelta] = field(default_factory=_short_kinds)

    def of(self, table: HistoryTable) -> timedelta:
        return {
            "positions": self.positions,
            "states": self.states,
            "events": self.events,
            "totals": self.totals,
        }[table]

    def cutoffs(self, table: HistoryTable, now: datetime) -> tuple[datetime, dict[str, datetime]]:
        """What is older than this goes: the table's cutoff, and the later ones of some kinds."""
        keep = self.of(table)
        kinds = {kind: now - kept for kind, kept in self.kinds.items() if kept < keep}
        return now - keep, kinds


class HistorySink(Protocol):
    async def write(self, samples: Sequence[HistorySample]) -> None:
        """Store samples; a sample already stored (same entity and time) is ignored."""
        ...

    async def prune(self, older_than: datetime) -> int:
        """Delete samples measured before `older_than`; return how many."""
        ...

    async def query(self, entity_id: str, start: datetime, end: datetime) -> list[HistorySample]:
        """Samples of one entity measured in `[start, end]`, oldest first."""
        ...

    async def query_many(
        self, entity_ids: Collection[str], start: datetime, end: datetime, *, limit: int
    ) -> list[HistorySample]:
        """Samples of several entities in `[start, end]`, by entity then time; at most `limit`."""
        ...


class InMemoryHistorySink:
    """History kept in a list: for tests and throwaway development runs.

    At most `max_samples` are kept; the oldest go first.
    """

    def __init__(self, max_samples: int = 100_000) -> None:
        self.samples: list[HistorySample] = []
        self.max_samples = max_samples

    async def write(self, samples: Sequence[HistorySample]) -> None:
        self.samples.extend(samples)
        if len(self.samples) > self.max_samples:
            del self.samples[: len(self.samples) - self.max_samples]

    async def prune(self, older_than: datetime) -> int:
        kept = [s for s in self.samples if s.position.ts_source >= older_than]
        removed = len(self.samples) - len(kept)
        self.samples = kept
        return removed

    async def query(self, entity_id: str, start: datetime, end: datetime) -> list[HistorySample]:
        return sorted(
            (
                s
                for s in self.samples
                if s.entity_id == entity_id and start <= s.position.ts_source <= end
            ),
            key=lambda s: s.position.ts_source,
        )

    async def query_many(
        self, entity_ids: Collection[str], start: datetime, end: datetime, *, limit: int
    ) -> list[HistorySample]:
        wanted = set(entity_ids)
        found = sorted(
            (
                s
                for s in self.samples
                if s.entity_id in wanted and start <= s.position.ts_source <= end
            ),
            key=lambda s: (s.entity_id, s.position.ts_source),
        )
        return found[:limit]


class HistoryRecorder:
    """Samples position updates and flushes them to a sink in batches.

    `offer` is synchronous and cheap, so it can sit on the ingestion path; `run`
    is the background task that flushes and prunes. When the sink fails,
    samples are kept for the next flush, up to `max_buffer` (oldest dropped).
    """

    def __init__(
        self,
        sink: HistorySink,
        policy: HistoryPolicy | None = None,
        *,
        max_buffer: int = 50_000,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._sink = sink
        self.policy = policy or HistoryPolicy()
        self._buffer: deque[HistorySample] = deque(maxlen=max_buffer)
        self._last: dict[str, Position] = {}
        self._clock = clock

    @property
    def pending(self) -> int:
        return len(self._buffer)

    def offer(self, entity: Entity) -> bool:
        """Consider the entity's current position; return whether it was sampled."""
        position = entity.position
        if position is None or not self.policy.should_record(self._last.get(entity.id), position):
            return False
        self._last[entity.id] = position
        self._buffer.append(HistorySample(entity_id=entity.id, kind=entity.kind, position=position))
        return True

    def forget(self, entity_id: str) -> None:
        self._last.pop(entity_id, None)

    async def flush(self) -> int:
        """Write buffered samples to the sink; return how many were written."""
        if not self._buffer:
            return 0
        batch = list(self._buffer)
        self._buffer.clear()
        try:
            await self._sink.write(batch)
        except Exception:
            log.exception("history write failed, will retry", samples=len(batch))
            # Put the batch back in front; a bounded deque drops the oldest samples.
            self._buffer = deque([*batch, *self._buffer], maxlen=self._buffer.maxlen)
            return 0
        return len(batch)

    async def prune(self) -> int:
        return await self._sink.prune(self._clock() - self.policy.retention)

    async def run(self, flush_every: float = 1.0, prune_every: float | None = 3600.0) -> None:
        """Flush (and prune, unless `prune_every` is `None`: the storage does it) periodically
        until cancelled, flushing once more on the way out."""
        loop = asyncio.get_running_loop()
        next_prune = loop.time()
        try:
            while True:
                await finish(self.flush())
                if prune_every is not None and loop.time() >= next_prune:
                    await finish(self.prune())
                    next_prune = loop.time() + prune_every
                await asyncio.sleep(flush_every)
        finally:
            await self.flush()
