"""The outbox of outbound connectors (ADR-0042): messages kept until delivered, tried again
later and later, given up at last, and found again by another process."""

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.connectors.manager import ConnectorInstance
from floormesh.connectors.outbox import LEASE, MAX_ATTEMPTS, ConnectorOutbox, retry_after
from floormesh.connectors.store import ConnectorStore
from tests.support import FakeClock

Sessions = async_sessionmaker[AsyncSession]

HOOK = ConnectorInstance.model_validate(
    {
        "id": "mes-out",
        "type": "webhook-out",
        "config": {
            "events": ["alarm.raised"],
            "requests": [{"url": "https://mes.example.com/hooks"}],
        },
    }
)


def message(n: int) -> tuple[str, dict[str, object]]:
    return "alarm.raised", {"method": "POST", "url": f"https://mes.example.com/hooks/{n}"}


async def test_messages_are_taken_in_order_for_a_while_and_kept_until_delivered(
    sessions: Sessions,
) -> None:
    await ConnectorStore(sessions).create(HOOK, None)
    clock = FakeClock()
    outbox = ConnectorOutbox(sessions, clock=clock)
    await outbox.put("mes-out", [message(1), message(2), message(3)])

    first, second, third = await outbox.claim("mes-out")
    assert [m.message["url"][-1] for m in (first, second, third)] == ["1", "2", "3"]
    assert first.attempts == 1
    assert await outbox.claim("mes-out") == []  # taken, for a while

    await outbox.delivered(first)
    retry = await outbox.failed(second, "ConnectionError: mes.example.com answered 503")
    assert retry == clock.now + retry_after(1)
    assert await outbox.next_due("mes-out") == retry  # before the third's lease ends

    # Another process, after the lease: the third again (its taker stopped), not the first.
    clock.advance(LEASE.total_seconds() + 1)
    again = ConnectorOutbox(sessions, clock=clock)
    taken = await again.claim("mes-out")
    assert [m.id for m in taken] == [second.id, third.id]
    assert [m.attempts for m in taken] == [2, 2]

    log = await again.recent("mes-out")
    assert (log.pending, log.failed) == (2, 0)
    states = {d.id: d.state for d in log.deliveries}
    assert states[first.id] == "delivered"
    assert log.deliveries[-1].summary == "POST https://mes.example.com/hooks/1"


async def test_a_message_is_given_up_after_so_many_attempts(sessions: Sessions) -> None:
    await ConnectorStore(sessions).create(HOOK, None)
    clock = FakeClock()
    outbox = ConnectorOutbox(sessions, clock=clock)
    await outbox.put("mes-out", [message(1)])
    for attempt in range(1, MAX_ATTEMPTS + 1):
        [taken] = await outbox.claim("mes-out")
        assert taken.attempts == attempt
        retry = await outbox.failed(taken, "TimeoutError: ")
        if attempt < MAX_ATTEMPTS:
            assert retry is not None
            clock.now = retry
    assert retry is None
    assert await outbox.next_due("mes-out") is None
    log = await outbox.recent("mes-out")
    assert (log.pending, log.failed, log.deliveries[0].state) == (0, 1, "failed")
    assert retry_after(12) == timedelta(minutes=15)

    clock.advance(timedelta(days=8).total_seconds())
    assert await outbox.prune() == 1


async def test_removing_the_instance_removes_its_deliveries(sessions: Sessions) -> None:
    store = ConnectorStore(sessions)
    await store.create(HOOK, None)
    outbox = ConnectorOutbox(sessions, clock=FakeClock())
    await outbox.put("mes-out", [message(1)])
    await store.delete("mes-out", None)
    assert (await outbox.recent("mes-out")).deliveries == ()
