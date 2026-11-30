"""The state of storage locations (ADR-0040): what the warehouse system says of each one.

Sparse, by map and code: only the locations it has spoken of. Kept in the database and,
since one process serves the site (ADR-0005), in memory for live views. A write replaces
a location's state; the last one wins, and one older than the state kept (by the source's
own clock, when it gives one) is dropped. Writes that say the same again change nothing:
only changes are events (`location.state`), live deltas and history.

Connectors (an MQTT mapping) hand their states over as they read them; they are written
together a moment later (`run`), in the order they came, as the connector's source. A
connector writes the locations of any map it names: whoever may configure connectors may.
"""

import asyncio
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final

import structlog
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.auth.access import (
    LOCATIONS_WRITE,
    Access,
    Principal,
    Resource,
    access_to,
    has_permission,
)
from floormesh.core.bus import EventBus
from floormesh.core.events import LocationStates
from floormesh.core.locations import (
    LocationChange,
    LocationIndex,
    LocationState,
    LocationStateEntry,
    LocationStatesWritten,
)
from floormesh.storage.tables import LocationStateRow, Map
from floormesh.views.errors import ForbiddenError, NotFoundError

log = structlog.get_logger(__name__)

ROWS_A_STATEMENT: Final = 4000
"""States written by one statement (asyncpg takes 32,767 arguments at most)."""

MAX_PENDING: Final = 50_000
"""States connectors may have waiting to be written; more are dropped (the database does
not keep up)."""

GATHER: Final = 0.1
"""Seconds connectors' states gather before they are written together."""


@dataclass(slots=True)
class _Pending:
    """States a connector handed over for a map, or a location it forgets."""

    map_slug: str
    source: str
    entries: list[LocationStateEntry] = field(default_factory=list)
    clear: str | None = None


class LocationStateService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        index: LocationIndex,
        bus: EventBus,
        clock: Callable[[], datetime],
        workspace_id: str = "default",
    ) -> None:
        self._sessions = sessions
        self.workspace_id = workspace_id
        self.index = index
        self._bus = bus
        self._clock = clock
        self._states: dict[str, dict[str, LocationState]] = {}
        self._writing = asyncio.Lock()
        """One write at a time: each decides from the states the one before left."""

        self._pending: list[_Pending] = []
        self._waiting = 0
        """States in `_pending`."""

        self._wake = asyncio.Event()
        self._flushing = asyncio.Lock()
        """When `flush` returns, what was handed over before is written, whoever wrote it."""

        self._map_ids: dict[str, uuid.UUID] = {}

    async def load(self) -> None:
        """Every map's states, from the database: at start, and when maps come and go."""
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    select(Map.slug, LocationStateRow)
                    .join(Map, Map.id == LocationStateRow.map_id)
                    .where(Map.workspace_id == self.workspace_id)
                )
            ).all()
        states: dict[str, dict[str, LocationState]] = {}
        for slug, row in rows:
            states.setdefault(slug, {})[row.code] = _state(row)
        self._states = states
        self._map_ids = {}  # maps may have come and gone
        log.info("location states loaded", states=len(rows))

    # --- reading -----------------------------------------------------------------------------

    def states(self, map_slug: str, codes: Iterable[str] | None = None) -> list[LocationState]:
        """A map's states, of the locations its published version has (all, or these)."""
        kept = self._states.get(map_slug, {})
        wanted = kept.keys() if codes is None else (code for code in codes if code in kept)
        return [kept[code] for code in sorted(wanted) if self.index.get(map_slug, code)]

    def state(self, map_slug: str, code: str) -> LocationState | None:
        if self.index.get(map_slug, code) is None:
            return None
        return self._states.get(map_slug, {}).get(code)

    # --- writing -----------------------------------------------------------------------------

    async def write(
        self, principal: Principal, map_slug: str, entries: Sequence[LocationStateEntry]
    ) -> LocationStatesWritten:
        """Replace these locations' states, as `principal` says them (`locations:write`)."""
        map_id = await self.may_write(principal, map_slug)
        return await self.apply(map_slug, map_id, entries, f"api:{principal.username}")

    async def apply(
        self,
        map_slug: str,
        map_id: uuid.UUID,
        entries: Sequence[LocationStateEntry],
        source: str,
    ) -> LocationStatesWritten:
        """Replace these locations' states as `source` says them; a later entry of the same
        code wins over an earlier one."""
        async with self._writing:
            return await self._apply(map_slug, map_id, entries, source)

    async def _apply(
        self,
        map_slug: str,
        map_id: uuid.UUID,
        entries: Sequence[LocationStateEntry],
        source: str,
    ) -> LocationStatesWritten:
        now = self._clock()
        kept = self._states.get(map_slug, {})
        changed: dict[str, LocationState] = {}
        stale: list[str] = []
        unknown: list[str] = []
        for entry in entries:
            if self.index.get(map_slug, entry.code) is None:
                unknown.append(entry.code)
                continue
            before = changed.get(entry.code) or kept.get(entry.code)
            at = entry.at or now
            if before is not None and at < before.updated_at:
                stale.append(entry.code)
                continue
            state = LocationState(
                code=entry.code,
                occupancy=entry.occupancy,
                items=entry.items,
                attributes=entry.attributes,
                updated_at=at,
                source=source,
            )
            if before is not None and _same(before, state):
                continue  # the same again: still so since it was first said
            changed[entry.code] = state
        if changed:
            async with self._sessions.begin() as session:
                await _upsert(session, map_id, changed.values())
            self._states.setdefault(map_slug, {}).update(changed)
            changes = [LocationChange(code=c, state=s) for c, s in changed.items()]
            self._publish(map_slug, changes, source)
        return LocationStatesWritten(
            changed=len(changed), stale=tuple(dict.fromkeys(stale)), unknown=tuple(unknown)
        )

    async def clear(self, principal: Principal, map_slug: str, code: str) -> None:
        """Forget a location's state: the warehouse system says nothing of it any more."""
        map_id = await self.may_write(principal, map_slug)
        if not await self._forget(map_slug, map_id, code, f"api:{principal.username}"):
            raise NotFoundError(f"no state of location {code!r} in map {map_slug!r}")

    async def _forget(self, map_slug: str, map_id: uuid.UUID, code: str, source: str) -> bool:
        """Forget a location's state; whether there was one."""
        async with self._writing:
            if self._states.get(map_slug, {}).get(code) is None:
                return False
            async with self._sessions.begin() as session:
                await session.execute(
                    delete(LocationStateRow).where(
                        LocationStateRow.map_id == map_id, LocationStateRow.code == code
                    )
                )
            del self._states[map_slug][code]
            self._publish(map_slug, [LocationChange(code=code, state=None)], source)
            return True

    async def may_write(self, principal: Principal, map_slug: str) -> uuid.UUID:
        """The map's id, if `principal` may write its locations' state; refused otherwise."""
        async with self._sessions() as session:
            site = await session.scalar(
                select(Map).where(Map.workspace_id == self.workspace_id, Map.slug == map_slug)
            )
        if site is None:
            raise NotFoundError(f"unknown map {map_slug!r}")
        resource = Resource("map", site.id, site.visibility)  # type: ignore[arg-type]
        if access_to(principal, resource) is Access.NONE:
            raise NotFoundError(f"unknown map {map_slug!r}")
        if not has_permission(principal, LOCATIONS_WRITE, resource):
            raise ForbiddenError(f"the locations of {map_slug!r} need locations:write")
        return site.id

    # --- from connectors (`LocationSink`) ----------------------------------------------------

    def known(self, map_slug: str, code: str) -> bool:
        return self.index.get(map_slug, code) is not None

    def codes(self, map_slug: str) -> list[str]:
        found = self.index.find(map_slug, limit=self.index.count(map_slug))
        return [location.code for location in found.locations]

    def submit(
        self, map_slug: str, entries: Sequence[LocationStateEntry], source: str
    ) -> str | None:
        """Queue these states, as `source` says them; why some (or all) are dropped."""
        known = [entry for entry in entries if self.known(map_slug, entry.code)]
        problems = []
        if len(known) < len(entries):
            unknown = [entry.code for entry in entries if not self.known(map_slug, entry.code)]
            problems.append(_unknown(map_slug, unknown))
        if known and self._waiting + len(known) > MAX_PENDING:
            problems.append(f"{len(known)} state(s) dropped: too many waiting to be written")
        elif known:
            last = self._pending[-1] if self._pending else None
            if last and last.clear is None and (last.map_slug, last.source) == (map_slug, source):
                last.entries.extend(known)
            else:
                self._pending.append(_Pending(map_slug, source, known))
            self._waiting += len(known)
            self._wake.set()
        return "; ".join(problems) or None

    def submit_clear(self, map_slug: str, code: str, source: str) -> str | None:
        """Queue forgetting a location's state; why not, if not."""
        if not self.known(map_slug, code):
            return _unknown(map_slug, [code])
        self._pending.append(_Pending(map_slug, source, clear=code))
        self._wake.set()
        return None

    async def run(self) -> None:
        """Write what connectors hand over as it comes, gathered for a moment."""
        while True:
            await self._wake.wait()
            await asyncio.sleep(GATHER)
            await self.flush()

    async def flush(self) -> None:
        """Write what connectors have handed over, in the order they did."""
        async with self._flushing:
            await self._flush()

    async def _flush(self) -> None:
        pending, self._pending, self._waiting = self._pending, [], 0
        self._wake.clear()
        for batch in pending:
            try:
                map_id = await self._map_id(batch.map_slug)
                if map_id is None:
                    log.warning("location states of an unknown map", map=batch.map_slug)
                elif batch.clear is not None:
                    await self._forget(batch.map_slug, map_id, batch.clear, batch.source)
                else:
                    await self.apply(batch.map_slug, map_id, batch.entries, batch.source)
            except Exception:
                log.exception(
                    "location states not written",
                    map=batch.map_slug,
                    source=batch.source,
                    states=len(batch.entries) or 1,
                )

    async def _map_id(self, map_slug: str) -> uuid.UUID | None:
        if map_slug not in self._map_ids:
            async with self._sessions() as session:
                found = await session.scalar(
                    select(Map.id).where(
                        Map.workspace_id == self.workspace_id, Map.slug == map_slug
                    )
                )
            if found is None:
                return None
            self._map_ids[map_slug] = found
        return self._map_ids[map_slug]

    def _publish(self, map_slug: str, changes: list[LocationChange], source: str) -> None:
        event = LocationStates(
            ts=self._clock(), map=map_slug, changes=tuple(changes), source=source
        )
        self._bus.publish(event)


def _unknown(map_slug: str, codes: Sequence[str]) -> str:
    shown = ", ".join(codes[:3]) + (f" and {len(codes) - 3} more" if len(codes) > 3 else "")
    return f"not locations of the published map {map_slug!r}: {shown}"


def _same(a: LocationState, b: LocationState) -> bool:
    return (a.occupancy, a.items, a.attributes) == (b.occupancy, b.items, b.attributes)


def _state(row: LocationStateRow) -> LocationState:
    return LocationState.model_validate(
        {
            "code": row.code,
            "occupancy": row.occupancy,
            "items": row.items,
            "attributes": row.attributes,
            "updated_at": row.updated_at,
            "source": row.source,
        }
    )


async def _upsert(
    session: AsyncSession, map_id: uuid.UUID, states: Iterable[LocationState]
) -> None:
    rows = [
        {
            "map_id": map_id,
            "code": state.code,
            "occupancy": state.occupancy,
            "items": [item.model_dump(mode="json", exclude_none=True) for item in state.items],
            "attributes": state.attributes,
            "updated_at": state.updated_at,
            "source": state.source,
        }
        for state in states
    ]
    # asyncpg takes at most 32,767 arguments a statement: 7 a row.
    for start in range(0, len(rows), ROWS_A_STATEMENT):
        statement = insert(LocationStateRow).values(rows[start : start + ROWS_A_STATEMENT])
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[LocationStateRow.map_id, LocationStateRow.code],
                set_={
                    "occupancy": statement.excluded.occupancy,
                    "items": statement.excluded["items"],
                    "attributes": statement.excluded.attributes,
                    "updated_at": statement.excluded.updated_at,
                    "source": statement.excluded.source,
                    "written_at": func.now(),
                },
            )
        )
