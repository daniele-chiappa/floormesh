"""Hourly totals (ADR-0048): counters' growth by the hour, spread in proportion to time."""

import asyncio
import contextlib
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from floormesh.core.entity import Entity, EntityPatch
from floormesh.runtime import Runtime
from floormesh.settings import Settings
from floormesh.storage.assets import FilesystemAssetStorage
from floormesh.widgets.models import TotalSpec, WidgetSpec
from floormesh.widgets.totals import (
    HOUR,
    InMemoryTotals,
    TotalRow,
    TotalsEngine,
    hour_of,
    hours_between,
    merge,
)
from tests.support import pos

H9 = datetime(2026, 10, 7, 9, 0, tzinfo=UTC)
ENERGY = TotalSpec.model_validate({"id": "energy", "of": "attributes.energy", "unit": "kWh"})
PIECES = TotalSpec.model_validate({"id": "pieces", "of": "attributes.pieces"})


def entity(id: str = "meter-1", kind: str = "meter", **attributes: Any) -> Entity:
    return Entity.model_validate(
        {"id": id, "source": "test", "kind": kind, "attributes": attributes}
    )


def totals_of(entity: Entity) -> Sequence[TotalSpec]:
    return {"meter": (ENERGY,), "workbench": (PIECES,), "person": (PIECES,)}.get(entity.kind, ())


def engine(sink: InMemoryTotals | None = None, **options: Any) -> TotalsEngine:
    return TotalsEngine(totals_of, sink or InMemoryTotals(), **options)


def by_hour(rows: Sequence[TotalRow]) -> dict[datetime, TotalRow]:
    return {row.ts: row for row in rows}


def secs(seconds: float) -> datetime:
    return H9 + timedelta(seconds=seconds)


def test_hours_between_splits_a_span_at_the_hours() -> None:
    assert list(hours_between(secs(3590), secs(3610))) == [(H9, 10.0), (H9 + HOUR, 10.0)]
    assert [s for _, s in hours_between(secs(1800), secs(3 * 3600 + 900))] == [
        1800.0,
        3600.0,
        3600.0,
        900.0,
    ]
    assert hour_of(secs(3599.9)) == H9


def test_a_growth_is_spread_over_the_hours_in_proportion_to_time() -> None:
    totals = engine()
    totals.observe(entity(energy=100.0), secs(3590))  # 09:59:50
    totals.observe(entity(energy=102.0), secs(3610))  # 10:00:10

    rows = by_hour(totals.take())

    assert rows[H9].growth == pytest.approx(1.0)
    assert rows[H9 + HOUR].growth == pytest.approx(1.0)
    assert rows[H9].readings == 1
    assert rows[H9 + HOUR].readings == 1
    assert rows[H9].covered == 10
    assert rows[H9 + HOUR].covered == 10
    # The last reading goes on its hour's row, for a restart to carry on from.
    assert (rows[H9 + HOUR].last_at, rows[H9 + HOUR].last_value) == (secs(3610), 102.0)
    assert rows[H9].last_at is None


def test_an_hour_is_the_difference_of_the_readings_at_its_ends_with_a_reset() -> None:
    """Readings every 10 s for three hours at a steady 36 kW; the meter is replaced at
    10:30 and starts again from zero. Each hour holds 36 kWh to the rounding."""
    totals = engine()
    value = 1000.0
    for step in range(3 * 360 + 1):
        if step == 540:  # 10:30: a new meter
            value = 0.0
        totals.observe(entity(energy=round(value, 6)), secs(step * 10))
        value += 0.1  # 0.1 kWh every 10 s: 36 kWh an hour

    rows = by_hour(totals.take())

    for hour in (H9, H9 + HOUR, H9 + 2 * HOUR):
        # The reset reading itself grows from zero: 0 kWh, so 10:30's segment adds nothing.
        expected = 36.0 if hour != H9 + HOUR else 35.9
        assert rows[hour].growth == pytest.approx(expected, rel=1e-3)
        assert rows[hour].covered == pytest.approx(3600)


def test_a_hole_is_spread_but_not_covered() -> None:
    totals = engine()
    totals.observe(entity(energy=0.0), secs(0))
    totals.observe(entity(energy=1.0), secs(600))  # 10 minutes: measured
    totals.observe(entity(energy=4.0), secs(600 + 1800))  # a 30-minute hole

    row = by_hour(totals.take())[H9]

    assert row.growth == pytest.approx(4.0)  # the sum is right...
    assert row.covered == pytest.approx(600)  # ...but only 10 minutes were measured


def test_a_hole_longer_than_the_spread_starts_the_counter_again() -> None:
    totals = engine(max_spread=timedelta(hours=2))
    totals.observe(entity(energy=10.0), secs(0))
    totals.observe(entity(energy=50.0), secs(3 * 3600))

    rows = by_hour(totals.take())

    assert sum(row.growth for row in rows.values()) == 0
    assert rows[H9 + 3 * HOUR].readings == 1


def test_an_entity_reported_without_a_change_counts_as_read() -> None:
    seen: dict[str, datetime] = {}
    meter = entity(energy=5.0)
    totals = engine(seen=seen.get, current=lambda _: meter)
    totals.observe(meter, secs(0))
    for minute in range(1, 60):
        seen["meter-1"] = secs(minute * 60)  # the meter speaks, its reading the same
        totals.tick(secs(minute * 60))

    row = by_hour(totals.take())[H9]

    assert row.growth == 0
    assert row.covered == pytest.approx(59 * 60)
    assert row.readings == 60


def test_people_other_values_and_the_past_are_left_out() -> None:
    totals = engine()
    totals.observe(entity("p-1", "person", pieces=3), secs(0))
    totals.observe(entity("door-1", "door", energy=3), secs(0))  # no totals
    totals.observe(entity(energy="12"), secs(0))  # not a number
    totals.observe(entity(energy=True), secs(5))
    assert totals.counters == 0
    totals.observe(entity(energy=10), secs(20))
    totals.observe(entity(energy=11), secs(10))  # before the last reading: ignored
    totals.observe(entity(energy=11), secs(20))  # the same moment: ignored

    rows = totals.take()

    assert [(row.entity_id, row.growth, row.readings) for row in rows] == [("meter-1", 0.0, 1)]


async def test_the_first_hour_kept_of_some_counters() -> None:
    sink = InMemoryTotals()
    await sink.add(
        [
            TotalRow("M-1", "energy", H9 + HOUR, "meter", 1.0, 1, 60.0),
            TotalRow("M-2", "energy", H9, "meter", 1.0, 1, 60.0),
            TotalRow("wb-1", "pieces", H9 - HOUR, "workbench", 3.0, 1, 60.0),
        ]
    )
    assert await sink.first(["M-1", "M-2"], "energy") == H9
    assert await sink.first(["M-1"], "energy") == H9 + HOUR
    assert await sink.first(["M-1", "wb-1"], "pieces") == H9 - HOUR
    assert await sink.first(["M-3"], "energy") is None


async def test_a_restart_carries_on_from_the_last_reading() -> None:
    sink = InMemoryTotals()
    first = engine(sink)
    first.observe(entity(energy=100.0), secs(3000))
    first.observe(entity(energy=110.0), secs(3300))
    assert await first.flush() == 1

    second = engine(sink)  # the server was down from 09:55 to 10:05
    second.restore(await sink.last_readings(secs(0)))
    second.observe(entity(energy=130.0), secs(3900))
    await second.flush()

    rows = by_hour(await sink.between(H9, H9 + 2 * HOUR))
    assert rows[H9].growth == pytest.approx(10 + 10)  # half the 20 kWh over the gap
    assert rows[H9 + HOUR].growth == pytest.approx(10)
    assert rows[H9].readings == 2
    assert rows[H9 + HOUR].readings == 1
    assert rows[H9].covered == pytest.approx(300 + 300)  # 10 minutes apart: measured
    assert (rows[H9 + HOUR].last_at, rows[H9 + HOUR].last_value) == (secs(3900), 130.0)


async def test_a_reset_and_a_restart_in_one_hour() -> None:
    """36 kWh an hour read every 10 s; the meter replaced at 09:20 (from zero), the
    server stopped at 09:40 and started again at 09:42. The hour holds the growth its
    readings tell: before the new meter, and after it (the step across it is lost)."""
    sink = InMemoryTotals()
    totals = engine(sink)
    value, read = 5000.0, []
    for step in range(361):
        if step == 120:
            value = 0.0
        if step == 241:  # stopping, it writes what it gathered
            await totals.flush()
        if step == 252:  # starting, it carries on from what it wrote
            totals = engine(sink)
            totals.restore(await sink.last_readings(secs(0)))
        if not 240 < step < 252:
            totals.observe(entity(energy=round(value, 6)), secs(step * 10))
            read.append(value)
        value += 0.1
    await totals.flush()

    row = by_hour(await sink.between(H9, H9 + HOUR))[H9]
    told = (read[119] - read[0]) + (read[-1] - read[120])  # 11.9 + 24.0
    assert row.growth == pytest.approx(told, rel=1e-3)
    assert row.covered == pytest.approx(3600)  # two minutes apart: measured


async def test_what_could_not_be_written_waits() -> None:
    class Failing(InMemoryTotals):
        fail = True

        async def add(self, rows: Sequence[TotalRow]) -> None:
            if self.fail:
                self.fail = False
                raise ConnectionError("down")
            await super().add(rows)

    sink = Failing()
    totals = engine(sink)
    totals.observe(entity(energy=1.0), secs(0))
    totals.observe(entity(energy=2.0), secs(60))
    with pytest.raises(ConnectionError):
        await totals.flush()
    totals.observe(entity(energy=4.0), secs(120))
    assert await totals.flush() == 1

    [row] = await sink.between(H9, H9 + HOUR)
    assert (row.growth, row.readings, row.covered) == (3.0, 3, 120.0)
    assert (row.last_at, row.last_value) == (secs(120), 4.0)


def test_merging_adds_and_keeps_the_later_reading() -> None:
    row = TotalRow("m", "energy", H9, "meter", 2.0, 3, 3500.0, secs(100), 5.0)
    earlier = TotalRow("m", "energy", H9, "meter", 1.0, 1, 300.0, secs(50), 4.0)
    plain = TotalRow("m", "energy", H9, "meter", 1.0, 0, 0.0)

    assert merge(row, earlier) == TotalRow(
        "m", "energy", H9, "meter", 3.0, 4, 3600.0, secs(100), 5.0
    )
    assert merge(plain, earlier).last_value == 4.0


def test_widgets_declare_their_totals() -> None:
    base = {"id": "meter", "base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}}}
    spec = WidgetSpec.model_validate(
        {**base, "totals": [{"id": "energy", "of": "attributes.energy", "unit": " kWh "}]}
    )
    assert spec.totals[0].unit == "kWh"
    with pytest.raises(ValidationError, match="total ids must be unique"):
        WidgetSpec.model_validate({**base, "totals": [ENERGY.model_dump()] * 2})
    with pytest.raises(ValidationError):
        WidgetSpec.model_validate({**base, "totals": [{"id": "energy", "of": "position.x +"}]})


def test_a_counter_going_back_a_little_read_wrong() -> None:
    """A device restarted, its counter a little behind: no growth, and nothing twice."""
    totals = engine()
    for seconds, value in [(0, 1000.0), (60, 1010.0), (120, 1002.0), (180, 1008.0), (240, 1015.0)]:
        totals.observe(entity(energy=value), secs(seconds))

    row = by_hour(totals.take())[H9]

    assert row.growth == pytest.approx(15.0)  # 1000 to 1010, then from 1010 to 1015


async def test_the_runtime_reads_changes_as_fast_as_a_busy_site_tells_them(tmp_path: Path) -> None:
    """400 vehicles moving every half second, for three seconds: the totals' queue never
    fills. Read every 10 s, the demo's vehicles and people overflowed it all day long."""
    runtime = Runtime(settings=Settings.model_construct(), assets=FilesystemAssetStorage(tmp_path))
    loop = asyncio.create_task(runtime._totals())
    try:
        for step in range(6):
            for n in range(400):
                patch = {"id": f"agv-{n}", "source": "sim", "kind": "agv",
                         "position": pos(step + n % 20, 1)}  # fmt: skip
                runtime.ingestor.ingest(EntityPatch.model_validate(patch))
            await asyncio.sleep(0.5)
    finally:
        loop.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await loop

    (totals,) = [s for s in runtime.bus.subscriptions if s.name == "totals"]
    assert totals.dropped == 0
