"""Iteration 14's performance criterion (ADR-0055): 13 months of a place's OEE, day by day
and month by month, read in under a second. Timed on the clock: the database's time is
what it is about."""

import time
from datetime import UTC, datetime, timedelta

import pytest

from floormesh.core.places import PlaceTree
from floormesh.core.types import utc_now
from floormesh.runtime import Runtime
from floormesh.widgets.totals import TotalRow
from tests.api.conftest import AppFactory
from tests.api.test_energy_api import WIDGETS, put
from tests.api.test_places_api import DEMO, square

DAYS = 396
HOUR = (
    ("oee.planned", 3600.0),
    ("oee.run", 3000.0),
    ("oee.stop.material", 600.0),
    ("oee.ideal", 2400.0),
    ("pieces", 40.0),
    ("scrap", 2.0),
)
"""An hour of two shifts (06:00 to 22:00): 50 minutes run, 40 pieces at a minute, 2 of them
scrapped."""


def months(entity_id: str, end: datetime) -> list[TotalRow]:
    start = end - timedelta(days=DAYS)
    rows = []
    for h in range(DAYS * 24):
        at = start + timedelta(hours=h)
        if 6 <= at.hour < 22:
            rows += [TotalRow(entity_id, n, at, "workbench", v, 360, 3600.0) for n, v in HOUR]
    return rows


@pytest.mark.performance
async def test_thirteen_months_of_a_place_by_day_and_by_month_in_under_a_second(
    running_app: AppFactory,
) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        zones = [*runtime.zones.zones, square("hall", 10, 30, level="department", name="Hall")]
        runtime.zones.set_zones(zones)
        runtime.places = PlaceTree(zones)
        end = utc_now().replace(minute=0, second=0, microsecond=0)
        for n in range(3):
            put(runtime, f"wb-{n}", "workbench", 12 + n)
            await runtime.totals.sink.add(months(f"wb-{n}", end))
        await api.as_user("admin")
        view = {"id": "plant", "title": "Plant", "maps": ["demo-plant"], "visibility": "public"}
        assert (await api.post("/api/views", view)).status_code == 201
        since = (end - timedelta(days=DAYS - 1)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        timings: dict[str, list[float]] = {"day": [], "month": []}
        answers = {}
        for by in timings:
            query = f"/api/views/plant/oee?from={since}&by={by}&subject=hall"
            await api.get(query)  # the first, warming up
            for _ in range(3):
                began = time.perf_counter()
                answers[by] = await api.get(query)
                timings[by].append(time.perf_counter() - began)

    days = answers["day"].json()
    assert answers["day"].status_code == 200, answers["day"].text
    assert len(days["periods"]) >= DAYS - 1
    [hall] = [p for p in days["places"] if p["id"] == "hall"]
    assert hall["oee"][100] == round(3000 / 3600 * 2400 / 3000 * 38 / 40, 4)
    assert days["overall"]["whole"]["planned"] >= 3 * 16 * (DAYS - 2)
    assert [r["reason"] for r in days["pareto"]] == ["material"]
    assert len(answers["month"].json()["periods"]) in (13, 14)
    for by, taken in timings.items():
        print(
            f"13 months by {by}: {min(taken) * 1000:.0f} ms at best,"
            f" {max(taken) * 1000:.0f} at worst"
        )
        assert min(taken) < 1.0, f"13 months by {by}: {min(taken) * 1000:.0f} ms"
