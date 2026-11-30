"""Iteration 13's performance criterion (ADR-0048): a year of a place, day by day, read in
under a second. Timed on the clock: the database's time is what it is about."""

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from floormesh.core.places import PlaceTree
from floormesh.core.types import utc_now
from floormesh.runtime import Runtime
from floormesh.widgets.totals import TotalRow
from tests.api.conftest import AppFactory
from tests.api.test_energy_api import WIDGETS, put
from tests.api.test_places_api import DEMO, square


def year(entity_id: str, total: str, kind: str, end: datetime, each: float) -> list[TotalRow]:
    start = end - timedelta(days=366)
    return [
        TotalRow(entity_id, total, start + timedelta(hours=h), kind, each, 360, 3600.0)
        for h in range(366 * 24)
    ]


@pytest.mark.performance
async def test_a_year_of_a_place_day_by_day_in_under_a_second(
    running_app: AppFactory, tmp_path: Path
) -> None:
    (tmp_path / "energy.yaml").write_text(
        "indicators:\n"
        "  - { id: kwh-per-piece, place: hall, energy: { carrier: electricity },"
        " per: { kinds: [workbench], metric: made, total: pieces }, unit: kWh/piece }\n"
    )
    async with running_app(
        demo_site_dir=DEMO, widgets_dir=WIDGETS, energy_file=tmp_path / "energy.yaml"
    ) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        zones = [*runtime.zones.zones, square("hall", 10, 30, level="department", name="Hall")]
        runtime.zones.set_zones(zones)
        runtime.places = PlaceTree(zones)
        end = utc_now().replace(minute=0, second=0, microsecond=0)
        for n in range(4):
            put(runtime, f"M-{n}", "meter", 11 + n, measures="hall")
            await runtime.totals.sink.add(year(f"M-{n}", "energy", "meter", end, 2.0))
        put(runtime, "wb-1", "workbench", 17)
        await runtime.totals.sink.add(year("wb-1", "pieces", "workbench", end, 10.0))
        await api.as_user("admin")
        view = {"id": "plant", "title": "Plant", "maps": ["demo-plant"], "visibility": "public"}
        assert (await api.post("/api/views", view)).status_code == 201
        since = (end - timedelta(days=365)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        await api.get(f"/api/views/plant/energy?from={since}&by=day")  # the first, warming up
        timings = []
        for _ in range(3):
            began = time.perf_counter()
            answer = await api.get(f"/api/views/plant/energy?from={since}&by=day")
            timings.append(time.perf_counter() - began)

    assert answer.status_code == 200, answer.text
    report = answer.json()
    assert len(report["periods"]) >= 365
    [hall] = [p for p in report["places"] if p["place"] == "hall"]
    assert hall["values"][100] == 4 * 2.0 * 24  # four meters, 2 kWh an hour
    [indicator] = report["indicators"]
    assert indicator["values"][100] == 8.0 / 10.0
    print(
        f"a year by day: {min(timings) * 1000:.0f} ms at best, {max(timings) * 1000:.0f} at worst"
    )
    assert min(timings) < 1.0, f"a year by day: {min(timings) * 1000:.0f} ms"
