"""What this server can carry on this machine (DL4, ADR-0033), measured when it starts,
and how much of it it carries now (DL5).

Before the connectors bring any load, synthetic messages go through the real pipeline
on private copies: an MQTT mapping, ingestion with the published maps' zones and a
bus with as many subscribers as the real one, widgets resolved with the real
registry, and messages compressed for a session as uvicorn compresses them. Nothing
touches the database, the shared bus or the history. The costs measured, and how
much of a core the server gets on this machine, give how much it can take.
"""

import asyncio
import json
import math
import socket
import time
import zlib
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, Literal

import structlog

from floormesh.connectors.mqtt_generic import MqttInboundConfig, map_message
from floormesh.core.bus import EventBus
from floormesh.core.events import EntityUpdated, ZoneEntered, ZoneExited
from floormesh.core.expressions import entity_context
from floormesh.core.ingest import Ingestor
from floormesh.core.model import ContractModel
from floormesh.core.state import EntityStore
from floormesh.core.types import UtcDatetime
from floormesh.core.zones import Zone, ZoneEngine

if TYPE_CHECKING:
    from floormesh.core.entity import Entity
    from floormesh.widgets.engine import WidgetEngine
    from floormesh.widgets.models import ResolvedWidget

log = structlog.get_logger(__name__)

TARGET: Final = 0.7
"""The share of a core the estimates let the server use: the rest is for bursts, the web
client's requests and the periodic work (alarms, metrics, history)."""

INGEST_FACTOR: Final = 1.8
"""A message's real cost over what the measure goes through: the bus's subscribers (widget
events, alarm rules, metrics, outbound connectors), the history's records and the MQTT
client. From the load bench on the development machine: 555 µs of a core for each
message, against about 300 measured (docs/performance.md, how to work it out again).
The live views' work is measured as it is: the bench agrees with it (93 µs for an update
a view works out, 5 µs for one a session receives)."""

ENTITIES: Final = 200
PER_STAGE: Final = 0.25
"""Seconds of wall time each stage runs for (at least `MIN_ITEMS` items)."""

MIN_ITEMS: Final = 200
BATCH: Final = 50


class CapacityReport(ContractModel):
    """What the server can carry on this machine, as measured when it started."""

    measured_at: UtcDatetime
    seconds: float
    """How long the measure took."""

    cpu_available: float
    """The share of a core the server got while measuring (the best of three moments):
    less than 1 when other work on the machine takes the CPU from it."""

    ingest_us: float
    """CPU time of one message ingested, in microseconds: mapping, the entity, its zones,
    the bus, and what follows it (`INGEST_FACTOR`)."""

    look_us: float
    """CPU time of one entity's look worked out (its widget resolved): once an update for
    the live views that draw it the same way, more for those with overrides."""

    update_us: float
    """CPU time of one entity's update put into one live view's message (a feed, shared by
    the sessions that see the same): its JSON."""

    send_us: float
    """CPU time of one entity's update received by one live session: its frame compressed
    (unless `ws_compression` is off) and written."""

    target: float
    """The share of a core the estimates let the server use."""

    messages_per_second: float
    """Messages it can ingest a second, with no live session."""

    view_updates_per_second: float
    """Entity updates its live views can work out a second, each different view counting
    once, with nothing else to do."""

    session_updates_per_second: float
    """Entity updates it can send to live sessions a second, with nothing else to do (100
    sessions each seeing 20 updates a second are 2,000)."""


def calibrate(
    zones: tuple[Zone, ...],
    widgets: "WidgetEngine",
    subscribers: int,
    now: datetime,
    *,
    per_stage: float = PER_STAGE,
    compression: bool = True,
) -> CapacityReport:
    """Measure; blocks for about five times `per_stage`. Without `compression`
    (`ws_compression` off), a session's update costs its frame written to a socket."""
    started = time.perf_counter()
    # How much of a core it gets, at three moments: a burst of other work at start (every
    # container of the machine starting at once) should not set the figures for good.
    probes = [_available(per_stage / 3)]
    floor, box = _area(zones)
    config = MqttInboundConfig.model_validate(
        {
            "subscriptions": [
                {
                    "topic": "capacity/{kind}/{id}",
                    "mapping": {
                        "id": "{id}",
                        "kind": "{kind}",
                        "position": {
                            "x": "$.x",
                            "y": "$.y",
                            "theta": {"path": "$.heading", "unit": "deg"},
                            "floor": {"path": "$.floor", "default": floor},
                        },
                        "status": "$.status",
                        "attributes": {"battery": "$.battery", "load": "$.load"},
                    },
                }
            ]
        }
    )
    store = EntityStore()
    bus = EventBus()
    for _ in range(max(subscribers, 1)):
        # Queues large enough for the measure: dropping would warn in the server's log.
        bus.subscribe(EntityUpdated, ZoneEntered, ZoneExited, maxsize=1_000_000, name="capacity")
    ingestor = Ingestor(store=store, bus=bus, zones=ZoneEngine(zones), clock=lambda: now)
    messages = [_message(i, box) for i in range(1000)]

    def ingest(i: int) -> None:
        topic, payload = messages[i % len(messages)]
        stamp = now + timedelta(milliseconds=i)
        for patch in map_message(config, "capacity", topic, payload, stamp).patches:
            ingestor.ingest(patch)

    ingest_us = round(_cost(ingest, per_stage) * 1e6 * INGEST_FACTOR, 1)
    probes.append(_available(per_stage / 3))
    entities = [e for e in store.snapshot() if e.position is not None][:ENTITIES]
    if not entities:  # nothing ingested (a mapping that no longer fits): say nothing false
        raise RuntimeError("the capacity measure ingested nothing")

    def moved(i: int) -> "Entity":
        entity = entities[i % len(entities)]
        return entity.model_copy(update={"status": "moving" if i % 2 else "idle"})

    def look(i: int) -> "ResolvedWidget":
        entity = moved(i)  # an update: a new entity, whose look nobody has worked out yet
        entity_context(entity)
        return widgets.resolve(entity)

    look_us = round(_cost(look, per_stage) * 1e6, 1)
    worked = [(entity, widgets.resolve(entity)) for entity in map(moved, range(1000))]

    def update(i: int) -> str:
        entity, resolved = worked[i % len(worked)]  # as a feed does for each update of its view
        return f'{{"entity":{entity.model_dump_json()},"widget":{resolved.model_dump_json()}}}'

    update_us = round(_cost(update, per_stage) * 1e6, 1)
    # Deltas of five different updates each, never the same twice: zlib keeps what it
    # saw, and compresses a repeated message for nothing.
    updates = [update(i).encode() for i in range(1000)]
    frames = [b"[" + b",".join(updates[i : i + 5]) + b"]" for i in range(0, len(updates), 5)]
    encoders = [zlib.compressobj(wbits=-12, memLevel=5) for _ in range(8)]  # as uvicorn's
    near, far = socket.socketpair()  # uncompressed, the cost is in the writes

    def send(i: int) -> None:
        frame = frames[i % len(frames)]
        if not compression:
            near.sendall(frame)
            far.recv(len(frame), socket.MSG_WAITALL)
            return
        encoder = encoders[i % len(encoders)]
        encoder.compress(frame)
        encoder.flush(zlib.Z_SYNC_FLUSH)

    try:
        send_us = max(round(_cost(send, per_stage) * 1e6 / 5, 1), 0.1)
    finally:
        near.close()
        far.close()
    probes.append(_available(per_stage / 3))
    available = round(max(probes), 3)
    budget = TARGET * available * 1e6  # from the figures as told, so that they add up
    report = CapacityReport(
        measured_at=now,
        seconds=round(time.perf_counter() - started, 3),
        cpu_available=available,
        ingest_us=ingest_us,
        look_us=look_us,
        update_us=update_us,
        send_us=send_us,
        target=TARGET,
        messages_per_second=round(budget / ingest_us),
        view_updates_per_second=round(budget / (look_us + update_us)),
        session_updates_per_second=round(budget / send_us),
    )
    log.info("capacity measured", **report.model_dump(mode="json", exclude={"measured_at"}))
    return report


def _available(seconds: float) -> float:
    """The share of a core this thread gets: CPU time over wall time, busy all along."""
    cpu, wall = time.thread_time(), time.perf_counter()
    spin = 0
    while time.perf_counter() - wall < seconds:
        for i in range(2000):
            spin += i
    return min(1.0, (time.thread_time() - cpu) / (time.perf_counter() - wall))


def _cost(work: Callable[[int], Any], seconds: float) -> float:
    """CPU seconds of one `work(i)`, running it for about `seconds` of wall time."""
    count = 0
    cpu = time.thread_time()
    until = time.perf_counter() + seconds
    while count < MIN_ITEMS or time.perf_counter() < until:
        for _ in range(BATCH):
            work(count)
            count += 1
    return (time.thread_time() - cpu) / count


def _area(zones: tuple[Zone, ...]) -> tuple[str, tuple[float, float, float, float]]:
    """A floor with zones and its bounding box, where the synthetic entities move."""
    if not zones:
        return "A1", (0.0, 0.0, 50.0, 30.0)
    floor = zones[0].floor
    points = [p for z in zones if z.floor == floor for p in z.shape]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return floor, (min(xs), min(ys), max(xs), max(ys))


def _message(i: int, box: tuple[float, float, float, float]) -> tuple[str, bytes]:
    """The i-th synthetic message: an AGV somewhere in the box, as a device sends it."""
    x0, y0, x1, y1 = box
    angle = i * 0.61803398875
    x = x0 + (x1 - x0) * (0.5 + 0.45 * math.cos(angle))
    y = y0 + (y1 - y0) * (0.5 + 0.45 * math.sin(angle * 1.3))
    payload = {"x": round(x, 3), "y": round(y, 3), "heading": round(angle * 57.3 % 360, 1),
               "status": "moving", "battery": 50 + i % 50, "load": i % 3 == 0}  # fmt: skip
    return f"capacity/agv/capacity-{i % ENTITIES:03d}", json.dumps(payload).encode()


# --- the load now (DL5) ----------------------------------------------------------------

LAG_EVERY: Final = 0.25
"""How often the event loop's lag is sampled, in seconds."""

LAG_WINDOW: Final = 60.0
RATE_EVERY: Final = 5.0
RATE_WINDOW: Final = 30.0
BUSY_WINDOW: Final = 10.0

OVERLOADED_LAG: Final = 0.25
"""The loop this late at the 95th percentile over the last 10 s is overloaded."""

START_GRACE: Final = 60.0
"""Seconds after the watch starts in which a late loop is not overload: starting is busy
work (seeding, reading the history back), and every client reconnects then."""

LATE_LAG: Final = 0.1
NEAR: Final = 0.8
"""A load past this share of the capacity is near it."""

type LoadState = Literal["ok", "near", "over"]


@dataclass(frozen=True, slots=True)
class LoadCounters:
    """What the server has done so far, read every 5 s (totals, but `sessions`)."""

    messages: int
    """Messages its inbound connectors handled."""

    view_updates: int
    """Entity updates its live views worked out (once a view, whatever its sessions)."""

    looks: int
    """Looks its live views had worked out for them (shared by those that draw alike)."""

    session_updates: int
    """Entity updates handed to live sessions."""

    coalesced: int
    """Messages replaced by a newer one on their topic (the backend behind)."""

    sessions: int
    """Live sessions open now."""


class LoadReport(ContractModel):
    """How much of what it can carry the server carries now, and how far it could go."""

    messages_per_second: float
    """Messages the inbound connectors handled a second, over the last 30 s."""

    view_updates_per_second: float
    """Entity updates the live views worked out a second, over the last 30 s."""

    session_updates_per_second: float
    """Entity updates handed to live sessions a second, over the last 30 s."""

    sessions: int
    cpu: float
    """The share of a core the server used, over the last 30 s."""

    loop_lag_p95_ms: float
    """How late the event loop ran what was due, at the 95th percentile, over the last
    minute: the first sign of more work than time."""

    loop_lag_max_ms: float
    coalescing: bool
    """Whether MQTT messages coalesced over the last 10 s: ingestion does not keep up."""

    load: float | None
    """What the rates above cost at the costs measured at start, over what the server may
    use: 1 is its capacity. None when the capacity was not measured."""

    more_messages_per_second: float | None
    """Messages a second it could take on besides, with the live views and sessions they
    would feed as now, before its capacity."""

    more_sessions: int | None
    """Live sessions it could take on besides, seeing what the open ones see on average,
    before its capacity. None without a session open."""

    state: LoadState
    """`over` while ingestion does not keep up (messages coalesce) or the loop is 250 ms
    late, `near` past 80% of the capacity or with the loop 100 ms late, `ok` otherwise."""


class LoadMonitor:
    """Samples the event loop's lag, and the server's counters every 5 s."""

    def __init__(
        self,
        counters: Callable[[], LoadCounters],
        capacity: Callable[[], CapacityReport | None],
        *,
        observe_lag: Callable[[float], None] | None = None,
        cpu: Callable[[], float] = time.process_time,
    ) -> None:
        self._counters = counters
        self._capacity = capacity
        self._observe_lag = observe_lag
        self._cpu = cpu
        self._lags: deque[tuple[float, float]] = deque()
        self._counts: deque[tuple[float, LoadCounters, float]] = deque()
        self._first: float | None = None

    async def run(self, every: float = LAG_EVERY) -> None:
        loop = asyncio.get_running_loop()
        told = -math.inf
        while True:
            due = loop.time() + every
            await asyncio.sleep(every)
            now = loop.time()
            try:
                self.sample(now, max(0.0, now - due))
            except Exception:  # a counter that fails never stops the watch
                if now - told >= 60:
                    told = now
                    log.exception("the load could not be sampled")

    def sample(self, now: float, lag: float) -> None:
        """One lag measured at `now` (seconds, monotonic); the counters every 5 s."""
        if self._first is None:
            self._first = now
        self._lags.append((now, lag))
        while self._lags and now - self._lags[0][0] > LAG_WINDOW:
            self._lags.popleft()
        if self._observe_lag is not None:
            self._observe_lag(lag)
        if not self._counts or now - self._counts[-1][0] >= RATE_EVERY:
            self._counts.append((now, self._counters(), self._cpu()))
            while len(self._counts) > 2 and now - self._counts[1][0] >= RATE_WINDOW:
                self._counts.popleft()

    def overloaded(self) -> bool:
        """Ingestion that does not keep up (messages coalesced over the last 10 s), or the
        loop late past `OVERLOADED_LAG` at the 95th percentile over the last 10 s (not in
        the first minute: `START_GRACE`)."""
        return self._coalescing() or self._late()

    def refusing(self) -> bool:
        """Whether new live sessions should wait: while ingestion does not keep up. A late
        loop alone does not refuse: other work on the machine can make it late (the CI's
        browser beside the server), and refusing the server's users relieves nothing."""
        return self._coalescing()

    def _late(self) -> bool:
        if not self._lags or self._first is None:
            return False
        latest = self._lags[-1][0]
        if latest - self._first < START_GRACE:
            return False
        recent = [lag for at, lag in self._lags if latest - at <= BUSY_WINDOW]
        return _p95(recent) > OVERLOADED_LAG

    def _coalescing(self) -> bool:
        if len(self._counts) < 2:
            return False
        latest, now = self._counts[-1][1], self._counts[-1][0]
        before = next(
            (c for at, c, _ in reversed(self._counts) if now - at >= BUSY_WINDOW),
            self._counts[0][1],
        )
        return latest.coalesced > before.coalesced

    def report(self) -> LoadReport:
        lags = [lag for _, lag in self._lags]
        messages = looks = views = sessions_rate = cpu = 0.0
        sessions = 0
        if self._counts:
            sessions = self._counts[-1][1].sessions
        if len(self._counts) >= 2:
            (t0, c0, cpu0), (t1, c1, cpu1) = self._counts[0], self._counts[-1]
            span = max(t1 - t0, 1e-9)
            messages = (c1.messages - c0.messages) / span
            views = (c1.view_updates - c0.view_updates) / span
            looks = (c1.looks - c0.looks) / span
            sessions_rate = (c1.session_updates - c0.session_updates) / span
            cpu = (cpu1 - cpu0) / span
        capacity = self._capacity()
        load = more_messages = None
        more_sessions = None
        if capacity is not None:
            budget = capacity.target * capacity.cpu_available * 1e6
            used = (
                messages * capacity.ingest_us
                + looks * capacity.look_us
                + views * capacity.update_us
                + sessions_rate * capacity.send_us
            )
            load = used / budget
            room = max(0.0, budget - used)
            per_message = capacity.ingest_us  # and the views and sessions it feeds, as now
            if messages > 0:
                follows = looks * capacity.look_us + views * capacity.update_us
                per_message += (follows + sessions_rate * capacity.send_us) / messages
            more_messages = round(room / per_message, 1)
            if sessions > 0 and sessions_rate > 0:
                more_sessions = math.floor(room / (sessions_rate / sessions * capacity.send_us))
        p95 = _p95(lags)
        state: LoadState = "ok"
        if self.overloaded():
            state = "over"
        elif (load is not None and load >= NEAR) or p95 > LATE_LAG:
            state = "near"
        return LoadReport(
            messages_per_second=round(messages, 1),
            view_updates_per_second=round(views, 1),
            session_updates_per_second=round(sessions_rate, 1),
            sessions=sessions,
            cpu=round(cpu, 3),
            loop_lag_p95_ms=round(p95 * 1000, 1),
            loop_lag_max_ms=round(max(lags, default=0.0) * 1000, 1),
            coalescing=self._coalescing(),
            load=round(load, 3) if load is not None else None,
            more_messages_per_second=more_messages,
            more_sessions=more_sessions,
            state=state,
        )


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)]
