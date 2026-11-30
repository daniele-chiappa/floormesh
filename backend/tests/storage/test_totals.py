"""Hourly totals in PostgreSQL (ADR-0048): increments added up, monthly partitions."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.history import HistoryRetention
from floormesh.storage.partitions import HistoryPartitions, partition_name, partitions_of
from floormesh.storage.tables import DailyTotalRow, HourlyTotalRow
from floormesh.storage.totals import PostgresTotals
from floormesh.widgets.totals import HOUR, InMemoryTotals, LastReading, Span, TotalRow
from tests.support import FakeClock

# Far from the other tests' days (their retention would drop these months).
NOW = datetime(2032, 5, 20, 12, 30, tzinfo=UTC)
H = datetime(2032, 5, 20, 9, 0, tzinfo=UTC)


async def months(sessions: async_sessionmaker[AsyncSession]) -> list[date]:
    async with sessions() as session:
        return sorted(await partitions_of(await session.connection(), "hourly_totals"))


async def test_increments_add_up_and_keep_the_later_reading(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    totals = PostgresTotals(sessions, HistoryPartitions(sessions, clock=FakeClock(NOW)))
    await totals.add(
        [
            TotalRow(
                "t-meter", "energy", H, "meter", 1.5, 2, 3000.0, H + timedelta(minutes=50), 7.0
            ),
            TotalRow("t-meter", "energy", H + HOUR, "meter", 0.5, 1, 600.0),
            TotalRow("t-bench", "pieces", H, "workbench", 12.0, 4, 3600.0),
        ]
    )
    await totals.add(
        [
            # Later: a reading at 09:55 (on the same hour), and one in March (another month).
            TotalRow(
                "t-meter", "energy", H, "meter", 0.5, 1, 900.0, H + timedelta(minutes=55), 8.0
            ),
            TotalRow("t-meter", "energy", H - timedelta(days=60), "meter", 3.0, 1, 0.0),
        ]
    )
    # An increment with an earlier reading keeps the row's.
    await totals.add(
        [TotalRow("t-meter", "energy", H, "meter", 0.0, 0, 0.0, H + timedelta(minutes=5), 1.0)]
    )

    rows = await totals.between(H, H + 2 * HOUR, entity_ids=["t-meter"])
    assert rows == [
        TotalRow("t-meter", "energy", H, "meter", 2.0, 3, 3600.0, H + timedelta(minutes=55), 8.0),
        TotalRow("t-meter", "energy", H + HOUR, "meter", 0.5, 1, 600.0),
    ]
    assert [r.total for r in await totals.between(H, H + HOUR, totals=["pieces"])] == ["pieces"]
    assert {date(2032, 3, 1), date(2032, 5, 1)} <= set(await months(sessions))

    firsts = await totals.firsts()
    assert firsts[("t-meter", "energy")] == H - timedelta(days=60)
    assert firsts[("t-bench", "pieces")] == H
    # The first hour of some counters' total, for a baseline from their first day.
    assert await totals.first(["t-meter", "t-bench"], "energy") == H - timedelta(days=60)
    assert await totals.first(["t-bench"], "pieces") == H
    assert await totals.first(["t-bench"], "energy") is None
    assert await totals.first([], "energy") is None
    assert await totals.last_readings(H - timedelta(days=1)) == [
        LastReading("t-meter", "energy", "meter", H + timedelta(minutes=55), 8.0)
    ]


async def test_months_are_kept_for_years(sessions: async_sessionmaker[AsyncSession]) -> None:
    partitions = HistoryPartitions(sessions, clock=FakeClock(NOW))
    totals = PostgresTotals(sessions, partitions)
    old, kept = datetime(2029, 4, 30, 23, 0, tzinfo=UTC), datetime(2029, 6, 1, 0, 0, tzinfo=UTC)
    await totals.add(
        [
            TotalRow("t-old", "energy", old, "meter", 1.0, 1, 3600.0),
            TotalRow("t-old", "energy", kept, "meter", 1.0, 1, 3600.0),
        ]
    )

    # Only the totals' retention bites: the other tables are other tests' too.
    forever = timedelta(days=36500)
    retention = HistoryRetention(
        positions=forever, states=forever, events=forever, totals=timedelta(days=3 * 365), kinds={}
    )
    report = await partitions.maintain(retention)

    # Three years before 2032-05-20 is 2029-05-21: April 2029 goes whole, May's rows before
    # the cutoff go, June stays; and the current month's partition is made.
    assert partition_name("hourly_totals", old.date()) in report["hourly_totals"].partitions
    assert date(2029, 6, 1) in await months(sessions)
    assert [r.ts for r in await totals.between(old, kept + HOUR, entity_ids=["t-old"])] == [kept]
    assert date(2032, 5, 1) in await months(sessions)


async def test_days_added_up_in_the_site_time(sessions: async_sessionmaker[AsyncSession]) -> None:
    totals = PostgresTotals(sessions, HistoryPartitions(sessions, clock=FakeClock(NOW)))
    # 21:00 and 22:00 UTC on 18 May are the 18th and the 19th in Rome (UTC+2).
    hours = [datetime(2032, 5, 18, h, tzinfo=UTC) for h in (20, 21, 22, 23)]
    await totals.add([TotalRow("t-day", "energy", h, "meter", 1.0, 360, 3600.0) for h in hours])

    days = await totals.daily(hours[0], hours[-1] + HOUR, ["t-day"], "Europe/Rome")

    assert [(r.ts, r.growth, r.readings, r.covered) for r in days] == [
        (datetime(2032, 5, 17, 22, tzinfo=UTC), 2.0, 720, 7200.0),  # the 18th in Rome
        (datetime(2032, 5, 18, 22, tzinfo=UTC), 2.0, 720, 7200.0),  # the 19th
    ]
    memory = InMemoryTotals()
    await memory.add([TotalRow("t-day", "energy", h, "meter", 1.0, 360, 3600.0) for h in hours])
    assert await memory.daily(hours[0], hours[-1] + HOUR, ["t-day"], "Europe/Rome") == days


async def test_the_days_the_hour_changes_have_23_and_25_hours(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    """A kWh every hour around two changes of the hour in Rome (26 October 2031, 28 March
    2032): the days in the site's time hold 24, 25, 24 and 24, 23, 24 of them."""
    totals = PostgresTotals(sessions, HistoryPartitions(sessions, clock=FakeClock(NOW)))
    memory = InMemoryTotals()
    rome = ZoneInfo("Europe/Rome")
    added: list[tuple[datetime, datetime, list[TotalRow], list[TotalRow]]] = []
    for day, hours in ((date(2031, 10, 25), [24, 25, 24]), (date(2032, 3, 27), [24, 23, 24])):
        midnight = datetime(day.year, day.month, day.day, tzinfo=rome)
        start, end = midnight.astimezone(UTC), (midnight + timedelta(days=3)).astimezone(UTC)
        rows = [
            TotalRow("t-dst", "energy", start + n * HOUR, "meter", 1.0, 360, 3600.0)
            for n in range(int((end - start) / HOUR))
        ]
        await totals.add(rows)
        await memory.add(rows)

        days = await totals.daily(start, end, ["t-dst"], "Europe/Rome")

        assert [r.ts.astimezone(rome).date() for r in days] == [
            day + timedelta(d) for d in (0, 1, 2)
        ]
        assert [(r.growth, r.covered) for r in days] == [(h * 1.0, h * 3600.0) for h in hours]
        assert await memory.daily(start, end, ["t-dst"], "Europe/Rome") == days
        added.append((start, end, rows, days))

    kept = zoned(sessions)
    await kept.keep_days()  # the days made from those hours, then written through
    for start, end, rows, days in added:
        await kept.add([replace(r, growth=0.0, readings=0, covered=0.0) for r in rows])
        assert await kept.daily(start, end, ["t-dst"], "Europe/Rome") == days


# --- days kept (ADR-0056) ------------------------------------------------------------------

ROME = ZoneInfo("Europe/Rome")


def zoned(sessions: async_sessionmaker[AsyncSession], zone: str = "Europe/Rome") -> PostgresTotals:
    return PostgresTotals(sessions, HistoryPartitions(sessions, clock=FakeClock(NOW)), lambda: zone)


async def kept(
    sessions: async_sessionmaker[AsyncSession], entity_id: str, zone: str = "Europe/Rome"
) -> list[tuple[date, str, float, float]]:
    """An entity's days kept in `zone`: (day, kind, growth, covered)."""
    row = DailyTotalRow
    query = (
        select(row.day, row.kind, row.growth, row.covered)
        .where(row.zone == zone, row.entity_id == entity_id)
        .order_by(row.day, row.kind)
    )
    async with sessions() as session:
        return [(d, k, g, c) for d, k, g, c in (await session.execute(query)).all()]


async def test_days_are_kept_as_hours_are_written(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    """Each batch makes its days again from their hours: right whatever the increments did
    to an hour (its covered time stops at 3600 s, its kind changed)."""
    totals = zoned(sessions)
    await totals.keep_days()
    start = datetime(2032, 4, 10, tzinfo=ROME).astimezone(UTC)
    rows = [
        TotalRow("t-kept", "energy", start + n * HOUR, "meter", 1.0, 60, 3000.0) for n in range(72)
    ]
    more = [
        TotalRow("t-kept", "energy", start + 30 * HOUR, "meter", 0.5, 10, 1200.0),
        TotalRow("t-kept", "energy", start + 50 * HOUR, "sensor", 2.0, 10, 0.0),
    ]
    for batch in (rows[:40], rows[40:], more):
        await totals.add(batch)

    assert await kept(sessions, "t-kept") == [
        (date(2032, 4, 10), "meter", 24.0, 72000.0),
        (date(2032, 4, 11), "meter", 24.5, 72600.0),
        (date(2032, 4, 12), "meter", 23.0, 69000.0),
        (date(2032, 4, 12), "sensor", 3.0, 3000.0),
    ]


async def test_whole_days_are_read_from_those_kept_and_the_edges_from_the_hours(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    totals = zoned(sessions)
    await totals.keep_days()
    start = datetime(2032, 4, 14, tzinfo=ROME).astimezone(UTC)
    await totals.add(
        [TotalRow("t-read", "energy", start + n * HOUR, "meter", 1.0, 1, 3600.0) for n in range(72)]
    )
    async with sessions.begin() as session:  # what is kept is what is read
        await session.execute(
            update(DailyTotalRow)
            .where(DailyTotalRow.entity_id == "t-read", DailyTotalRow.day == date(2032, 4, 15))
            .values(growth=100.0)
        )

    days = await totals.daily(start + 12 * HOUR, start + 60 * HOUR, ["t-read"], "Europe/Rome")

    assert [(r.ts, r.growth, r.covered) for r in days] == [
        (start, 12.0, 12 * 3600.0),  # from noon on the 14th, from the hours
        (start + 24 * HOUR, 100.0, 24 * 3600.0),  # the 15th, kept
        (start + 48 * HOUR, 12.0, 12 * 3600.0),  # until noon on the 16th
    ]
    # Another zone's days are not kept: the hours are added up.
    utc = await totals.daily(start, start + 72 * HOUR, ["t-read"], "UTC")
    assert sum(r.growth for r in utc) == 72.0


async def test_weeks_and_months_add_up_the_days_kept(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    totals = zoned(sessions)
    await totals.keep_days()
    memory = InMemoryTotals()
    start = datetime(2032, 4, 26, tzinfo=ROME).astimezone(UTC)  # a Monday
    rows = [
        TotalRow("t-span", "energy", start + n * HOUR, "meter", 1.0, 1, 3600.0)
        for n in range(8 * 24)
    ]
    await totals.add(rows)
    await memory.add(rows)
    end = start + 8 * 24 * HOUR

    cases: list[tuple[Span, list[tuple[date, float]]]] = [
        ("week", [(date(2032, 4, 26), 168.0), (date(2032, 5, 3), 24.0)]),
        ("month", [(date(2032, 4, 26), 120.0), (date(2032, 5, 1), 72.0)]),
    ]
    for by, spans in cases:
        found = await totals.daily(start, end, ["t-span"], "Europe/Rome", by)
        assert [(r.ts.astimezone(ROME).date(), r.growth) for r in found] == spans
        assert found == await memory.daily(start, end, ["t-span"], "Europe/Rome", by)


async def test_days_are_made_from_the_hours_on_a_first_start_and_when_the_zone_changes(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    await zoned(sessions, "UTC").keep_days()  # the site's days so far in UTC
    hours = [datetime(2032, 2, 28, 20, tzinfo=UTC) + n * HOUR for n in range(30)]
    await zoned(sessions, "UTC").add(
        [TotalRow("t-made", "pieces", h, "workbench", 2.0, 1, 3600.0) for h in hours]
    )
    totals = zoned(sessions)

    assert await totals.keep_days()
    assert not await totals.keep_days()  # made already
    # From 21:00 on 28 February in Rome, across the end of a month (and of a leap February).
    assert [(d, g) for d, _, g, _ in await kept(sessions, "t-made")] == [
        (date(2032, 2, 28), 6.0),
        (date(2032, 2, 29), 48.0),
        (date(2032, 3, 1), 6.0),
    ]
    memory = InMemoryTotals()
    await memory.add([TotalRow("t-made", "pieces", h, "workbench", 2.0, 1, 3600.0) for h in hours])
    whole = (datetime(2032, 2, 28, tzinfo=ROME), datetime(2032, 3, 2, tzinfo=ROME))
    assert await totals.daily(*whole, ["t-made"], "Europe/Rome") == await memory.daily(
        *whole, ["t-made"], "Europe/Rome"
    )

    assert await zoned(sessions, "UTC").keep_days()  # the site moved to UTC
    assert await kept(sessions, "t-made") == []
    assert [(d, g) for d, _, g, _ in await kept(sessions, "t-made", "UTC")] == [
        (date(2032, 2, 28), 8.0),
        (date(2032, 2, 29), 48.0),
        (date(2032, 3, 1), 4.0),
    ]


async def test_days_follow_the_hours_pruned(sessions: async_sessionmaker[AsyncSession]) -> None:
    """The days before the cutoff go; the day on it is made again from the hours left of it,
    for the kinds kept less long too."""
    totals = zoned(sessions)
    await totals.keep_days()
    start = datetime(2032, 4, 20, tzinfo=ROME).astimezone(UTC)
    for entity_id, kind in (("t-pruned", "meter"), ("t-pruned-person", "person")):
        await totals.add(
            [
                TotalRow(entity_id, "steps", start + n * HOUR, kind, 1.0, 1, 3600.0)
                for n in range(48)
            ]
        )
    before, people = start + 30 * HOUR, start + 40 * HOUR  # 06:00 and 16:00 on the 21st
    async with sessions.begin() as session:  # as the pruning of the hours leaves them
        for entity_id, cutoff in (("t-pruned", before), ("t-pruned-person", people)):
            row = HourlyTotalRow
            await session.execute(delete(row).where(row.entity_id == entity_id, row.ts < cutoff))

    assert await totals.prune_days(before, {"person": people}) >= 2

    assert [(d, g) for d, _, g, _ in await kept(sessions, "t-pruned")] == [
        (date(2032, 4, 21), 18.0)
    ]
    assert [(d, g) for d, _, g, _ in await kept(sessions, "t-pruned-person")] == [
        (date(2032, 4, 21), 8.0)
    ]
