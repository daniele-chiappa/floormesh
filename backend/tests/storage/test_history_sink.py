from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.entity import Entity
from floormesh.core.history import HistoryPolicy, HistoryRecorder, HistorySample
from floormesh.storage.history import PostgresHistorySink
from tests.support import FakeClock, at, pos


def sample(entity_id: str, t: float, x: float = 0.0) -> HistorySample:
    return HistorySample(entity_id=entity_id, kind="agv", position=pos(x, 1.5, t=t, theta=0.5))


async def test_write_and_query_round_trip(sessions: async_sessionmaker[AsyncSession]) -> None:
    sink = PostgresHistorySink(sessions)
    await sink.write([sample("a", 10, x=2), sample("a", 0, x=1), sample("b", 5)])

    result = await sink.query("a", at(0), at(10))

    assert result == [sample("a", 0, x=1), sample("a", 10, x=2)]
    assert await sink.query("a", at(1), at(9)) == []


async def test_duplicates_are_ignored(sessions: async_sessionmaker[AsyncSession]) -> None:
    sink = PostgresHistorySink(sessions)
    await sink.write([sample("a", 0)])
    await sink.write([sample("a", 0), sample("a", 1)])
    await sink.write([])

    assert len(await sink.query("a", at(0), at(1))) == 2


async def test_prune_deletes_old_samples(sessions: async_sessionmaker[AsyncSession]) -> None:
    sink = PostgresHistorySink(sessions)
    await sink.write([sample("a", t) for t in (0, 10, 20)])

    assert await sink.prune(at(15)) == 2
    assert [s.position.ts_source for s in await sink.query("a", at(0), at(30))] == [at(20)]


async def test_recorder_flushes_into_postgres(sessions: async_sessionmaker[AsyncSession]) -> None:
    sink = PostgresHistorySink(sessions)
    recorder = HistoryRecorder(sink, HistoryPolicy(), clock=FakeClock())
    for t, x in [(0, 0), (2, 3), (4, 6)]:
        recorder.offer(Entity(id="agv-1", kind="agv", source="sim", position=pos(x, 0, t=t)))

    assert await recorder.flush() == 3
    assert [s.position.x for s in await sink.query("agv-1", at(0), at(10))] == [0, 3, 6]
