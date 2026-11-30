"""What the agent proposes in a live view, carried out once the person says yes (ADR-0073).

The agent's token only reads (ADR-0072). A proposal is checked at once, with the person's
permissions and the state of now, by the checks the services make themselves: what the
person could not carry out never reaches them, and the agent is told why. It then waits,
up to `Settings.agent_proposal_wait`, for the person's answer. On yes it is carried out as
proposed, by the same service as the view's own controls, as the person of that moment
(their permissions read again), under the audit's `via: agent` that the MCP server sets for
the call and the proposal's id. On no, on Stop, or with no answer in time, nothing happens.

One proposal waits at a time in a conversation. Waiting ones live in this process: a
restart ends their turn, and a turn's record reads one left `waiting` as `stopped`.

People of the registry, whom planners assign by name, reach the agent as opaque references
(`who-…`), stable within a conversation: FloorMesh never tells the model their names
(ADR-0072). The card shows the person who asks the names they may see.
"""

import asyncio
import hashlib
import hmac
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import structlog

from floormesh.agent.protocol import (
    MAX_SUMMARY,
    AgentProposal,
    AlarmProposal,
    AssignmentProposal,
    EntityActionProposal,
    PersonRef,
    ProposalStatus,
    ProposedAction,
    ShownOnMap,
    StopReasonProposal,
)
from floormesh.alarms.lifecycle import Acknowledge, AlarmService, Shelve, Unshelve
from floormesh.auth.access import Principal
from floormesh.core.model import ContractModel
from floormesh.core.phrases import Phrase, PhraseValue
from floormesh.core.types import utc_now
from floormesh.live.access import ViewAccess
from floormesh.live.actions import ActionRun, ActionService
from floormesh.oee.service import OeeService, ReasonGiven
from floormesh.people.assignment_service import AssignmentService
from floormesh.people.assignments import Assignment, AssignmentTarget, AssignmentWrite
from floormesh.people.service import PeopleService
from floormesh.storage import audit
from floormesh.views.errors import (
    ConflictError,
    DomainError,
    ForbiddenError,
    InvalidError,
    NotFoundError,
)
from floormesh.widgets.models import ActionField, FieldType, LossCategory, WidgetAction

log = structlog.get_logger(__name__)

PREFIX: Final = "who-"
"""Of a person's reference, as the agent knows them."""

RECENT: Final = 200
"""Proposals that ended kept at hand, for an answer that comes too late."""

FOUND: Final = 10
"""People `find_people` gives at most."""

STOPS: Final = 20
"""Stops without a reason `view_actions` gives at most, the latest first."""

STOPS_BACK: Final = timedelta(days=7)
"""How far back a stop may still be given its reason."""


class OfferedField(ContractModel):
    id: str
    label: str | None
    type: FieldType
    required: bool
    options: tuple[str, ...] = ()
    min: float | None = None
    max: float | None = None


class OfferedAction(ContractModel):
    """An action of the entity's widget the person may run now."""

    id: str
    label: str
    fields: tuple[OfferedField, ...] = ()
    confirm: str | None = None


class StopToExplain(ContractModel):
    """A stop with no reason yet."""

    id: uuid.UUID
    started_at: datetime
    ended_at: datetime | None
    seconds: float


class ReasonOffered(ContractModel):
    id: str
    label: str
    category: LossCategory


class AssignmentHeld(ContractModel):
    """An assignment to the entity, its person as a reference."""

    id: uuid.UUID
    person: PersonRef
    shift: str | None
    date: str | None
    start: datetime
    end: datetime | None


class EntityActions(ContractModel):
    entity: str
    actions: tuple[OfferedAction, ...] = ()
    stops_without_reason: tuple[StopToExplain, ...] = ()
    reasons: tuple[ReasonOffered, ...] = ()
    """What a stop of it may be given."""

    assignments: tuple[AssignmentHeld, ...] = ()
    """Today's and tomorrow's."""


class ShiftOffered(ContractModel):
    """A shift of the view's calendars on a day: what an assignment names (`shift`, `date`)."""

    shift: str
    date: str
    start: datetime
    end: datetime


class ViewActions(ContractModel):
    """What the person you talk with may do in the view, for you to propose."""

    view: str
    on: bool
    """Whether you may propose actions here at all."""

    may: tuple[str, ...]
    """The permissions they have here: `alarms:ack`, `alarms:shelve`, `entities:operate`,
    `assignments:edit`."""

    entity: EntityActions | None = None

    shifts: tuple[ShiftOffered, ...] = ()
    """The view's shifts of today and tomorrow, for whoever may assign."""


class PersonFound(ContractModel):
    """Someone of the registry who matches what the person wrote, as you may name them."""

    person: PersonRef
    department: str | None


type Publish = Callable[[AgentProposal], Awaitable[None]]
"""Tells the conversation's pages a proposal, at each change of its status."""

type _Run = Callable[[Principal], Awaitable[tuple[str, Phrase]]]
"""Carries an action out: what came of it, in English and as a phrase (ADR-0074)."""


class PersonRefs:
    """The registry's people as the agent names them: `who-` and 16 hex digits, an HMAC of
    the conversation and the person, so that the same person is the same reference in a
    conversation and another in the next."""

    def __init__(self, key: bytes, people: PeopleService | None) -> None:
        self._key = hmac.new(key, b"floormesh agent people", hashlib.sha256).digest()
        self._people = people

    def of(self, conversation: uuid.UUID, person: uuid.UUID) -> str:
        digest = hmac.new(self._key, conversation.bytes + person.bytes, hashlib.sha256)
        return PREFIX + digest.hexdigest()[:16]

    def find(self, conversation: uuid.UUID, query: str) -> tuple[PersonFound, ...]:
        """The active people matching what the person wrote, as references."""
        if self._people is None:
            return ()
        return tuple(
            PersonFound(person=self.of(conversation, p.id), department=p.department)
            for p in self._people.matching(query, active=True)[:FOUND]
        )

    def resolve(self, conversation: uuid.UUID, reference: str) -> uuid.UUID | None:
        """The active person behind the reference in this conversation, if any."""
        if self._people is None or not reference.startswith(PREFIX):
            return None
        return next(
            (
                p.id
                for p in self._people.matching(active=True)
                if hmac.compare_digest(self.of(conversation, p.id), reference)
            ),
            None,
        )


@dataclass(frozen=True, slots=True)
class Proposed:
    """How a proposal ended, and how the agent is told of it: the person's words with the
    registry's people as references."""

    proposal: AgentProposal
    told: str
    """What it does, as the agent may read it."""

    outcome: str | None
    """What came of it, as the agent may read it."""


@dataclass(frozen=True, slots=True)
class _Checked:
    text: str
    told: str
    shown: ShownOnMap | None
    run: _Run
    names: tuple[tuple[str, str], ...] = ()
    """Names in what the services may say, and the references the agent knows them by."""
    phrase: Phrase | None = None
    """`text` as a key and values, for the page to write in the person's language."""


@dataclass(eq=False)
class _Waiting:
    conversation: uuid.UUID
    proposal: AgentProposal
    answer: "asyncio.Future[bool | None]"
    """Yes, no, or `None`: the turn was stopped."""


class Proposals:
    def __init__(
        self,
        *,
        principal_of: Callable[[uuid.UUID], Awaitable[Principal | None]],
        access: ViewAccess,
        alarms: AlarmService | None,
        actions: ActionService | None,
        oee: OeeService | None,
        assignments: AssignmentService | None,
        refs: PersonRefs,
        wait: timedelta,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._principal_of = principal_of
        self._access = access
        self._alarms = alarms
        self._actions = actions
        self._oee = oee
        self._assignments = assignments
        self.refs = refs
        self._wait = wait
        self._clock = clock
        self._waiting: dict[uuid.UUID, _Waiting] = {}
        """By conversation."""
        self._checking: set[uuid.UUID] = set()
        """Conversations whose proposal is being checked, before it waits."""
        self._recent: OrderedDict[uuid.UUID, tuple[uuid.UUID, AgentProposal]] = OrderedDict()
        """Proposals that ended, and their conversations, by id."""

    # --- what the gateway and the MCP server ask ----------------------------------------------

    async def propose(
        self,
        *,
        person: uuid.UUID,
        conversation: uuid.UUID,
        view: str,
        action: ProposedAction,
        why: str | None,
        time_zone: str | None,
        publish: Publish,
    ) -> Proposed:
        """Check the action, show it to the person, wait for their answer and carry it out
        on yes. What the person could not carry out raises, with why, and is never shown."""
        if conversation in self._waiting or conversation in self._checking:
            raise ConflictError("a proposal waits for an answer already: one at a time")
        self._checking.add(conversation)
        try:
            principal = await self._person(person)
            checked = await self._check(principal, conversation, view, action, time_zone)
        finally:
            self._checking.discard(conversation)
        now = self._clock()
        proposal = AgentProposal(
            id=uuid.uuid4(),
            action=action,
            text=checked.text,
            phrase=checked.phrase,
            why=why,
            shown=checked.shown,
            until=now + self._wait,
            at=now,
        )
        waiting = _Waiting(conversation, proposal, asyncio.get_running_loop().create_future())
        self._waiting[conversation] = waiting
        try:
            await publish(proposal)
            try:
                answer = await asyncio.wait_for(
                    asyncio.shield(waiting.answer), self._wait.total_seconds()
                )
            except TimeoutError:
                return await self._ended(waiting, checked, "expired", "no answer in time", publish)
            if answer is None:
                return await self._ended(
                    waiting, checked, "stopped", "the turn was stopped", publish
                )
            if not answer:
                return await self._ended(
                    waiting, checked, "declined", "the person said no", publish
                )
            try:
                with audit.through(proposal=str(proposal.id)):
                    outcome, said = await checked.run(await self._person(person))
            except DomainError as error:
                return await self._ended(waiting, checked, "refused", str(error), publish)
            return await self._ended(waiting, checked, "done", outcome, publish, said)
        except asyncio.CancelledError:
            if not waiting.answer.done():
                waiting.answer.set_result(None)
            await self._ended(waiting, checked, "stopped", "the turn was stopped", publish)
            raise
        finally:
            if self._waiting.get(conversation) is waiting:
                del self._waiting[conversation]

    def decide(
        self, conversation: uuid.UUID, proposal: uuid.UUID, yes: bool
    ) -> AgentProposal | None:
        """The person's answer: `None` once taken; the proposal as it is when it waits no
        more (answered already, expired). `NotFoundError` when this process does not know
        it in the conversation (another's, or from before a restart)."""
        waiting = self._waiting.get(conversation)
        if waiting is not None and waiting.proposal.id == proposal:
            if not waiting.answer.done():
                waiting.answer.set_result(yes)
                return None
            return waiting.proposal
        recent = self._recent.get(proposal)
        if recent is None or recent[0] != conversation:
            raise NotFoundError(f"no proposal {proposal} in this conversation")
        return recent[1]

    def stop(self, conversation: uuid.UUID) -> None:
        """The turn is stopped: the proposal waiting in it ends so, carried out never."""
        waiting = self._waiting.get(conversation)
        if waiting is not None and not waiting.answer.done():
            waiting.answer.set_result(None)

    async def abilities(
        self,
        *,
        person: uuid.UUID,
        conversation: uuid.UUID,
        view: str,
        entity: str | None,
        on: bool,
        time_zone: str | None = None,
    ) -> ViewActions:
        """What the person may do in the view, and on the entity: what to propose."""
        principal = await self._person(person)
        live = (await self._access.for_user(principal, view)).view
        may = tuple(
            name
            for name, held in (
                ("alarms:ack", live.can_acknowledge_alarms),
                ("alarms:shelve", live.can_shelve_alarms),
                ("entities:operate", live.can_operate),
                ("assignments:edit", live.can_assign),
            )
            if held
        )
        found = None
        if entity is not None:
            found = await self._of_entity(principal, conversation, view, entity)
        shifts: tuple[ShiftOffered, ...] = ()
        if live.can_assign and self._assignments is not None:
            today = self._clock().astimezone(_zone(time_zone) or UTC).date()
            shifts = tuple(
                ShiftOffered(shift=s.id, date=day.isoformat(), start=s.start, end=s.end)
                for day in (today, today + timedelta(days=1))
                for s in self._assignments.shifts(principal, live, day).shifts
            )
        return ViewActions(view=view, on=on, may=may, entity=found, shifts=shifts)

    def find_people(
        self, conversation: uuid.UUID, can_assign: bool, query: str
    ) -> tuple[PersonFound, ...]:
        if not can_assign:
            raise ForbiddenError("finding people to assign needs the permission assignments:edit")
        if len(query.strip()) < 2:
            raise InvalidError("say at least two letters of who it is")
        return self.refs.find(conversation, query)

    async def can_assign(self, person: uuid.UUID, view: str) -> bool:
        principal = await self._person(person)
        return (await self._access.for_user(principal, view)).view.can_assign

    async def _of_entity(
        self, principal: Principal, conversation: uuid.UUID, view: str, entity: str
    ) -> EntityActions:
        actions = await self._actions.offered(principal, view, entity) if self._actions else ()
        stops: tuple[StopToExplain, ...] = ()
        reasons: tuple[ReasonOffered, ...] = ()
        if self._oee is not None and self._actions is not None:
            try:
                journal = await self._oee.stops(
                    principal, view, entity, since=self._clock() - STOPS_BACK
                )
            except DomainError:
                journal = None  # no OEE for it
            if journal is not None and journal.can_give:
                stops = tuple(
                    StopToExplain(
                        id=s.id, started_at=s.started_at, ended_at=s.ended_at, seconds=s.seconds
                    )
                    for s in journal.stops
                    if s.reason is None
                )[:STOPS]
                reasons = tuple(
                    ReasonOffered(id=r.id, label=r.label, category=r.category)
                    for r in journal.reasons
                )
        held: tuple[AssignmentHeld, ...] = ()
        if self._assignments is not None:
            live = (await self._access.for_user(principal, view)).view
            if live.can_assign:
                now = self._clock()
                running = await self._assignments.between(
                    principal, live, now, now + timedelta(days=1),
                    target=AssignmentTarget(kind="entity", id=entity),
                )  # fmt: skip
                held = tuple(
                    AssignmentHeld(
                        id=a.id,
                        person=self.refs.of(conversation, a.person),
                        shift=a.shift,
                        date=a.date.isoformat() if a.date else None,
                        start=a.start,
                        end=a.end,
                    )
                    for a in running.assignments
                )
        return EntityActions(
            entity=entity,
            actions=tuple(_offered(a) for a in actions),
            stops_without_reason=stops,
            reasons=reasons,
            assignments=held,
        )

    # --- checked at once ----------------------------------------------------------------------

    async def _check(
        self,
        principal: Principal,
        conversation: uuid.UUID,
        view: str,
        action: ProposedAction,
        time_zone: str | None,
    ) -> _Checked:
        zone = _zone(time_zone)
        match action:
            case AlarmProposal():
                return await self._alarm(principal, view, action)
            case EntityActionProposal():
                return await self._entity_action(principal, view, action)
            case StopReasonProposal():
                return await self._stop_reason(principal, view, action, zone)
            case AssignmentProposal():
                return await self._assignment(principal, conversation, view, action, zone)

    async def _alarm(self, principal: Principal, view: str, action: AlarmProposal) -> _Checked:
        alarms = _needed(self._alarms, "alarms")
        occurrence = await alarms.check(principal, view, action.alarm, action.do)
        about = f"the alarm “{occurrence.title}” on {occurrence.subject}"
        note = f", with the note “{action.note}”" if action.note else ""
        params: dict[str, str | int] = {"title": occurrence.title, "subject": occurrence.subject}
        if action.note:
            params["note"] = action.note
        match action.do:
            case "acknowledge":
                text = f"Acknowledge {about}{note}"
            case "silence":
                text = f"Silence the sirens of {about}{note}"
            case "shelve":
                text = f"Shelve {about} for {_duration(action.duration)}{note}"
                params["minutes"] = _minutes(action.duration)
            case "unshelve":
                text = f"Take {about} back from the shelf{note}"
        phrase = Phrase(key=f"alarm.{action.do}", params=_summaries(params))
        shown = (
            ShownOnMap(entities=(occurrence.subject,), note=occurrence.title[:300])
            if occurrence.subject_type != "place"
            else None
        )

        async def run(person: Principal) -> tuple[str, Phrase]:
            match action.do:
                case "acknowledge":
                    done = await alarms.acknowledge(
                        person, view, action.alarm, Acknowledge(note=action.note)
                    )
                    if done.closed_at:
                        return "acknowledged, and closed", Phrase(key="done.acknowledgedClosed")
                    return "acknowledged", Phrase(key="done.acknowledged")
                case "silence":
                    await alarms.silence(person, view, action.alarm, Unshelve(note=action.note))
                    return "its sirens silenced", Phrase(key="done.silenced")
                case "shelve":
                    shelve = Shelve(duration=action.duration or timedelta(0), note=action.note)
                    done = await alarms.shelve(person, view, action.alarm, shelve)
                    until = done.shelved_until
                    if until is None:  # shelved for no time: as good as not
                        return "shelved", Phrase(key="done.shelvedNow")
                    return (
                        f"shelved until {until:%Y-%m-%d %H:%M} UTC",
                        Phrase(key="done.shelved", params={"until_at": _iso(until)}),
                    )
                case "unshelve":
                    await alarms.unshelve(person, view, action.alarm, Unshelve(note=action.note))
                    return "taken back from the shelf", Phrase(key="done.unshelved")

        return _Checked(text, text, shown, run, phrase=phrase)

    async def _entity_action(
        self, principal: Principal, view: str, action: EntityActionProposal
    ) -> _Checked:
        actions = _needed(self._actions, "actions")
        body = ActionRun(fields=action.fields)
        checked = await actions.check(principal, view, action.entity, action.action, body)
        named = {f.id: f.label or f.id for f in checked.action.fields}
        values = ", ".join(
            f"{named.get(key, key)}: {value}"
            for key, value in checked.values.items()
            if value is not None
        )
        name = checked.shown.attributes.get("name")
        on = name if isinstance(name, str) else action.entity
        text = f"{checked.action.label} on {on}"
        text += f" ({values})" if values else ""
        if checked.action.confirm:
            text += f". {checked.action.confirm}"
        params: dict[str, str | int] = {"action": checked.action.label, "entity": on}
        if values:
            params["values"] = values
        if checked.action.confirm:
            params["confirm"] = checked.action.confirm
        phrase = Phrase(key="entity.action", params=_summaries(params))

        async def run(person: Principal) -> tuple[str, Phrase]:
            done = await actions.run(person, view, action.entity, action.action, body)
            match done.outcome:
                case "done":
                    return "done", Phrase(key="done.done")
                case "accepted":
                    return "accepted by the device, not done yet", Phrase(key="done.accepted")
                case "refused":
                    raise ConflictError("the device refused it")
                case "timed_out":
                    raise ConflictError("the device did not answer in time")

        shown = ShownOnMap(entities=(action.entity,))
        return _Checked(text[:300], text[:300], shown, run, phrase=phrase)

    async def _stop_reason(
        self, principal: Principal, view: str, action: StopReasonProposal, zone: ZoneInfo | None
    ) -> _Checked:
        oee = _needed(self._oee, "OEE")
        body = ReasonGiven(reason=action.reason)
        checked = await oee.check_reason(principal, view, action.entity, action.stop, body)
        if checked.stop.reason is not None:
            raise ConflictError(f"the stop has a reason already: {checked.stop.reason}")
        began = _when(checked.stop.started_at, zone)
        text = f"Give the stop of {action.entity} that began {began} the reason “{checked.label}”"
        phrase = Phrase(
            key="stop.reason",
            params=_summaries(
                {
                    "entity": action.entity,
                    "began_at": _iso(checked.stop.started_at),
                    "reason": checked.label,
                }
            ),
        )

        async def run(person: Principal) -> tuple[str, Phrase]:
            await oee.give_reason(person, view, action.entity, action.stop, body)
            said = Phrase(key="done.reasonGiven", params=_summaries({"reason": checked.label}))
            return f"the stop's reason is {checked.label}", said

        shown = ShownOnMap(entities=(action.entity,))
        return _Checked(text, text, shown, run, phrase=phrase)

    async def _assignment(
        self,
        principal: Principal,
        conversation: uuid.UUID,
        view: str,
        action: AssignmentProposal,
        zone: ZoneInfo | None,
    ) -> _Checked:
        assignments = _needed(self._assignments, "assignments")
        grant = await self._access.for_user(principal, view)
        if action.do == "end" and action.assignment is not None:
            ending = await assignments.check_end(grant.view, action.assignment)
            ref = self.refs.of(conversation, ending.person)
            when = _span(ending, zone)
            text = f"End the assignment of {ending.person_name} to {ending.target.id} {when}"
            told = f"End the assignment of {ref} to {ending.target.id} {when}"
            assignment_id = action.assignment

            async def end(person: Principal) -> tuple[str, Phrase]:
                live = (await self._access.for_user(person, view)).view
                await assignments.end(person, live, assignment_id, revision=None)
                return "the assignment ended", Phrase(key="done.unassigned")

            return _Checked(
                text,
                told,
                _target_shown(ending),
                end,
                ((ending.person_name, ref),),
                phrase=_assignment_phrase("unassign", ending),
            )
        if action.person is None or action.target is None:
            raise InvalidError("to assign, a person and a target")
        person_id = self.refs.resolve(conversation, action.person)
        if person_id is None:
            raise InvalidError(f"no one active in the registry is {action.person}")
        write = AssignmentWrite(
            person=person_id,
            target=action.target,
            shift=action.shift,
            date=action.date,
            start=action.start,
            end=action.end,
        )
        planned = assignments.check_create(grant.view, write)
        when = _span(planned, zone)
        text = f"Assign {planned.person_name} to {planned.target.id} {when}"
        told = f"Assign {action.person} to {planned.target.id} {when}"

        async def assign(person: Principal) -> tuple[str, Phrase]:
            live = (await self._access.for_user(person, view)).view
            await assignments.create(person, live, write)
            return "assigned", Phrase(key="done.assigned")

        return _Checked(
            text,
            told,
            _target_shown(planned),
            assign,
            ((planned.person_name, action.person),),
            phrase=_assignment_phrase("assign", planned),
        )

    # --- helpers ------------------------------------------------------------------------------

    async def _person(self, user_id: uuid.UUID) -> Principal:
        """The person as they are now: their permissions read again."""
        person = await self._principal_of(user_id)
        if person is None or person.password_change_required:
            raise ForbiddenError("the person may no longer act here")
        return person

    async def _ended(
        self,
        waiting: _Waiting,
        checked: _Checked,
        status: ProposalStatus,
        outcome: str,
        publish: Publish,
        said: Phrase | None = None,
    ) -> Proposed:
        proposal = waiting.proposal = replace_proposal(
            waiting.proposal, status=status, outcome=outcome[:300], outcome_phrase=said
        )
        self._recent[proposal.id] = (waiting.conversation, proposal)
        while len(self._recent) > RECENT:
            self._recent.popitem(last=False)
        try:
            await publish(proposal)
        except Exception:  # the pages may be gone: the agent is told all the same
            log.exception("a proposal's end could not be told", proposal=str(proposal.id))
        told = outcome
        for name, ref in checked.names:
            if name:
                told = told.replace(name, ref)
        return Proposed(proposal, checked.told, told)


def _offered(action: WidgetAction) -> OfferedAction:
    return OfferedAction(
        id=action.id,
        label=action.label,
        fields=tuple(_field(f) for f in action.fields),
        confirm=action.confirm,
    )


def _field(field: ActionField) -> OfferedField:
    return OfferedField(
        id=field.id,
        label=field.label,
        type=field.type,
        required=field.required,
        options=field.options,
        min=field.min,
        max=field.max,
    )


def replace_proposal(proposal: AgentProposal, **changes: object) -> AgentProposal:
    return proposal.model_copy(update=changes)


def _needed[T](service: T | None, what: str) -> T:
    if service is None:
        raise ConflictError(f"this instance has no {what}")
    return service


def _zone(name: str | None) -> ZoneInfo | None:
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def _when(at: datetime, zone: ZoneInfo | None) -> str:
    if zone is None:
        return f"at {at:%Y-%m-%d %H:%M} UTC"
    return f"at {at.astimezone(zone):%Y-%m-%d %H:%M}"


def _span(assignment: Assignment, zone: ZoneInfo | None) -> str:
    if assignment.shift is not None and assignment.date is not None:
        return f"for the {assignment.shift} shift of {assignment.date:%Y-%m-%d}"
    start = _when(assignment.start, zone).removeprefix("at ")
    end = _when(assignment.end, zone).removeprefix("at ") if assignment.end else None
    return f"from {start} to {end}" if end else f"from {start}, until further notice"


def _iso(at: datetime) -> str:
    """A time for a phrase: ISO 8601, in UTC."""
    return f"{at.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}"


def _minutes(duration: timedelta | None) -> int:
    return int((duration or timedelta(0)).total_seconds() // 60)


def _summaries(params: Mapping[str, str | int]) -> dict[str, PhraseValue]:
    """A phrase's values within a summary's length (titles and notes may be long)."""
    return {k: v[:MAX_SUMMARY] if isinstance(v, str) else v for k, v in params.items()}


def _assignment_phrase(verb: str, assignment: Assignment) -> Phrase:
    """`assign.…` or `unassign.…`: by a shift of a day, from a time to another, or open."""
    params: dict[str, str | int] = {
        "person": assignment.person_name or "",
        "target": assignment.target.id,
    }
    if assignment.shift is not None and assignment.date is not None:
        params |= {"shift": assignment.shift, "date": f"{assignment.date:%Y-%m-%d}"}
        return Phrase(key=f"{verb}.shift", params=_summaries(params))
    params["start_at"] = _iso(assignment.start)
    if assignment.end is None:
        return Phrase(key=f"{verb}.open", params=_summaries(params))
    params["end_at"] = _iso(assignment.end)
    return Phrase(key=f"{verb}.span", params=_summaries(params))


def _duration(duration: timedelta | None) -> str:
    minutes = int((duration or timedelta(0)).total_seconds() // 60)
    hours, minutes = divmod(minutes, 60)
    if hours and minutes:
        return f"{hours} h {minutes} min"
    return f"{hours} h" if hours else f"{minutes} min"


def _target_shown(assignment: Assignment) -> ShownOnMap | None:
    if assignment.target.kind == "entity":
        return ShownOnMap(entities=(assignment.target.id,))
    return None
