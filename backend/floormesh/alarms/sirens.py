"""Sirens sounded by alarms (ADR-0027).

With a `sirens` policy in `alarms.yaml`, an alarm active, unacknowledged, not
shelved and not silenced by hand sounds the sirens of its place, with its
priority's tone: the nearest place, from the alarm's subject up, that has
sirens (the entity's work centre, else its department...), or else those of
its floor (a site without places has all its sirens there). A siren sounds the
tone of the most pressing alarm that wants it, and is silenced once none does:
acknowledged, returned, shelved or silenced. Each second the controller
compares what the alarms want with what it told the sirens, and tells them the
difference; it only silences sirens it sounded (one sounded by hand stays).

A siren is told through its connector (a fixture through its `horn` device),
and must then report the sound (or the silence) within `answer_within`. One
that refuses, does not answer or does not report it is out of order: a
`siren.fault` event, which FloorMesh's own rule `siren-fault` makes an alarm
(latched, of `fault_priority`); it is left alone for `retry_after`, then told
again. Alarms of that rule sound no siren.
"""

import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

import structlog

from floormesh.alarms.config import AlarmsFile, SirenPolicy
from floormesh.alarms.engine import AlarmEngine
from floormesh.alarms.models import PRIORITIES, AlarmOccurrence, AlarmRuleSpec
from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity
from floormesh.core.events import SirenFault
from floormesh.core.places import PlaceTree
from floormesh.core.state import EntityStore
from floormesh.live.actions import CommandSender

log = structlog.get_logger(__name__)

FAULT_RULE: Final = "siren-fault"
HORN: Final = "horn"
"""The role of a siren fixture's device (`sources: "horn:SIR-1"`)."""

OFF: Final = "off"
EVACUATION: Final = "evacuation"
SETTLE: Final = timedelta(seconds=30)


def fault_rule(policy: SirenPolicy) -> AlarmRuleSpec:
    """FloorMesh's own rule: a siren out of order is an alarm."""
    return AlarmRuleSpec.model_validate(
        {
            "id": FAULT_RULE,
            "title": "A siren does not answer",
            "priority": policy.fault_priority,
            "scope": "event",
            "kinds": list(policy.kinds),
            "on": "siren.fault",
            "latched": True,
            "clear_after": "10m",
            "message": "{id} did not {event.command}: {event.reason}",
        }
    )


@dataclass(slots=True)
class _Siren:
    told: str | None = None
    """What it was last told and did: a tone, or `off`; `None`: nothing, or unknown."""

    busy: asyncio.Task[None] | None = None
    asked: str = ""
    """The last command it took."""

    expect: str | None = None
    """What it must report, by `deadline`."""

    deadline: datetime | None = None
    left_alone_until: datetime | None = None


class SirenController:
    def __init__(
        self,
        engine: AlarmEngine,
        bus: EventBus,
        entities: EntityStore,
        *,
        membership: Callable[[str], frozenset[str]],
        places: Callable[[], PlaceTree],
        placed: Callable[[Entity], Entity | None],
        config: Callable[[], AlarmsFile],
        command: CommandSender,
        clock: Callable[[], datetime],
        evacuating: Callable[[], bool] = lambda: False,
    ) -> None:
        """`evacuating`: an evacuation is under way (ADR-0028), every siren sounds it."""
        self._evacuating = evacuating
        self._engine = engine
        self._bus = bus
        self._entities = entities
        self._membership = membership
        self._places = places
        self._placed = placed
        self._config = config
        self._command = command
        self._clock = clock
        self._sirens: dict[str, _Siren] = {}

    # --- what alarms want --------------------------------------------------------------

    def _where(self, entity: Entity) -> Entity:
        return (self._placed(entity) if entity.position is None else entity) or entity

    def _places_of(self, entity: Entity, tree: PlaceTree) -> frozenset[str]:
        return tree.holding(self._membership(self._where(entity).id))

    def _floor_of(self, occurrence: AlarmOccurrence, tree: PlaceTree) -> str | None:
        if occurrence.subject_type == "place":
            subject = occurrence.subject
            return tree.zone(subject).floor if subject in tree.places else None
        entity = self._entities.get(occurrence.subject)
        position = self._where(entity).position if entity is not None else None
        floor = position.floor if position is not None else occurrence.data.get("floor")
        return floor if isinstance(floor, str) else None

    def _subject_places(self, occurrence: AlarmOccurrence, tree: PlaceTree) -> list[str]:
        """The places of what an alarm is about, the nearest first."""
        if occurrence.subject_type == "place":
            subject = occurrence.subject
            return [subject, *tree.ancestors(subject)] if subject in tree.places else []
        entity = self._entities.get(occurrence.subject)
        if entity is not None:
            holding = self._places_of(entity, tree)
        else:
            was_in = occurrence.data.get("zones")
            zones = [z for z in was_in if isinstance(z, str)] if isinstance(was_in, list) else []
            holding = tree.holding(zones)
        return sorted(holding, key=lambda p: (-len(tree.ancestors(p)), p))

    def wanted(self, policy: SirenPolicy, now: datetime) -> dict[str, str]:
        """The tone each siren should sound now (those not listed: none)."""
        tree = self._places()
        found = [e for e in self._entities.snapshot() if e.kind in policy.kinds]
        if self._evacuating():
            return {e.id: EVACUATION for e in found}
        sirens = {e.id: self._places_of(e, tree) for e in found}
        floors = {e.id: p.floor for e in found if (p := self._where(e).position) is not None}
        wanted: dict[str, tuple[int, str]] = {}
        for occurrence in self._engine.open:
            tone = policy.tones.get(occurrence.priority)
            if tone is None or occurrence.rule == FAULT_RULE:
                continue
            if not occurrence.active or occurrence.acknowledged or occurrence.silenced_at:
                continue
            if occurrence.shelved_until is not None and occurrence.shelved_until > now:
                continue
            rank = PRIORITIES.index(occurrence.priority)
            for siren in self._sirens_for(occurrence, tree, sirens, floors):
                if siren not in wanted or rank < wanted[siren][0]:
                    wanted[siren] = (rank, tone)
        return {siren: tone for siren, (_, tone) in wanted.items()}

    def _sirens_for(
        self,
        occurrence: AlarmOccurrence,
        tree: PlaceTree,
        sirens: dict[str, frozenset[str]],
        floors: dict[str, str],
    ) -> list[str]:
        """The sirens of the nearest place with some, else those of the subject's floor."""
        for place in self._subject_places(occurrence, tree):
            found = [siren for siren, held in sirens.items() if place in held]
            if found:
                return found
        floor = self._floor_of(occurrence, tree)
        return [siren for siren, at in floors.items() if floor is not None and at == floor]

    # --- telling the sirens ------------------------------------------------------------

    async def step(self, now: datetime) -> None:
        """Tell the sirens what alarms want of them, and check they did it."""
        policy = self._config().sirens
        if policy is None:
            return
        wanted = self.wanted(policy, now)
        for siren_id, state in self._sirens.items():
            if state.expect is None or state.busy is not None:
                continue
            entity = self._entities.get(siren_id)
            reported = entity.attributes.get("sound") if entity is not None else None
            if reported == state.expect:
                state.told, state.expect, state.deadline = state.expect, None, None
            elif state.deadline is not None and now >= state.deadline:
                reason = f"it reports {reported or 'nothing'}, not {state.expect}"
                self._fault(policy, siren_id, state, state.asked, reason, now)
        for entity in self._entities.snapshot():
            if entity.kind not in policy.kinds:
                continue
            state = self._sirens.setdefault(entity.id, _Siren())
            if state.busy is not None or state.expect is not None:
                continue
            if state.left_alone_until is not None and now < state.left_alone_until:
                continue
            tone = wanted.get(entity.id)
            if tone is not None and state.told != tone:
                if entity.attributes.get("sound") == tone:
                    state.told = tone  # it already does (after a restart)
                else:
                    self._tell(policy, entity, state, "activate", {"tone": tone}, tone)
            elif tone is None and state.told not in (None, OFF):
                self._tell(policy, entity, state, "silence", {}, OFF)

    def _tell(
        self,
        policy: SirenPolicy,
        siren: Entity,
        state: _Siren,
        name: str,
        args: dict[str, str],
        expect: str,
    ) -> None:
        async def tell() -> None:
            try:
                outcome, message = await self._command(siren, name, dict(args), HORN)
            except Exception as error:  # a connector that takes no commands, a device gone
                outcome, message = "refused", str(error)
            now = self._clock()
            state.busy = None
            if outcome in ("done", "accepted"):
                state.asked, state.expect = name, expect
                state.deadline = now + policy.answer_within
                return
            reason = message or ("no answer" if outcome == "timed_out" else outcome)
            self._fault(policy, siren.id, state, name, reason, now)

        log.info("siren told", siren=siren.id, command=name, **args)
        state.busy = asyncio.create_task(tell(), name=f"siren:{siren.id}")

    def _fault(
        self,
        policy: SirenPolicy,
        siren_id: str,
        state: _Siren,
        command: str,
        reason: str,
        now: datetime,
    ) -> None:
        state.told, state.expect, state.deadline = None, None, None
        state.left_alone_until = now + policy.retry_after
        self._bus.publish(SirenFault(ts=now, entity_id=siren_id, command=command, reason=reason))
        log.warning("siren out of order", siren=siren_id, command=command, reason=reason)

    async def settle(self) -> None:
        """Wait for the commands under way (tests, and stopping)."""
        busy = [s.busy for s in self._sirens.values() if s.busy is not None]
        if busy:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(SETTLE.total_seconds()):
                    await asyncio.gather(*busy)
