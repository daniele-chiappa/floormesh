"""Attendance at time clocks (ADR-0025): badges in and out, who is in, and people's privacy."""

from datetime import timedelta
from typing import Any

from floormesh.core.bus import EventBus
from floormesh.core.entity import EntityPatch
from floormesh.core.events import (
    AttendanceCleared,
    AttendanceClockIn,
    AttendanceClockOut,
    AttendanceRejected,
)
from floormesh.core.ingest import Ingestor
from floormesh.core.places import PlaceTree
from floormesh.core.recorders import EventRecorder, InMemoryRecords
from floormesh.core.state import EntityStore
from floormesh.core.zones import Zone
from floormesh.live.privacy import pseudonym
from floormesh.stations.attendance import AttendanceService
from tests.live.conftest import KEY, live_view
from tests.support import FakeClock, pos


class Site:
    def __init__(self, clock: FakeClock) -> None:
        self.bus = EventBus()
        self.ingestor = Ingestor(store=EntityStore(), bus=self.bus, clock=clock)
        self.attendance = AttendanceService(self.bus, clock=clock)
        self.attendance.start()
        self.events = self.bus.subscribe(
            AttendanceClockIn, AttendanceClockOut, AttendanceRejected, name="test"
        )

    def badge(self, clock_id: str, person: str, at: str, **fields: Any) -> list[str]:
        self.ingestor.ingest(
            EntityPatch.model_validate(
                {
                    "id": clock_id,
                    "source": "map",
                    "kind": "time_clock",
                    "position": pos(1, 1),
                    # A reader tells all of a reading, every time.
                    "attributes": {
                        "last_person": person,
                        "last_at": at,
                        "last_direction": "in",
                        "last_result": "ok",
                        "last_reason": None,
                        **fields,
                    },
                }
            )
        )
        return [e.type for e in self.attendance.step()]


def test_badges_in_and_out(clock: FakeClock) -> None:
    site = Site(clock)
    assert site.badge("tc-1", "badge-17", "07:58", last_direction="in") == ["attendance.clock_in"]
    assert site.badge("tc-2", "badge-4", "08:01", last_direction="in") == ["attendance.clock_in"]
    assert site.attendance.present == {"badge-17": "tc-1", "badge-4": "tc-2"}
    assert site.badge(
        "tc-1", "badge-9", "08:03", last_result="rejected", last_reason="expired"
    ) == ["attendance.rejected"]
    assert site.badge("tc-1", "badge-17", "12:02", last_direction="out") == ["attendance.clock_out"]
    assert site.attendance.present == {"badge-4": "tc-2"}
    # The same reading told again is not a new badge.
    assert site.badge("tc-1", "badge-17", "12:02", last_direction="out") == []
    [first, *_, rejected, _] = site.events.drain()
    assert (first.person, first.entity_id, first.read_at) == ("badge-17", "tc-1", "07:58")  # type: ignore[attr-defined]
    assert isinstance(rejected, AttendanceRejected)
    assert rejected.reason == "expired"


def test_who_is_in_comes_back_from_the_history(clock: FakeClock) -> None:
    site = Site(clock)
    site.attendance.restore(
        [
            AttendanceClockIn(ts=clock(), entity_id="tc-1", person="badge-17", read_at="07:58"),
            AttendanceClockIn(ts=clock(), entity_id="tc-1", person="badge-5", read_at="07:59"),
            AttendanceClockOut(
                ts=clock(), entity_id="tc-1", person="badge-5", direction="out", read_at="09:00"
            ),
        ]
    )
    assert site.attendance.present == {"badge-17": "tc-1"}
    # The clock tells its last reading again after the restart: nothing new.
    assert site.badge("tc-1", "badge-5", "09:00", last_direction="out") == []


def test_a_clock_in_with_no_clock_out_counts_for_16_hours(clock: FakeClock) -> None:
    # A clock-out forgotten would leave someone missing from every roll call.
    site = Site(clock)
    site.badge("tc-1", "badge-17", "07:58")
    started = clock()
    clock.advance(16 * 3600 - 1)
    assert site.attendance.step() == []
    assert site.attendance.since("badge-17") == started

    clock.advance(1)
    [expired] = site.attendance.step()

    assert isinstance(expired, AttendanceCleared)
    assert (expired.person, expired.entity_id, expired.reason) == ("badge-17", "tc-1", "expired")
    assert expired.since == started
    assert site.attendance.present == {}
    assert site.attendance.since("badge-17") is None


def test_after_a_restart_old_clock_ins_expire_and_those_cleared_stay_out(
    clock: FakeClock,
) -> None:
    site = Site(clock)
    yesterday = clock() - timedelta(hours=17)
    site.attendance.restore(
        [
            AttendanceClockIn(ts=yesterday, entity_id="tc-1", person="badge-1", read_at="06:00"),
            AttendanceClockIn(ts=clock(), entity_id="tc-1", person="badge-2", read_at="07:00"),
            AttendanceClockIn(ts=clock(), entity_id="tc-1", person="badge-3", read_at="07:01"),
            AttendanceCleared(ts=clock(), entity_id="tc-1", person="badge-3", reason="by_hand"),
        ]
    )
    assert site.attendance.present == {"badge-1": "tc-1", "badge-2": "tc-1"}

    assert [(e.type, e.person) for e in site.attendance.step()] == [
        ("attendance.cleared", "badge-1")
    ]
    assert site.attendance.present == {"badge-2": "tc-1"}


def test_someone_is_checked_out_by_hand(clock: FakeClock) -> None:
    site = Site(clock)
    site.badge("tc-1", "badge-17", "07:58")

    event = site.attendance.check_out("badge-17", "Ada Coordinator")

    assert event is not None
    assert (event.reason, event.by, event.entity_id) == ("by_hand", "Ada Coordinator", "tc-1")
    assert site.attendance.present == {}
    assert site.attendance.check_out("badge-17", "Ada Coordinator") is None  # not in


def test_present_by_place(clock: FakeClock) -> None:
    site = Site(clock)
    for person in ("a", "b", "c"):
        site.badge("tc-1", person, f"08:0{len(person)}{person}")
    site.badge("tc-2", "d", "08:10")
    square = ((0, 0), (1, 0), (1, 1), (0, 1))
    tree = PlaceTree(
        [
            Zone(id="hall", floor="A1", type="area", shape=square, level="department"),
            Zone(id="gate-a", floor="A1", type="area", shape=square, level="unit", parent="hall"),
        ]
    )
    where = {"tc-1": frozenset({"gate-a"}), "tc-2": frozenset({"hall"}), "tc-3": frozenset()}
    counts = site.attendance.by_place(tree, lambda c: where.get(c, frozenset()), ["tc-1", "tc-2"])
    assert counts == {"gate-a": 3, "hall": 4}


def test_events_name_people_as_views_show_them(clock: FakeClock) -> None:
    data = {"person": "badge-17", "direction": "in"}
    assert live_view("full").event_data("attendance.clock_in", data) == data
    anonymized = live_view("anonymized")
    assert anonymized.event_data("attendance.clock_in", data) == {
        "person": pseudonym(KEY, anonymized.view_id, "badge-17"),
        "direction": "in",
    }
    assert live_view("hidden").event_data("attendance.clock_out", data) == {"direction": "in"}
    assert live_view("hidden").event_data("zone.entered", data) == data  # no people in it


async def test_attendance_is_kept_as_long_as_people_are(clock: FakeClock) -> None:
    records = InMemoryRecords()
    recorder = EventRecorder(records, kind_of=lambda _: "time_clock")
    recorder.offer(AttendanceClockIn(ts=clock(), entity_id="tc-1", person="badge-17"))
    await recorder.flush()
    [row] = records.events
    assert (row.entity_id, row.kind, row.subject) == ("tc-1", "person", None)
