from datetime import timedelta

import pytest

from floormesh.connectors.health import HealthTracker, RateMeter
from floormesh.core.bus import EventBus, Subscription
from floormesh.core.events import ConnectorLost, ConnectorRestored
from tests.support import FakeClock


@pytest.fixture
def bus() -> EventBus:
    return EventBus()


@pytest.fixture
def events(bus: EventBus) -> Subscription:
    return bus.subscribe(ConnectorLost, ConnectorRestored)


@pytest.fixture
def tracker(bus: EventBus, clock: FakeClock) -> HealthTracker:
    return HealthTracker("sim", "simulator", "inbound", bus=bus, clock=clock)


def names(events: Subscription) -> list[str]:
    return [event.type for event in events.drain()]


def test_first_message_connects_a_starting_connector(
    tracker: HealthTracker, events: Subscription
) -> None:
    tracker.starting()
    tracker.message()

    assert tracker.state == "connected"
    assert names(events) == []  # nothing was lost, nothing to restore


def test_losing_and_restoring_publishes_one_event_each(
    tracker: HealthTracker, events: Subscription
) -> None:
    tracker.connected()

    tracker.error("socket closed")
    tracker.starting()  # retrying does not publish again
    tracker.error("socket closed")
    assert names(events) == ["connector.lost"]

    tracker.connected()
    assert names(events) == ["connector.restored"]
    assert tracker.last_error is None


def test_lost_event_carries_the_reason(tracker: HealthTracker, events: Subscription) -> None:
    tracker.connected()
    tracker.error("broker unreachable")

    [event] = events.drain()
    assert isinstance(event, ConnectorLost)
    assert (event.source, event.reason) == ("sim", "broker unreachable")


def test_a_connector_stopping_on_its_own_is_lost_one_stopped_on_purpose_is_not(
    tracker: HealthTracker, events: Subscription
) -> None:
    tracker.connected()
    tracker.stopped(on_purpose=False)  # its run() ended
    assert names(events) == ["connector.lost"]

    tracker.connected()
    assert names(events) == ["connector.restored"]
    tracker.stopped()  # a restart, a new configuration: nothing would say it is back
    assert names(events) == []


def test_silence_beyond_lost_after_makes_it_stale_until_the_next_message(
    tracker: HealthTracker, events: Subscription, clock: FakeClock
) -> None:
    tracker.starting()
    tracker.message()

    clock.advance(9)
    tracker.check(timedelta(seconds=10))
    assert tracker.state == "connected"

    clock.advance(2)
    tracker.check(timedelta(seconds=10))
    assert tracker.snapshot().state == "stale"
    assert names(events) == ["connector.lost"]

    tracker.message()
    assert tracker.snapshot().state == "connected"
    assert names(events) == ["connector.restored"]


def test_check_without_lost_after_does_nothing(tracker: HealthTracker, clock: FakeClock) -> None:
    tracker.connected()
    tracker.message()
    clock.advance(3600)

    tracker.check(None)

    assert tracker.state == "connected"


def test_snapshot_counts_messages_and_rejections(tracker: HealthTracker, clock: FakeClock) -> None:
    tracker.starting()
    tracker.message()
    tracker.message(rejected=True, reason="owned by another source")

    health = tracker.snapshot()

    assert (health.messages_total, health.rejected_total) == (2, 1)
    assert health.last_error == "owned by another source"
    assert health.last_message_at == clock.now
    assert (health.id, health.type, health.direction) == ("sim", "simulator", "inbound")


def test_rate_meter_converges_to_the_steady_rate(clock: FakeClock) -> None:
    meter = RateMeter(time_constant=10)
    for _ in range(600):  # 5 messages per second for 2 minutes
        clock.advance(0.2)
        meter.mark(clock.now)

    assert meter.rate(clock.now) == pytest.approx(5, rel=0.02)

    clock.advance(30)  # silence decays the rate
    assert meter.rate(clock.now) == pytest.approx(5 * 2.718281828**-3, rel=0.02)
    assert RateMeter().rate(clock.now) == 0.0
