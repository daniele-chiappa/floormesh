"""What the server can carry, measured at start (DL4, ADR-0033)."""

from structlog.testing import capture_logs

from floormesh.capacity import TARGET, calibrate
from floormesh.core.bus import EventBus
from floormesh.core.state import EntityStore
from floormesh.core.zones import Zone
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.registry import WidgetRegistry
from tests.live.conftest import EXAMPLES
from tests.support import T0

ZONES = (
    Zone.model_validate(
        {"id": "hall", "floor": "A1", "type": "area", "shape": ((0, 0), (60, 0), (60, 30), (0, 30))}
    ),
    Zone.model_validate(
        {
            "id": "press",
            "floor": "A1",
            "type": "danger",
            "shape": ((26, 3), (34, 3), (34, 9), (26, 9)),
        }
    ),
)


def test_the_measure_gives_costs_and_what_they_allow() -> None:
    bus, store = EventBus(), EntityStore()
    widgets = WidgetEngine(WidgetRegistry.load([EXAMPLES]), store, bus)
    with capture_logs() as logs:
        report = calibrate(ZONES, widgets, subscribers=5, now=T0, per_stage=0.02)
    assert report.measured_at == T0
    assert 0 < report.cpu_available <= 1
    assert report.ingest_us > 0
    assert report.look_us > 0
    assert report.update_us > 0
    assert report.send_us > 0
    budget = TARGET * report.cpu_available * 1e6
    assert abs(report.messages_per_second - budget / report.ingest_us) <= 1
    look_and_json = report.look_us + report.update_us  # a view that shares no look
    assert abs(report.view_updates_per_second - budget / look_and_json) <= 1
    assert abs(report.session_updates_per_second - budget / report.send_us) <= 1
    assert [e["event"] for e in logs] == ["capacity measured"]  # no lagging subscriber
    assert store.snapshot() == []  # its own store and bus, not these
    assert bus.subscriber_count == 0


def test_sessions_cost_less_without_compression() -> None:
    widgets = WidgetEngine(WidgetRegistry.load([EXAMPLES]), EntityStore(), EventBus())

    deflated = calibrate((), widgets, subscribers=0, now=T0, per_stage=0.02)
    plain = calibrate((), widgets, subscribers=0, now=T0, per_stage=0.02, compression=False)

    assert 0 < plain.send_us < deflated.send_us / 2
    assert plain.session_updates_per_second > deflated.session_updates_per_second


def test_it_measures_without_zones_too() -> None:
    widgets = WidgetEngine(WidgetRegistry.load([EXAMPLES]), EntityStore(), EventBus())
    assert calibrate((), widgets, subscribers=0, now=T0, per_stage=0.01).messages_per_second > 0
