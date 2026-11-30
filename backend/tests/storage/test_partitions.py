"""History in daily partitions (ADR-0023): made when needed, dropped when expired."""

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.history import HistoryRetention, HistorySample
from floormesh.settings import Settings
from floormesh.storage.database import create_engine, session_factory
from floormesh.storage.history import PostgresHistorySink
from floormesh.storage.migrate import upgrade
from floormesh.storage.partitions import (
    HistoryPartitions,
    include_name,
    partition_day,
    partition_name,
    partitions_of,
)
from tests.conftest import create_database, drop_database, throwaway_name
from tests.support import FakeClock, pos

# Far from the other tests' days: these ones drop partitions.
NOW = datetime(2031, 3, 10, 12, 0, tzinfo=UTC)


def sample(entity_id: str, when: datetime, kind: str = "agv") -> HistorySample:
    position = pos(1, 2).model_copy(update={"ts_source": when, "ts_received": when})
    return HistorySample(entity_id=entity_id, kind=kind, position=position)


async def days(sessions: async_sessionmaker[AsyncSession], table: str) -> list[date]:
    async with sessions() as session:
        return sorted(await partitions_of(await session.connection(), table))


async def count(sessions: async_sessionmaker[AsyncSession], sql: str) -> int:
    async with sessions() as session:
        return int((await session.execute(text(sql))).scalar_one())


def test_partitions_are_named_by_day() -> None:
    assert partition_name("entity_history", date(2031, 3, 9)) == "entity_history_p20310309"
    assert partition_day("entity_history_p20310309") == ("entity_history", date(2031, 3, 9))
    assert partition_day("users_p20310309") is None  # not a history table
    assert partition_day("entity_history") is None
    # Hourly totals, kept for years, have a partition a month (ADR-0048).
    assert partition_name("hourly_totals", date(2031, 3, 9)) == "hourly_totals_p203103"
    assert partition_day("hourly_totals_p203103") == ("hourly_totals", date(2031, 3, 1))
    assert partition_day("hourly_totals_p20310309") is None
    assert partition_day("entity_history_p203103") is None
    # Alembic compares the tables of the migrations, not the partitions made at run time.
    assert not include_name("position_history_p20310309", "table", {})
    assert include_name("position_history", "table", {})
    assert include_name("ix_position_history_ts_brin", "index", {})


async def test_positions_make_the_partitions_of_their_days(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    clock = FakeClock(NOW)
    sink = PostgresHistorySink(sessions, HistoryPartitions(sessions, clock=clock))
    late = NOW - timedelta(days=3)

    await sink.write(
        [
            sample("a", NOW),
            sample("a", late),  # late data, a day not made ahead
            sample("b", NOW + timedelta(days=30)),  # a clock far ahead: dropped
        ]
    )

    assert {late.date(), NOW.date()} <= set(await days(sessions, "position_history"))
    assert NOW.date() + timedelta(days=30) not in await days(sessions, "position_history")
    assert [s.entity_id for s in await sink.query_many(["a", "b"], late, NOW, limit=10)] == [
        "a",
        "a",
    ]


async def test_retention_drops_days_and_deletes_the_rest(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    partitions = HistoryPartitions(sessions, clock=FakeClock(NOW))
    sink = PostgresHistorySink(sessions, partitions)
    old = NOW - timedelta(days=40)
    await sink.write(
        [
            sample("agv-1", old),
            sample("agv-1", NOW - timedelta(hours=2)),
            sample("agv-1", NOW),
            sample("person-1", NOW - timedelta(hours=1), kind="person"),
            sample("person-1", NOW, kind="person"),
        ]
    )

    pruned = await partitions.prune(
        "position_history",
        NOW - timedelta(hours=3),
        {"person": NOW - timedelta(minutes=30), "agv": NOW - timedelta(days=100)},
    )

    # The day 40 days ago dropped whole (with other tests' earlier days); on the others, rows
    # deleted: a person's older than its kind's cutoff (a later one for agv changes nothing).
    assert partition_name("position_history", old.date()) in pruned.partitions
    assert partition_name("position_history", NOW.date()) not in pruned.partitions
    assert pruned.rows == 1
    remaining = await sink.query_many(["agv-1", "person-1"], old, NOW, limit=10)
    assert [(s.entity_id, s.position.ts_source) for s in remaining] == [
        ("agv-1", NOW - timedelta(hours=2)),
        ("agv-1", NOW),
        ("person-1", NOW),
    ]
    with pytest.raises(ValueError, match="not a history table"):
        await partitions.prune("users", NOW)


async def test_maintenance_makes_days_ahead_and_keeps_each_table_its_time(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    clock = FakeClock(NOW)
    partitions = HistoryPartitions(sessions, clock=clock)
    old, recent = NOW - timedelta(days=20), NOW - timedelta(days=5)
    async with sessions.begin() as session:
        for table in ("entity_history", "event_history"):
            await session.execute(
                text(
                    f"CREATE TABLE {partition_name(table, old.date())} PARTITION OF {table}"
                    f" FOR VALUES FROM ('{old.date()}') TO ('{old.date() + timedelta(days=1)}')"
                )
            )
    await partitions.ensure("entity_history", [recent])
    async with sessions.begin() as session:
        await session.execute(
            text(
                "INSERT INTO entity_history (entity_id, ts, kind, op) VALUES"
                " ('person-1', :recent, 'person', 'full'), ('agv-1', :recent, 'agv', 'full')"
            ),
            {"recent": recent},
        )

    retention = HistoryRetention(
        positions=timedelta(days=30),
        states=timedelta(days=10),
        events=timedelta(days=30),
        kinds={"person": timedelta(days=2)},
    )
    followed: list[tuple[datetime, dict[str, datetime]]] = []

    async def follow(before: datetime, kinds: Mapping[str, datetime]) -> None:
        followed.append((before, dict(kinds)))

    partitions.after_prune["hourly_totals"] = follow  # the days of the hourly totals
    report = await partitions.maintain(retention)

    before, kinds = retention.cutoffs("totals", NOW)
    assert followed == [(before, dict(kinds))]
    today = NOW.date()
    for table in ("position_history", "entity_history", "event_history"):
        made = await days(sessions, table)
        assert {today, today + timedelta(days=1), today + timedelta(days=2)} <= set(made)
    # States are kept 10 days, events 30: the old day goes from one, not from the other.
    assert partition_name("entity_history", old.date()) in report["entity_history"].partitions
    assert old.date() in await days(sessions, "event_history")
    # People are kept 2 days.
    assert report["entity_history"].rows == 1
    assert await count(sessions, "SELECT count(*) FROM entity_history") == 1


async def test_the_migration_keeps_the_positions_it_partitions(admin_database_url: str) -> None:
    name = throwaway_name()
    engine = create_engine(await create_database(admin_database_url, name))
    try:
        await upgrade(engine, "d8e2b4c61f03")  # before the partitions
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO position_history"
                    " (entity_id, ts, kind, floor, x, y, z, received_at) VALUES"
                    " ('agv-1', '2026-09-26 23:59:59+00', 'agv', 'A1', 1, 2, 0, now()),"
                    " ('agv-1', '2026-09-27 00:00:00+00', 'agv', 'A1', 3, 4, 0, now())"
                )
            )
        await upgrade(engine)
        sessions = session_factory(engine)
        assert await days(sessions, "position_history") == [date(2026, 9, 26), date(2026, 9, 27)]
        assert await count(sessions, "SELECT count(*) FROM position_history_p20260927") == 1
        assert await count(sessions, "SELECT count(*) FROM position_history") == 2
    finally:
        await engine.dispose()
        await drop_database(admin_database_url, name)


def test_retention_is_set_by_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLOORMESH_HISTORY_STATES_RETENTION", "30d")
    monkeypatch.setenv("FLOORMESH_HISTORY_KINDS_RETENTION", '{"person": "1d", "visitor": "12h"}')

    retention = Settings().history_retention()

    assert retention.states == timedelta(days=30)
    assert retention.positions == timedelta(days=30)  # the default
    assert retention.kinds == {"person": timedelta(days=1), "visitor": timedelta(hours=12)}
    before, kinds = retention.cutoffs("states", NOW)
    assert before == NOW - timedelta(days=30)
    assert kinds == {"person": NOW - timedelta(days=1), "visitor": NOW - timedelta(hours=12)}
    # A kind kept longer than its table changes nothing.
    longer = HistoryRetention(states=timedelta(days=1), kinds={"agv": timedelta(days=5)})
    assert longer.cutoffs("states", NOW)[1] == {}
