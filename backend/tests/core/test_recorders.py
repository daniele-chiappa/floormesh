"""Recording states and events (ADR-0023): what is written, and when."""

from datetime import timedelta
from typing import Any

from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.events import DoorForced, LinkRemoved, ZoneEntered, ZoneRef
from floormesh.core.ingest import Ingestor
from floormesh.core.links import LinkEndpoint, LinkSpec
from floormesh.core.recorders import (
    EventRecorder,
    InMemoryRecords,
    StatePolicy,
    StateRecorder,
    StateRow,
    WidgetEventStarted,
    numbers_only,
)
from floormesh.core.state import EntityStore
from floormesh.core.timeline import past_entity, rebuild
from tests.support import FakeClock, at, pos


def agv(**fields: Any) -> Entity:
    return Entity.model_validate(
        {"id": "agv-1", "kind": "agv", "source": "sim", "position": pos(1, 1), **fields}
    )


def recorder(
    clock: FakeClock, records: InMemoryRecords, attributes: frozenset[str] | None = None
) -> StateRecorder:
    return StateRecorder(records, attributes=lambda _: attributes, clock=clock)


async def rows(
    recorder: StateRecorder, records: InMemoryRecords
) -> list[tuple[str, dict[str, Any]]]:
    recorder.collect()
    await recorder.flush()
    written: list[tuple[str, dict[str, Any]]] = [(row.op, row.data) for row in records.states]
    records.states.clear()
    return written


def test_numbers_only_means_the_same_shape() -> None:
    assert numbers_only(-61, -63)
    assert numbers_only([{"ap": "AP-1", "rssi": -60}], [{"ap": "AP-1", "rssi": -58}])
    assert not numbers_only([{"ap": "AP-1", "rssi": -60}], [{"ap": "AP-2", "rssi": -60}])
    # Items with ids in another order are the same items (an AGV's candidates, by signal).
    one = [{"id": "AP-1", "rssi": -60}, {"id": "AP-2", "rssi": -70}]
    other = [{"id": "AP-2", "rssi": -58}, {"id": "AP-1", "rssi": -61}]
    assert numbers_only(one, other)
    assert not numbers_only(one, [{"id": "AP-3", "rssi": -58}, {"id": "AP-1", "rssi": -61}])
    assert not numbers_only(["a", "b"], ["b", "a"])  # no ids: the order counts
    assert not numbers_only([1, 2], [1, 2, 3])
    assert not numbers_only(1, "1")
    assert not numbers_only(True, False)  # booleans are not numbers
    assert numbers_only("idle", "idle")


async def test_a_keyframe_first_then_what_changes(clock: FakeClock) -> None:
    records = InMemoryRecords()
    states = recorder(clock, records)
    states.offer(agv(status="idle", attributes={"battery": 80}, tags=["line-3"]), clock())

    assert await rows(states, records) == [
        (
            "full",
            {
                "source": "sim",
                "status": "idle",
                "tags": ["line-3"],
                "parent": None,
                "attributes": {"battery": 80},
                "metrics": {},
                # Where it is: things that never move still have a position in replays.
                "position": pos(1, 1).model_dump(mode="json"),
            },
        )
    ]

    clock.advance(1)
    states.offer(agv(status="moving", attributes={"battery": 80, "load": "full"}), clock())
    assert await rows(states, records) == [
        ("change", {"status": "moving", "tags": [], "attributes": {"load": "full"}})
    ]
    clock.advance(1)
    states.offer(agv(status="moving", attributes={"load": "full"}), clock())
    assert await rows(states, records) == [("change", {"attributes": {"battery": None}})]


async def test_metrics_are_kept_as_numbers_are_and_come_back(clock: FakeClock) -> None:
    records = InMemoryRecords()
    states = recorder(clock, records)
    states.offer(agv(), clock())
    [(_, keyframe)] = await rows(states, records)
    clock.advance(2)
    states.offer(agv(metrics={"rate": 30.0}), clock())  # a new metric: at once
    [(op, change)] = await rows(states, records)
    assert (op, change) == ("change", {"metrics": {"rate": 30.0}})
    clock.advance(2)
    states.offer(agv(metrics={"rate": 31.0}), clock())  # a number: waits its turn
    assert await rows(states, records) == []
    clock.advance(10)
    [(_, later)] = await rows(states, records)
    assert later == {"metrics": {"rate": 31.0}}
    state = rebuild(
        rebuild(rebuild(None, row("full", keyframe)), row("change", change)), row("change", later)
    )
    assert state is not None
    assert past_entity("agv-1", "agv", state).metrics == {"rate": 31.0}


def row(op: str, data: dict[str, Any]) -> StateRow:
    return StateRow(ts=at(0), entity_id="agv-1", kind="agv", op=op, data=data)  # type: ignore[arg-type]


async def test_numbers_wait_their_turn_other_changes_do_not(clock: FakeClock) -> None:
    records = InMemoryRecords()
    states = recorder(clock, records)
    states.offer(agv(attributes={"battery": 80, "ap": "AP-1"}), clock())
    await rows(states, records)

    for battery in (79, 78, 77):  # every 2 s: numbers only
        clock.advance(2)
        states.offer(agv(attributes={"battery": battery, "ap": "AP-1"}), clock())
        assert await rows(states, records) == []
    clock.advance(4)  # 10 s after the keyframe: the latest value
    assert await rows(states, records) == [("change", {"attributes": {"battery": 77}})]

    clock.advance(1)  # a roaming is written at once, with the numbers changed meanwhile
    states.offer(agv(attributes={"battery": 76, "ap": "AP-2"}), clock())
    assert await rows(states, records) == [
        ("change", {"attributes": {"ap": "AP-2", "battery": 76}})
    ]


async def test_some_entities_keep_their_numbers_more_often(clock: FakeClock) -> None:
    records = InMemoryRecords()
    states = StateRecorder(
        records,
        numbers_every=lambda e: timedelta(seconds=1) if e.kind == "survey_robot" else None,
        clock=clock,
    )
    robot = {"id": "survey-1", "kind": "survey_robot"}
    states.offer(agv(**robot, attributes={"ap_rssi": -60}), clock())
    states.offer(agv(attributes={"battery": 80}), clock())
    await rows(states, records)

    clock.advance(1)
    states.offer(agv(**robot, attributes={"ap_rssi": -70}), clock())
    states.offer(agv(attributes={"battery": 79}), clock())
    assert await rows(states, records) == [("change", {"attributes": {"ap_rssi": -70}})]


async def test_a_keyframe_every_five_minutes_changed_or_not(clock: FakeClock) -> None:
    records = InMemoryRecords()
    states = StateRecorder(records, StatePolicy(keyframe_every=timedelta(minutes=5)), clock=clock)
    states.offer(agv(status="idle"), clock())
    await rows(states, records)

    clock.advance(299)
    assert await rows(states, records) == []
    clock.advance(1)
    written = await rows(states, records)
    assert [op for op, _ in written] == ["full"]
    assert written[0][1]["status"] == "idle"


async def test_only_the_attributes_the_widget_keeps(clock: FakeClock) -> None:
    records = InMemoryRecords()
    states = recorder(clock, records, frozenset({"battery"}))
    states.offer(agv(attributes={"battery": 80, "secret": "x"}), clock())
    written = await rows(states, records)
    assert written[0][1]["attributes"] == {"battery": 80}

    clock.advance(1)
    states.offer(agv(attributes={"battery": 80, "secret": "y"}), clock())
    assert await rows(states, records) == []  # nothing the history keeps changed


async def test_large_attributes_are_left_out_of_a_row(clock: FakeClock) -> None:
    records = InMemoryRecords()
    states = StateRecorder(records, StatePolicy(max_row_bytes=300), clock=clock)
    states.offer(agv(attributes={"battery": 80, "map": "x" * 1000}), clock())

    [(op, data)] = await rows(states, records)
    assert op == "full"
    assert data["attributes"] == {"battery": 80}
    assert data["omitted"] == ["map"]


async def test_removals_and_rows_in_time_order(clock: FakeClock) -> None:
    records = InMemoryRecords()
    states = recorder(clock, records)
    entity = agv(status="idle")
    states.offer(entity, clock())
    states.collect()
    states.offer(agv(status="moving"), clock())  # the same instant: moved on a microsecond
    states.collect()
    states.remove(entity, clock())
    await states.flush()

    assert [row.op for row in records.states] == ["full", "change", "removed"]
    times = [row.ts for row in records.states]
    assert times == sorted(times)
    assert len(set(times)) == 3
    states.remove(agv(id="never-seen"), clock())  # nothing recorded, nothing to remove
    assert states.pending == 0


async def test_the_ingestor_offers_what_is_not_only_a_position(clock: FakeClock) -> None:
    records = InMemoryRecords()
    states = recorder(clock, records)
    ingestor = Ingestor(store=EntityStore(), bus=EventBus(), states=states, clock=clock)

    def patch(**fields: Any) -> None:
        ingestor.ingest(EntityPatch.model_validate({"id": "agv-1", "source": "sim", **fields}))

    patch(kind="agv", position=pos(1, 1), status="idle")
    states.collect()
    patch(position=pos(2, 1, t=1))  # a position alone: the position history's business
    assert states.collect() == 0
    patch(status="moving")
    ingestor.remove("agv-1", source="sim")  # before the next tick: written first anyway
    await states.flush()

    assert [(row.op, row.data.get("status")) for row in records.states] == [
        ("full", "idle"),
        ("change", "moving"),
        ("removed", None),
    ]

    records.states.clear()  # born and gone within one tick: still in the history
    patch(kind="agv", status="idle")
    ingestor.remove("agv-1", source="sim")
    await states.flush()
    assert [row.op for row in records.states] == ["full", "removed"]


async def test_sink_failures_keep_the_rows(clock: FakeClock) -> None:
    class Failing(InMemoryRecords):
        fail = True

        async def write_states(self, rows: Any) -> None:
            if self.fail:
                raise OSError("database away")
            await super().write_states(rows)

    records = Failing()
    states = recorder(clock, records)
    states.offer(agv(), clock())
    states.collect()
    assert await states.flush() == 0
    records.fail = False
    assert await states.flush() == 1


async def test_events_kept_with_their_entity_kind_and_subject(clock: FakeClock) -> None:
    records = InMemoryRecords()
    bus = EventBus()
    events = EventRecorder(records, kind_of={"person-1": "person"}.get)
    events.listen(bus)
    zone = ZoneRef(id="press-area", type="danger", name="Press area")
    bus.publish(ZoneEntered(ts=at(1), entity_id="person-1", zone=zone))
    bus.publish(
        DoorForced(
            ts=at(2), entity_id="bay-1", kind="sectional_door", status="forced", previous="closed"
        )
    )
    link = LinkSpec(
        id="c1", kind="ethernet", a=LinkEndpoint(entity="SW-1"), b=LinkEndpoint(entity="AP-1")
    )
    bus.publish(LinkRemoved(ts=at(3), link=link))
    events.widget_event(
        WidgetEventStarted(
            ts=at(1),
            widget="person",
            rule="danger-zone",
            on="zone.entered",
            entity_id="person-1",
            source=None,
            expires=at(11),
        )
    )

    events.drain()
    assert await events.flush() == 4
    assert [(e.type, e.entity_id, e.kind, e.subject) for e in records.events] == [
        ("widget.event", "person-1", "person", "danger-zone"),
        ("zone.entered", "person-1", "person", "press-area"),
        ("door.forced", "bay-1", "sectional_door", None),
        ("link.removed", None, None, "c1"),
    ]
    assert records.events[1].data["zone"]["id"] == "press-area"
    assert records.events[0].data["expires"] == at(11).isoformat()
