import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Iterable
from itertools import count
from pathlib import Path
from typing import Any

import pytest

from floormesh.core.bus import EventBus
from floormesh.core.entity import EntityPatch
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.core.zones import Zone, ZoneEngine
from floormesh.live.access import Grant
from floormesh.live.hub import LiveConfig, LiveHub, TransportClosedError
from floormesh.live.privacy import pseudonym_key
from floormesh.live.view import LiveView
from floormesh.views.models import PersonsPrivacy, ViewSpec
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.registry import WidgetRegistry
from tests.support import FakeClock, pos

EXAMPLES = Path(__file__).resolve().parents[3] / "examples" / "widgets"
SECRET = b"test-secret"
KEY = pseudonym_key(SECRET)

DANGER = Zone(
    id="press-area",
    floor="A1",
    type="danger",
    name="Press area",
    shape=((10, 0), (20, 0), (20, 10), (10, 10)),
)
PICKING = Zone(
    id="picking-area", floor="A1", type="picking", shape=((30, 0), (40, 0), (40, 10), (30, 10))
)


def spec(**fields: Any) -> ViewSpec:
    return ViewSpec.model_validate(
        {"id": "test-view", "title": "Test", "maps": ["plant"], **fields}
    )


def live_view(
    persons: PersonsPrivacy = "anonymized",
    floors: frozenset[str] = frozenset({"A1"}),
    view_id: uuid.UUID | None = None,
    **fields: Any,
) -> LiveView:
    return LiveView(
        view_id=view_id or uuid.UUID(int=1),
        spec=spec(**fields),
        floors=floors,
        persons=persons,
        pseudonym_key=KEY,
    )


class FakeTransport:
    """The client end of a connection: what the server sent, and how it closed."""

    def __init__(self, *incoming: str | None) -> None:
        self.incoming: asyncio.Queue[str | None] = asyncio.Queue()
        for message in incoming:
            self.incoming.put_nowait(message)
        self.outgoing: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.closed: tuple[int, str] | None = None
        self.gone = False

    async def receive(self) -> str | None:
        return await self.incoming.get()

    async def send(self, text: str) -> None:
        if self.gone or self.closed is not None:
            raise TransportClosedError
        self.outgoing.put_nowait(json.loads(text))

    async def close(self, code: int, reason: str) -> None:
        self.closed = (code, reason)

    def leave(self) -> None:
        self.gone = True
        self.incoming.put_nowait(None)

    async def next(self) -> dict[str, Any]:
        async with asyncio.timeout(1.0):
            return await self.outgoing.get()

    def pending(self) -> list[dict[str, Any]]:
        messages = []
        while not self.outgoing.empty():
            messages.append(self.outgoing.get_nowait())
        return messages


class World:
    """Store, bus, zones, widgets and a hub, driven by hand: `await world.tick()`."""

    def __init__(self, clock: FakeClock, config: LiveConfig) -> None:
        self.clock = clock
        self.store = EntityStore()
        self.bus = EventBus()
        self.zones = ZoneEngine([DANGER, PICKING])
        self.ingestor = Ingestor(store=self.store, bus=self.bus, zones=self.zones, clock=clock)
        self.widgets = WidgetEngine(
            WidgetRegistry.load([EXAMPLES]), self.store, self.bus, clock=clock
        )
        self.hub = LiveHub(
            store=self.store,
            zones=self.zones,
            bus=self.bus,
            widgets=self.widgets,
            config=config,
        )
        self._t = count(1)
        self.tasks: list[asyncio.Task[None]] = []

    def put(self, entity_id: str, kind: str, x: float, y: float, **fields: Any) -> None:
        floor = fields.pop("floor", "A1")
        position = pos(x, y, t=next(self._t), floor=floor) if x is not None else None
        patch: dict[str, Any] = {
            "id": entity_id,
            "source": "sim",
            "kind": kind,
            "position": position,
        }
        self.ingestor.ingest(EntityPatch.model_validate({**patch, **fields}))

    def remove(self, entity_id: str) -> None:
        self.ingestor.remove(entity_id, source="sim")

    async def settle(self) -> None:
        for _ in range(20):
            await asyncio.sleep(0)

    async def tick(self) -> None:
        await self.settle()  # the widget engine handles the bus events first
        self.hub.tick()
        await self.settle()

    def watch(
        self, view: LiveView, only: Iterable[str] | None = None, **grant: Any
    ) -> FakeTransport:
        transport = FakeTransport()
        full = Grant(view=view, revision=1, map_versions={}, **grant)
        entities = frozenset(only) if only is not None else None
        self.tasks.append(asyncio.create_task(self.hub.watch(transport, full, entities)))
        return transport


@pytest.fixture
async def world(clock: FakeClock) -> AsyncIterator[World]:
    world = World(clock, LiveConfig(tick=3600, revalidate=3600, subscribe_timeout=0.2))
    await world.widgets.start()
    await world.hub.start()
    yield world
    await world.hub.stop()
    await world.widgets.stop()
    for task in world.tasks:
        task.cancel()
    await asyncio.gather(*world.tasks, return_exceptions=True)
