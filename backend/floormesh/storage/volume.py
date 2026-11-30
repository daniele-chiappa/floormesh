"""How much room history takes (ADR-0023), measured on PostgreSQL.

`floormesh history measure` writes the history of a simulated site into a
database of its own, made for the measure and dropped after it, second by
second as the recorders flush. It reports the rows and bytes a day of each
table would take, and how long each second's writes took.

The site: `entities` things. A fifth are vehicles that move all the time,
report a battery and their WiFi signal (numbers) and roam from one access
point to another every half minute. Three fifths are people, half of them
walking at any time, entering or leaving a zone every minute. The rest are
fixed sensors with a reading. The recording follows ADR-0023: positions at
most once a second while moving (every 5 minutes otherwise), numbers at most
every 10 s, other changes at once, a full state every 5 minutes. Each sensor
also has a counter totalled by the hour (ADR-0048): a day of hourly totals is
written as it is, one row a counter and an hour.
"""

import math
import secrets
import statistics
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import make_url, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.entity import Position
from floormesh.core.history import HistorySample
from floormesh.storage.database import create_engine, session_factory
from floormesh.storage.history import PostgresHistorySink
from floormesh.storage.migrate import upgrade
from floormesh.storage.partitions import HISTORY_TABLES, HistoryPartitions
from floormesh.storage.tables import EntityHistoryRow, EventHistoryRow
from floormesh.storage.totals import PostgresTotals
from floormesh.widgets.totals import TotalRow

DAY = 86_400
START = datetime(2026, 1, 5, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class Scenario:
    entities: int = 500
    seconds: int = 600
    """Simulated time; what a day takes is extrapolated from it."""

    vehicles: float = 0.2
    people: float = 0.6
    numbers_every: int = 10
    """Numeric attributes are recorded at most this often (seconds)."""

    keyframe_every: int = 300
    roam_every: int = 30
    zone_every: int = 60
    still_every: int = 300
    """A position that does not change is still recorded this often."""


@dataclass(slots=True)
class Second:
    positions: list[HistorySample] = field(default_factory=list)
    states: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class TableVolume:
    table: str
    rows: int
    bytes: int
    rows_per_day: float
    bytes_per_day: float
    kinds: dict[str, int] = field(default_factory=dict)
    """Rows by kind of entity."""

    @property
    def bytes_per_row(self) -> float:
        return self.bytes / self.rows if self.rows else 0.0

    def kept(self, days: float, kinds: Mapping[str, float]) -> float:
        """Bytes kept for `days`, rows of `kinds` for less (those days, by kind)."""
        if not self.rows:
            return 0.0
        shorter = {k: min(days, d) for k, d in kinds.items()}
        weighted = sum(n * shorter.get(k, days) for k, n in self.kinds.items())
        others = self.rows - sum(self.kinds.values())
        return self.bytes_per_day * (weighted + others * days) / self.rows


@dataclass(frozen=True, slots=True)
class Measure:
    scenario: Scenario
    tables: list[TableVolume]
    write_ms: list[float]
    """How long each simulated second's writes took."""

    def percentile(self, p: float) -> float:
        ordered = sorted(self.write_ms)
        return ordered[min(len(ordered) - 1, math.ceil(p * len(ordered)) - 1)]


def _kind(n: int, scenario: Scenario) -> str:
    share = n / scenario.entities
    if share < scenario.vehicles:
        return "agv"
    return "person" if share < scenario.vehicles + scenario.people else "sensor"


def _candidates(n: int, t: int) -> list[dict[str, Any]]:
    return [
        {"ap": f"AP-{(n + t // 30 + k) % 12 + 1:02}", "rssi": -55 - 5 * k - t % 7}
        for k in (0, 1, 2)
    ]


def _state(n: int, kind: str, t: int) -> dict[str, Any]:
    attributes: dict[str, Any]
    if kind == "agv":
        attributes = {
            "battery": 100 - (t // 60 + n) % 80,
            "load": "full" if (t // 120 + n) % 2 else "empty",
            "ap": _candidates(n, t)[0]["ap"],
            "ap_rssi": -55 - t % 7,
            "ap_candidates": _candidates(n, t),
        }
    elif kind == "person":
        attributes = {"role": "operator", "badge": f"B-{n:05}"}
    else:
        attributes = {"temperature": 21.5 + (t % 50) / 10, "unit": "°C"}
    return {
        "source": "sim",
        "status": "moving" if kind != "sensor" else "online",
        "tags": ["line-3"] if n % 3 == 0 else [],
        "parent": None,
        "attributes": attributes,
    }


def simulate(scenario: Scenario, start: datetime = START) -> Iterator[Second]:
    """The history each second of the scenario gives, as the recorders would write it."""
    for t in range(scenario.seconds):
        now = start + timedelta(seconds=t)
        second = Second()
        for n in range(scenario.entities):
            kind = _kind(n, scenario)
            entity_id = f"{kind}-{n:04}"
            moving = kind == "agv" or (kind == "person" and n % 2 == 0)
            phase = n % scenario.still_every
            if moving or t % scenario.still_every == phase:
                position = Position(
                    x=(n % 50) + math.cos(t / 20 + n),
                    y=(n // 50) + math.sin(t / 20 + n),
                    floor="A1",
                    theta=(t / 20 + n) % math.tau,
                    ts_source=now,
                    ts_received=now,
                )
                second.positions.append(
                    HistorySample(entity_id=entity_id, kind=kind, position=position)
                )
            state = _state(n, kind, t)
            if t % scenario.keyframe_every == n % scenario.keyframe_every:
                second.states.append(
                    {"entity_id": entity_id, "ts": now, "kind": kind, "op": "full", "data": state}
                )
            elif kind == "agv" and t % scenario.roam_every == n % scenario.roam_every:
                change = {k: state["attributes"][k] for k in ("ap", "ap_rssi", "ap_candidates")}
                second.states.append(
                    {
                        "entity_id": entity_id,
                        "ts": now,
                        "kind": kind,
                        "op": "change",
                        "data": {"attributes": change},
                    }
                )
            elif kind != "person" and t % scenario.numbers_every == n % scenario.numbers_every:
                numbers = {
                    k: v
                    for k, v in state["attributes"].items()
                    if isinstance(v, int | float) or k == "ap_candidates"
                }
                second.states.append(
                    {
                        "entity_id": entity_id,
                        "ts": now,
                        "kind": kind,
                        "op": "change",
                        "data": {"attributes": numbers},
                    }
                )
            if moving and t % scenario.zone_every == n % scenario.zone_every:
                entered = (t // scenario.zone_every + n) % 2 == 0
                kind_of_event = "zone.entered" if entered else "zone.exited"
                zone = {"id": f"zone-{n % 12}", "type": "picking", "name": f"Picking {n % 12}"}
                second.events.append(
                    {
                        "ts": now,
                        "type": kind_of_event,
                        "entity_id": entity_id,
                        "kind": kind,
                        "subject": zone["id"],
                        "data": {
                            "type": kind_of_event,
                            "ts": now.isoformat(),
                            "entity_id": entity_id,
                            "zone": zone,
                        },
                    }
                )
        yield second


async def _write(
    sessions: async_sessionmaker[AsyncSession],
    partitions: HistoryPartitions,
    positions: PostgresHistorySink,
    second: Second,
) -> None:
    await positions.write(second.positions)
    for table, rows in (
        (EntityHistoryRow, second.states),
        (EventHistoryRow, second.events),
    ):
        if not rows:
            continue
        await partitions.ensure(table.__tablename__, (row["ts"] for row in rows))
        async with sessions.begin() as session:
            await session.execute(insert(table), rows)


async def _totals(totals: PostgresTotals, scenario: Scenario) -> None:
    """A day of hourly totals of the sensors' counters, written as the engine does: an
    increment a minute, added to the hour's row."""
    counters = [n for n in range(scenario.entities) if _kind(n, scenario) == "sensor"]
    for hour in range(24):
        ts = START + timedelta(hours=hour)
        for minute in range(0, 60, 15):  # a few of the hour's increments, not all 60
            last = ts + timedelta(minutes=minute)
            await totals.add(
                [
                    TotalRow(f"sensor-{n:04}", "energy", ts, "sensor", 0.25, 90, 900.0, last, 1.0)
                    for n in counters
                ]
            )


async def _sizes(
    sessions: async_sessionmaker[AsyncSession],
) -> dict[str, tuple[int, int, dict[str, int]]]:
    sizes = {}
    async with sessions() as session:
        for table in HISTORY_TABLES:
            query = text(f'SELECT count(*) FROM "{table}"')  # noqa: S608 (a history table)
            rows: int = (await session.execute(query)).scalar_one()
            size: int = (
                await session.execute(
                    text(
                        "SELECT coalesce(sum(pg_total_relation_size(inhrelid)), 0)"
                        " FROM pg_inherits WHERE inhparent = CAST(:table AS regclass)"
                    ),
                    {"table": table},
                )
            ).scalar_one()
            by_kind = await session.execute(
                text(f'SELECT kind, count(*) FROM "{table}" GROUP BY kind')  # noqa: S608
            )
            sizes[table] = (int(rows), int(size), {str(k): int(n) for k, n in by_kind.all()})
    return sizes


async def measure(admin_url: str, scenario: Scenario) -> Measure:
    """Write the scenario's history into a scratch database made on `admin_url`'s server."""
    name = f"floormesh_measure_{secrets.token_hex(4)}"
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    async with admin.connect() as connection:
        await connection.execute(text(f'CREATE DATABASE "{name}"'))
    engine = create_engine(
        make_url(admin_url).set(database=name).render_as_string(hide_password=False)
    )
    try:
        await upgrade(engine)
        sessions = session_factory(engine)
        partitions = HistoryPartitions(sessions)
        positions = PostgresHistorySink(sessions, partitions)
        timings = []
        for second in simulate(scenario):
            began = time.perf_counter()
            await _write(sessions, partitions, positions, second)
            timings.append((time.perf_counter() - began) * 1000)
        await _totals(PostgresTotals(sessions, partitions), scenario)
        async with engine.connect() as connection:
            await connection.execution_options(isolation_level="AUTOCOMMIT")
            await connection.execute(text("VACUUM ANALYZE"))
        sizes = await _sizes(sessions)
    finally:
        await engine.dispose()
        async with admin.connect() as connection:
            await connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        await admin.dispose()

    def scale(table: str) -> float:
        """Hourly totals were written for a whole day; the rest is extrapolated to one."""
        return 1.0 if table == "hourly_totals" else DAY / scenario.seconds

    tables = [
        TableVolume(table, rows, size, rows * scale(table), size * scale(table), kinds)
        for table, (rows, size, kinds) in sizes.items()
    ]
    return Measure(scenario, tables, timings)


def report(result: Measure, retention_days: Mapping[str, float], kinds: Mapping[str, float]) -> str:
    """A table of the measure; `kinds`: days some kinds are kept, less than their tables."""
    s = result.scenario
    lines = [
        f"{s.entities} entities, {s.seconds} s simulated, extrapolated to a day:",
        "",
        f"{'table':<18} {'rows/day':>12} {'bytes/row':>10} {'MB/day':>9}"
        f" {'kept':>6} {'GB kept':>9}",
    ]
    for t in result.tables:
        days = retention_days.get(t.table, 0)
        lines.append(
            f"{t.table:<18} {t.rows_per_day:>12,.0f} {t.bytes_per_row:>10.0f}"
            f" {t.bytes_per_day / 1e6:>9.0f} {days:>5.0f}d {t.kept(days, kinds) / 1e9:>9.1f}"
        )
    lines += [
        "",
        "GB kept: with "
        + (", ".join(f"{k} kept {d:.0f}d" for k, d in kinds.items()) or "no kind kept less"),
        f"writes of one second: median {statistics.median(result.write_ms):.1f} ms,"
        f" p95 {result.percentile(0.95):.1f} ms, max {max(result.write_ms):.1f} ms",
    ]
    return "\n".join(lines)
