"""Partitions of the history tables (ADR-0023, ADR-0048).

`position_history`, `entity_history` and `event_history` are partitioned by
range on their time, one partition a day (UTC), named `<table>_pYYYYMMDD`;
`hourly_totals`, kept for years, one a month, named `<table>_pYYYYMM`.
Partitions are made ahead of time by the maintenance, and on demand for the
periods a batch of rows falls on (late data, a restart after a pause). Retention
drops whole partitions; rows in the partition on the boundary, and rows of
kinds kept for less time (people), are deleted.
"""

import asyncio
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final, cast

import structlog
from sqlalchemy import CursorResult, text
from sqlalchemy.dialects.postgresql import Insert, insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, async_sessionmaker

from floormesh.core.aio import finish
from floormesh.core.history import HistoryRetention, HistoryTable
from floormesh.core.types import utc_now

log = structlog.get_logger(__name__)

HISTORY_TABLES: Final[Mapping[str, HistoryTable]] = {
    "position_history": "positions",
    "entity_history": "states",
    "event_history": "events",
    "hourly_totals": "totals",
}
"""The partitioned tables, and whose retention each follows."""

MONTHLY: Final = frozenset({"hourly_totals"})
"""Tables with a partition a month; the others have one a day."""

AHEAD: Final = 2
"""Days of partitions made ahead of today."""

LATEST: Final = timedelta(days=1)
"""Rows up to this far in the future get a partition (a device's clock ahead); later ones
are refused by the table, and the sinks drop them."""

type Then = Callable[[AsyncSession, Sequence[Mapping[str, Any]]], Awaitable[None]]
"""More work on the rows written, in their transaction."""

type AfterPrune = Callable[[datetime, Mapping[str, datetime]], Awaitable[object]]
"""What follows the pruning of a table, with its cutoffs (`before`, and by kind)."""

_PARTITION = re.compile(r"^(?P<table>[a-z_]+)_p(?P<day>\d{6}|\d{8})$")


def period_of(table: str, day: date) -> date:
    """The first day of the partition `day` falls in."""
    return day.replace(day=1) if table in MONTHLY else day


def next_period(table: str, day: date) -> date:
    """The first day of the partition after the one starting on `day`."""
    if table in MONTHLY:
        return (day.replace(day=1) + timedelta(days=32)).replace(day=1)
    return day + timedelta(days=1)


def partition_name(table: str, day: date) -> str:
    return f"{table}_p{day:%Y%m}" if table in MONTHLY else f"{table}_p{day:%Y%m%d}"


def partition_day(name: str) -> tuple[str, date] | None:
    """The table and first day of a partition's name; `None` for other names."""
    match = _PARTITION.match(name)
    if not match or match["table"] not in HISTORY_TABLES:
        return None
    table, digits = match["table"], match["day"]
    if (len(digits) == 6) != (table in MONTHLY):
        return None
    return table, date.fromisoformat(f"{digits[:4]}-{digits[4:6]}-{digits[6:] or '01'}")


def include_name(name: str | None, type_: str, parent_names: MutableMapping[Any, Any]) -> bool:
    """For Alembic's comparisons: partitions are made at run time, not by migrations."""
    return not (type_ == "table" and name is not None and partition_day(name) is not None)


def day_start(day: date) -> datetime:
    return datetime.combine(day, time(), tzinfo=UTC)


def days_between(start: datetime, end: datetime) -> list[date]:
    """The UTC days from `start`'s to `end`'s, both included."""
    first, last = start.astimezone(UTC).date(), end.astimezone(UTC).date()
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


async def create_partitions(connection: AsyncConnection, table: str, days: Iterable[date]) -> None:
    """Make the partitions of these days, those missing (under a lock, as two writers may)."""
    await connection.execute(text("SELECT pg_advisory_xact_lock(hashtext(:t))"), {"t": table})
    for day in sorted({period_of(table, day) for day in days}):
        # Names and bounds come from dates, never from input: DDL takes no parameters.
        start, end = day_start(day), day_start(next_period(table, day))
        await connection.execute(
            text(
                f'CREATE TABLE IF NOT EXISTS "{partition_name(table, day)}" PARTITION OF "{table}"'
                f" FOR VALUES FROM ('{start.isoformat()}') TO ('{end.isoformat()}')"
            )
        )


async def partitions_of(connection: AsyncConnection, table: str) -> dict[date, str]:
    """A table's partitions, by day."""
    rows = await connection.execute(
        text(
            "SELECT child.relname FROM pg_inherits"
            " JOIN pg_class child ON child.oid = pg_inherits.inhrelid"
            " JOIN pg_class parent ON parent.oid = pg_inherits.inhparent"
            " WHERE parent.relname = :table"
        ),
        {"table": table},
    )
    found = {}
    for (name,) in rows:
        parsed = partition_day(name)
        if parsed is not None and parsed[0] == table:
            found[parsed[1]] = name
    return found


@dataclass(slots=True)
class Pruned:
    """What a pruning removed: whole days, and rows."""

    partitions: list[str] = field(default_factory=list)
    rows: int = 0


class HistoryPartitions:
    """The history tables' partitions: made when needed, dropped when expired."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        ahead: int = AHEAD,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._sessions = sessions
        self.ahead = ahead
        self._clock = clock
        self._known: dict[str, set[date]] = {table: set() for table in HISTORY_TABLES}
        self.after_prune: dict[str, AfterPrune] = {}
        """By table: what `maintain` does once it pruned it (the days of hourly totals)."""

    def accepts(self, ts: datetime) -> bool:
        """Whether a row of this time may be written (not too far in the future)."""
        return ts <= self._clock() + LATEST

    async def write(
        self,
        model: Any,
        rows: Sequence[Mapping[str, Any]],
        on_conflict: Callable[[Insert], Insert] | None = None,
        then: Then | None = None,
    ) -> int:
        """Insert rows into a history table (`model`, a table class), making the partitions
        their `ts` fall in; rows too far in the future are dropped. A row already there is
        left as it is, unless `on_conflict` says what to do; `then` works on the rows
        written in the same transaction. How many were written."""
        table: str = model.__tablename__
        accepted = [row for row in rows if self.accepts(row["ts"])]
        if len(accepted) < len(rows):
            log.warning(
                "history from the future dropped", table=table, rows=len(rows) - len(accepted)
            )
        if not accepted:
            return 0
        await self.ensure(table, (row["ts"] for row in accepted))
        try:
            await self._insert(model, accepted, on_conflict, then)
        except DBAPIError as error:
            if "no partition" not in str(error):
                raise
            # A partition dropped by something else than this process: make it again.
            self.forget(table)
            await self.ensure(table, (row["ts"] for row in accepted))
            await self._insert(model, accepted, on_conflict, then)
        return len(accepted)

    async def _insert(
        self,
        model: Any,
        rows: Sequence[Mapping[str, Any]],
        on_conflict: Callable[[Insert], Insert] | None,
        then: Then | None = None,
    ) -> None:
        statement = insert(model)
        statement = (
            on_conflict(statement)
            if on_conflict is not None
            else statement.on_conflict_do_nothing()
        )
        async with self._sessions.begin() as session:
            await session.execute(statement, list(rows))
            if then is not None:
                await then(session, rows)

    def forget(self, table: str) -> None:
        """Check again which partitions exist, next time."""
        self._known[table].clear()

    async def ensure(self, table: str, times: Iterable[datetime]) -> None:
        """Make the partitions the rows of these times fall in, those not known to exist."""
        days = {period_of(table, t.astimezone(UTC).date()) for t in times} - self._known[table]
        if not days:
            return
        async with self._sessions.begin() as session:
            connection = await session.connection()
            existing = await partitions_of(connection, table)
            missing = days - set(existing)
            if missing:
                await create_partitions(connection, table, missing)
                log.info("history partitions made", table=table, days=sorted(map(str, missing)))
        self._known[table] |= days

    async def prune(
        self, table: str, before: datetime, kinds: Mapping[str, datetime] | None = None
    ) -> Pruned:
        """Remove what is older than `before`, and the rows of `kinds` older than theirs."""
        if table not in HISTORY_TABLES:
            raise ValueError(f"not a history table: {table!r}")
        pruned = Pruned()
        cutoff = before.astimezone(UTC).date()
        async with self._sessions.begin() as session:
            connection = await session.connection()
            for day, name in sorted((await partitions_of(connection, table)).items()):
                if next_period(table, day) <= cutoff:
                    await connection.execute(text(f'DROP TABLE "{name}"'))
                    self._known[table].discard(day)
                    pruned.partitions.append(name)
            result = await connection.execute(
                text(f'DELETE FROM "{table}" WHERE ts < :before'),  # noqa: S608 (a history table)
                {"before": before},
            )
            pruned.rows += cast(CursorResult[Any], result).rowcount
            for kind, older in (kinds or {}).items():
                if older <= before:
                    continue
                result = await connection.execute(
                    text(f'DELETE FROM "{table}" WHERE kind = :kind AND ts < :before'),  # noqa: S608
                    {"kind": kind, "before": older},
                )
                pruned.rows += cast(CursorResult[Any], result).rowcount
        return pruned

    async def maintain(self, retention: HistoryRetention) -> dict[str, Pruned]:
        """Make the coming days' partitions, and apply the retention to every table."""
        now = self._clock()
        report = {}
        for table, name in HISTORY_TABLES.items():
            await self.ensure(table, [now + timedelta(days=n) for n in range(self.ahead + 1)])
            before, kinds = retention.cutoffs(name, now)
            report[table] = await self.prune(table, before, kinds)
            if (follow := self.after_prune.get(table)) is not None:
                await follow(before, kinds)
        return report

    async def run(self, retention: HistoryRetention, every: float = 3600.0) -> None:
        """Maintain the tables now and then, until cancelled."""
        while True:
            try:
                report = await finish(self.maintain(retention))
            except Exception:
                log.exception("history maintenance failed, will retry")
            else:
                dropped = {t: p.partitions for t, p in report.items() if p.partitions}
                deleted = {t: p.rows for t, p in report.items() if p.rows}
                if dropped or deleted:
                    log.info("history pruned", partitions=dropped, rows=deleted)
            await asyncio.sleep(every)
