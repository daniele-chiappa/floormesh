"""Connector health: state machine, counters and message rate.

States:

- `starting`: configured and starting up;
- `connected`: delivering (inbound) or accepting (outbound) messages;
- `stale`: connected, but silent for longer than the instance's `lost_after`;
- `error`: failed, and possibly retrying;
- `stopped`: stopped on purpose.

Leaving `connected` for `stale`, `error` or `stopped` publishes
`connector.lost`; returning to `connected` afterwards publishes
`connector.restored`. Widgets use these events to show the entities of that
source as offline.
"""

import math
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Final, Literal

from floormesh.core.bus import EventBus
from floormesh.core.events import ConnectorLost, ConnectorRestored
from floormesh.core.model import ContractModel
from floormesh.core.types import SourceId, UtcDatetime

type ConnectorState = Literal["starting", "connected", "stale", "error", "stopped"]
type Direction = Literal["inbound", "outbound"]


class ConnectorHealth(ContractModel):
    """Health of one connector instance, as exposed by `GET /api/connectors`."""

    id: SourceId
    type: str
    """Connector type, e.g. `simulator` or `mqtt-generic`."""

    direction: Direction
    state: ConnectorState
    last_error: str | None
    last_message_at: UtcDatetime | None
    messages_total: int
    rejected_total: int
    """Inbound: patches refused by ingestion. Outbound: events that could not be delivered."""

    dropped_total: int
    """Lost because the connector could not keep up: outbound, events; inbound, messages
    its client discarded."""

    coalesced_total: int = 0
    """Inbound: messages replaced, unread, by a newer one on their topic while the backend
    was falling behind (ADR-0033)."""

    messages_per_second: float
    """Recent message rate, averaged over about ten seconds."""


type LogLevel = Literal["info", "warning", "error"]


class ConnectorLogEntry(ContractModel):
    """A line of an instance's log: what happened to it, as its health saw it."""

    at: UtcDatetime
    level: LogLevel
    message: str
    count: int = 1
    """The same line, this many times in a row (the last at `at`)."""


LOG_LINES: Final = 200
"""Lines kept per instance, across its restarts."""

DROPS_TOLD_EVERY: Final = timedelta(minutes=1)
"""Messages discarded are counted each, and told of at most this often."""


def new_log() -> deque[ConnectorLogEntry]:
    return deque(maxlen=LOG_LINES)


class RateMeter:
    """Exponentially decaying event rate: O(1) memory, smooth, in events per second."""

    def __init__(self, time_constant: float = 10.0) -> None:
        self._tau = time_constant
        self._value = 0.0
        self._last: datetime | None = None

    def _decayed(self, now: datetime) -> float:
        if self._last is None:
            return 0.0
        elapsed = max((now - self._last).total_seconds(), 0.0)
        return self._value * math.exp(-elapsed / self._tau)

    def mark(self, now: datetime) -> None:
        self._value = self._decayed(now) + 1.0 / self._tau
        self._last = now

    def rate(self, now: datetime) -> float:
        return self._decayed(now)


class HealthTracker:
    def __init__(
        self,
        instance_id: str,
        type_name: str,
        direction: Direction,
        *,
        bus: EventBus,
        clock: Callable[[], datetime],
    ) -> None:
        self.id = instance_id
        self.type_name = type_name
        self.direction = direction
        self._bus = bus
        self._clock = clock
        self.state: ConnectorState = "stopped"
        self.last_error: str | None = None
        self.last_message_at: datetime | None = None
        self.messages_total = 0
        self.rejected_total = 0
        self.dropped_total = 0
        self._dropped_told: datetime | None = None
        self.coalesced_total = 0
        self._coalesced_told: datetime | None = None
        self._rate = RateMeter()
        self._lost = False
        self.log = new_log()
        """What happened: the manager hands over the instance's own, kept across restarts."""

    def note(self, level: LogLevel, message: str) -> None:
        """A line in the instance's log; the same one again is counted, not repeated."""
        now = self._clock()
        last = self.log[-1] if self.log else None
        if last is not None and (last.level, last.message) == (level, message):
            self.log[-1] = last.model_copy(update={"at": now, "count": last.count + 1})
        else:
            self.log.append(ConnectorLogEntry(at=now, level=level, message=message))

    def inherit(self, previous: "HealthTracker") -> None:
        """Take over from the tracker of the instance this one replaces: if that one was
        lost, connecting announces the source is back."""
        self._lost = previous._lost

    def starting(self) -> None:
        self._set("starting")

    def connected(self) -> None:
        self.last_error = None
        self._set("connected")

    def error(self, reason: str) -> None:
        self.last_error = reason
        if self.state == "error":  # failing again: in the log, counted
            self.note("error", reason)
        self._set("error", reason)

    def stopped(self, *, on_purpose: bool = True) -> None:
        """Stopped on purpose (a restart, a new configuration) is not lost: its entities
        are not offline, and nothing would ever tell they are back. A `run()` that ends
        on its own is lost."""
        self._set("stopped", "stopped", lost=not on_purpose)

    def message(self, *, rejected: bool = False, reason: str | None = None) -> None:
        """Count one message. A message proves the connector is alive."""
        now = self._clock()
        self.messages_total += 1
        self.last_message_at = now
        self._rate.mark(now)
        if self.state in ("starting", "stale"):
            self._set("connected")
        if rejected:
            self.rejected_total += 1
            self.last_error = reason
            self.note("warning", f"message refused: {reason}" if reason else "message refused")

    def dropped(self) -> bool:
        """Count one message lost because the connector could not keep up; true when
        it is time to tell of them (the first, then at most once a minute)."""
        self.dropped_total += 1
        now = self._clock()
        if self._dropped_told is not None and now - self._dropped_told < DROPS_TOLD_EVERY:
            return False
        self._dropped_told = now
        return True

    def coalesced(self) -> bool:
        """Count one message replaced by a newer one on its topic; true when it is time to
        tell of them (the first, then at most once a minute)."""
        self.coalesced_total += 1
        now = self._clock()
        if self._coalesced_told is not None and now - self._coalesced_told < DROPS_TOLD_EVERY:
            return False
        self._coalesced_told = now
        return True

    def check(self, lost_after: timedelta | None) -> None:
        """Mark a silent connector stale; called periodically by the manager."""
        if lost_after is None or self.state != "connected" or self.last_message_at is None:
            return
        if self._clock() - self.last_message_at > lost_after:
            self._set("stale", f"no message for more than {lost_after.total_seconds():g}s")

    def _note_state(self, state: ConnectorState, reason: str | None, *, lost: bool) -> None:
        match state:
            case "error":
                self.note("error", reason or "error")
            case "stale":
                self.note("warning", "silent for longer than its lost_after")
            case "stopped" if lost:
                self.note("warning", "stopped by itself")
            case _:
                self.note("info", state)

    def snapshot(self) -> ConnectorHealth:
        return ConnectorHealth(
            id=self.id,
            type=self.type_name,
            direction=self.direction,
            state=self.state,
            last_error=self.last_error,
            last_message_at=self.last_message_at,
            messages_total=self.messages_total,
            rejected_total=self.rejected_total,
            dropped_total=self.dropped_total,
            coalesced_total=self.coalesced_total,
            messages_per_second=round(self._rate.rate(self._clock()), 3),
        )

    def _set(self, state: ConnectorState, reason: str | None = None, *, lost: bool = True) -> None:
        previous, self.state = self.state, state
        if previous == state:
            return
        self._note_state(state, reason, lost=lost)
        if (
            previous == "connected"
            and state in ("stale", "error", "stopped")
            and lost
            and not self._lost
        ):
            self._lost = True
            self._bus.publish(ConnectorLost(ts=self._clock(), source=self.id, reason=reason))
        elif state == "connected" and self._lost:
            self._lost = False
            self._bus.publish(ConnectorRestored(ts=self._clock(), source=self.id))
