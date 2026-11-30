"""Heatmaps of a view's past (ADR-0023): presence, signal, dead zones, roaming."""

from typing import Any

import pytest

from floormesh.live.heatmap import Heatmap, HeatmapError, HeatmapMetric, Heatmaps
from floormesh.live.view import LiveView
from floormesh.mapping.scene import Bounds
from tests.live.conftest import live_view
from tests.live.recorded import Recorded
from tests.support import at

BOUNDS = Bounds(min=(0, 0), max=(10, 4))


@pytest.fixture
def site() -> Recorded:
    return Recorded()


async def heatmap(
    site: Recorded, view: LiveView, metric: HeatmapMetric, until: float = 120, **options: Any
) -> Heatmap:
    heatmaps = Heatmaps(site.reader(), now=lambda: at(3600), **options.pop("heatmaps", {}))
    return await heatmaps.compute(
        view, "A1", BOUNDS, metric, at(0), at(until), locate=site.zones.locate, **options
    )


def cell(result: Heatmap, x: float, y: float) -> float | None:
    column, row = (
        int((x - result.origin[0]) // result.cell),
        int((y - result.origin[1]) // result.cell),
    )
    return result.values[row * result.columns + column]


async def test_occupancy_counts_the_time_spent_where_the_view_showed_things(
    site: Recorded,
) -> None:
    await site.at(0, "agv-1", "agv", x=1.5, y=1.5, status="idle")  # 60 s here
    await site.at(60, "agv-1", "agv", x=5.5, y=1.5)  # then 60 s there
    await site.at(0, "fork-1", "forklift", x=8.5, y=2.5)  # not in the view
    result = await heatmap(site, live_view(filters={"kinds": ["agv"]}), "occupancy")

    assert (result.columns, result.rows, result.cell, result.unit) == (10, 4, 1.0, "s")
    assert cell(result, 1.5, 1.5) == 60
    assert cell(result, 5.5, 1.5) == 60
    assert cell(result, 8.5, 2.5) is None
    assert (result.low, result.high) == (60, 60)


async def test_filters_on_the_data_of_then(site: Recorded) -> None:
    await site.at(0, "agv-1", "agv", x=1.5, y=1.5)
    await site.at(30, "agv-1", "agv", tags=["line-3"], x=2.5, y=1.5)  # on line 3 from here
    result = await heatmap(site, live_view(filters={"tags_any": ["line-3"]}), "occupancy", 60)

    assert cell(result, 1.5, 1.5) is None
    assert cell(result, 2.5, 1.5) == 30


async def test_people_count_only_where_enough_of_them_were(site: Recorded) -> None:
    for n in range(3):
        await site.at(0, f"p-{n}", "person", x=1.5, y=1.5)  # three together
    for n in range(2):
        await site.at(0, f"q-{n}", "person", x=7.5, y=1.5)  # only two
    anonymized = await heatmap(site, live_view("anonymized"), "occupancy", 10)
    two = await heatmap(site, live_view(privacy={"min_count": 2}), "occupancy", 10)
    hidden = await heatmap(site, live_view("hidden"), "occupancy", 10)

    assert cell(anonymized, 1.5, 1.5) == 30  # 3 people, 10 s each
    assert cell(anonymized, 7.5, 1.5) is None  # fewer than 3: nothing of them
    assert cell(two, 7.5, 1.5) == 20  # the view's own threshold
    assert hidden.positions == 0


async def test_signal_dead_zones_and_roaming(site: Recorded) -> None:
    await site.at(0, "agv-1", "agv", x=1.5, y=1.5, attributes={"ap": "AP-1", "ap_rssi": -60})
    await site.at(30, "agv-1", "agv", x=6.5, y=1.5, attributes={"ap": "AP-1", "ap_rssi": -80})
    await site.at(60, "agv-1", "agv", x=8.5, y=1.5, attributes={"ap": "AP-2", "ap_rssi": -70})
    await site.at(90, "agv-1", "agv", x=9.5, y=2.5, attributes={"ap": None, "ap_rssi": None})
    view = live_view()

    rssi = await heatmap(site, view, "rssi", 90)
    assert (cell(rssi, 1.5, 1.5), cell(rssi, 6.5, 1.5), cell(rssi, 8.5, 1.5)) == (-60, -80, -70)
    assert rssi.unit == "dBm"
    assert cell(rssi, 9.5, 2.5) is None  # out of reach: no signal to average
    dead = await heatmap(site, view, "dead_zones", 120)
    assert (cell(dead, 1.5, 1.5), cell(dead, 6.5, 1.5)) == (0, 1)  # below -75 dBm
    assert cell(dead, 9.5, 2.5) == 1  # on no access point any more: dead too
    assert dead.threshold == -75
    roaming = await heatmap(site, view, "roaming", 90)
    assert cell(roaming, 8.5, 1.5) == 1  # it roamed there, to AP-2
    assert cell(roaming, 1.5, 1.5) is None


async def test_zone_filters_keep_their_cells(site: Recorded) -> None:
    await site.at(0, "agv-1", "agv", x=5.5, y=1.5)
    await site.at(10, "agv-1", "agv", x=15.5, y=1.5)  # the press area: x 10 to 20
    wide = Bounds(min=(0, 0), max=(20, 4))
    heatmaps = Heatmaps(site.reader(), now=lambda: at(3600))
    result = await heatmaps.compute(
        live_view(filters={"zones": ["press-area"]}),
        "A1",
        wide,
        "occupancy",
        at(0),
        at(20),
        locate=site.zones.locate,
    )
    assert cell(result, 5.5, 1.5) is None
    assert cell(result, 15.5, 1.5) == 10


async def test_ranges_over_are_kept_and_mistakes_refused(site: Recorded) -> None:
    await site.at(0, "agv-1", "agv", x=1.5, y=1.5)
    heatmaps = Heatmaps(site.reader(), now=lambda: at(3600))
    view = live_view()

    def compute(**changes: Any) -> Any:
        options: dict[str, Any] = {"metric": "occupancy", "floor_id": "A1", "bounds": BOUNDS}
        options |= changes
        return heatmaps.compute(
            view,
            options["floor_id"],
            options["bounds"],
            options["metric"],
            at(0),
            at(60),
            locate=site.zones.locate,
            cell=options.get("cell", 1.0),
        )

    first = await compute()
    assert await compute() is first  # the past does not change: kept
    with pytest.raises(HeatmapError, match="unknown metric"):
        await compute(metric="noise")
    with pytest.raises(HeatmapError, match="not part of this view"):
        await compute(floor_id="B9")
    with pytest.raises(HeatmapError, match="too many cells"):
        await compute(bounds=Bounds(min=(0, 0), max=(10_000, 10_000)), cell=0.5)


async def test_long_ranges_take_fewer_positions_and_keep_the_time(site: Recorded) -> None:
    for second in range(0, 7200, 2):  # two hours, every 2 s
        await site.at(second, "agv-1", "agv", x=1.5 + (second // 3600) * 4, y=1.5)
    result = await heatmap(site, live_view(), "occupancy", 7200)

    assert result.positions == 720  # the first of each 10 s
    assert (cell(result, 1.5, 1.5), cell(result, 5.5, 1.5)) == (3600, 3600)
