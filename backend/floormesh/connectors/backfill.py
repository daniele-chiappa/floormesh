"""A past for a demo (ADR-0023): the simulators run in accelerated time to fill the history.

At the first start of a demo the history is empty, and replays, heatmaps and
analyses have nothing to show. `backfill` runs the site's simulators over a
stretch of the past (an hour) in simulated time, through a pipeline of its own
that records as the live one does (positions, states, zone and widget events)
into the same tables. The entities the simulators do not make, such as access
points placed by hand and the map's doors, are recorded as they are now.
"""

import asyncio
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from floormesh.connectors.base import ConnectorContext
from floormesh.connectors.simulator import SimulatorConfig, SimulatorConnector
from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.history import HistoryPolicy, HistoryRecorder, HistorySink
from floormesh.core.ingest import Ingestor
from floormesh.core.recorders import EventRecorder, RecordSink, StateRecorder, record_all
from floormesh.core.state import EntityStore
from floormesh.core.zones import Zone, ZoneEngine
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.registry import WidgetRegistry


@dataclass(slots=True)
class _Clock:
    now: datetime

    def __call__(self) -> datetime:
        return self.now


@dataclass(frozen=True, slots=True)
class BackfillReport:
    since: datetime
    until: datetime
    patches: int
    positions: int


def _now_at(entity: Entity, at: datetime) -> EntityPatch:
    """The entity as it is, reported at `at`."""
    data = entity.model_dump(mode="json", exclude_none=True)
    if entity.position is not None:
        data["position"] = {
            **entity.position.model_dump(mode="json"),
            "ts_source": at.isoformat(),
            "ts_received": at.isoformat(),
        }
    known = EntityPatch.model_fields
    return EntityPatch.model_validate({k: v for k, v in data.items() if k in known})


async def backfill(
    simulators: Sequence[tuple[str, SimulatorConfig]],
    *,
    others: Iterable[Entity],
    zones: Iterable[Zone],
    positions: HistorySink,
    records: RecordSink,
    policy: HistoryPolicy,
    since: datetime,
    until: datetime,
    widgets: WidgetRegistry | None = None,
    attributes: Callable[[Entity], Collection[str] | None] | None = None,
    numbers_every: Callable[[Entity], timedelta | None] | None = None,
    step: timedelta = timedelta(seconds=1),
    flush_every: timedelta = timedelta(minutes=1),
) -> BackfillReport:
    """Record what the simulators would have done in `[since, until)`, `step` by `step`."""
    clock = _Clock(since)
    store = EntityStore()
    bus = EventBus()
    history = HistoryRecorder(positions, policy, clock=clock)
    states = StateRecorder(
        records,
        attributes=attributes or record_all,
        numbers_every=numbers_every,
        current=store.get,
        clock=clock,
    )
    events = EventRecorder(records, kind_of=lambda i: e.kind if (e := store.get(i)) else None)
    events.listen(bus)
    ingestor = Ingestor(
        store=store,
        bus=bus,
        zones=ZoneEngine(zones),
        history=history,
        states=states,
        clock=clock,
    )
    engine = WidgetEngine(widgets, store, bus, clock=clock) if widgets is not None else None
    for_widgets = bus.subscribe(name="backfill-widgets") if engine is not None else None
    if engine is not None:
        engine.listeners.append(events.widget_event)
    context = ConnectorContext(ingestor=ingestor, bus=bus, clock=clock)
    running = [
        SimulatorConnector(name, config, context, type_name="simulator")
        for name, config in simulators
    ]
    for entity in others:
        ingestor.ingest(_now_at(entity, since))
    patches = written = 0
    flushed = since
    t = since
    while t < until:
        clock.now = t
        for simulator in running:
            for patch in simulator.step(step):
                simulator.emit(patch)
                patches += 1
        if engine is not None and for_widgets is not None:
            for event in for_widgets.drain():
                engine.handle(event)
        events.drain()
        states.collect()
        if t - flushed >= flush_every:
            written += await history.flush()
            await states.flush()
            await events.flush()
            flushed = t
            await asyncio.sleep(0)  # the live site keeps going meanwhile
        t += step
    written += await history.flush()
    await states.flush()
    await events.flush()
    return BackfillReport(since=since, until=until, patches=patches, positions=written)
