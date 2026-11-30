import asyncio

import pytest

from floormesh.core.bus import EventBus
from floormesh.core.events import ConnectorLost, ConnectorRestored, ZoneEntered, ZoneRef
from tests.support import at


def lost(n: int) -> ConnectorLost:
    return ConnectorLost(ts=at(n), source=f"src-{n}")


def test_subscribers_receive_events_in_order() -> None:
    bus = EventBus()
    first, second = bus.subscribe(), bus.subscribe()

    for n in range(3):
        bus.publish(lost(n))

    assert [e.ts for e in first.drain()] == [at(0), at(1), at(2)]
    assert len(second.drain()) == 3


def test_subscriptions_filter_by_event_type() -> None:
    bus = EventBus()
    zones_only = bus.subscribe(ZoneEntered)
    connectors = bus.subscribe(ConnectorLost, ConnectorRestored)

    bus.publish(lost(0))
    bus.publish(ConnectorRestored(ts=at(1), source="src-0"))
    bus.publish(ZoneEntered(ts=at(2), entity_id="agv-1", zone=ZoneRef(id="z1", type="danger")))

    assert [e.type for e in zones_only.drain()] == ["zone.entered"]
    assert [e.type for e in connectors.drain()] == ["connector.lost", "connector.restored"]


def test_a_full_queue_drops_the_oldest_events_and_counts_them() -> None:
    bus = EventBus()
    subscription = bus.subscribe(maxsize=2, name="slow")

    for n in range(5):
        bus.publish(lost(n))

    assert [e.ts for e in subscription.drain()] == [at(3), at(4)]
    assert subscription.dropped == 3


def test_closing_unsubscribes() -> None:
    bus = EventBus()
    subscription = bus.subscribe()
    subscription.close()
    subscription.close()  # idempotent

    bus.publish(lost(0))

    assert bus.subscriber_count == 0
    assert subscription.drain() == []


def test_maxsize_must_be_positive() -> None:
    with pytest.raises(ValueError, match="maxsize"):
        EventBus().subscribe(maxsize=0)


async def test_async_iteration_waits_for_events_published_later() -> None:
    bus = EventBus()
    received: list[str] = []

    async def consume() -> None:
        with bus.subscribe(name="consumer") as subscription:
            async for event in subscription:
                assert isinstance(event, ConnectorLost)
                received.append(event.source)

    task = asyncio.create_task(consume())
    await asyncio.sleep(0)  # the consumer subscribes and waits
    bus.publish(lost(1))
    await asyncio.sleep(0)
    assert received == ["src-1"]

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert bus.subscriber_count == 0  # leaving the `with` block unsubscribed


async def test_close_delivers_queued_events_but_no_new_ones() -> None:
    bus = EventBus()
    subscription = bus.subscribe()
    bus.publish(lost(1))
    bus.publish(lost(2))

    subscription.close()
    bus.publish(lost(3))

    assert [e.ts async for e in subscription] == [at(1), at(2)]


async def test_iterating_a_closed_drained_subscription_ends_immediately() -> None:
    subscription = EventBus().subscribe()
    subscription.close()
    subscription.drain()

    events = [event async for event in subscription]

    assert events == []
