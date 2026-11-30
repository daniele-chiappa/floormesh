"""The load against the capacity measured at start (DL5, ADR-0033)."""

import asyncio
from dataclasses import replace

from structlog.testing import capture_logs

from floormesh.capacity import CapacityReport, LoadCounters, LoadMonitor
from tests.support import T0

CAPACITY = CapacityReport(
    measured_at=T0,
    seconds=1.0,
    cpu_available=1.0,
    ingest_us=500.0,
    look_us=80.0,
    update_us=20.0,
    send_us=5.0,
    target=0.5,
    messages_per_second=1000,
    view_updates_per_second=5000,
    session_updates_per_second=100000,
)


class Server:
    """Counters that grow at the rates a test sets."""

    def __init__(self) -> None:
        self.counters = LoadCounters(0, 0, 0, 0, 0, 0)
        self.cpu = 0.0


def monitor(server: Server, capacity: CapacityReport | None = CAPACITY) -> LoadMonitor:
    return LoadMonitor(lambda: server.counters, lambda: capacity, cpu=lambda: server.cpu)


def run(watch: LoadMonitor, server: Server, seconds: int, *, messages: int = 0,
        views: int = 0, looks: int | None = None, updates: int = 0, coalesced: int = 0,
        sessions: int = 0,
        cpu: float = 0.1, lag: float = 0.001, start: float = 0.0) -> float:  # fmt: skip
    """`seconds` at these rates (a second), sampled 4 times a second; when it ends."""
    now = start
    for _ in range(seconds * 4):
        now += 0.25
        c = server.counters
        server.counters = replace(
            c,
            messages=c.messages + messages // 4,
            view_updates=c.view_updates + views // 4,
            looks=c.looks + (views if looks is None else looks) // 4,  # none shared, unless said
            session_updates=c.session_updates + updates // 4,
            coalesced=c.coalesced + coalesced // 4,
            sessions=sessions,
        )
        server.cpu += cpu / 4
        watch.sample(now, lag)
    return now


def test_the_rates_what_they_cost_and_how_far_it_could_go() -> None:
    server = Server()
    watch = monitor(server)
    run(watch, server, 40, messages=200, views=1000, updates=20000, sessions=20, cpu=0.45)
    report = watch.report()
    assert (report.messages_per_second, report.view_updates_per_second) == (200, 1000)
    assert (report.session_updates_per_second, report.sessions) == (20000, 20)
    assert report.cpu == 0.45
    # 200 * 500 µs + 1,000 * 100 µs + 20,000 * 5 µs = 0.3 s a second, of 0.5 it may use.
    assert report.load == 0.6
    # 0.2 s a second left; a message costs 500 µs, and 5 view and 100 session updates.
    assert report.more_messages_per_second == 133.3
    # A session sees 1,000 updates a second: 5,000 µs a second each.
    assert report.more_sessions == 40
    assert (report.state, report.coalescing) == ("ok", False)
    assert report.loop_lag_p95_ms == 1.0


def test_views_that_share_their_looks_cost_less() -> None:
    server = Server()
    watch = monitor(server)
    # Five views drawing alike: each update's look worked out once for the five.
    run(watch, server, 40, messages=200, views=1000, looks=200, updates=20000, sessions=20)
    # 200 * 500 µs + 200 * 80 µs + 1,000 * 20 µs + 20,000 * 5 µs = 0.236 s, of 0.5.
    assert watch.report().load == 0.472


def test_past_80_percent_it_is_near_and_nothing_more_fits_past_all_of_it() -> None:
    server = Server()
    watch = monitor(server)
    run(watch, server, 40, messages=800, sessions=0)
    assert (watch.report().load, watch.report().state) == (0.8, "near")
    run(watch, server, 40, messages=1200, start=40)
    report = watch.report()
    assert (report.more_messages_per_second, report.more_sessions) == (0.0, None)


def test_coalescing_or_a_late_loop_is_overloaded_until_it_passes() -> None:
    server = Server()
    watch = monitor(server)
    now = run(watch, server, 20, messages=100, lag=0.4)  # starting: busy, not overloaded
    assert not watch.overloaded()
    now = run(watch, server, 65, messages=100, start=now)
    assert watch.report().state == "ok"  # the start's lateness out of the last minute
    now = run(watch, server, 12, messages=100, coalesced=40, start=now)
    assert watch.overloaded()
    assert watch.refusing()  # ingestion does not keep up: new sessions wait
    assert (watch.report().state, watch.report().coalescing) == ("over", True)
    now = run(watch, server, 15, messages=100, start=now)
    assert not watch.overloaded()  # no message coalesced over the last 10 s
    now = run(watch, server, 5, messages=100, lag=0.4, start=now)
    assert watch.report().state == "over"
    assert watch.report().loop_lag_max_ms == 400.0
    assert not watch.refusing()  # the machine can make the loop late: users are let in
    run(watch, server, 12, messages=100, start=now)
    assert not watch.overloaded()
    assert watch.report().state == "near"  # the last minute's 95th percentile still says late


def test_without_a_capacity_the_load_is_not_told() -> None:
    server = Server()
    watch = monitor(server, capacity=None)
    run(watch, server, 10, messages=100, updates=10, sessions=1)
    report = watch.report()
    assert (report.load, report.more_messages_per_second, report.more_sessions) == (
        None, None, None,
    )  # fmt: skip
    assert monitor(Server()).report().messages_per_second == 0  # nothing sampled yet


async def test_a_counter_that_fails_stops_nothing() -> None:
    def broken() -> LoadCounters:
        raise RuntimeError("no luck")

    watch = LoadMonitor(broken, lambda: None)
    task = asyncio.create_task(watch.run(every=0.01))
    with capture_logs() as logs:
        await asyncio.sleep(0.05)
    assert not task.done()
    task.cancel()
    assert [e["event"] for e in logs] == ["the load could not be sampled"]  # once, not each time


async def test_it_measures_the_loops_lag() -> None:
    lags: list[float] = []
    watch = LoadMonitor(
        lambda: LoadCounters(0, 0, 0, 0, 0, 0), lambda: None, observe_lag=lags.append
    )
    task = asyncio.create_task(watch.run(every=0.01))
    await asyncio.sleep(0.05)
    task.cancel()
    assert lags
    assert all(lag >= 0 for lag in lags)
