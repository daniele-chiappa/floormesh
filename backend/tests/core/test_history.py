import asyncio
from collections.abc import Sequence
from datetime import datetime, timedelta

import pytest

from floormesh.core.entity import Entity, Position
from floormesh.core.history import (
    HistoryPolicy,
    HistoryRecorder,
    HistorySample,
    InMemoryHistorySink,
)
from tests.support import FakeClock, at, pos

POLICY = HistoryPolicy(
    min_interval=timedelta(seconds=1),
    min_distance=0.5,
    max_interval=timedelta(seconds=60),
    retention=timedelta(hours=1),
)


def agv(x: float, y: float, *, t: float, floor: str = "A1") -> Entity:
    return Entity(id="agv-1", kind="agv", source="sim", position=pos(x, y, t=t, floor=floor))


class TestPolicy:
    @pytest.mark.parametrize(
        ("previous", "current", "expected"),
        [
            (None, pos(0, 0), True),  # first sample
            (pos(0, 0, t=0), pos(5, 0, t=0.5), False),  # too soon, however far
            (pos(0, 0, t=0), pos(0.4, 0, t=2), False),  # too close
            (pos(0, 0, t=0), pos(0.5, 0, t=2), True),  # exactly min_distance
            (pos(0, 0, t=0), pos(0, 0, t=60), True),  # stationary heartbeat
            (pos(0, 0, t=0), pos(0, 0, t=0.2, floor="B2"), True),  # floor change
            (pos(0, 0, t=0, z=0), pos(0, 0, t=2, z=3), True),  # vertical movement counts
        ],
    )
    def test_should_record(
        self, previous: Position | None, current: Position, expected: bool
    ) -> None:
        assert POLICY.should_record(previous, current) is expected

    def test_without_heartbeat_stationary_entities_are_never_recorded_again(self) -> None:
        policy = HistoryPolicy(max_interval=None)

        assert not policy.should_record(pos(0, 0, t=0), pos(0, 0, t=86_400))


class TestRecorder:
    def test_offer_samples_according_to_the_policy(self) -> None:
        recorder = HistoryRecorder(InMemoryHistorySink(), POLICY)

        taken = [recorder.offer(agv(x, 0, t=t)) for t, x in [(0, 0), (0.5, 1), (1.5, 2), (3, 2.1)]]

        assert taken == [True, False, True, False]
        assert recorder.pending == 2

    def test_entities_without_position_are_skipped(self) -> None:
        recorder = HistoryRecorder(InMemoryHistorySink(), POLICY)

        assert not recorder.offer(Entity(id="s", kind="sensor", source="sim"))

    def test_forget_restarts_sampling(self) -> None:
        recorder = HistoryRecorder(InMemoryHistorySink(), POLICY)
        recorder.offer(agv(0, 0, t=0))

        recorder.forget("agv-1")

        assert recorder.offer(agv(0, 0, t=0.1))

    async def test_flush_writes_batches_and_clears_the_buffer(self) -> None:
        sink = InMemoryHistorySink()
        recorder = HistoryRecorder(sink, POLICY)
        recorder.offer(agv(0, 0, t=0))
        recorder.offer(agv(3, 0, t=2))

        assert await recorder.flush() == 2
        assert await recorder.flush() == 0
        assert [s.position.x for s in await sink.query("agv-1", at(0), at(10))] == [0, 3]
        assert (await sink.query("agv-1", at(1), at(10)))[0].kind == "agv"

    async def test_failed_writes_are_retried_and_the_buffer_stays_bounded(self) -> None:
        class FlakySink(InMemoryHistorySink):
            fail = True

            async def write(self, samples: Sequence[HistorySample]) -> None:
                if self.fail:
                    raise ConnectionError("database down")
                await super().write(samples)

        sink = FlakySink()
        recorder = HistoryRecorder(sink, HistoryPolicy(min_interval=timedelta(0)), max_buffer=3)
        for t in range(3):
            recorder.offer(agv(t, 0, t=t))

        assert await recorder.flush() == 0
        recorder.offer(agv(10, 0, t=10))  # buffer is full: the oldest sample goes
        sink.fail = False

        assert await recorder.flush() == 3
        assert [s.position.x for s in sink.samples] == [1, 2, 10]

    async def test_prune_applies_the_retention(self) -> None:
        sink = InMemoryHistorySink()
        clock = FakeClock(at(3600 + 30))
        recorder = HistoryRecorder(sink, POLICY, clock=clock)
        recorder.offer(agv(0, 0, t=0))
        recorder.offer(agv(5, 0, t=60))
        await recorder.flush()

        assert await recorder.prune() == 1
        assert [s.position.ts_source for s in sink.samples] == [at(60)]

    async def test_run_flushes_periodically_and_on_cancellation(self) -> None:
        sink = InMemoryHistorySink()
        recorder = HistoryRecorder(sink, POLICY, clock=FakeClock(at(0)))
        task = asyncio.create_task(recorder.run(flush_every=0.01))

        recorder.offer(agv(0, 0, t=0))
        await asyncio.sleep(0.05)
        assert len(sink.samples) == 1

        recorder.offer(agv(5, 0, t=5))
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(sink.samples) == 2


async def test_in_memory_query_filters_by_entity_and_time() -> None:
    sink = InMemoryHistorySink()
    sink.samples = [
        HistorySample(entity_id=e, kind="agv", position=pos(0, 0, t=t))
        for e, t in [("a", 20), ("a", 10), ("b", 5), ("a", 0)]
    ]

    result: list[datetime] = [s.position.ts_source for s in await sink.query("a", at(5), at(20))]

    assert result == [at(10), at(20)]


async def test_in_memory_sink_keeps_at_most_max_samples() -> None:
    sink = InMemoryHistorySink(max_samples=2)

    await sink.write(
        [HistorySample(entity_id="a", kind="agv", position=pos(t, 0, t=t)) for t in range(3)]
    )

    assert [s.position.x for s in sink.samples] == [1, 2]
