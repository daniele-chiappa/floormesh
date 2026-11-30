"""Hourly totals in PostgreSQL (ADR-0048): `hourly_totals`, a partition a month; and the
days they add up to in the site's time (ADR-0056): `daily_totals`, kept as hours are
written, for reports over weeks and months.

A batch of hours makes the days it touches again from their hours, in its transaction:
exact whatever the increments did to the hours (a capped `covered`, a kind that changed).
The days of a time zone are made from every hour kept on a server's first start with it
(`keep_days`), a month at a time; until then, and for the parts of days at a period's
edges, days are added up from the hours. A pruning of hours makes the days on its cutoff
again (`prune_days`). One lock orders whatever changes days.
"""

import time as clock
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final, cast
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import (
    CompoundSelect,
    CursorResult,
    Date,
    DateTime,
    Select,
    and_,
    case,
    delete,
    func,
    or_,
    select,
    text,
    union_all,
)
from sqlalchemy import cast as cast_
from sqlalchemy.dialects.postgresql import Insert, distinct_on
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.types import utc_now
from floormesh.storage.partitions import HistoryPartitions
from floormesh.storage.tables import DailyTotalRow, DailyTotalsZone, HourlyTotalRow
from floormesh.widgets.totals import HOUR, LastReading, Span, TotalRow, hour_of

log = structlog.get_logger(__name__)

_LOCK: Final = text("SELECT pg_advisory_xact_lock(hashtext('daily_totals'))")
"""Held by whatever changes days, to the end of its transaction."""

_FORGET: Final = text(
    # The days a batch touched: (entity, total, local day), as three arrays.
    "DELETE FROM daily_totals AS d USING unnest(CAST(:entities AS varchar[]),"
    " CAST(:totals AS varchar[]), CAST(:days AS date[])) AS k(entity_id, total, day)"
    " WHERE d.zone = :zone AND d.entity_id = k.entity_id AND d.total = k.total"
    " AND d.day = k.day"
)
_SUM: Final = text(
    "INSERT INTO daily_totals (zone, entity_id, total, day, kind, growth, readings, covered)"
    " SELECT CAST(:zone AS varchar), h.entity_id, h.total, k.day, h.kind, sum(h.growth),"
    " sum(h.readings), sum(h.covered)"
    " FROM unnest(CAST(:entities AS varchar[]), CAST(:totals AS varchar[]),"
    " CAST(:days AS date[])) AS k(entity_id, total, day)"
    " JOIN hourly_totals AS h ON h.entity_id = k.entity_id AND h.total = k.total"
    # The day's hours: those whose local date it is, looked for from a little before its
    # midnight to a little after the next (a midnight a change of the hour skips).
    " AND h.ts >= timezone(:zone, k.day::timestamp) - interval '3 hours'"
    " AND h.ts < timezone(:zone, (k.day + 1)::timestamp) + interval '3 hours'"
    " AND timezone(:zone, h.ts)::date = k.day"
    " GROUP BY h.entity_id, h.total, k.day, h.kind"
)
_MONTH: Final = text(
    "INSERT INTO daily_totals (zone, entity_id, total, day, kind, growth, readings, covered)"
    " SELECT CAST(:zone AS varchar), entity_id, total, timezone(:zone, ts)::date AS day, kind,"
    " sum(growth), sum(readings), sum(covered)"
    " FROM hourly_totals WHERE ts >= :start AND ts < :end"
    " GROUP BY entity_id, total, day, kind"
)


def _add(statement: Insert) -> Insert:
    """An increment added to the row already there; the later last reading kept."""
    row, new = HourlyTotalRow, statement.excluded
    later = and_(new.last_at.is_not(None), or_(row.last_at.is_(None), new.last_at > row.last_at))
    return statement.on_conflict_do_update(
        index_elements=[row.entity_id, row.total, row.ts],
        set_={
            "kind": new.kind,
            "growth": row.growth + new.growth,
            "readings": row.readings + new.readings,
            "covered": func.least(HOUR.total_seconds(), row.covered + new.covered),
            "last_at": case((later, new.last_at), else_=row.last_at),
            "last_value": case((later, new.last_value), else_=row.last_value),
        },
    )


type Days = Select[str, str, str, date, float, int, float]
"""(entity, total, kind, day, growth, readings, covered)"""


def _midnight(day: date, site: ZoneInfo) -> datetime:
    """The start of a day in the site's time, in UTC."""
    return datetime.combine(day, time(), tzinfo=site).astimezone(UTC)


async def _remake(session: AsyncSession, zone: str, keys: Iterable[tuple[str, str, date]]) -> None:
    """Make these days (entity, total, local day) again from their hours: each once."""
    entities, totals, days = [], [], []
    for entity_id, total, day in set(keys):
        entities.append(entity_id)
        totals.append(total)
        days.append(day)
    if not days:
        return
    values = {"zone": zone, "entities": entities, "totals": totals, "days": days}
    await session.execute(_FORGET, values)
    await session.execute(_SUM, values)


class PostgresTotals:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        partitions: HistoryPartitions,
        zone: Callable[[], str] = lambda: "UTC",
    ) -> None:
        self._sessions = sessions
        self._partitions = partitions
        self._zone = zone
        """The site's time zone, whose days are kept."""

    async def add(self, rows: Sequence[TotalRow]) -> None:
        if not rows:
            return
        zone = self._zone()
        site = ZoneInfo(zone)

        async def days(session: AsyncSession, written: Sequence[Mapping[str, Any]]) -> None:
            await session.execute(_LOCK)
            await _remake(
                session,
                zone,
                ((r["entity_id"], r["total"], r["ts"].astimezone(site).date()) for r in written),
            )

        await self._partitions.write(HourlyTotalRow, [asdict(row) for row in rows], _add, days)

    async def keep_days(self) -> bool:
        """Make the days of the site's time zone from every hour kept, unless they are
        made already; the days of another zone are forgotten. Whether it made them."""
        zone = self._zone()
        site = ZoneInfo(zone)
        async with self._sessions() as session:
            if await session.get(DailyTotalsZone, zone) is not None:
                return False
        began = clock.perf_counter()
        async with self._sessions.begin() as session:
            await session.execute(_LOCK)
            await session.execute(delete(DailyTotalsZone))
            await session.execute(delete(DailyTotalRow).where(DailyTotalRow.zone != zone))
            row = HourlyTotalRow
            first, last = (await session.execute(select(func.min(row.ts), func.max(row.ts)))).one()
        if first is not None and last is not None:
            month = first.astimezone(site).date().replace(day=1)
            while _midnight(month, site) <= last:
                following = (month + timedelta(days=32)).replace(day=1)
                async with self._sessions.begin() as session:
                    await session.execute(_LOCK)
                    await session.execute(
                        delete(DailyTotalRow).where(
                            DailyTotalRow.zone == zone,
                            DailyTotalRow.day >= month,
                            DailyTotalRow.day < following,
                        )
                    )
                    span = {
                        "zone": zone,
                        "start": _midnight(month, site),
                        "end": _midnight(following, site),
                    }
                    await session.execute(_MONTH, span)
                month = following
        async with self._sessions.begin() as session:
            await session.execute(_LOCK)
            session.add(DailyTotalsZone(zone=zone, made_at=utc_now()))
        log.info(
            "daily totals made",
            zone=zone,
            seconds=round(clock.perf_counter() - began, 1),
        )
        return True

    async def prune_days(self, before: datetime, kinds: Mapping[str, datetime]) -> int:
        """Forget the days of hours pruned before `before` (and of `kinds` before theirs),
        and make the day on each cutoff again from what is left of it. How many went."""
        zone = self._zone()
        site = ZoneInfo(zone)
        row = DailyTotalRow
        forgotten = 0
        cutoffs: list[tuple[str | None, datetime]] = [(None, before)]
        cutoffs += [(kind, older) for kind, older in kinds.items() if older > before]
        async with self._sessions.begin() as session:
            await session.execute(_LOCK)
            for kind, cutoff in cutoffs:
                day = cutoff.astimezone(site).date()
                wanted = [row.zone == zone] + ([row.kind == kind] if kind is not None else [])
                result = await session.execute(delete(row).where(*wanted, row.day < day))
                forgotten += cast(CursorResult[Any], result).rowcount
                edge = await session.execute(
                    select(row.entity_id, row.total, row.day).where(*wanted, row.day == day)
                )
                await _remake(session, zone, [(e, t, d) for e, t, d in edge.all()])
        return forgotten

    async def last_readings(self, since: datetime) -> list[LastReading]:
        row = HourlyTotalRow
        query = (
            select(row.entity_id, row.total, row.kind, row.last_at, row.last_value)
            .where(row.ts >= hour_of(since), row.last_at.is_not(None))
            .order_by(row.entity_id, row.total, row.ts.desc())
            .ext(distinct_on(row.entity_id, row.total))
        )
        async with self._sessions() as session:
            found = (await session.execute(query)).all()
        return [
            LastReading(entity_id, total, kind, at, value)
            for entity_id, total, kind, at, value in found
            if at is not None and value is not None
        ]

    async def daily(
        self,
        start: datetime,
        end: datetime,
        entity_ids: Collection[str],
        zone: str,
        by: Span = "day",
    ) -> list[TotalRow]:
        site = ZoneInfo(zone)
        local = start.astimezone(site).date()
        first = local if _midnight(local, site) == start else local + timedelta(days=1)
        last = end.astimezone(site).date()
        ids = list(entity_ids)
        hours = HourlyTotalRow
        day = cast_(func.timezone(zone, hours.ts), Date).label("day")  # in the site's time

        def added_up(*spans: tuple[datetime, datetime]) -> Days:
            """The hours of these spans, added up by day."""
            return (
                select(
                    hours.entity_id,
                    hours.total,
                    hours.kind,
                    day,
                    func.sum(hours.growth).label("growth"),
                    func.sum(hours.readings).label("readings"),
                    func.sum(hours.covered).label("covered"),
                )
                .where(
                    hours.entity_id.in_(ids),
                    or_(*(and_(hours.ts >= a, hours.ts < b) for a, b in spans)),
                )
                .group_by(hours.entity_id, hours.total, hours.kind, day)
            )

        async with self._sessions() as session:
            connection = await session.connection()
            made = select(DailyTotalsZone.zone).where(DailyTotalsZone.zone == zone)
            query: Days | CompoundSelect[str, str, str, date, float, int, float]
            if first >= last or (await connection.execute(made)).first() is None:
                query = added_up((start, end))
            else:  # whole days kept, the parts of days at the edges from their hours
                kept = DailyTotalRow
                whole: Days = select(
                    kept.entity_id,
                    kept.total,
                    kept.kind,
                    kept.day,
                    kept.growth,
                    kept.readings,
                    kept.covered,
                )
                if by != "day":  # the days of a period added up, `ts` the first of them
                    span = func.date_trunc(by, cast_(kept.day, DateTime))
                    whole = select(
                        kept.entity_id,
                        kept.total,
                        kept.kind,
                        func.min(kept.day).label("day"),
                        func.sum(kept.growth).label("growth"),
                        func.sum(kept.readings).label("readings"),
                        func.sum(kept.covered).label("covered"),
                    ).group_by(kept.entity_id, kept.total, kept.kind, span)
                query = union_all(
                    whole.where(
                        kept.zone == zone,
                        kept.entity_id.in_(ids),
                        kept.day >= first,
                        kept.day < last,
                    ),
                    added_up((start, _midnight(first, site)), (_midnight(last, site), end)),
                )
            found = query.subquery()
            ordered = select(found).order_by(found.c.entity_id, found.c.total, found.c.day)
            rows = (await connection.execute(ordered)).all()
        midnights: dict[date, datetime] = {}  # a few hundred days for many rows
        return [
            TotalRow(
                entity_id,
                total,
                midnights.get(on) or midnights.setdefault(on, _midnight(on, site)),
                kind,
                growth,
                readings,
                covered,
            )
            for entity_id, total, kind, on, growth, readings, covered in rows
        ]

    async def firsts(self) -> dict[tuple[str, str], datetime]:
        row = HourlyTotalRow
        query = select(row.entity_id, row.total, func.min(row.ts)).group_by(
            row.entity_id, row.total
        )
        async with self._sessions() as session:
            found = (await session.execute(query)).all()
        return {(entity_id, total): first for entity_id, total, first in found}

    async def first(self, entity_ids: Collection[str], total: str) -> datetime | None:
        if not entity_ids:
            return None
        row = HourlyTotalRow
        query = select(func.min(row.ts)).where(
            row.entity_id.in_(list(entity_ids)), row.total == total
        )
        async with self._sessions() as session:
            return (await session.execute(query)).scalar_one_or_none()

    async def between(
        self,
        start: datetime,
        end: datetime,
        entity_ids: Collection[str] | None = None,
        totals: Collection[str] | None = None,
    ) -> list[TotalRow]:
        row = HourlyTotalRow
        query = select(row).where(row.ts >= start, row.ts < end)
        if entity_ids is not None:
            query = query.where(row.entity_id.in_(list(entity_ids)))
        if totals is not None:
            query = query.where(row.total.in_(list(totals)))
        query = query.order_by(row.entity_id, row.total, row.ts)
        async with self._sessions() as session:
            found = (await session.scalars(query)).all()
        return [
            TotalRow(
                r.entity_id,
                r.total,
                r.ts,
                r.kind,
                r.growth,
                r.readings,
                r.covered,
                r.last_at,
                r.last_value,
            )
            for r in found
        ]
