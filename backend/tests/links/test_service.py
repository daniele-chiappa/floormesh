"""Cables of the workspace (ADR-0021): stored as intent, routed from where their ends are."""

import itertools
import json
import math
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.events import EntityUpdated, LinkRemoved, LinkUpdated
from floormesh.core.ingest import Ingestor
from floormesh.core.links import LinkEndpoint, LinkSpec
from floormesh.core.state import EntityStore
from floormesh.core.zones import ZoneEngine
from floormesh.links.service import LinkService
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.manifest import SiteManifest
from floormesh.mapping.scene import FloorScene
from floormesh.storage.tables import AuditEntry, Link
from floormesh.views.errors import ConflictError, InvalidError, NotFoundError, StaleRevisionError
from tests.support import pos

NOW = datetime(2026, 9, 27, 12, tzinfo=UTC)


class World:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.bus = EventBus()
        self.store = EntityStore()
        self.ingestor = Ingestor(
            store=self.store, bus=self.bus, zones=ZoneEngine(), clock=lambda: NOW
        )
        self.events = self.bus.subscribe(LinkUpdated, LinkRemoved, name="test")
        self.service = LinkService(sessions, self.store, self.bus, clock=lambda: NOW)

    def put(
        self,
        entity_id: str,
        kind: str,
        x: float | None = None,
        y: float = 0,
        floor: str = "A1",
        **fields: Any,
    ) -> None:
        patch: dict[str, Any] = {"id": entity_id, "source": "manual", "kind": kind, **fields}
        if x is not None:
            patch["position"] = pos(x, y, floor=floor)
        result = self.ingestor.ingest(EntityPatch.model_validate(patch))
        assert result.outcome != "rejected", result.reason

    def published(self) -> list[tuple[str, str, float]]:
        return [
            (e.type, e.link.id, e.length if isinstance(e, LinkUpdated) else 0)
            for e in self.events.drain()
            if isinstance(e, LinkUpdated | LinkRemoved)
        ]


def cable(**fields: Any) -> LinkSpec:
    data = {
        "id": "uplink-ap-05",
        "a": {"entity": "SW-A1", "port": "ge-0/0/5"},
        "b": {"entity": "AP-05"},
    }
    return LinkSpec.model_validate({**data, "kind": "ethernet", **fields})


@pytest.fixture
async def world(sessions: async_sessionmaker[AsyncSession]) -> World:
    world = World(sessions)
    world.put("CAB-A", "cabinet", 0, 0)
    world.put("SW-A1", "switch", parent="CAB-A")  # inside the cabinet: no position of its own
    world.put("AP-05", "access_point", 10, 0)
    await world.service.load()
    return world


async def test_a_cable_is_stored_audited_routed_and_announced(
    world: World, sessions: async_sessionmaker[AsyncSession]
) -> None:
    record = await world.service.create(None, cable(route={"waypoints": [{"at": [5, 0, 3]}]}))

    assert record.revision == 1
    assert [p for s in record.route.segments for p in s.points] == [
        (0, 0, 0),
        (5, 0, 3),
        (10, 0, 0),
    ]
    assert record.route.length == pytest.approx(2 * (25 + 9) ** 0.5, abs=1e-3)
    assert world.published() == [("link.updated", "uplink-ap-05", record.route.length)]
    assert [r.spec.id for r in world.service.of_entity("AP-05")] == ["uplink-ap-05"]
    assert world.service.of_entity("CAB-A") == []  # an end is the switch, not its cabinet
    async with sessions() as session:
        row = await session.get(Link, ("default", "uplink-ap-05"))
        assert row is not None
        assert (row.a_entity, row.b_entity, row.source) == ("SW-A1", "AP-05", "manual")
        actions = (await session.scalars(select(AuditEntry.action))).all()
        assert list(actions) == ["link.create"]

    with pytest.raises(ConflictError):
        await world.service.create(None, cable())
    with pytest.raises(InvalidError, match="no entity"):
        await world.service.create(None, cable(id="x", b={"entity": "nothing"}))
    world.put("p-1", "person", 1, 1)
    with pytest.raises(InvalidError, match="people"):
        await world.service.create(None, cable(id="y", b={"entity": "p-1"}))


async def test_routes_follow_ends_and_the_containers_they_are_in(world: World) -> None:
    await world.service.create(None, cable())
    world.published()

    world.put("AP-05", "access_point", 30, 0)  # dragged 20 m further
    world.put("CAB-A", "cabinet", 0, 4)  # the switch's cabinet moves too
    world.put("AP-05", "access_point", 30, 0, status="online")  # not a move: nothing to do
    for event in world.bus.subscribe(name="x").drain():
        world.service.touch(event)
    assert world.service.flush() == []  # nothing marked yet: follow() drains the bus
    service_events = world.service._events
    assert service_events is not None
    for event in service_events.drain():
        world.service.touch(event)
    assert world.service.flush() == ["uplink-ap-05"]
    route = world.service.get("uplink-ap-05").route  # type: ignore[union-attr]
    assert route.segments[0].points == ((0, 4, 0), (30, 0, 0))
    assert world.published() == [("link.updated", "uplink-ap-05", route.length)]
    assert world.service.flush() == []

    world.ingestor.remove("AP-05", source="manual")
    for event in service_events.drain():
        world.service.touch(event)
    world.service.flush()
    dangling = world.service.get("uplink-ap-05").route  # type: ignore[union-attr]
    assert (dangling.segments, dangling.problem) == ((), "dangling")


async def test_revisions_protect_edits_and_the_database_is_the_source(
    world: World, sessions: async_sessionmaker[AsyncSession]
) -> None:
    await world.service.create(None, cable())
    updated = await world.service.update(None, cable(status="planned"), expected_revision=1)
    assert (updated.revision, updated.spec.status) == (2, "planned")
    with pytest.raises(StaleRevisionError):
        await world.service.update(None, cable(status="faulty"), expected_revision=1)
    with pytest.raises(NotFoundError):
        await world.service.update(None, cable(id="nope"))

    again = LinkService(sessions, world.store, world.bus)
    assert await again.load() == 1
    assert again.get("uplink-ap-05").spec.status == "planned"  # type: ignore[union-attr]

    with pytest.raises(StaleRevisionError):
        await world.service.delete(None, "uplink-ap-05", expected_revision=1)
    world.published()
    await world.service.delete(None, "uplink-ap-05", expected_revision=2)
    assert world.service.get("uplink-ap-05") is None
    assert world.published() == [("link.removed", "uplink-ap-05", 0)]
    async with sessions() as session:
        assert (await session.scalars(select(Link))).all() == []


def floor_with_a_door() -> FloorScene:
    """20 by 10 m, cut in two by a wall at x = 10 with a door from y = 7 to 8."""
    features = [
        {
            "type": "Feature",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[0, 0], [20, 0], [20, 10], [0, 10], [0, 0]]],
            },
            "properties": {"layer": "floor", "generator": "floor", "id": "hall"},
        },
        *(
            {
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": line},
                "properties": {"layer": "walls", "generator": "wall", "id": f"w{i}"},
            }
            for i, line in enumerate([[[10, 0], [10, 7]], [[10, 8], [10, 10]]])
        ),
    ]
    data = json.dumps({"type": "FeatureCollection", "features": features}).encode()
    manifest = SiteManifest.model_validate(
        {"site": "s", "floors": [{"id": "A1", "sources": [{"file": "sketch/A1.geojson"}]}]}
    )
    return SitePipeline().build(manifest, {"sketch/A1.geojson": data}).floors["A1"].scene


async def test_automatic_routes_use_the_floor_and_only_the_legs_that_moved_again(
    world: World,
) -> None:
    world.put("SW-A1", "switch", 2, 2, parent=None)
    world.put("AP-05", "access_point", 18, 2)
    world.service.set_floors({"A1": floor_with_a_door()})
    spec = cable(route={"mode": "auto", "waypoints": [{"at": [15, 5, 0]}]})
    record = await world.service.create(None, spec)

    points = [p[:2] for p in record.route.segments[0].points]
    assert points[0] == (2, 2)
    assert points[-1] == (18, 2)
    assert (15, 5) in points
    assert any(9.5 < x < 10.5 and 7 <= y <= 8 for x, y in points)  # through the door
    assert record.route.length > math.dist((2, 2), (15, 5)) + math.dist((15, 5), (18, 2))

    graph = world.service._graph("A1", 0.1)
    assert graph is not None
    calls: list[tuple[float, float]] = []
    plan = graph.plan

    def counted(a: tuple[float, float], b: tuple[float, float], **options: Any) -> Any:
        calls.append(b)
        return plan(a, b, **options)

    graph.plan = counted  # type: ignore[method-assign]
    world.put("AP-05", "access_point", 18, 3)
    service_events = world.service._events
    assert service_events is not None
    for event in service_events.drain():
        world.service.touch(event)
    assert world.service.flush() == ["uplink-ap-05"]
    assert calls == [(18, 3)]  # the leg to the access point only: the first one is kept
    moved = world.service.get("uplink-ap-05")
    assert moved is not None
    assert moved.route.segments[0].points[-1] == (18, 3, 0)

    pinned = await world.service.update(
        None, cable(route={**spec.route.model_dump(), "pinned": True})
    )
    assert [p[:2] for p in pinned.route.segments[0].points] == [(2, 2), (15, 5), (18, 3)]


async def test_a_cable_to_another_floor_rises_where_it_leaves(world: World) -> None:
    world.put("SW-A1", "switch", 2, 2, parent=None)
    world.put("AP-05", "access_point", 18, 2, floor="A2")
    below = floor_with_a_door()
    above = below.model_copy(
        update={"floor": below.floor.model_copy(update={"id": "A2", "elevation": 4.0})}
    )
    world.service.set_floors({"A1": below, "A2": above})
    record = await world.service.create(None, cable(route={"mode": "auto"}))

    downstairs, upstairs = record.route.segments
    assert (downstairs.floor, downstairs.points) == ("A1", ((2, 2, 0), (2, 2, 0)))
    assert upstairs.floor == "A2"
    assert (upstairs.points[0], upstairs.points[-1]) == ((2, 2, 0), (18, 2, 0))
    assert any(9.5 < x < 10.5 and 7 <= y <= 8 for x, y, _ in upstairs.points)  # the door above
    on_a2 = sum(math.dist(p, q) for p, q in itertools.pairwise(upstairs.points))
    assert record.route.length == pytest.approx(on_a2 + 4.0, abs=1e-3)  # and the riser


async def test_a_route_frozen_as_built_keeps_its_points_and_trays(world: World) -> None:
    world.put("SW-A1", "switch", 2, 1, parent=None)
    world.put("AP-05", "access_point", 18, 1)
    manifest = SiteManifest.model_validate(
        {"site": "s", "floors": [{"id": "A1", "sources": [{"file": "sketch/A1.geojson"}]}]}
    )
    sketch = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[0, 0], [20, 0], [20, 10], [0, 10], [0, 0]]],
                },
                "properties": {"layer": "floor", "generator": "floor", "id": "hall"},
            },
            {
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": [[2, 5], [18, 5]]},
                "properties": {"layer": "trays", "generator": "tray", "id": "T1"},
            },
        ],
    }
    data = json.dumps(sketch).encode()
    scene = SitePipeline().build(manifest, {"sketch/A1.geojson": data}).floors["A1"].scene
    world.service.set_floors({"A1": scene})
    record = await world.service.create(None, cable(route={"mode": "auto", "prefer": "trays"}))
    assert [s.tray for s in record.route.segments] == [None, "T1", None]

    pinned = await world.service.pin(None, "uplink-ap-05", expected_revision=1)
    assert pinned.revision == 2
    assert (pinned.spec.route.pinned, pinned.spec.route.mode) == (True, "straight")
    assert pinned.route == record.route  # the same route, now as waypoints
    # Up at the switch, into the tray, along it (in T1), out above the access point.
    assert [(w.at, w.tray) for w in pinned.spec.route.waypoints] == [
        ((2, 1, 3.05), None),
        ((2, 5, 3.05), None),
        ((18, 5, 3.05), "T1"),
        ((18, 1, 3.05), None),
    ]

    with pytest.raises(InvalidError, match="no wall 'T1'"):  # trays are not walls to follow
        world.service.follow_walls(
            LinkEndpoint(entity="SW-A1"), LinkEndpoint(entity="AP-05"), ["T1"], 0.1
        )


def slot_height(device: Entity, _: Entity) -> float | None:
    """10 cm a slot, for the test."""
    slot = device.attributes.get("slot")
    return 0.1 * slot if isinstance(slot, int) else None


async def test_a_cable_starts_at_the_slot_of_the_device_in_its_cabinet(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    world = World(sessions)
    world.service = LinkService(
        sessions,
        world.store,
        world.bus,
        clock=lambda: NOW,
        heights=slot_height,
    )
    world.put("CAB-A", "cabinet", 0, 0)
    world.put("SW-A1", "switch", parent="CAB-A", attributes={"slot": 12})
    world.put("AP-05", "access_point", 10, 0)
    await world.service.load()
    record = await world.service.create(None, cable())
    assert record.route.segments[0].points[0] == (0, 0, 1.2)  # at its slot, 1.2 m up

    events = world.bus.subscribe(EntityUpdated, name="moves")
    world.put("SW-A1", "switch", parent="CAB-A", attributes={"slot": 3})
    for event in events.drain():
        world.service.touch(event)
    assert world.service.flush() == ["uplink-ap-05"]  # its slot changed: so did its cable
    moved = world.service.get("uplink-ap-05")
    assert moved is not None
    assert moved.route.segments[0].points[0] == (0, 0, 0.3)
