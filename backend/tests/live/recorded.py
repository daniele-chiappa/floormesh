"""A site whose history is recorded as the runtime records it (replays, heatmaps)."""

from typing import Any

from floormesh.core.bus import EventBus
from floormesh.core.entity import EntityPatch
from floormesh.core.history import HistoryPolicy, HistoryRecorder, InMemoryHistorySink
from floormesh.core.ingest import Ingestor
from floormesh.core.recorders import EventRecorder, InMemoryRecords, StateRecorder
from floormesh.core.state import EntityStore
from floormesh.core.timeline import InMemoryHistory
from floormesh.core.zones import ZoneEngine
from floormesh.live.replay import Replayer
from floormesh.live.view import LiveView
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.registry import WidgetRegistry
from tests.live.conftest import DANGER, EXAMPLES
from tests.support import FakeClock, at, pos


class Recorded:
    """A site whose history is recorded as the runtime does, second by second."""

    def __init__(self) -> None:
        self.clock = FakeClock()
        self.store = EntityStore()
        self.bus = EventBus()
        self.zones = ZoneEngine([DANGER])
        self.positions = InMemoryHistorySink()
        self.records = InMemoryRecords()
        self.history = HistoryRecorder(
            self.positions, HistoryPolicy(min_distance=0.0), clock=self.clock
        )
        self.states = StateRecorder(self.records, current=self.store.get, clock=self.clock)
        self.events = EventRecorder(self.records, kind_of=self._kind)
        self.events.listen(self.bus)
        self.ingestor = Ingestor(
            store=self.store,
            bus=self.bus,
            zones=self.zones,
            history=self.history,
            states=self.states,
            clock=self.clock,
        )
        self.widgets = WidgetEngine(
            WidgetRegistry.load([EXAMPLES]), self.store, self.bus, clock=self.clock
        )
        self.widgets.listeners.append(self.events.widget_event)
        self._for_widgets = self.bus.subscribe(name="test-widgets")

    def _kind(self, entity_id: str) -> str | None:
        entity = self.store.get(entity_id)
        return entity.kind if entity else None

    async def at(self, t: float, entity_id: str, kind: str, **fields: Any) -> None:
        """At `t` seconds, this entity reports these fields (x and y, and maybe floor: a
        position)."""
        self.clock.now = at(t)
        patch: dict[str, Any] = {"id": entity_id, "source": "sim", "kind": kind}
        if "x" in fields:
            floor = fields.pop("floor", "A1")
            patch["position"] = pos(fields.pop("x"), fields.pop("y"), t=t, floor=floor)
        self.ingestor.ingest(EntityPatch.model_validate({**patch, **fields}))
        await self.settle()

    async def settle(self) -> None:
        for event in self._for_widgets.drain():
            self.widgets.handle(event)
        self.events.drain()
        self.states.collect()
        await self.states.flush()
        await self.events.flush()
        await self.history.flush()

    def replayer(self, view: LiveView, **options: Any) -> Replayer:
        return Replayer(
            view,
            InMemoryHistory(self.positions, self.records),
            self.widgets,
            locate=self.zones.locate,
            now=lambda: at(3600),
            **options,
        )

    def reader(self) -> InMemoryHistory:
        return InMemoryHistory(self.positions, self.records)
