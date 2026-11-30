"""What the agent proposes in a live view, with the real services (ADR-0073): checked with
the person's permissions before they see it, carried out on yes as the person, audited."""

import asyncio
import uuid
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.agent.proposals import Proposals
from floormesh.agent.protocol import (
    AgentProposal,
    AlarmProposal,
    EntityActionProposal,
    ProposedAction,
)
from floormesh.runtime import Runtime
from floormesh.storage.tables import AuditEntry
from floormesh.views.errors import ConflictError, ForbiddenError, InvalidError, NotFoundError
from tests.api.conftest import AppFactory
from tests.api.test_alarms_api import DEMO, PLANT, STUCK, WIDGETS, fault, step

CONVERSATION = uuid.uuid4()


async def person(runtime: Runtime, username: str) -> uuid.UUID:
    assert runtime.auth is not None
    return next(u.id for u in await runtime.auth.directory.list_users() if u.username == username)


async def proposed(
    proposals: Proposals, who: uuid.UUID, action: ProposedAction, yes: bool
) -> tuple[list[AgentProposal], Any]:
    """Propose as `who`, answer once the page has it, and what the page was told."""
    told: list[AgentProposal] = []
    shown = asyncio.Event()

    async def publish(proposal: AgentProposal) -> None:
        told.append(proposal)
        shown.set()

    task = asyncio.create_task(
        proposals.propose(
            person=who,
            conversation=CONVERSATION,
            view="plant",
            action=action,
            why=None,
            time_zone="Europe/Rome",
            publish=publish,
        )
    )
    waited = asyncio.create_task(shown.wait())
    await asyncio.wait({task, waited}, return_when=asyncio.FIRST_COMPLETED)
    if task.done():
        waited.cancel()
        return told, task.result()  # refused before the card: raises here
    proposals.decide(CONVERSATION, told[0].id, yes)
    return told, await task


async def test_proposals_are_checked_as_the_person_and_carried_out_on_yes_as_them(
    running_app: AppFactory, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        assert runtime.proposals is not None
        await api.as_user("editor")
        assert (await api.post("/api/views", PLANT)).status_code == 201
        assert (await api.post("/api/alarm-rules", STUCK)).status_code == 201
        fault(runtime, "stuck")
        await step(runtime)
        await api.as_user("operator")
        [alarm] = (await api.get("/api/views/plant/alarms")).json()["alarms"]
        operator, viewer = await person(runtime, "operator"), await person(runtime, "viewer")
        acknowledge = AlarmProposal(alarm=alarm["id"], do="acknowledge", note="on my way")

        # Not theirs to do: refused before anyone sees it, as the service says why.
        refusals: dict[str, BaseException] = {}
        for name, who, action in (
            ("viewer", viewer, acknowledge),
            ("unknown alarm", operator, AlarmProposal(alarm=uuid.uuid4(), do="silence")),
            ("not shelved", operator, AlarmProposal(alarm=alarm["id"], do="unshelve")),
            ("no such action", operator, EntityActionProposal(entity="cart-01", action="fly")),
            ("a field missing", operator, EntityActionProposal(entity="cart-01", action="note")),
        ):
            with pytest.raises((ForbiddenError, NotFoundError, ConflictError, InvalidError)) as e:
                await proposed(runtime.proposals, who, action, yes=True)
            refusals[name] = e.value

        # No: nothing changes. Yes: taken in charge by the operator.
        declined_told, declined = await proposed(runtime.proposals, operator, acknowledge, False)
        still = (await api.get(f"/api/views/plant/alarms/{alarm['id']}")).json()["alarm"]
        told, done = await proposed(runtime.proposals, operator, acknowledge, yes=True)
        after = (await api.get(f"/api/views/plant/alarms/{alarm['id']}")).json()["alarm"]
        with pytest.raises(ConflictError, match="already acknowledged"):
            await proposed(runtime.proposals, operator, acknowledge, True)  # done already

        # A widget's action, as its widget declares it.
        loaded_told, _ = await proposed(
            runtime.proposals, operator, EntityActionProposal(entity="cart-01", action="loaded"),
            yes=True,
        )  # fmt: skip
        cart = runtime.store.get("cart-01")

    assert isinstance(refusals["viewer"], ForbiddenError)
    assert "alarms:ack" in str(refusals["viewer"])
    assert isinstance(refusals["unknown alarm"], NotFoundError)
    assert str(refusals["not shelved"]) == "the alarm is not shelved"
    assert isinstance(refusals["no such action"], NotFoundError)
    assert "Note is required" in str(refusals["a field missing"])
    assert [p.status for p in declined_told] == ["waiting", "declined"]
    assert declined.proposal.status == "declined"
    assert still["acknowledged"] is False
    assert [p.status for p in told] == ["waiting", "done"]
    assert told[0].text == (
        "Acknowledge the alarm “An AGV stuck” on agv-77, with the note “on my way”"
    )
    assert done.outcome == "acknowledged"
    assert after["acknowledged"] is True
    assert after["acknowledged_by"] == "Operator"  # the person, by name
    assert [p.status for p in loaded_told] == ["waiting", "done"]
    assert loaded_told[0].text.endswith("on cart-01")
    assert cart is not None
    assert cart.attributes["load"] == "full"
    async with sessions() as session:
        entries = (
            await session.scalars(
                select(AuditEntry).where(
                    AuditEntry.action.in_(["alarm.acknowledged", "entity.action"])
                )
            )
        ).all()
    assert sorted((e.action, e.details.get("proposal")) for e in entries) == sorted(
        [("alarm.acknowledged", str(told[0].id)), ("entity.action", str(loaded_told[0].id))]
    )
