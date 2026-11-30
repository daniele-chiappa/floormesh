"""A demo's past, made up by its simulators in accelerated time (ADR-0023)."""

from datetime import timedelta
from pathlib import Path

from floormesh.connectors.backfill import backfill
from floormesh.connectors.manager import ConnectorsFile
from floormesh.connectors.simulator import SimulatorConfig
from floormesh.core.entity import Entity
from floormesh.core.history import HistoryPolicy, InMemoryHistorySink
from floormesh.core.recorders import InMemoryRecords
from floormesh.core.timeline import InMemoryHistory
from floormesh.core.types import utc_now
from floormesh.runtime import Runtime
from floormesh.settings import Settings
from floormesh.storage.assets import FilesystemAssetStorage
from floormesh.widgets.registry import WidgetRegistry
from tests.live.conftest import DANGER, EXAMPLES
from tests.support import at, pos

FLEET = SimulatorConfig.model_validate(
    {
        "floor": "A1",
        "seed": 3,
        "agvs": {"count": 1, "speed": 2.0, "route": [[5, 5], [25, 5], [25, 8], [5, 8]]},
        "wifi": {"every": "1s", "noise": 0},
    }
)
AP = Entity(id="AP-1", kind="access_point", source="manual", position=pos(15, 6, z=2.8, t=-9999))


async def test_ten_minutes_recorded_as_if_they_had_happened() -> None:
    positions, records = InMemoryHistorySink(), InMemoryRecords()
    report = await backfill(
        [("sim", FLEET)],
        others=[AP],
        zones=[DANGER],  # x 10 to 20: the route goes through it
        positions=positions,
        records=records,
        policy=HistoryPolicy(min_distance=0.0),
        widgets=WidgetRegistry.load([EXAMPLES]),
        since=at(0),
        until=at(600),
    )
    history = InMemoryHistory(positions, records)

    assert (report.patches, report.positions) == (600, 601)  # 1 Hz, and the AP once
    samples = await history.positions_between(at(0), at(600), limit=10_000)
    assert min(s.position.ts_source for s in samples) >= at(0)
    assert max(s.position.ts_source for s in samples) < at(600)
    rows = await history.states_between(at(-1), at(600))
    agv = [r for r in rows if r.entity_id == "agv-01"]
    assert [r.op for r in agv].count("full") == 2  # at first sight, and 5 minutes later
    assert any(r.data.get("attributes", {}).get("ap") == "AP-1" for r in agv)
    assert [r.entity_id for r in rows if r.op == "full"].count("AP-1") >= 1
    events = await history.events_between(at(-1), at(600))
    types = {e.type for e in events}
    assert {
        "zone.entered",
        "zone.exited",
        "widget.event",
    } <= types  # the danger zone, and its widget event
    assert all(at(0) <= e.ts < at(600) for e in events)


async def test_a_fresh_site_starts_with_its_past(tmp_path: Path) -> None:
    runtime = Runtime(
        settings=Settings.model_construct(history_backfill=timedelta(minutes=3)),
        assets=FilesystemAssetStorage(tmp_path),
    )
    runtime.connectors.configure(
        ConnectorsFile.model_validate(
            {"connectors": [{"id": "sim", "type": "simulator", "config": FLEET.model_dump()}]}
        )
    )
    started = utc_now()
    await runtime.start()
    try:
        made_up = next(t for t in runtime._tasks if t.get_name() == "history-backfill")
        await made_up
    finally:
        await runtime.stop()

    sink = runtime.history_sink
    assert isinstance(sink, InMemoryHistorySink)
    past = [s for s in sink.samples if s.position.ts_source < started]
    assert len(past) > 150  # three minutes of an AGV, at most once a second
    assert min(s.position.ts_source for s in past) >= started - timedelta(minutes=3, seconds=1)
