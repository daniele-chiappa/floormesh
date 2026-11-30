"""The runtime keeps the time entities spend in each state with the hourly totals
(ADR-0055)."""

import asyncio
import contextlib
from pathlib import Path

from floormesh.core.entity import EntityPatch
from floormesh.oee.engine import PLANNED, RUN
from floormesh.runtime import Runtime
from floormesh.settings import Settings
from floormesh.storage.assets import FilesystemAssetStorage
from floormesh.widgets.totals import InMemoryTotals

EXAMPLES = Path(__file__).resolve().parents[3] / "examples" / "widgets"


async def test_a_machine_s_time_running_is_written_with_the_totals(tmp_path: Path) -> None:
    settings = Settings.model_construct(widgets_dir=EXAMPLES)
    runtime = Runtime(settings=settings, assets=FilesystemAssetStorage(tmp_path))
    await runtime.widget_engine.start()
    loop = asyncio.create_task(runtime._totals(every=0.05, write_every=0.2, read_every=0.05))
    try:
        await asyncio.sleep(0.1)  # subscribed
        machine = {"id": "PR-1", "source": "presses", "kind": "machine", "status": "executing",
                   "attributes": {"pieces": 10}}  # fmt: skip
        runtime.ingestor.ingest(EntityPatch.model_validate(machine))
        found = runtime._producing_of(runtime.store.get("PR-1"))  # type: ignore[arg-type]
        assert found is not None
        assert (found.widget, found.pieces.id) == ("machine", "pieces")
        await asyncio.sleep(0.5)
        stopped = {"id": "PR-1", "source": "presses", "status": "not_executing"}
        runtime.ingestor.ingest(EntityPatch.model_validate(stopped))
        await asyncio.sleep(0.5)
    finally:
        loop.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await loop
        await runtime.widget_engine.stop()

    sink = runtime.totals.sink
    assert isinstance(sink, InMemoryTotals)
    seconds = {total: 0.0 for total in (PLANNED, RUN, "oee.stop")}
    for (entity_id, total, _), row in sink.rows.items():
        if entity_id == "PR-1" and total in seconds:
            seconds[total] += row.growth
    assert seconds[PLANNED] >= 0.6  # the example widgets' place has no calendar
    assert 0.3 <= seconds[RUN] < seconds[PLANNED]
    assert seconds["oee.stop"] > 0
