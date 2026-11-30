"""The OEE of a view's entities and places over periods, over REST and through share links
(ADR-0055)."""

import csv
import io
import uuid
from datetime import UTC, datetime, timedelta

from floormesh.core.places import PlaceTree
from floormesh.oee.stops import StopNote
from floormesh.runtime import Runtime
from floormesh.widgets.totals import TotalRow
from tests.api.conftest import AppFactory
from tests.api.test_energy_api import WIDGETS, put
from tests.api.test_places_api import DEMO, square

DAY = datetime(2026, 10, 5, tzinfo=UTC)


def hours(entity_id: str, **values: float) -> list[TotalRow]:
    """Eight hours of the same totals, from 06:00."""
    names = {"stop_material": "oee.stop.material", "pieces": "pieces", "scrap": "scrap"}
    return [
        TotalRow(
            entity_id,
            names.get(name, f"oee.{name}"),
            DAY + timedelta(hours=6 + h),
            "workbench",
            value,
            360,
            3600.0,
        )
        for h in range(8)
        for name, value in values.items()
    ]


async def test_the_oee_of_a_view(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        zones = [
            *runtime.zones.zones,
            square("hall", 10, 30, level="department", name="Hall"),
            square("cell", 15, 20, level="work_centre", parent="hall"),
        ]
        runtime.zones.set_zones(zones)
        runtime.places = PlaceTree(zones)
        put(runtime, "wb-1", "workbench", 17)
        put(runtime, "wb-2", "workbench", 25)
        put(runtime, "M-HALL", "meter", 11, measures="hall")
        await runtime.totals.sink.add(
            [
                *hours(
                    "wb-1",
                    planned=3600,
                    run=3000,
                    stop_material=600,
                    ideal=2400,
                    pieces=40,
                    scrap=2,
                ),
                *hours("wb-2", planned=3600, run=3600, ideal=3600, pieces=60),
            ]
        )
        await runtime.stops.apply(
            [
                StopNote("began", uuid.uuid4(), "wb-1", DAY + timedelta(hours=7), "material"),
                StopNote("began", uuid.uuid4(), "wb-1", DAY + timedelta(hours=9), "material"),
                StopNote("began", uuid.uuid4(), "wb-2", DAY - timedelta(days=2)),  # before
            ]
        )
        await api.as_user("admin")
        view = {"id": "plant", "title": "Plant", "maps": ["demo-plant"], "visibility": "public"}
        assert (await api.post("/api/views", view)).status_code == 201
        query = "from=2026-10-04T00:00:00Z&to=2026-10-06T00:00:00Z"
        days = await api.get(f"/api/views/plant/oee?{query}&by=day")
        cell = await api.get(f"/api/views/plant/oee?{query}&subject=cell")
        hourly = await api.get(f"/api/views/plant/oee?{query}&by=hour&subject=wb-2")
        sheet = await api.get(f"/api/views/plant/oee?{query}&format=csv")
        meter = await api.get(f"/api/views/plant/oee?{query}&subject=M-HALL")
        shifts = await api.get(f"/api/views/plant/oee?{query}&by=shift")
        day = "from=2026-10-05T00:00:00Z&to=2026-10-05T23:59:00Z"
        mapped = await api.get(f"/api/views/plant/heatmap?floor=A1&metric=oee&{day}")
        token = (await api.post("/api/views/plant/shares", {"label": "wall"})).json()["token"]
        await api.logout()
        shared = await api.get(f"/api/share/{token}/oee?{query}&by=day")
        unknown = await api.get(f"/api/views/plant/oee?{query}")

    assert days.status_code == 200, days.text
    report = days.json()
    assert (report["timezone"], report["by"], report["subject"]) == ("UTC", "day", None)
    assert [p["label"] for p in report["periods"]] == ["2026-10-04", "2026-10-05"]
    entities = {s["id"]: s for s in report["entities"]}
    assert set(entities) == {"wb-1", "wb-2"}  # a meter does not produce
    one = entities["wb-1"]
    assert (one["kind"], one["planned"], one["oee"]) == ("workbench", [None, 8.0], [None, 0.6333])
    assert (one["availability"], one["performance"], one["quality"]) == (
        [None, 0.8333],
        [None, 0.8],
        [None, 0.95],
    )
    places = {s["id"]: s for s in report["places"]}
    assert places["cell"]["oee"] == [None, 0.6333]  # wb-1 alone
    assert places["hall"]["availability"] == [None, 0.9167]  # 14.67 h run of 16: the sums'
    order = [s["id"] for s in report["places"]]
    assert order.index("hall") < order.index("cell")  # root first
    assert [loss["kind"] for loss in report["losses"]] == [
        "planned", "stop", "unaccounted", "run", "speed", "ideal", "scrap", "good",
    ]  # fmt: skip
    assert report["losses"][1] == {"kind": "stop", "category": "material", "hours": 1.333}
    assert report["pareto"] == [
        {"reason": "material", "label": "Material", "category": "material", "hours": 1.333,
         "stops": 2},
    ]  # fmt: skip
    assert cell.json()["losses"][0]["hours"] == 8  # wb-1's alone
    assert hourly.status_code == 200, hourly.text
    two = {s["id"]: s for s in hourly.json()["entities"]}["wb-2"]
    assert len(two["oee"]) == 48
    assert two["oee"][30] == 1.0  # 06:00 on the 5th
    assert hourly.json()["pareto"] == []
    lines = list(csv.DictReader(io.StringIO(sheet.text)))
    assert sheet.headers["content-type"].startswith("text/csv")
    line = next(x for x in lines if x["subject"] == "wb-1" and x["period"] == "2026-10-05")
    assert (line["kind"], line["planned_h"], line["oee"]) == ("workbench", "8", "0.6333")
    assert next(line for line in lines if line["subject"] == "hall")["kind"] == "place"
    assert meter.status_code == 404
    assert shifts.status_code == 422  # no shifts to group by
    assert shared.json() == report
    assert unknown.status_code == 401
    # On the map: each place by the OEE of the entities in it, each entity by its own.
    assert mapped.status_code == 200, mapped.text
    heatmap = mapped.json()
    assert (heatmap["metric"], heatmap["unit"]) == ("oee", "share")

    def at(x: float, y: float) -> float | None:
        column = int((x - heatmap["origin"][0]) // heatmap["cell"])
        row = int((y - heatmap["origin"][1]) // heatmap["cell"])
        value: float | None = heatmap["values"][row * heatmap["columns"] + column]
        return value

    assert (at(17, 17), at(25, 25)) == (0.6333, 1.0)
    # Places hold wb-1, wb-2 or both (the hall: 14.67 h run of 16, 0.98 good).
    assert {v for v in heatmap["values"] if v is not None} <= {0.6333, 1.0, 0.8167}
    assert at(28, 12) == 0.8167
