"""The history read back from PostgreSQL (ADR-0023): the rows around an instant."""

from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.history import HistorySample
from floormesh.core.recorders import EventRow, StateRow
from floormesh.core.timeline import states_of
from floormesh.storage import history
from floormesh.storage.history import PostgresHistoryReader, PostgresHistorySink, PostgresRecords
from tests.support import at, pos


def state(entity_id: str, t: float, op: str, **data: object) -> StateRow:
    return StateRow(entity_id, at(t), "agv", op, dict(data))  # type: ignore[arg-type]


async def test_states_from_the_last_keyframe_positions_and_events(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    records = PostgresRecords(sessions)
    await records.write_states(
        [
            state("a", 0, "full", status="idle", attributes={"battery": 90}),
            state("a", 100, "change", attributes={"battery": 80}),
            state("a", 700, "full", status="moving", attributes={"battery": 70}),
            state("a", 750, "change", status="error"),
            state("a", 1300, "change", status="idle"),  # after the instant
            state("b", 0, "full", status="idle", attributes={}),  # its keyframe is too old
            state("c", 610, "full", status="idle", attributes={}),
            state("c", 620, "removed"),
        ]
    )
    await records.write_events(
        [
            EventRow(
                at(5), "zone.entered", "a", "agv", "press-area", {"zone": {"id": "press-area"}}
            ),
            EventRow(at(6), "door.forced", "bay-1", "sectional_door", None, {"status": "forced"}),
            EventRow(at(900), "zone.exited", "a", "agv", "press-area", {}),
        ]
    )
    await PostgresHistorySink(sessions).write(
        [
            HistorySample(entity_id="a", kind="agv", position=pos(1, 1, t=780)),
            HistorySample(entity_id="a", kind="agv", position=pos(2, 1, t=790)),
            HistorySample(entity_id="a", kind="agv", position=pos(3, 1, t=900)),
            HistorySample(entity_id="b", kind="agv", position=pos(9, 9, t=0)),  # too old
        ]
    )
    reader = PostgresHistoryReader(sessions)

    rows = await reader.states_at(at(1000))
    # From each entity's last keyframe within 10 minutes: not b's, 1000 s old.
    assert [(r.entity_id, r.ts, r.op) for r in rows] == [
        ("a", at(700), "full"),
        ("a", at(750), "change"),
        ("c", at(610), "full"),
        ("c", at(620), "removed"),
    ]
    states = states_of(rows)
    assert states["a"][1]["status"] == "error"
    assert "c" not in states  # removed then
    assert [(r.entity_id, r.ts) for r in await reader.states_between(at(700), at(1300))] == [
        ("a", at(750)),
        ("a", at(1300)),
    ]

    [latest] = await reader.positions_at(at(1000))
    assert (latest.entity_id, latest.position.x) == ("a", 3.0)
    assert [s.position.x for s in await reader.positions_at(at(795))] == [2.0]
    between = await reader.positions_between(at(780), at(900), limit=10)
    assert [s.position.x for s in between] == [2.0, 3.0]  # after `since`, up to `until`
    assert len(await reader.positions_between(at(0), at(900), limit=1)) == 1

    events = await reader.events_between(at(0), at(100))
    assert [(e.type, e.entity_id, e.subject) for e in events] == [
        ("zone.entered", "a", "press-area"),
        ("door.forced", "bay-1", None),
    ]
    only = await reader.events_between(at(0), at(1000), ["zone.exited"])
    assert [e.ts for e in only] == [at(900)]


async def test_floor_samples_by_entity_and_thinned(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    await PostgresHistorySink(sessions).write(
        [
            *(
                HistorySample(entity_id="fs-a", kind="agv", position=pos(t, 1, t=t))
                for t in range(10)
            ),
            HistorySample(entity_id="fs-b", kind="agv", position=pos(1, 1, t=3)),
            HistorySample(entity_id="fs-c", kind="agv", position=pos(1, 1, t=3, floor="B1")),
        ]
    )
    reader = PostgresHistoryReader(sessions)
    ids = ["fs-a", "fs-b", "fs-c"]

    every = await reader.floor_samples("A1", at(0), at(9), ids)
    assert [(s.entity_id, s.ts) for s in every][:2] == [("fs-a", at(0)), ("fs-a", at(1))]
    assert [s.entity_id for s in every] == ["fs-a"] * 10 + ["fs-b"]
    thinned = await reader.floor_samples("A1", at(0), at(9), ids, timedelta(seconds=5))
    # The first of each 5 s of each entity.
    assert [(s.entity_id, s.ts, s.x) for s in thinned] == [
        ("fs-a", at(0), 0),
        ("fs-a", at(5), 5),
        ("fs-b", at(3), 1),
    ]
    assert await reader.floor_samples("A1", at(0), at(9), []) == []


async def test_positions_come_back_a_batch_at_a_time_as_they_were_written(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An hour of a fleet is read `BATCH` samples at a time, the server answering others
    between two: all of them, in their order, as written."""
    monkeypatch.setattr(history, "BATCH", 3)
    written = [
        HistorySample(entity_id=f"rb-{i % 2}", kind="agv", position=pos(i, 2, t=i, theta=0.5))
        for i in range(10)
    ]
    sink = PostgresHistorySink(sessions)
    await sink.write(written)
    reader = PostgresHistoryReader(sessions)
    ids = ["rb-0", "rb-1"]

    assert await reader.positions_between(at(-1), at(9), limit=100, entity_ids=ids) == written
    assert await reader.positions_between(at(-1), at(9), limit=7, entity_ids=ids) == written[:7]
    assert await reader.positions_at(at(9), ids) == written[8:]
    by_entity = sorted(written, key=lambda s: (s.entity_id, s.position.ts_source))
    assert await sink.query_many(ids, at(0), at(9), limit=None) == by_entity
    [first] = await sink.query("rb-1", at(0), at(1))
    assert first.position.ts_source.utcoffset() == timedelta(0)
    assert first.position.model_dump() == written[1].position.model_dump()
