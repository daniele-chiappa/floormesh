"""Entities placed and moved by people: database first, then the ingestor (ADR-0017)."""

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity, EntityPatch, Position
from floormesh.core.events import ZoneEntered
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.core.zones import Zone, ZoneEngine
from floormesh.storage.tables import AuditEntry, ManualEntity
from floormesh.views.errors import ConflictError, NotFoundError, StaleRevisionError
from floormesh.views.manual import MANUAL_SOURCE, ManualEntityService

NOW = datetime(2026, 9, 27, 12, tzinfo=UTC)
PICKING = Zone(
    id="picking-area",
    floor="A1",
    type="picking",
    name=None,
    shape=((10, 10), (20, 10), (20, 20), (10, 20)),
    holes=(),
)


def at(x: float, y: float, floor: str = "A1") -> Position:
    return Position(x=x, y=y, floor=floor, ts_source=NOW, ts_received=NOW)


def xy(entity: Entity | None) -> tuple[float, float] | None:
    position = entity.position if entity is not None else None
    return (position.x, position.y) if position is not None else None


class World:
    """A runtime's core (store, bus, zones, ingestor) and the service, as after a start."""

    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], accepts: set[str] | None = None
    ) -> None:
        self.bus = EventBus()
        self.store = EntityStore()
        self.zones = ZoneEngine()
        self.zones.set_zones([PICKING])
        self.ingestor = Ingestor(
            store=self.store, bus=self.bus, zones=self.zones, clock=lambda: NOW
        )
        self.service = ManualEntityService(
            sessions,
            self.ingestor,
            self.store,
            self.bus,
            accepts_manual_positions=lambda source: source in (accepts or set()),
            clock=lambda: NOW,
        )


@pytest.fixture
def world(sessions: async_sessionmaker[AsyncSession]) -> World:
    return World(sessions, accepts={"assets"})


async def test_created_entities_are_stored_then_ingested(
    world: World, sessions: async_sessionmaker[AsyncSession]
) -> None:
    record = await world.service.create(
        None, kind="cart", position=at(2, 3), attributes={"load": "empty"}, tags=["line-3"]
    )

    assert (record.entity.id, record.entity.source, record.revision) == ("cart-1", MANUAL_SOURCE, 1)
    assert world.store.get("cart-1") == record.entity
    assert record.entity.attributes == {"load": "empty"}
    async with sessions() as session:
        row = await session.get(ManualEntity, ("default", "cart-1"))
        audit = (await session.scalars(select(AuditEntry.action))).all()
    assert row is not None
    assert row.position == {
        "x": 2.0,
        "y": 3.0,
        "z": 0.0,
        "theta": None,
        "orientation": None,
        "floor": "A1",
    }
    assert audit == ["entity.create"]
    second = await world.service.create(None, kind="cart", position=at(4, 4))
    assert second.entity.id == "cart-2"
    with pytest.raises(ConflictError, match="already exists"):
        await world.service.create(None, kind="cart", entity_id="cart-1", position=at(1, 1))


async def test_moves_check_the_revision_and_go_through_zones(world: World) -> None:
    await world.service.create(None, kind="cart", position=at(2, 3))
    events = world.bus.subscribe(ZoneEntered)

    moved = await world.service.move(
        None, "cart-1", at(15, 15), expected_revision=1, attributes={"moved_by": "Operator"}
    )

    assert moved.revision == 2
    assert xy(moved.entity) == (15, 15)
    assert moved.entity.attributes["moved_by"] == "Operator"
    [entered] = events.drain()
    assert isinstance(entered, ZoneEntered)
    assert entered.zone.id == "picking-area"
    with pytest.raises(StaleRevisionError, match="revision 2"):
        await world.service.move(None, "cart-1", at(1, 1), expected_revision=1)


async def test_status_attributes_and_tags_change_and_entities_go(world: World) -> None:
    await world.service.create(None, kind="bin", position=at(1, 1), attributes={"a": 1, "b": 2})

    updated = await world.service.update(
        None, "bin-1", status="full", attributes={"a": None, "c": 3}, tags=["locked"]
    )

    assert (updated.entity.status, updated.entity.attributes, updated.entity.tags) == (
        "full",
        {"b": 2, "c": 3},
        ("locked",),
    )
    await world.service.delete(None, "bin-1", expected_revision=updated.revision)
    assert world.store.get("bin-1") is None
    with pytest.raises(NotFoundError):
        await world.service.delete(None, "bin-1")


async def test_manual_entities_come_back_after_a_restart(
    world: World, sessions: async_sessionmaker[AsyncSession]
) -> None:
    await world.service.create(None, kind="cart", position=at(2, 3), status="parked")
    await world.service.move(None, "cart-1", at(15, 12))

    again = World(sessions)
    assert await again.service.load() == 1

    restored = again.store.get("cart-1")
    assert restored is not None
    assert (restored.source, restored.status) == (MANUAL_SOURCE, "parked")
    assert xy(restored) == (15, 12)
    assert again.zones.membership("cart-1") == {"picking-area"}


async def test_connector_entities_move_only_when_the_connector_accepts_it(
    world: World, sessions: async_sessionmaker[AsyncSession]
) -> None:
    world.ingestor.ingest(EntityPatch(id="agv-1", source="fleet", kind="agv", position=at(1, 1)))
    world.ingestor.ingest(EntityPatch(id="pallet-7", source="assets", kind="pallet"))

    with pytest.raises(ConflictError, match="located by its connector"):
        await world.service.move(None, "agv-1", at(5, 5))
    moved = await world.service.move(None, "pallet-7", at(12, 12))

    assert moved.entity.source == "assets"  # the connector stays its owner
    assert xy(moved.entity) == (12, 12)

    # After a restart, the connector brings the pallet back without a position: it gets its own.
    again = World(sessions, accepts={"assets"})
    assert await again.service.load() == 0
    follower = asyncio.create_task(again.service.follow())
    try:
        again.ingestor.ingest(EntityPatch(id="pallet-7", source="assets", kind="pallet"))
        for _ in range(50):
            if xy(again.store.get("pallet-7")) is not None:
                break
            await asyncio.sleep(0.01)
        assert xy(again.store.get("pallet-7")) == (12, 12)
    finally:
        follower.cancel()


async def test_only_manual_entities_are_edited_or_deleted(world: World) -> None:
    world.ingestor.ingest(EntityPatch(id="pallet-7", source="assets", kind="pallet"))

    with pytest.raises(NotFoundError, match="no manual entity"):
        await world.service.update(None, "pallet-7", status="x")
    with pytest.raises(NotFoundError):
        await world.service.move(None, "nothing", at(1, 1))
