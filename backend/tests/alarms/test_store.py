"""Alarm rules, occurrences and the journal in the database (ADR-0027)."""

from datetime import timedelta
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.alarms.models import AlarmRuleSpec
from floormesh.alarms.store import AlarmStore
from floormesh.storage.tables import User
from floormesh.views.errors import ConflictError, NotFoundError, StaleRevisionError
from tests.support import at

SLOW = {
    "id": "slow-bench",
    "title": "A workbench slower than its shift",
    "priority": "high",
    "kinds": ["workbench"],
    "places": ["assembly"],
    "when": "attributes.phase == 'running' and metrics.vs_shift < 0.7",
    "delay": "5m",
    "in_shift": True,
}


def rule(**fields: Any) -> AlarmRuleSpec:
    return AlarmRuleSpec.model_validate({**SLOW, **fields})


@pytest.mark.parametrize(
    ("fields", "why"),
    [
        ({"when": None}, "says when it is active"),
        ({"when": "stauts == 'x'"}, "unknown name"),
        ({"when": "alarm.count > 1"}, "unknown name"),
        ({"kinds": ["person"]}, "never watch people"),
        ({"scope": "event", "when": None}, "says the event it watches"),
        ({"scope": "event", "when": None, "on": "nothing.happened"}, "unknown event"),
        ({"scope": "event", "when": None, "on": "alarm.raised"}, "unknown event"),
        ({"scope": "event", "when": None, "on": "entity.updated"}, "unknown event"),
        ({"scope": "event", "when": None, "on": "door.forced"}, "no `delay`"),
        ({"scope": "place", "when": "metrics.rate < 10"}, "`places` and `levels` only"),
        ({"levels": ["work_centre"]}, "only place rules"),
        ({"on": "door.forced"}, "only event rules"),
        ({"priority": "critical"}, "priority"),
    ],
)
def test_rules_are_checked(fields: dict[str, Any], why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        rule(**fields)


def test_place_and_event_rules() -> None:
    place = rule(
        scope="place",
        kinds=[],
        levels=["work_centre"],
        when="metrics.rate < 100 and present > 0",
    )
    assert place.levels == ("work_centre",)
    forced = rule(
        scope="event", kinds=["door"], when=None, on="door.forced", priority="urgent", delay=0
    )
    assert (forced.on, forced.clear_after) == ("door.forced", timedelta(minutes=1))


async def test_rules_are_kept_with_revisions(sessions: async_sessionmaker[AsyncSession]) -> None:
    store = AlarmStore(sessions)
    created = await store.create_rule(rule(), None)
    assert (created.id, created.priority, created.scope, created.revision) == (
        "slow-bench",
        "high",
        "entity",
        1,
    )
    with pytest.raises(ConflictError):
        await store.create_rule(rule(), None)
    updated = await store.update_rule("slow-bench", rule(priority="urgent"), None, revision=1)
    assert (updated.priority, updated.revision) == ("urgent", 2)
    with pytest.raises(StaleRevisionError):
        await store.update_rule("slow-bench", rule(), None, revision=1)
    assert [r.id for r in await store.rules()] == ["slow-bench"]
    await store.delete_rule("slow-bench")
    with pytest.raises(NotFoundError):
        await store.rule("slow-bench")


async def test_occurrences_and_their_journal(sessions: async_sessionmaker[AsyncSession]) -> None:
    async with sessions.begin() as session:
        operator = User(username="op-7", display_name="Operator Seven", password_hash="x")
        session.add(operator)
    store = AlarmStore(sessions)
    spec = rule()
    raised = await store.raise_occurrence(
        spec, "wb-3", "entity", at(0), message="wb-3 runs at 0.6", data={"vs_shift": 0.6}
    )
    assert (raised.active, raised.acknowledged, raised.priority) == (True, False, "high")
    with pytest.raises(ConflictError):  # one open occurrence per rule and subject
        await store.raise_occurrence(spec, "wb-3", "entity", at(1))
    other = await store.raise_occurrence(spec, "wb-4", "entity", at(2))

    acked = await store.change(
        raised.id,
        "acknowledged",
        at(60),
        actor=operator.id,
        note="on my way",
        acknowledged=True,
        acknowledged_at=at(60),
        acknowledged_by=operator.id,
    )
    assert (acked.acknowledged, acked.acknowledged_by) == (True, "Operator Seven")
    closed = await store.change(
        raised.id, "closed", at(120), active=False, returned_at=at(120), closed_at=at(120)
    )
    assert closed.closed_at == at(120)
    assert [o.id for o in await store.open_occurrences()] == [other.id]
    again = await store.raise_occurrence(spec, "wb-3", "entity", at(200))  # a new one now
    assert again.id != raised.id
    journal = await store.journal(raised.id)
    assert [(e.action, e.actor, e.note) for e in journal] == [
        ("raised", None, None),
        ("acknowledged", "Operator Seven", "on my way"),
        ("closed", None, None),
    ]
    between = await store.occurrences_between(at(100), at(150))
    assert {o.subject for o in between} == {"wb-3", "wb-4"}
