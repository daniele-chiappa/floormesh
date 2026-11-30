"""What the backend is doing, for Prometheus (`GET /metrics`, DO1).

Durations of the periodic work are measured where it runs (`Telemetry.timed`); the
rest is read from the running backend when Prometheus asks: connectors, entities,
the bus's subscribers, live sessions, history not written yet, alarm notifications
not delivered yet.
"""

import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Final

from prometheus_client import (
    CollectorRegistry,
    Histogram,
    PlatformCollector,
    ProcessCollector,
    generate_latest,
)
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily, Metric
from prometheus_client.registry import Collector

from floormesh import __version__

if TYPE_CHECKING:
    from floormesh.runtime import Runtime

CONTENT_TYPE: Final = "text/plain; version=0.0.4; charset=utf-8"

TICK_BUCKETS: Final = (0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5)
LAG_BUCKETS: Final = (0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)
JOB_BUCKETS: Final = (0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0, 600.0)


class Telemetry:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        ProcessCollector(registry=self.registry)
        PlatformCollector(registry=self.registry)
        self.ticks = Histogram(
            "floormesh_tick_seconds",
            "How long one round of periodic work took, by loop.",
            ["loop"],
            buckets=TICK_BUCKETS,
            registry=self.registry,
        )
        self.lag = Histogram(
            "floormesh_event_loop_lag_seconds",
            "How late the event loop ran what was due (ADR-0033): more work than time.",
            buckets=LAG_BUCKETS,
            registry=self.registry,
        )
        self.map_jobs = Histogram(
            "floormesh_map_job_seconds",
            "How long heavy work on maps' drawings took, by kind: analysis, estimate, floor "
            "(the editor's), draft, published, archived (a whole version's build).",
            ["kind"],
            buckets=JOB_BUCKETS,
            registry=self.registry,
        )
        self._undelivered: int | None = None

    def observe(self, loop: str, seconds: float) -> None:
        self.ticks.labels(loop=loop).observe(seconds)

    def map_job(self, kind: str, seconds: float) -> None:
        self.map_jobs.labels(kind=kind).observe(seconds)

    @contextmanager
    def timed(self, loop: str) -> Iterator[None]:
        started = time.perf_counter()
        try:
            yield
        finally:
            self.observe(loop, time.perf_counter() - started)

    def watch(self, runtime: "Runtime") -> None:
        self.registry.register(_RuntimeCollector(runtime, self))

    async def scrape(self, runtime: "Runtime") -> bytes:
        """The exposition, after reading what needs the database."""
        store = runtime.alarm_store
        self._undelivered = await store.undelivered() if store is not None else None
        return generate_latest(self.registry)


class _RuntimeCollector(Collector):
    def __init__(self, runtime: "Runtime", telemetry: Telemetry) -> None:
        self._runtime = runtime
        self._telemetry = telemetry

    def collect(self) -> Iterator[Metric]:
        runtime = self._runtime
        info = GaugeMetricFamily("floormesh_build_info", "The running version.", labels=["version"])
        info.add_metric([__version__], 1)
        yield info
        up = GaugeMetricFamily("floormesh_ready", "1 once every part of the backend has started.")
        up.add_metric([], 1 if runtime.started else 0)
        yield up
        yield from self._connectors()
        yield from self._entities()
        yield from self._bus()
        yield from self._live()
        yield from self._history()
        yield from self._capacity()
        if self._telemetry._undelivered is not None:
            pending = GaugeMetricFamily(
                "floormesh_alarm_notifications_undelivered",
                "Alarm notifications neither delivered nor given up yet.",
            )
            pending.add_metric([], self._telemetry._undelivered)
            yield pending

    def _capacity(self) -> Iterator[Metric]:
        sent = CounterMetricFamily(
            "floormesh_live_updates_sent", "Entity updates handed to live sessions."
        )
        sent.add_metric([], self._runtime.live.updates_sent)
        yield sent
        worked = CounterMetricFamily(
            "floormesh_live_view_updates",
            "Entity updates the live views worked out, once a view whatever its sessions.",
        )
        worked.add_metric([], self._runtime.live.view_updates)
        yield worked
        load = self._runtime.load.report()
        over = GaugeMetricFamily(
            "floormesh_overloaded",
            "1 while the server is over its capacity: MQTT messages coalesce, or its loop is late.",
        )
        over.add_metric([], 1 if load.state == "over" else 0)
        yield over
        if load.load is not None:
            ratio = GaugeMetricFamily(
                "floormesh_load_ratio",
                "What the current rates cost over what the server may use: 1 is its capacity.",
            )
            ratio.add_metric([], load.load)
            yield ratio
        report = self._runtime.capacity
        if report is None:
            return
        for name, value, help_ in (
            ("messages_per_second", report.messages_per_second,
             "Messages it can ingest a second on this machine, as measured at start."),
            ("view_updates_per_second", report.view_updates_per_second,
             "Entity updates its live views can work out a second, as measured at start."),
            ("session_updates_per_second", report.session_updates_per_second,
             "Entity updates it can send to live sessions a second, as measured at start."),
            ("cpu_available", report.cpu_available,
             "The share of a core it got while measuring at start."),
        ):  # fmt: skip
            gauge = GaugeMetricFamily(f"floormesh_capacity_{name}", help_)
            gauge.add_metric([], value)
            yield gauge

    def _connectors(self) -> Iterator[Metric]:
        labels = ["connector", "type", "direction"]
        up = GaugeMetricFamily(
            "floormesh_connector_up", "1 while the connector is connected.", labels=labels
        )
        state = GaugeMetricFamily(
            "floormesh_connector_state",
            "1 for the connector's state.",
            labels=["connector", "state"],
        )
        messages = CounterMetricFamily(
            "floormesh_connector_messages", "Messages handled.", labels=["connector"]
        )
        rejected = CounterMetricFamily(
            "floormesh_connector_rejected",
            "Inbound: patches refused; outbound: events not delivered.",
            labels=["connector"],
        )
        coalesced = CounterMetricFamily(
            "floormesh_connector_coalesced",
            "Inbound: messages replaced by a newer one on their topic, the backend behind.",
            labels=["connector"],
        )
        dropped = CounterMetricFamily(
            "floormesh_connector_dropped",
            "Lost because the connector could not keep up: events (outbound), messages (inbound).",
            labels=["connector"],
        )
        last = GaugeMetricFamily(
            "floormesh_connector_last_message_timestamp_seconds",
            "When the connector last handled a message.",
            labels=["connector"],
        )
        for health in self._runtime.connectors.health():
            up.add_metric([health.id, health.type, health.direction], health.state == "connected")
            state.add_metric([health.id, health.state], 1)
            messages.add_metric([health.id], health.messages_total)
            rejected.add_metric([health.id], health.rejected_total)
            dropped.add_metric([health.id], health.dropped_total)
            coalesced.add_metric([health.id], health.coalesced_total)
            if health.last_message_at is not None:
                last.add_metric([health.id], health.last_message_at.timestamp())
        yield from (up, state, messages, rejected, dropped, coalesced, last)

    def _entities(self) -> Iterator[Metric]:
        entities = GaugeMetricFamily(
            "floormesh_entities", "Live entities, by source.", labels=["source"]
        )
        for source, count in sorted(
            Counter(e.source for e in self._runtime.store.snapshot()).items()
        ):
            entities.add_metric([source], count)
        yield entities

    def _bus(self) -> Iterator[Metric]:
        depth = GaugeMetricFamily(
            "floormesh_bus_queue_depth", "Events waiting, by subscriber.", labels=["subscriber"]
        )
        dropped = CounterMetricFamily(
            "floormesh_bus_dropped",
            "Events a lagging subscriber lost, by subscriber.",
            labels=["subscriber"],
        )
        by_name: dict[str, tuple[int, int]] = {}
        for subscription in self._runtime.bus.subscriptions:
            waiting, lost = by_name.get(subscription.name, (0, 0))
            by_name[subscription.name] = (waiting + subscription.depth, lost + subscription.dropped)
        for name, (waiting, lost) in sorted(by_name.items()):
            depth.add_metric([name], waiting)
            dropped.add_metric([name], lost)
        yield from (depth, dropped)

    def _live(self) -> Iterator[Metric]:
        sessions = GaugeMetricFamily(
            "floormesh_live_sessions",
            "Open live subscriptions, by view (share links counted with their view).",
            labels=["view"],
        )
        by_view = Counter(session.view.spec.id for session in self._runtime.live.sessions)
        for view, count in sorted(by_view.items()):
            sessions.add_metric([view], count)
        yield sessions

    def _history(self) -> Iterator[Metric]:
        pending = GaugeMetricFamily(
            "floormesh_history_pending",
            "History kept in memory, not written to the database yet, by kind.",
            labels=["kind"],
        )
        runtime = self._runtime
        pending.add_metric(["positions"], runtime.history.pending)
        pending.add_metric(["states"], runtime.states.pending)
        pending.add_metric(["events"], runtime.events.pending)
        yield pending
