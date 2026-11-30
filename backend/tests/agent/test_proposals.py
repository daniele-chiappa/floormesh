"""What the agent proposes in a live view, carried out on the person's yes (ADR-0073):
the waiting, the answers and who carries it out, with services that only remember."""

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest

from floormesh.agent.proposals import PREFIX, PersonRefs, Proposals
from floormesh.agent.protocol import (
    AgentProposal,
    AlarmProposal,
    AssignmentProposal,
    ProposedAction,
)
from floormesh.auth.access import Principal
from floormesh.people.assignments import Assignment, AssignmentTarget
from floormesh.storage import audit
from floormesh.views.errors import ConflictError, ForbiddenError, NotFoundError

PERSON = uuid.uuid4()
CONVERSATION = uuid.uuid4()
ALARM = uuid.uuid4()
NOW = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


@dataclass
class Alarms:
    """The alarms' service, as far as proposals use it: what it was asked, and as whom."""

    refuse_check: str | None = None
    refuse_run: str | None = None
    hold: asyncio.Event | None = None
    """Checks wait for it, when set."""
    done: list[tuple[str, str | None, dict[str, str]]] = field(default_factory=list)

    async def check(self, principal: Principal, view: str, alarm: uuid.UUID, move: str) -> Any:
        if self.hold is not None:
            await self.hold.wait()
        if self.refuse_check:
            raise ConflictError(self.refuse_check)
        return SimpleNamespace(
            title="Slower than its shift", subject="wb-a2", subject_type="entity"
        )

    async def acknowledge(
        self, principal: Principal, view: str, alarm: uuid.UUID, body: Any
    ) -> Any:
        if self.refuse_run:
            raise ConflictError(self.refuse_run)
        self.done.append((principal.username, body.note, dict(audit._THROUGH.get() or {})))
        return SimpleNamespace(closed_at=None)


@dataclass
class People:
    people: list[Any]

    def matching(self, query: str = "", *, active: bool | None = None) -> list[Any]:
        return [p for p in self.people if active is None or p.active == active]


@dataclass
class Assignments:
    planned: list[Any] = field(default_factory=list)

    def check_create(self, view: Any, write: Any) -> Assignment:
        if write.person is None:
            raise ConflictError("nobody")
        return Assignment(
            id=uuid.UUID(int=0), person=write.person, person_name="Mario Rossi",
            target=write.target, shift="morning", date=NOW.date(), start=NOW, end=None,
            source="manual", external_id=None, revision=0, updated_at=NOW, updated_by=None,
        )  # fmt: skip

    async def create(self, principal: Principal, view: Any, write: Any) -> None:
        raise ConflictError("Mario Rossi is assigned elsewhere then")


class Access:
    async def for_user(self, principal: Principal, view: str) -> Any:
        return SimpleNamespace(view=SimpleNamespace())


def proposals(
    alarms: Alarms,
    *,
    wait: float = 5.0,
    who: list[Principal | None] | None = None,
    assignments: Assignments | None = None,
    people: People | None = None,
) -> Proposals:
    asked = iter(who or [])

    async def principal_of(user: uuid.UUID) -> Principal | None:
        assert user == PERSON
        return next(asked, Principal(user_id=PERSON, username="planner", display_name="P"))

    return Proposals(
        principal_of=principal_of,
        access=cast(Any, Access()),
        alarms=cast(Any, alarms),
        actions=None,
        oee=None,
        assignments=cast(Any, assignments),
        refs=PersonRefs(b"key", cast(Any, people)),
        wait=timedelta(seconds=wait),
        clock=lambda: NOW,
    )


class Pages:
    """What the conversation's pages were told, in order."""

    def __init__(self) -> None:
        self.told: list[AgentProposal] = []
        self.first = asyncio.Event()

    async def __call__(self, proposal: AgentProposal) -> None:
        self.told.append(proposal)
        self.first.set()


def acknowledge(note: str | None = "On my way") -> ProposedAction:
    return AlarmProposal(alarm=ALARM, do="acknowledge", note=note)


async def propose(service: Proposals, pages: Pages, action: ProposedAction | None = None) -> Any:
    return await service.propose(
        person=PERSON, conversation=CONVERSATION, view="production",
        action=action or acknowledge(), why="It has been open for 20 minutes.",
        time_zone="Europe/Rome", publish=pages,
    )  # fmt: skip


async def answered(service: Proposals, pages: Pages, yes: bool | None) -> Any:
    """Propose, and once the pages have it answer yes, no, or stop the turn (`None`)."""
    task = asyncio.create_task(propose(service, pages))
    await pages.first.wait()
    proposal = pages.told[0]
    if yes is None:
        service.stop(CONVERSATION)
    else:
        assert service.decide(CONVERSATION, proposal.id, yes) is None  # taken
    return await task


async def test_yes_carries_it_out_once_as_the_person_is_now_with_the_proposal_in_the_audit() -> (
    None
):
    alarms = Alarms()
    service = proposals(alarms)
    pages = Pages()
    ended = await answered(service, pages, yes=True)
    assert [p.status for p in pages.told] == ["waiting", "done"]
    waiting = pages.told[0]
    assert waiting.text == (
        "Acknowledge the alarm “Slower than its shift” on wb-a2, with the note “On my way”"
    )
    assert waiting.why == "It has been open for 20 minutes."
    # The same, as a key and values for the page to write in the person's language.
    assert waiting.phrase is not None
    assert (waiting.phrase.key, waiting.phrase.params) == (
        "alarm.acknowledge",
        {"title": "Slower than its shift", "subject": "wb-a2", "note": "On my way"},
    )
    assert waiting.shown is not None
    assert waiting.shown.entities == ("wb-a2",)
    assert waiting.until == NOW + timedelta(seconds=5)
    assert ended.proposal.status == "done"
    assert ended.outcome == "acknowledged"
    said = ended.proposal.outcome_phrase
    assert said is not None
    assert said.key == "done.acknowledged"
    [(who, note, through)] = alarms.done
    assert (who, note) == ("planner", "On my way")
    assert through == {"proposal": str(waiting.id)}
    # Too late, or a second time: the proposal as it is, and nothing carried out again.
    late = service.decide(CONVERSATION, waiting.id, True)
    assert late is not None
    assert late.status == "done"
    assert len(alarms.done) == 1
    with pytest.raises(NotFoundError):
        service.decide(CONVERSATION, uuid.uuid4(), True)  # never known
    with pytest.raises(NotFoundError):
        service.decide(uuid.uuid4(), waiting.id, True)  # another conversation's


async def test_no_stop_and_silence_carry_nothing_out() -> None:
    for yes, status in ((False, "declined"), (None, "stopped")):
        alarms = Alarms()
        pages = Pages()
        ended = await answered(proposals(alarms), pages, yes)
        assert (ended.proposal.status, [p.status for p in pages.told]) == (
            status,
            ["waiting", status],
        )
        assert alarms.done == []
    alarms = Alarms()
    pages = Pages()
    ended = await propose(proposals(alarms, wait=0.05), pages)
    assert ended.proposal.status == "expired"
    assert ended.outcome == "no answer in time"
    assert alarms.done == []


async def test_what_the_person_could_not_do_is_refused_before_they_see_it() -> None:
    pages = Pages()
    with pytest.raises(ConflictError, match="already acknowledged"):
        await propose(proposals(Alarms(refuse_check="already acknowledged by ada")), pages)
    assert pages.told == []
    # Nor by someone who may not act any more (deactivated, or a password to change).
    with pytest.raises(ForbiddenError):
        await propose(proposals(Alarms(), who=[None]), pages)
    assert pages.told == []


async def test_on_yes_it_is_checked_again_as_the_person_is_then() -> None:
    alarms = Alarms(refuse_run="already acknowledged by ada")
    ended = await answered(proposals(alarms), Pages(), yes=True)
    assert (ended.proposal.status, ended.outcome) == ("refused", "already acknowledged by ada")
    # The person lost their account meanwhile: refused, never carried out.
    alarms = Alarms()
    asked: list[Principal | None] = [
        Principal(user_id=PERSON, username="planner", display_name="P"),
        None,
    ]
    ended = await answered(proposals(alarms, who=asked), Pages(), yes=True)
    assert ended.proposal.status == "refused"
    assert alarms.done == []


async def test_one_proposal_waits_at_a_time() -> None:
    service = proposals(Alarms())
    pages = Pages()
    first = asyncio.create_task(propose(service, pages))
    await pages.first.wait()
    with pytest.raises(ConflictError, match="one at a time"):
        await propose(service, Pages())
    service.stop(CONVERSATION)
    await first
    second = asyncio.create_task(propose(service, Pages()))  # the first ended: the next waits
    await asyncio.sleep(0.01)
    service.stop(CONVERSATION)
    assert (await second).proposal.status == "stopped"
    # Two at once: the second is refused while the first is still being checked.
    alarms = Alarms(hold=asyncio.Event())
    service = proposals(alarms)
    pages = Pages()
    checking = asyncio.create_task(propose(service, pages))
    await asyncio.sleep(0)
    with pytest.raises(ConflictError, match="one at a time"):
        await propose(service, Pages())
    assert alarms.hold is not None
    alarms.hold.set()
    await pages.first.wait()
    service.stop(CONVERSATION)
    assert (await checking).proposal.status == "stopped"


async def test_people_reach_the_agent_as_references_never_by_name() -> None:
    mario = SimpleNamespace(id=uuid.uuid4(), active=True)
    gone = SimpleNamespace(id=uuid.uuid4(), active=False)
    refs = PersonRefs(b"key", cast(Any, People([mario, gone])))
    ref = refs.of(CONVERSATION, mario.id)
    assert ref.startswith(PREFIX)
    assert len(ref) == len(PREFIX) + 16
    assert refs.of(CONVERSATION, mario.id) == ref  # the same, in a conversation
    assert refs.of(uuid.uuid4(), mario.id) != ref  # another in the next
    assert refs.resolve(CONVERSATION, ref) == mario.id
    assert refs.resolve(CONVERSATION, refs.of(CONVERSATION, gone.id)) is None  # not active
    assert refs.resolve(uuid.uuid4(), ref) is None
    # The person who asks reads the name; the agent, what came of it, the reference.
    service = proposals(Alarms(), assignments=Assignments(), people=People([mario]))
    pages = Pages()
    action = AssignmentProposal(
        do="assign", person=ref, target=AssignmentTarget(kind="entity", id="wb-a2"),
        shift="morning", date=NOW.date(),
    )  # fmt: skip
    task = asyncio.create_task(propose(service, pages, action))
    await pages.first.wait()
    assert pages.told[0].text == "Assign Mario Rossi to wb-a2 for the morning shift of 2026-11-20"
    phrase = pages.told[0].phrase
    assert phrase is not None
    assert (phrase.key, phrase.params) == (
        "assign.shift",
        {"person": "Mario Rossi", "target": "wb-a2", "shift": "morning", "date": "2026-11-20"},
    )
    service.decide(CONVERSATION, pages.told[0].id, True)
    ended = await task
    assert ended.told == f"Assign {ref} to wb-a2 for the morning shift of 2026-11-20"
    assert ended.proposal.status == "refused"
    assert ended.outcome == f"{ref} is assigned elsewhere then"
    assert ended.proposal.outcome_phrase is None  # refused: the server's words, as they are
    assert "Mario" not in ended.told + (ended.outcome or "")


class Viewing:
    """The view as the person may act in it."""

    def __init__(self, *, assign: bool) -> None:
        self.assign = assign

    async def for_user(self, principal: Principal, view: str) -> Any:
        return SimpleNamespace(
            view=SimpleNamespace(
                can_acknowledge_alarms=False,
                can_shelve_alarms=False,
                can_operate=False,
                can_assign=self.assign,
            )
        )


async def test_who_may_assign_reads_the_view_s_shifts_of_today_and_tomorrow() -> None:
    asked: list[Any] = []

    class Planning(Assignments):
        def shifts(self, principal: Principal, view: Any, day: Any) -> Any:
            asked.append(day)
            start = datetime.combine(day, datetime.min.time(), UTC) + timedelta(hours=5)
            return SimpleNamespace(
                shifts=[SimpleNamespace(id="morning", start=start, end=start + timedelta(hours=8))]
            )

    def service(assign: bool) -> Proposals:
        return Proposals(
            principal_of=lambda _user: _principal(),
            access=cast(Any, Viewing(assign=assign)),
            alarms=None,
            actions=None,
            oee=None,
            assignments=cast(Any, Planning()),
            refs=PersonRefs(b"key", None),
            wait=timedelta(seconds=5),
            clock=lambda: datetime(2026, 11, 21, 23, 30, tzinfo=UTC),  # 00:30 in Rome
        )

    found = await service(assign=True).abilities(
        person=PERSON, conversation=CONVERSATION, view="production", entity=None, on=True,
        time_zone="Europe/Rome",
    )  # fmt: skip
    assert found.may == ("assignments:edit",)
    assert [(s.shift, s.date) for s in found.shifts] == [
        ("morning", "2026-11-22"),  # today, where the person is
        ("morning", "2026-11-23"),
    ]
    asked.clear()
    reading = await service(assign=False).abilities(
        person=PERSON, conversation=CONVERSATION, view="production", entity=None, on=True
    )
    assert (reading.shifts, asked) == ((), [])


async def _principal() -> Principal:
    return Principal(user_id=PERSON, username="planner", display_name="P")
