"""The alarm engine (ADR-0027): delays, returns, latching, shifts, events, restarts."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.alarms.engine import AlarmEngine, message_of, place_summaries
from floormesh.alarms.models import AlarmRuleSpec
from floormesh.alarms.store import AlarmStore
from floormesh.core.bus import EventBus
from floormesh.core.entity import EntityPatch
from floormesh.core.events import ALARM_EVENTS, AttendanceRejected, DoorForced
from floormesh.core.expressions import entity_context
from floormesh.core.ingest import Ingestor
from floormesh.core.places import PlaceTree
from floormesh.core.shifts import ShiftCalendar, ShiftsFile
from floormesh.core.state import EntityStore
from floormesh.core.zones import Zone, ZoneEngine
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.registry import WidgetRegistry
from floormesh.yamlio import load_yaml
from tests.live.conftest import EXAMPLES
from tests.support import FakeClock, pos

MONDAY_9 = datetime(2026, 9, 28, 7, 0, tzinfo=UTC)  # 09:00 in Rome
SHIFTS = ShiftCalendar(
    ShiftsFile.model_validate(
        {
            "timezone": "Europe/Rome",
            "calendars": [
                {
                    "id": "production",
                    "places": ["assembly"],
                    "shifts": [{"id": "morning", "start": "06:00", "end": "14:00"}],
                    "stops": [{"id": "break", "start": "10:00", "end": "10:15"}],
                }
            ],
        }
    )
)


def square(id: str, x0: float, x1: float, **fields: Any) -> Zone:
    return Zone.model_validate(
        {
            "id": id,
            "floor": "A1",
            "type": "area",
            "shape": ((x0, 0), (x1, 0), (x1, 20), (x0, 20)),
            **fields,
        }
    )


ZONES = [
    square("assembly", 0, 40, level="department", name="Assembly"),
    square("cell-1", 0, 10, level="work_centre", parent="assembly"),
    square("cell-2", 20, 30, level="work_centre", parent="assembly"),
    square("yard", 60, 80, level="department"),
]


def rule(**fields: Any) -> AlarmRuleSpec:
    return AlarmRuleSpec.model_validate(
        {"id": "hot", "title": "Too hot", "when": "attributes.temp > 50", **fields}
    )


class Site:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], clock: FakeClock, **engine: Any
    ) -> None:
        self.clock = clock
        self.bus = EventBus()
        self.store = EntityStore()
        self.zones = ZoneEngine(ZONES)
        self.tree = PlaceTree(ZONES)
        self.ingestor = Ingestor(store=self.store, bus=self.bus, zones=self.zones, clock=clock)
        self.alarms = AlarmStore(sessions)
        widgets = WidgetEngine(WidgetRegistry.load([EXAMPLES]), self.store, self.bus)
        self.present: dict[str, int] = {}
        self.engine = AlarmEngine(
            self.alarms,
            self.bus,
            self.store,
            widgets,
            membership=self.zones.membership,
            places=lambda: self.tree,
            schedule_of=lambda entity_id: SHIFTS.schedule(
                sorted(self.tree.holding(self.zones.membership(entity_id)))
            ),
            place_schedule=lambda place: SHIFTS.schedule([place, *self.tree.ancestors(place)]),
            present=lambda: self.present,
            **engine,
        )
        self.published = self.bus.subscribe(*ALARM_EVENTS, name="test")

    async def start(self, *rules: AlarmRuleSpec) -> None:
        for spec in rules:
            await self.alarms.create_rule(spec, None)
        await self.engine.load(self.clock())

    def report(self, id: str, x: float = 5, kind: str = "sensor", **attributes: Any) -> None:
        self.ingestor.ingest(
            EntityPatch.model_validate(
                {"id": id, "source": "sim", "kind": kind, "position": pos(x, 5)}
                | ({"attributes": attributes} if attributes else {})
            )
        )

    async def after(self, seconds: float) -> list[str]:
        """Steps one second apart for `seconds`: the `alarm.*` events published."""
        for _ in range(int(seconds)):
            self.clock.advance(1)
            await self.engine.step(self.clock())
        return [e.type for e in self.published.drain()]


@pytest.fixture
def site(sessions: async_sessionmaker[AsyncSession]) -> Site:
    return Site(sessions, FakeClock(MONDAY_9))


def test_messages_fill_in_what_they_name() -> None:
    context = {"id": "wb-1", "metrics": {"vs_shift": 0.62}, "attributes": {}}
    assert message_of("{id} at {metrics.vs_shift} {{x}}", context) == "wb-1 at 0.62 {x}"
    assert message_of("{attributes.order}", context) == "?"
    # A number in a format of its own; anything else as it is.
    ratio = {"id": "wb-1", "metrics": {"vs_shift": 0.4595, "pieces": 12}}
    assert message_of("{id} at {metrics.vs_shift:.0%}", ratio) == "wb-1 at 46%"
    assert message_of("{metrics.vs_shift:.2f} {metrics.pieces:d}", ratio) == "0.46 12"
    assert message_of("{id:.0%} {metrics.pieces:.0%x}", ratio) == "wb-1 ?"
    assert message_of("{metrics.vs_shift:d}", ratio) == "0.4595"  # no int format for a float
    assert message_of(None, context) is None


async def test_raised_after_its_delay_and_returned_after_its_clear_delay(site: Site) -> None:
    await site.start(rule(delay="5s", clear_delay="3s", message="{id} at {attributes.temp}"))
    site.report("s-1", temp=60)
    assert await site.after(4) == []  # not long enough yet
    site.report("s-1", temp=45)
    site.report("s-1", temp=61)  # the delay starts again: it did not hold throughout
    assert await site.after(4) == []
    assert await site.after(1) == ["alarm.raised"]
    (occurrence,) = site.engine.open
    assert (occurrence.subject, occurrence.active, occurrence.message) == ("s-1", True, "s-1 at 61")
    site.report("s-1", temp=40)
    assert await site.after(3) == []
    assert await site.after(1) == ["alarm.returned", "alarm.closed"]
    assert site.engine.open == []
    journal = await site.alarms.journal(occurrence.id)
    assert [e.action for e in journal] == ["raised", "returned"]
    assert (await site.alarms.occurrence(occurrence.id)).closed_at is not None


async def test_one_open_occurrence_per_rule_and_subject(site: Site) -> None:
    await site.start(rule(), rule(id="very-hot", title="Very hot", when="attributes.temp > 80"))
    site.report("s-1", temp=90)
    site.report("s-2", x=25, temp=60)
    assert await site.after(1) == ["alarm.raised"] * 3
    site.report("s-1", temp=95)
    assert await site.after(3) == []
    assert sorted((o.rule, o.subject) for o in site.engine.open) == [
        ("hot", "s-1"),
        ("hot", "s-2"),
        ("very-hot", "s-1"),
    ]


async def test_latched_alarms_wait_to_be_acknowledged(site: Site) -> None:
    await site.start(rule(latched=True))
    site.report("s-1", temp=60)
    assert await site.after(1) == ["alarm.raised"]
    site.report("s-1", temp=20)
    assert await site.after(1) == ["alarm.returned"]  # returned, but open
    (returned,) = site.engine.open
    assert not returned.active
    assert returned.returned_at is not None
    site.report("s-1", temp=70)
    assert await site.after(1) == ["alarm.reactivated"]
    (again,) = site.engine.open
    assert (again.id, again.active, again.returned_at) == (returned.id, True, None)
    # Acknowledged (as the lifecycle will), it closes once returned.
    acked = await site.alarms.change(again.id, "acknowledged", site.clock(), acknowledged=True)
    site.engine.changed(acked)
    site.report("s-1", temp=20)
    assert await site.after(1) == ["alarm.returned", "alarm.closed"]


async def test_what_rules_watch(site: Site) -> None:
    await site.start(
        rule(kinds=["sensor"], places=["cell-1"], tags_any=["oven"], where="attributes.line == 2")
    )
    site.report("s-1", temp=60, line=2)  # no tag
    site.ingestor.ingest(
        EntityPatch.model_validate(
            {"id": "s-2", "source": "sim", "kind": "sensor", "position": pos(5, 5),
             "tags": ["oven"], "attributes": {"temp": 60, "line": 2}}
        )
    )  # fmt: skip
    site.report("s-3", x=25, temp=60, line=2)  # in cell-2
    site.report("p-1", kind="person", temp=60, line=2)
    assert await site.after(1) == ["alarm.raised"]
    assert [o.subject for o in site.engine.open] == ["s-2"]


async def test_in_shift_rules_watch_only_while_their_place_works(site: Site) -> None:
    await site.start(rule(in_shift=True, delay="10s"))
    site.report("s-1", temp=60)  # in assembly, in the morning shift
    site.report("s-9", x=70, temp=60)  # in the yard: no calendar, always working
    assert await site.after(10) == []
    assert await site.after(1) == ["alarm.raised"] * 2
    # The break (10:00 to 10:15): the bench's alarm returns, the yard's stays.
    site.clock.now = MONDAY_9 + timedelta(hours=1)
    assert await site.after(1) == ["alarm.returned", "alarm.closed"]
    assert [o.subject for o in site.engine.open] == ["s-9"]
    # After the break its delay runs again, on the same unchanged reading.
    site.clock.now = MONDAY_9 + timedelta(hours=1, minutes=15)
    assert await site.after(9) == []
    assert await site.after(2) == ["alarm.raised"]


async def test_place_rules_read_the_places_summary(site: Site) -> None:
    await site.start(
        rule(
            id="crowded",
            title="Crowded cell",
            scope="place",
            levels=["work_centre"],
            when="people >= 2 or present > 3",
            message="{id}: {people} people",
        )
    )
    site.report("p-1", kind="person")
    site.report("p-2", kind="person")
    site.report("p-3", x=25, kind="person")
    assert await site.after(1) == ["alarm.raised"]
    (crowded,) = site.engine.open
    assert (crowded.subject, crowded.subject_type, crowded.message) == (
        "cell-1",
        "place",
        "cell-1: 2 people",
    )  # the department has three, but it is no work centre
    site.present = {"cell-2": 4, "assembly": 4}
    site.ingestor.remove("p-2", source="sim")
    assert await site.after(1) == ["alarm.returned", "alarm.closed", "alarm.raised"]
    assert [o.subject for o in site.engine.open] == ["cell-2"]


async def test_the_demo_s_rule_on_electricity_used_out_of_work(site: Site) -> None:
    """The demo plant's `electricity-off-work`: its department's meter drawing 30 kW
    raises nothing in the shift, and an alarm after 5 minutes of the break."""
    demo = EXAMPLES.parent / "sites" / "demo-plant" / "alarm-rules" / "electricity-off-work.yaml"
    await site.start(AlarmRuleSpec.model_validate(load_yaml(demo.read_text(encoding="utf-8"))))
    site.report("M-ASM", x=35, kind="meter", measures="assembly")
    site.ingestor.set_metrics("M-ASM", {"power": 30.0})
    assert await site.after(400) == []  # 09:00, working

    site.clock.now = MONDAY_9 + timedelta(hours=1)  # the break
    assert await site.after(300) == []
    assert await site.after(1) == ["alarm.raised"]
    (occurrence,) = site.engine.open
    assert (occurrence.subject, occurrence.message) == (
        "assembly",
        "Assembly uses 30.0 kW while it does not work",
    )
    site.clock.now = MONDAY_9 + timedelta(hours=1, minutes=15)  # working again
    assert await site.after(61) == ["alarm.returned", "alarm.closed"]


async def test_the_demo_s_rules_on_oee(site: Site) -> None:
    """The demo plant's `oee-low` and `stop-unexplained` (ADR-0055): a machine whose
    shift's OEE stays under 60 % a quarter of an hour; a stop with no reason for ten
    minutes, the alarm returning as soon as it has one."""
    rules = EXAMPLES.parent / "sites" / "demo-plant" / "alarm-rules"
    await site.start(
        *(
            AlarmRuleSpec.model_validate(load_yaml((rules / f"{name}.yaml").read_text("utf-8")))
            for name in ("oee-low", "stop-unexplained")
        )
    )
    site.report("wb-1", x=35, kind="machine")  # (`oee-low` is the presses', not the benches')
    site.ingestor.set_metrics("wb-1", {"oee": 0.55, "unexplained": None})
    assert await site.after(890) == []  # a slow start of the shift does not ring
    assert await site.after(20) == ["alarm.raised"]
    site.ingestor.set_metrics("wb-1", {"oee": 0.55, "unexplained": 599.0})
    assert await site.after(2) == []
    site.ingestor.set_metrics("wb-1", {"oee": 0.55, "unexplained": 600.0})
    assert await site.after(2) == ["alarm.raised"]
    stop = next(o for o in site.engine.open if o.rule == "stop-unexplained")
    assert stop.message == "wb-1 is stopped and nobody has said why"
    site.ingestor.set_metrics("wb-1", {"oee": 0.55, "unexplained": None})  # a reason given
    assert "alarm.returned" in await site.after(2)


def test_place_summaries_add_up_the_tree() -> None:
    zones = ZoneEngine(ZONES)
    store = EntityStore()
    widgets = WidgetEngine(WidgetRegistry.load([EXAMPLES]), store, EventBus())
    ingestor = Ingestor(store=store, bus=EventBus(), zones=zones)
    for id, x, kind in [("wb-1", 5, "workbench"), ("wb-2", 25, "workbench"), ("p-1", 5, "person")]:
        patch = {"id": id, "source": "sim", "kind": kind, "position": pos(x, 5)}
        ingestor.ingest(EntityPatch.model_validate(patch))
    ingestor.set_metrics("wb-1", {"rate": 100.0, "running": 0.5})
    ingestor.set_metrics("wb-2", {"rate": 50.0, "running": 1.0})
    got = place_summaries(PlaceTree(ZONES), store.snapshot(), zones.membership, widgets)
    assert got["assembly"]["entities"] == {"workbench": 2}
    assert got["assembly"]["metrics"] == {"rate": 150.0, "running": 0.75}
    assert (got["cell-1"]["people"], got["cell-2"]["people"], got["yard"]["people"]) == (1, 0, 0)


def test_place_summaries_say_what_places_use_and_whether_they_work() -> None:
    """Meters' power by carrier, a branch once; a rule on electricity out of work."""
    zones = ZoneEngine(ZONES)
    store = EntityStore()
    widgets = WidgetEngine(WidgetRegistry.load([EXAMPLES]), store, EventBus())
    ingestor = Ingestor(store=store, bus=EventBus(), zones=zones)
    for id, x, attributes in [
        ("M-ASM", 35, {"measures": "assembly"}),
        ("M-C1", 36, {"measures": "cell-1", "parent_meter": "M-ASM"}),
        ("M-AIR", 37, {"carrier": "compressed_air", "measures": "assembly"}),
    ]:
        patch = {"id": id, "source": "sim", "kind": "meter", "position": pos(x, 5),
                 "attributes": attributes}  # fmt: skip
        ingestor.ingest(EntityPatch.model_validate(patch))
    ingestor.set_metrics("M-ASM", {"power": 30.0})
    ingestor.set_metrics("M-C1", {"power": 12.0})
    ingestor.set_metrics("M-AIR", {"power": 6.0})
    calendar = ShiftCalendar(
        ShiftsFile.model_validate(
            {
                "timezone": "UTC",
                "calendars": [
                    {"id": "day", "shifts": [{"id": "day", "start": "06:00", "end": "14:00"}]}
                ],
            }
        )
    )

    def summaries(hour: int) -> dict[str, Any]:
        return place_summaries(
            PlaceTree(ZONES), store.snapshot(), zones.membership, widgets,
            place_schedule=lambda _: calendar.schedule(()),
            now=datetime(2026, 10, 7, hour, tzinfo=UTC),
        )  # fmt: skip

    night, day = summaries(22), summaries(9)
    assert night["assembly"]["energy"] == {"electricity": 30.0, "compressed_air": 6.0}
    assert night["cell-1"]["energy"] == {"electricity": 12.0}
    assert "power" not in night["assembly"]["metrics"]  # meters are not added up
    assert (night["assembly"]["shift"], night["assembly"]["working"]) == (None, False)
    assert (day["assembly"]["shift"], day["assembly"]["working"]) == ("day", True)
    off_work = rule(
        id="off-work", title="Electricity out of work", scope="place",
        when="not working and energy.electricity > 20",
        message="{name} uses {energy.electricity} kW out of work",
    )  # fmt: skip
    assert off_work.when is not None
    assert off_work.when.matches(night["assembly"])
    assert not off_work.when.matches(day["assembly"])
    assert not off_work.when.matches(night["yard"])  # no meter: no electricity
    assert message_of(off_work.message, night["assembly"]) == "Assembly uses 30.0 kW out of work"


async def test_event_rules_raise_on_their_events_and_return_after_a_while(site: Site) -> None:
    await site.start(
        rule(
            id="forced",
            title="Door forced",
            scope="event",
            kinds=["door"],
            when=None,
            on="door.forced",
            clear_after="30s",
            priority="urgent",
            message="{id} forced ({event.status})",
        ),
        rule(
            id="rejected",
            title="Badge rejected",
            scope="event",
            when="event.reason == 'expired'",
            on="attendance.rejected",
            message="{id}: {event.reason} ({event.person})",
        ),
    )
    site.ingestor.ingest(
        EntityPatch.model_validate(
            {"id": "door-1", "source": "map", "kind": "door", "position": pos(5, 5)}
        )
    )  # fmt: skip
    site.report("tc-1", kind="time_clock")
    assert await site.after(1) == []

    def forced() -> None:
        site.bus.publish(
            DoorForced(
                ts=site.clock(), entity_id="door-1", kind="door", status="open", previous="closed"
            )
        )

    forced()
    assert await site.after(1) == ["alarm.raised"]
    (occurrence,) = site.engine.open
    assert (occurrence.priority, occurrence.message) == ("urgent", "door-1 forced (open)")
    assert await site.after(20) == []
    forced()  # again: it stays active 30 s from this one
    assert await site.after(25) == []
    assert await site.after(10) == ["alarm.returned", "alarm.closed"]

    def rejected(reason: str) -> None:
        site.bus.publish(
            AttendanceRejected(
                ts=site.clock(), entity_id="tc-1", person="badge-17", direction="in",
                reason=reason,
            )
        )  # fmt: skip

    rejected("unknown")
    assert await site.after(1) == []
    rejected("expired")
    assert await site.after(1) == ["alarm.raised"]
    # Rules never read people: the badge is not in the message.
    assert [o.message for o in site.engine.open] == ["tc-1: expired (?)"]


async def test_rules_out_of_service_close_their_occurrences(site: Site) -> None:
    await site.start(rule(), rule(id="cold", title="Too cold", when="attributes.temp < 0"))
    site.report("s-1", temp=60)
    site.report("s-2", temp=-5)
    assert await site.after(1) == ["alarm.raised"] * 2
    info = await site.alarms.update_rule("hot", rule(enabled=False), None)
    await site.alarms.delete_rule("cold")
    site.engine.set_rules([info])
    assert await site.after(1) == ["alarm.closed"] * 2
    assert site.engine.open == []
    assert site.engine.rules == {}
    occurrences = await site.alarms.occurrences_between(MONDAY_9, site.clock())
    assert sorted((o.rule, o.closed_at is not None) for o in occurrences) == [
        ("cold", True),
        ("hot", True),
    ]
    journal = await site.alarms.journal(occurrences[0].id)
    assert (journal[-1].action, journal[-1].note) == ("closed", "the rule is out of service")


async def test_a_restart_takes_open_occurrences_back(
    sessions: async_sessionmaker[AsyncSession], site: Site
) -> None:
    await site.start(rule(clear_delay="2s"))
    site.report("s-1", temp=60)
    site.report("s-2", temp=60)
    assert await site.after(1) == ["alarm.raised"] * 2
    # Restarted: s-1 reports again soon, still hot; s-2 does not report at all.
    again = Site(sessions, FakeClock(site.clock() + timedelta(seconds=5)))
    await again.engine.load(again.clock())
    assert sorted(o.subject for o in again.engine.open) == ["s-1", "s-2"]
    again.report("s-1", temp=61)
    assert await again.after(30) == []  # nothing raised twice, nothing returned yet
    assert await again.after(35) == ["alarm.returned", "alarm.closed"]  # after the grace
    assert [o.subject for o in again.engine.open] == ["s-1"]


async def test_a_moment_is_enough_without_a_delay(site: Site) -> None:
    await site.start(rule(), rule(id="slow", title="Hot a while", delay="2s"))
    site.report("s-1", temp=60)
    site.report("s-1", temp=20)  # before the engine's step: seen all the same
    assert await site.after(1) == ["alarm.raised"]
    assert await site.after(1) == ["alarm.returned", "alarm.closed"]
    site.report("s-2", temp=60)
    assert await site.after(1) == ["alarm.raised"]
    site.ingestor.remove("s-2", source="sim")  # gone: back to normal
    assert await site.after(1) == ["alarm.returned", "alarm.closed"]
    assert site.engine.open == []


async def test_shelves_end_by_themselves(site: Site) -> None:
    await site.start(rule())
    site.report("s-1", temp=60)
    assert await site.after(1) == ["alarm.raised"]
    (raised,) = site.engine.open
    until = site.clock() + timedelta(seconds=30)
    async with site.engine.lock:  # as the lifecycle does
        shelved = await site.alarms.change(raised.id, "shelved", site.clock(), shelved_until=until)
        site.engine.changed(shelved)
    assert await site.after(29) == []
    assert await site.after(1) == ["alarm.unshelved"]
    (back,) = site.engine.open
    assert back.shelved_until is None
    journal = await site.alarms.journal(back.id)
    assert (journal[-1].action, journal[-1].note) == ("unshelved", "the shelf ended")


async def test_rules_never_read_the_attributes_naming_people(site: Site) -> None:
    await site.start(
        rule(
            kinds=["workbench"],
            when="attributes.phase == 'running'",
            message="{attributes.operator}",
        ),
        rule(id="whom", title="Whom", kinds=["workbench"], when="attributes.operator == 'badge-1'"),
    )
    site.report("wb-1", kind="workbench", phase="running", operator="badge-1")
    assert await site.after(1) == ["alarm.raised"]
    assert [(o.rule, o.message) for o in site.engine.open] == [("hot", "?")]
    workbench = site.store.get("wb-1")
    assert workbench is not None  # the view the others share still has it (DL3)
    assert entity_context(workbench)["attributes"]["operator"] == "badge-1"


def test_entities_know_their_most_pressing_alarm() -> None:
    from floormesh.alarms.engine import entity_alarms
    from floormesh.alarms.models import AlarmOccurrence

    def alarm(n: int, subject: str, priority: str, **fields: Any) -> AlarmOccurrence:
        return AlarmOccurrence.model_validate(
            {"id": f"0192f0f0-0000-7000-8000-00000000000{n}", "rule": f"r{n}", "title": "T",
             "priority": priority, "subject": subject, "subject_type": "entity",
             "active": True, "acknowledged": False, "raised_at": MONDAY_9, **fields}
        )  # fmt: skip

    marks = entity_alarms(
        [
            alarm(1, "s-1", "medium", acknowledged=True),
            alarm(2, "s-1", "urgent", active=False),
            alarm(3, "s-2", "low", shelved_until=MONDAY_9 + timedelta(hours=1)),
            alarm(4, "cell-1", "high", subject_type="place"),
        ],
        MONDAY_9,
    )
    assert {k: v.model_dump() for k, v in marks.items()} == {
        "s-1": {"priority": "urgent", "active": True, "acknowledged": False, "count": 2}
    }
