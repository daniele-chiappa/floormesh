"""Escalation and notifications (ADR-0027).

An alarm active and unacknowledged, and not shelved, climbs its priority's
escalation levels (`alarms.yaml`): each level, `after` its raise, tells its
channels; the level reached tells them again every `repeat` until someone
acknowledges it or the next level is due. Each escalation is journaled and
published (`alarm.escalated`, for a new level), and its notifications are put
in the outbox in the same transaction.

The dispatcher delivers the outbox at least once: it takes the notifications
due for a while (another instance leaves them alone), tells their channel, and
records how it went; one not delivered is tried again later, more and more
seldom, and given up after `MAX_ATTEMPTS` (journaled either way). Receivers
may get one twice: its `notification` id tells them.
"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any, Final

import structlog

from floormesh.alarms.config import AlarmsFile, Channel
from floormesh.alarms.engine import AlarmEngine, event_of
from floormesh.alarms.models import AlarmOccurrence
from floormesh.alarms.store import AlarmStore, Notification
from floormesh.core.bus import EventBus
from floormesh.core.events import AlarmEscalated

log = structlog.get_logger(__name__)

MAX_ATTEMPTS: Final = 12
FIRST_RETRY: Final = timedelta(seconds=5)
LONGEST_RETRY: Final = timedelta(minutes=15)
LEASE: Final = timedelta(minutes=2)
"""How long a delivery may take before another try."""

type Deliver = Callable[[Channel, dict[str, Any]], Awaitable[None]]


def retry_after(attempts: int) -> timedelta:
    """5 s, 10 s, 20 s... at most 15 minutes."""
    wait: timedelta = FIRST_RETRY * (2 ** max(attempts - 1, 0))
    return min(wait, LONGEST_RETRY)


def due(occurrence: AlarmOccurrence, config: AlarmsFile, now: datetime) -> tuple[int, bool] | None:
    """The level an alarm reaches now, and whether it is told again; `None`: nothing."""
    policy = config.policy(occurrence.priority)
    if policy is None or not occurrence.active or occurrence.acknowledged:
        return None
    if occurrence.closed_at is not None:
        return None
    if occurrence.shelved_until is not None and occurrence.shelved_until > now:
        return None
    level = occurrence.escalation
    if level < len(policy.levels) and now >= occurrence.raised_at + policy.levels[level].after:
        return level + 1, False
    if level == 0:
        return None
    every = policy.levels[min(level, len(policy.levels)) - 1].repeat
    last = occurrence.escalated_at
    if every is not None and last is not None and now >= last + every:
        return level, True
    return None


class Escalator:
    def __init__(
        self,
        store: AlarmStore,
        engine: AlarmEngine,
        bus: EventBus,
        config: Callable[[], AlarmsFile],
    ) -> None:
        self._store = store
        self._engine = engine
        self._bus = bus
        self._config = config

    async def step(self, now: datetime) -> None:
        """Escalate the alarms due, under the engine's lock."""
        config = self._config()
        if not config.escalation:
            return
        async with self._engine.lock:
            for occurrence in self._engine.open:
                reached = due(occurrence, config, now)
                if reached is not None:
                    await self._escalate(occurrence, *reached, config, now)

    async def _escalate(
        self,
        occurrence: AlarmOccurrence,
        level: int,
        repeat: bool,
        config: AlarmsFile,
        now: datetime,
    ) -> None:
        policy = config.policy(occurrence.priority)
        if policy is None:  # `due` found one
            return
        channels = policy.levels[level - 1].notify
        payload = {
            "alarm": occurrence.model_dump(mode="json"),
            "level": level,
            "repeat": repeat,
            "ts": now.isoformat(),
        }
        changed = await self._store.change(
            occurrence.id,
            "escalated",
            now,
            data={"level": level, "repeat": repeat, "channels": list(channels)},
            notify=[(channel, payload) for channel in channels],
            escalation=level,
            escalated_at=now,
        )
        self._engine.changed(changed)
        if not repeat:
            self._bus.publish(event_of(AlarmEscalated, changed, now, level=level))
        log.info("alarm escalated", rule=changed.rule, subject=changed.subject, level=level,
                 repeat=repeat, channels=list(channels))  # fmt: skip


class Dispatcher:
    def __init__(
        self,
        store: AlarmStore,
        config: Callable[[], AlarmsFile],
        deliver: Deliver,
        *,
        clock: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._config = config
        self._deliver = deliver
        self._clock = clock

    async def step(self) -> int:
        """Deliver the notifications due; how many went out."""
        now = self._clock()
        taken = await self._store.claim_notifications(now, lease=LEASE)
        if not taken:
            return 0
        outcomes = await asyncio.gather(*(self._one(n) for n in taken))
        return sum(outcomes)

    async def _one(self, notification: Notification) -> bool:
        channel = self._config().channel(notification.channel)
        if channel is None:
            await self._store.notified(
                notification, self._clock(), error=f"no channel {notification.channel!r}"
            )
            return False
        context = {
            **notification.payload,
            "notification": str(notification.id),
            "channel": channel.id,
        }
        try:
            async with asyncio.timeout(LEASE.total_seconds() / 2):
                await self._deliver(channel, context)
        except Exception as error:  # any failure: try again later
            now = self._clock()
            reason = f"{type(error).__name__}: {error}"
            last = notification.attempts >= MAX_ATTEMPTS
            retry_at = None if last else now + retry_after(notification.attempts)
            await self._store.notified(notification, now, error=reason, retry_at=retry_at)
            log.warning("alarm notification not delivered", channel=channel.id, error=reason,
                        attempts=notification.attempts, given_up=last)  # fmt: skip
            return False
        await self._store.notified(notification, self._clock())
        return True
