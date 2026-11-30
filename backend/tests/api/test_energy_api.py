"""What a view's meters used over periods, over REST and through share links (ADR-0048)."""

import csv
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from floormesh.core.entity import EntityPatch, Position
from floormesh.core.places import PlaceTree
from floormesh.core.types import utc_now
from floormesh.runtime import Runtime
from floormesh.widgets.totals import TotalRow
from tests.api.conftest import AppFactory
from tests.api.test_places_api import DEMO, square

WIDGETS = DEMO.parents[1] / "widgets"
DAY = datetime(2026, 10, 5, tzinfo=UTC)
ENERGY = """
factors:
  - { carrier: electricity, co2e: 0.5, toe: 0.0002, source: "A test's own" }
indicators:
  - id: hall-kwh-per-piece
    name: Energy per piece
    place: hall
    energy: { carrier: electricity }
    per: { kinds: [workbench], metric: made, total: pieces }
    unit: kWh/piece
"""


def put(runtime: Runtime, id: str, kind: str, x: float, **attributes: object) -> None:
    now = utc_now()
    runtime.ingestor.ingest(
        EntityPatch.model_validate(
            {
                "id": id,
                "source": "plant",
                "kind": kind,
                "position": Position(x=x, y=x, floor="A1", ts_source=now, ts_received=now),
                "attributes": attributes,
            }
        )
    )


def rows(entity_id: str, total: str, kind: str, each: float, hours: int = 24) -> list[TotalRow]:
    return [
        TotalRow(entity_id, total, DAY + timedelta(hours=h), kind, each, 360, 3600.0)
        for h in range(hours)
    ]


async def test_what_the_meters_of_a_view_used(running_app: AppFactory, tmp_path: Path) -> None:
    (tmp_path / "energy.yaml").write_text(ENERGY)
    async with running_app(
        demo_site_dir=DEMO, widgets_dir=WIDGETS, energy_file=tmp_path / "energy.yaml"
    ) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        zones = [
            *runtime.zones.zones,
            square("hall", 10, 30, level="department", name="Hall"),
            square("cell", 15, 20, level="work_centre", parent="hall"),
        ]
        runtime.zones.set_zones(zones)
        runtime.places = PlaceTree(zones)
        put(runtime, "M-HALL", "meter", 11, measures="hall")
        put(runtime, "M-CELL", "meter", 12, measures="cell", parent_meter="M-HALL")
        put(runtime, "wb-1", "workbench", 17)
        await runtime.totals.sink.add(
            [
                *rows("M-HALL", "energy", "meter", 10.0),
                *rows("M-CELL", "energy", "meter", 6.0, hours=12),  # half a day measured
                *rows("wb-1", "pieces", "workbench", 40.0),
            ]
        )
        await api.as_user("admin")
        view = {"id": "plant", "title": "Plant", "maps": ["demo-plant"], "visibility": "public"}
        assert (await api.post("/api/views", view)).status_code == 201
        query = "from=2026-10-04T00:00:00Z&to=2026-10-06T00:00:00Z"
        days = await api.get(f"/api/views/plant/energy?{query}&by=day")
        sheet = await api.get(f"/api/views/plant/energy?{query}&by=day&format=csv")
        shifts = await api.get(f"/api/views/plant/energy?{query}&by=shift")
        too_long = await api.get("/api/views/plant/energy?from=2020-01-01T00:00:00Z&by=hour")
        day = "from=2026-10-05T00:00:00Z&to=2026-10-05T23:59:00Z"
        mapped = await api.get(f"/api/views/plant/heatmap?floor=A1&metric=energy&{day}")
        token = (await api.post("/api/views/plant/shares", {"label": "wall"})).json()["token"]
        await api.logout()
        shared = await api.get(f"/api/share/{token}/energy?{query}")
        unknown = await api.get(f"/api/views/plant/energy?{query}")

    assert days.status_code == 200, days.text
    report = days.json()
    assert (report["timezone"], report["by"]) == ("UTC", "day")
    assert [p["label"] for p in report["periods"]] == ["2026-10-04", "2026-10-05"]
    meters = {m["id"]: m for m in report["meters"]}
    assert meters["M-HALL"]["values"] == [None, 240.0]
    assert meters["M-HALL"]["measured"] == [0.0, 1.0]
    assert meters["M-HALL"]["unmetered"] == [None, 240.0 - 72.0]
    assert (meters["M-CELL"]["parent"], meters["M-CELL"]["measured"]) == ("M-HALL", [0.0, 0.5])
    places = {(p["place"], p["carrier"]): p for p in report["places"]}
    assert places[("hall", "electricity")]["meters"] == ["M-HALL"]  # its branch once
    assert places[("cell", "electricity")]["values"] == [None, 72.0]
    assert places[("cell", "electricity")]["co2e"] == [None, 36.0]  # by the site's factor
    assert places[("cell", "electricity")]["toe"] == [None, 0.0144]
    assert report["factors"] == [
        {"carrier": "electricity", "co2e": 0.5, "toe": 0.0002, "source": "A test's own"}
    ]
    [indicator] = report["indicators"]
    assert (indicator["values"], indicator["per"]) == ([None, 0.25], [None, 960.0])
    lines = list(csv.DictReader(io.StringIO(sheet.text)))
    assert sheet.headers["content-type"].startswith("text/csv")
    assert {"period": "2026-10-05", "series": "indicator", "value": "0.25"}.items() <= next(
        line for line in lines if line["series"] == "indicator" and line["period"] == "2026-10-05"
    ).items()
    assert any(line["series"] == "place-co2e" and line["value"] == "36" for line in lines)
    assert shifts.status_code == 422  # no shifts to group by
    assert too_long.status_code == 422
    assert shared.json() == report
    assert unknown.status_code == 401
    # On the map: each place's kWh a square metre that day, the cell over the hall.
    assert mapped.status_code == 200, mapped.text
    heatmap = mapped.json()
    assert heatmap["unit"] == "kWh/m²"
    values = sorted({round(v, 4) for v in heatmap["values"] if v is not None})
    assert values == pytest.approx([240 / 400, 72 / 25], abs=1e-4)


async def test_a_baseline_and_what_it_saved(running_app: AppFactory, tmp_path: Path) -> None:
    """20 days at 100 kWh a day and 0.5 a piece; then 3 days using 10 % less, and one shut
    (no pieces, 30 kWh)."""
    (tmp_path / "energy.yaml").write_text(
        ENERGY
        + """
baselines:
  - id: hall-before
    name: Hall, before
    indicator: hall-kwh-per-piece
    from: 2026-09-01
    to: 2026-09-21
    model: regression
  - id: hall-first
    indicator: hall-kwh-per-piece
    from: first
    to: first+20d
"""
    )
    start = datetime(2026, 9, 1, tzinfo=UTC)
    rows = []
    for day in range(24):
        pieces = 100 + 10 * (day % 5) if day < 23 else 0
        energy = (100 + 0.5 * pieces) * (0.9 if day >= 20 else 1.0) if pieces else 30.0
        for hour in range(24):
            ts = start + timedelta(days=day, hours=hour)
            rows += [
                TotalRow("M-HALL", "energy", ts, "meter", energy / 24, 360, 3600.0),
                TotalRow("wb-1", "pieces", ts, "workbench", pieces / 24, 360, 3600.0),
            ]
    async with running_app(
        demo_site_dir=DEMO, widgets_dir=WIDGETS, energy_file=tmp_path / "energy.yaml"
    ) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        zones = [*runtime.zones.zones, square("hall", 10, 30, level="department", name="Hall")]
        runtime.zones.set_zones(zones)
        runtime.places = PlaceTree(zones)
        put(runtime, "M-HALL", "meter", 11, measures="hall")
        put(runtime, "wb-1", "workbench", 17)
        await runtime.totals.sink.add(rows)
        await api.as_user("admin")
        view = {"id": "plant", "title": "Plant", "maps": ["demo-plant"], "visibility": "public"}
        assert (await api.post("/api/views", view)).status_code == 201
        listed = await api.get("/api/views/plant/energy/baselines")
        query = "from=2026-09-17T00:00:00Z&to=2026-09-25T00:00:00Z&by=day"
        report = await api.get(f"/api/views/plant/energy/baselines/hall-before?{query}")
        sheet = await api.get(f"/api/views/plant/energy/baselines/hall-before?{query}&format=csv")
        hourly = await api.get(
            "/api/views/plant/energy/baselines/hall-before?from=2026-09-20T00:00:00Z&by=hour"
        )
        unknown = await api.get(f"/api/views/plant/energy/baselines/nope?{query}")

    baseline, first = sorted(listed.json(), key=lambda b: b["id"] != "hall-before")
    # Days after the first of its meters' totals: the same 20 days (ADR-0051).
    assert (first["id"], first["since"], first["until"]) == (
        "hall-first",
        "2026-09-01",
        "2026-09-21",
    )
    assert first["fit"] == baseline["fit"]
    assert (baseline["since"], baseline["until"], baseline["full_year"]) == (
        "2026-09-01",
        "2026-09-21",
        False,
    )
    assert baseline["fit"]["days"] == 20
    assert (baseline["fit"]["intercept"], baseline["fit"]["slope"]) == pytest.approx((100, 0.5))
    assert baseline["unit"] == "kWh"
    told = report.json()
    assert [p["label"] for p in told["periods"]][:2] == ["2026-09-17", "2026-09-18"]
    # Before the 21st nothing saved; after, 10 % of what was expected.
    assert told["saving"][:4] == pytest.approx([0, 0, 0, 0], abs=1e-6)
    assert told["saving"][4] == pytest.approx(told["expected"][4] * 0.1, rel=1e-3)
    saved = [s for s in told["saving"] if s is not None]
    assert told["cusum"][-1] == pytest.approx(sum(saved), rel=1e-3)
    # The shut day: in no saving, its energy apart (ADR-0050).
    assert (told["production"][-1], told["expected"][-1], told["saving"][-1]) == (0, None, None)
    assert told["idle"] == [*([None] * 7), pytest.approx(30)]
    assert told["idle_total"] == pytest.approx(30)
    assert told["saving_share"] == pytest.approx(sum(saved) / sum(told["expected"][:7]), rel=1e-3)
    lines = sheet.text.splitlines()
    assert lines[0] == "period,start,end,production,expected,measured,saving,cusum,idle"
    assert lines[-1].endswith(",0,,,,46.5,30")  # nothing made, nothing compared, 30 kWh apart
    assert hourly.status_code == 422
    assert unknown.status_code == 404
