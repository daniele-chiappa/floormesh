"""Sirens sounded by alarms (ADR-0027): which, with which tone, silenced, out of order."""

from typing import Any

import pytest
from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.alarms.config import AlarmsFile
from floormesh.alarms.sirens import FAULT_RULE, SirenController, fault_rule
from floormesh.connectors.base import CommandOutcome
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.events import SirenFault
from tests.alarms.test_engine import MONDAY_9, Site, rule
from tests.support import FakeClock, pos

POLICY = AlarmsFile.model_validate(
    {"sirens": {"tones": {"urgent": "evacuation", "high": "intermittent"}, "answer_within": "5s"}}
)
SIRENS = {"SIR-A": 5, "SIR-B": 25, "SIR-Y": 70}  # in cell-1, in cell-2, in the yard


class Sirens:
    def __init__(self, site: Site) -> None:
        self.site = site
        self.told: list[tuple[str, str, dict[str, JsonValue]]] = []
        self.broken: set[str] = set()
        self.mute: set[str] = set()
        """Sirens that take commands and do nothing."""

        self.controller = SirenController(
            site.engine,
            site.bus,
            site.store,
            membership=site.zones.membership,
            places=lambda: site.tree,
            placed=lambda entity: None,
            config=lambda: POLICY,
            command=self.command,
            clock=site.clock,
        )
        self.faults = site.bus.subscribe(SirenFault, name="faults")
        for siren, x in SIRENS.items():
            self.sound(siren, "off", x)

    def sound(self, siren: str, sound: str, x: float | None = None) -> None:
        x = SIRENS[siren] if x is None else x
        self.site.ingestor.ingest(
            EntityPatch.model_validate(
                {"id": siren, "source": "sim", "kind": "siren", "position": pos(x, 1),
                 "attributes": {"sound": sound}}
            )
        )  # fmt: skip

    async def command(
        self, entity: Entity, name: str, args: dict[str, JsonValue], role: str | None = None
    ) -> tuple[CommandOutcome, str | None]:
        assert role == "horn"
        self.told.append((entity.id, name, args))
        if entity.id in self.broken:
            return "timed_out", None
        if entity.id not in self.mute:
            self.sound(entity.id, str(args["tone"]) if name == "activate" else "off")
        return "done", None

    async def after(self, seconds: float) -> list[str]:
        """Steps of the engine and the sirens: the `alarm.*` and `siren.*` events."""
        events = []
        for _ in range(int(seconds)):
            events += await self.site.after(1)
            await self.controller.step(self.site.clock())
            await self.controller.settle()
            events += [e.type for e in self.site.published.drain()]
            events += [e.type for e in self.faults.drain()]
        return events

    def taken(self) -> list[tuple[str, str, JsonValue]]:
        told, self.told = self.told, []
        return [(siren, name, args.get("tone")) for siren, name, args in told]


@pytest.fixture
def sirens(sessions: async_sessionmaker[AsyncSession]) -> Sirens:
    assert POLICY.sirens is not None
    policy = POLICY.sirens
    return Sirens(Site(sessions, FakeClock(MONDAY_9), system_rules=lambda: [fault_rule(policy)]))


def hot(**fields: Any) -> Any:
    return rule(priority="urgent", **fields)


async def test_an_alarm_sounds_the_sirens_of_its_nearest_place_until_acknowledged(
    sirens: Sirens,
) -> None:
    site = sirens.site
    await site.start(hot())
    site.report("s-1", temp=60)  # in cell-1
    assert await sirens.after(1) == ["alarm.raised"]
    assert sirens.taken() == [("SIR-A", "activate", "evacuation")]  # cell-1's only
    assert await sirens.after(3) == []
    assert sirens.taken() == []  # it sounds: nothing more to tell
    (alarm,) = site.engine.open
    acked = await site.alarms.change(alarm.id, "acknowledged", site.clock(), acknowledged=True)
    site.engine.changed(acked)
    assert await sirens.after(1) == []
    assert sirens.taken() == [("SIR-A", "silence", None)]
    assert await sirens.after(2) == []
    assert sirens.taken() == []


async def test_place_alarms_sound_the_sirens_in_the_place_and_under_it(sirens: Sirens) -> None:
    site = sirens.site
    await site.start(
        rule(id="crowded", title="Crowded", scope="place", levels=["department"],
             when="people >= 1", priority="high")
    )  # fmt: skip
    site.report("p-1", kind="person", x=35)  # in the assembly, in no cell
    assert await sirens.after(1) == ["alarm.raised"]
    assert sorted(sirens.taken()) == [
        ("SIR-A", "activate", "intermittent"),
        ("SIR-B", "activate", "intermittent"),
    ]
    site.ingestor.remove("p-1", source="sim")
    assert await sirens.after(1) == ["alarm.returned", "alarm.closed"]
    assert sorted(sirens.taken()) == [("SIR-A", "silence", None), ("SIR-B", "silence", None)]


async def test_the_most_pressing_alarm_gives_the_tone(sirens: Sirens) -> None:
    site = sirens.site
    await site.start(
        hot(),
        rule(id="warm", title="Warm", when="attributes.temp > 30", priority="high"),
        rule(id="mild", title="Mild", when="attributes.temp > 20", priority="medium"),
    )
    site.report("s-1", temp=40)
    assert await sirens.after(1) == ["alarm.raised"] * 2
    assert sirens.taken() == [("SIR-A", "activate", "intermittent")]  # medium: no sound
    site.report("s-1", temp=60)
    assert await sirens.after(1) == ["alarm.raised"]
    assert await sirens.after(2) == []  # the urgent one's tone, at once
    assert sirens.taken() == [("SIR-A", "activate", "evacuation")]


async def test_silenced_by_hand_and_sounding_again_when_active_again(sirens: Sirens) -> None:
    site = sirens.site
    await site.start(hot(latched=True))
    site.report("s-1", temp=60)
    await sirens.after(1)
    assert sirens.taken() == [("SIR-A", "activate", "evacuation")]
    (alarm,) = site.engine.open
    async with site.engine.lock:
        silenced = await site.alarms.change(
            alarm.id, "silenced", site.clock(), silenced_at=site.clock()
        )
        site.engine.changed(silenced)
    await sirens.after(1)
    assert sirens.taken() == [("SIR-A", "silence", None)]
    site.report("s-1", temp=20)
    assert await sirens.after(1) == ["alarm.returned"]  # latched: open
    site.report("s-1", temp=70)
    assert await sirens.after(1) == ["alarm.reactivated"]  # active again: sounds again
    assert sirens.taken() == [("SIR-A", "activate", "evacuation")]


async def test_a_siren_that_does_not_answer_is_an_alarm(sirens: Sirens) -> None:
    site = sirens.site
    await site.start(hot())
    sirens.broken.add("SIR-A")
    site.report("s-1", temp=60)
    events = await sirens.after(1)
    assert events == ["alarm.raised", "siren.fault"]
    assert await sirens.after(1) == ["alarm.raised"]  # its own alarm, next step
    faults = [o for o in site.engine.open if o.rule == FAULT_RULE]
    assert [(o.subject, o.priority, o.message) for o in faults] == [
        ("SIR-A", "high", "SIR-A did not activate: no answer")
    ]
    assert await sirens.after(58) == []  # left alone a minute (and its alarm sounds none)
    assert sirens.taken() == [("SIR-A", "activate", "evacuation")]
    assert await sirens.after(1) == ["siren.fault"]  # told again: still broken
    sirens.broken.clear()
    sirens.taken()
    assert await sirens.after(60) == []
    assert sirens.taken() == [("SIR-A", "activate", "evacuation")]  # it works now


async def test_a_siren_must_report_what_it_was_told(sirens: Sirens) -> None:
    site = sirens.site
    await site.start(hot())
    sirens.mute.add("SIR-A")  # takes the command, never sounds
    site.report("s-1", temp=60)
    assert await sirens.after(5) == ["alarm.raised"]
    assert await sirens.after(1) == ["siren.fault"]  # 5 s to report it
    assert await sirens.after(1) == ["alarm.raised"]
    faults = [o.message for o in site.engine.open if o.rule == FAULT_RULE]
    assert faults == ["SIR-A did not activate: it reports off, not evacuation"]


async def test_sirens_sounding_already_are_taken_as_they_are(sirens: Sirens) -> None:
    site = sirens.site
    await site.start(hot())
    sirens.sound("SIR-A", "evacuation")  # from before a restart
    site.report("s-1", temp=60)
    await sirens.after(2)
    assert sirens.taken() == []
    site.report("s-1", temp=20)
    await sirens.after(1)
    assert sirens.taken() == [("SIR-A", "silence", None)]


async def test_without_a_policy_no_siren_sounds(sirens: Sirens) -> None:
    site = sirens.site
    controller = SirenController(
        site.engine, site.bus, site.store, membership=site.zones.membership,
        places=lambda: site.tree, placed=lambda entity: None, config=AlarmsFile,
        command=sirens.command, clock=site.clock,
    )  # fmt: skip
    await site.start(hot())
    site.report("s-1", temp=60)
    await site.after(1)
    await controller.step(site.clock())
    assert sirens.taken() == []


async def test_without_a_place_with_sirens_those_of_the_floor_sound(sirens: Sirens) -> None:
    site = sirens.site
    await site.start(hot())
    site.report("s-1", x=50, temp=60)  # between the assembly and the yard: in no place
    await sirens.after(1)
    assert sorted(sirens.taken()) == [
        ("SIR-A", "activate", "evacuation"),
        ("SIR-B", "activate", "evacuation"),
        ("SIR-Y", "activate", "evacuation"),
    ]


async def test_an_evacuation_sounds_every_siren(sirens: Sirens) -> None:
    site = sirens.site
    evacuating = True
    controller = SirenController(
        site.engine, site.bus, site.store, membership=site.zones.membership,
        places=lambda: site.tree, placed=lambda entity: None, config=lambda: POLICY,
        command=sirens.command, clock=site.clock, evacuating=lambda: evacuating,
    )  # fmt: skip
    await site.start(hot())
    await controller.step(site.clock())
    await controller.settle()
    assert sorted(sirens.taken()) == [
        ("SIR-A", "activate", "evacuation"),
        ("SIR-B", "activate", "evacuation"),
        ("SIR-Y", "activate", "evacuation"),
    ]
    await controller.step(site.clock())  # they report it: told
    evacuating = False
    await controller.step(site.clock())
    await controller.settle()
    assert sorted(sirens.taken()) == [
        ("SIR-A", "silence", None),
        ("SIR-B", "silence", None),
        ("SIR-Y", "silence", None),
    ]
