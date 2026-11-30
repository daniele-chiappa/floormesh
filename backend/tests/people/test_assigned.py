"""Who is assigned to what now (ADR-0041): the entities' `assigned` attribute, worked out
when assignments start and end, and given back to an entity that comes back."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from floormesh.core.bus import EventBus
from floormesh.core.entity import EntityPatch
from floormesh.core.events import EntityUpdated
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.people.assigned import AssignedNow
from floormesh.people.assignment_store import Planned, Stored
from tests.support import FakeClock, pos

T0 = datetime(2026, 10, 5, 6, tzinfo=UTC)
ADA, BOB = uuid.UUID(int=1), uuid.UUID(int=2)


def planned(
    person: uuid.UUID, target: str, start: int, end: int | None, kind: str = "entity"
) -> Planned:
    return Planned(
        person_id=person,
        target_kind=kind,
        target_id=target,
        shift=None,
        day=None,
        starts_at=T0 + timedelta(hours=start),
        ends_at=T0 + timedelta(hours=end) if end is not None else None,
        source="manual",
        external_id=None,
    )


class Plans:
    """Assignments, as the store answers about them."""

    def __init__(self, *plans: Planned) -> None:
        self.plans = list(plans)

    async def running(self, at: datetime) -> list[Stored]:
        return [
            Stored(uuid.uuid4(), p, 1, T0, None)
            for p in self.plans
            if p.starts_at <= at and (p.ends_at is None or p.ends_at > at)
        ]

    async def next_change(self, after: datetime) -> datetime | None:
        times = [t for p in self.plans for t in (p.starts_at, p.ends_at) if t and t > after]
        return min(times, default=None)


class Site:
    def __init__(self, plans: Plans) -> None:
        self.clock = FakeClock(T0)
        self.bus = EventBus()
        self.store = EntityStore()
        self.ingestor = Ingestor(store=self.store, bus=self.bus, clock=self.clock)
        self.assigned = AssignedNow(plans, self.ingestor, self.bus, clock=self.clock)  # type: ignore[arg-type]
        for bench in ("wb-1", "wb-2"):
            self.ingestor.ingest(
                EntityPatch(id=bench, source="mes", kind="workbench", position=pos(1, 1))
            )

    def assigned_to(self, entity_id: str) -> object:
        entity = self.store.get(entity_id)
        assert entity is not None
        return entity.attributes.get("assigned")


async def test_people_are_assigned_while_their_assignments_run() -> None:
    site = Site(
        Plans(
            planned(BOB, "wb-1", 0, 8),
            planned(ADA, "wb-1", 0, None),
            planned(ADA, "wb-2", 8, 16),
            planned(BOB, "assembly", 0, 8, kind="place"),
        )
    )
    upcoming = await site.assigned.refresh()
    assert site.assigned_to("wb-1") == [str(ADA), str(BOB)]
    assert site.assigned_to("wb-2") is None
    assert site.assigned.places == {"assembly": (str(BOB),)}
    assert upcoming == T0 + timedelta(hours=8)

    site.clock.advance(8 * 3600)
    assert await site.assigned.refresh() == T0 + timedelta(hours=16)
    assert site.assigned_to("wb-1") == [str(ADA)]  # Bob's shift is over
    assert site.assigned_to("wb-2") == [str(ADA)]
    assert site.assigned.places == {}


async def test_the_bench_s_own_source_keeps_it_and_it_comes_back_with_the_entity() -> None:
    site = Site(Plans(planned(ADA, "wb-1", 0, None)))
    await site.assigned.refresh()
    site.ingestor.ingest(EntityPatch(id="wb-1", source="mes", attributes={"pieces": 3}))
    assert site.assigned_to("wb-1") == [str(ADA)]

    following = asyncio.create_task(site.assigned.follow())
    await asyncio.sleep(0)
    site.ingestor.remove("wb-1", source="mes")
    seen = site.bus.subscribe(EntityUpdated, name="test")
    site.ingestor.ingest(EntityPatch(id="wb-1", source="mes", kind="workbench", position=pos(1, 1)))
    for _ in range(5):
        await asyncio.sleep(0)
    following.cancel()
    assert site.assigned_to("wb-1") == [str(ADA)]
    changes = [e.changed for e in seen.drain() if isinstance(e, EntityUpdated)]
    assert ("attributes",) in changes
