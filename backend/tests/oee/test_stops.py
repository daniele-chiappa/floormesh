"""Stops one by one (ADR-0055): noted as they begin and end, their reason for all their
time, given afterwards by someone who may operate the view."""

import uuid

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.oee.engine import PLANNED, OeeEngine
from floormesh.oee.stops import InMemoryStops, PostgresStops, Stop, StopNote, StopsSink
from floormesh.storage.tables import OeeStopRow
from tests.oee.test_engine import at, bench, engine, producing, seconds

Sessions = async_sessionmaker[AsyncSession]


def notes(oee: OeeEngine) -> list[tuple[str, str | None]]:
    return [(n.what, n.reason) for n in oee.take_notes()]


def test_stops_are_noted_as_they_begin_are_said_why_and_end() -> None:
    oee = engine()
    oee.observe(bench("running"), at(8))
    oee.observe(bench("stopped"), at(8, 10))
    stop = oee.current_stop("wb-1")
    assert stop is not None
    assert stop[1] == at(8, 10)
    oee.observe(bench("stopped", reason="quality"), at(8, 15))
    oee.observe(bench("running"), at(8, 20))
    assert oee.current_stop("wb-1") is None
    oee.observe(bench("stopped", reason="material"), at(8, 30))
    oee.forget("wb-1", at(8, 40))
    assert notes(oee) == [
        ("began", None),
        ("reason", "quality"),
        ("ended", None),
        ("began", "material"),
        ("ended", None),
    ]


def test_a_reason_said_during_a_stop_is_all_its_time() -> None:
    oee = engine()
    oee.observe(bench("stopped"), at(8))
    oee.tick(at(8, 5))
    oee.observe(bench("stopped", reason="quality"), at(8, 5))
    oee.tick(at(8, 15))
    assert seconds(oee.take()) == {
        (PLANNED, 8): 900,
        ("oee.stop", 8): 0,  # moved
        ("oee.stop.quality", 8): 900,
    }


def test_a_reason_given_to_the_stop_going_on() -> None:
    oee = engine()
    oee.observe(bench("stopped"), at(8))
    stop = oee.current_stop("wb-1")
    assert stop is not None
    oee.take_notes()
    assert not oee.give_reason("wb-1", uuid.uuid4(), "tooling", "operator", at(8, 5))
    assert oee.give_reason("wb-1", stop[0], "tooling", "operator", at(8, 5))
    oee.observe(bench("stopped"), at(8, 6))  # its source says none: the one given stays
    oee.tick(at(8, 10))
    assert seconds(oee.take()) == {
        (PLANNED, 8): 600,
        ("oee.stop", 8): 0,
        ("oee.stop.tooling", 8): 600,
    }
    [given] = oee.take_notes()
    assert (given.what, given.reason, given.given_by) == ("reason", "tooling", "operator")


def test_the_time_of_a_stop_that_ended_moves_to_its_reason() -> None:
    oee = engine()
    oee.move("wb-1", "workbench", at(8, 50), at(9, 10), "oee.stop", "oee.stop.material")
    assert seconds(oee.take()) == {
        ("oee.stop", 8): -600,
        ("oee.stop.material", 8): 600,
        ("oee.stop", 9): -600,
        ("oee.stop.material", 9): 600,
    }


def test_a_short_stop_s_reason_moves_nothing() -> None:
    oee = engine(producing(micro_stop="5m"))
    oee.observe(bench("stopped"), at(8))
    oee.tick(at(8, 1))
    oee.observe(bench("stopped", reason="material"), at(8, 2))  # still short
    oee.observe(bench("running"), at(8, 3))
    assert seconds(oee.take()) == {(PLANNED, 8): 180, ("oee.run", 8): 180, ("oee.micro", 8): 180}


async def check_sink(sink: StopsSink) -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    await sink.apply(
        [
            StopNote("began", first, "wb-1", at(8)),
            StopNote("reason", first, "wb-1", at(8, 5), "quality", "source"),
            StopNote("ended", first, "wb-1", at(8, 10)),
            StopNote("began", second, "wb-1", at(9), "material"),
        ]
    )
    stops = await sink.of("wb-1", at(7), 10)
    assert [(s.id, s.reason, s.given_by, s.ended_at) for s in stops] == [
        (second, "material", "source", None),
        (first, "quality", "source", at(8, 10)),
    ]
    assert [s.id for s in await sink.of("wb-1", at(8, 30), 10)] == [second]  # ended before
    assert [s.id for s in await sink.between(at(8), at(8, 30), ["wb-1"])] == [first]
    assert await sink.get(first) is not None
    assert await sink.close_open(at(10)) == 1
    closed = await sink.get(second)
    assert closed is not None
    assert closed.ended_at == at(10)
    third = Stop(uuid.uuid4(), "wb-2", at(6), at(6, 30), "tooling", "source", at(6))
    await sink.add([third, third])  # a demo's past: kept once
    assert [s.id for s in await sink.between(at(6), at(7), ["wb-2"])] == [third.id]
    assert await sink.prune(at(8, 30)) == 2  # as old as the hourly totals: those ended
    assert (await sink.get(first), await sink.get(third.id)) == (None, None)


async def test_stops_kept_in_memory() -> None:
    await check_sink(InMemoryStops())


async def test_stops_kept_in_the_database(sessions: Sessions) -> None:
    async with sessions() as session:
        await session.execute(delete(OeeStopRow))
        await session.commit()
    await check_sink(PostgresStops(sessions))
