import asyncio
import uuid

import pytest
from pydantic import ValidationError
from structlog.testing import capture_logs

from floormesh.connectors.log import LogConfig, LogConnector
from floormesh.core.entity import EntityPatch
from floormesh.core.events import (
    AssignmentCreated,
    ConnectorLost,
    LocationStates,
    ZoneEntered,
    ZoneRef,
)
from floormesh.core.locations import LocationChange
from tests.connectors.support import (
    EchoConfig,
    EchoConnector,
    RecorderConfig,
    RecorderConnector,
    make_context,
)
from tests.support import FakeClock, at

CLEARED = LocationChange(code="A-1", state=None)


async def settle() -> None:
    for _ in range(20):
        await asyncio.sleep(0.002)


class TestInbound:
    def test_emit_ingests_and_counts(self, clock: FakeClock) -> None:
        context = make_context(clock)
        connector = EchoConnector("echo", EchoConfig(), context, type_name="echo")

        result = connector.emit(connector.patch("s-1", kind="sensor"))

        assert result.outcome == "created"
        assert context.ingestor.store.get("s-1") is not None
        assert connector.health.messages_total == 1

    def test_emit_refuses_patches_for_another_source(self, clock: FakeClock) -> None:
        connector = EchoConnector("echo", EchoConfig(), make_context(clock), type_name="echo")

        with pytest.raises(ValueError, match="cannot emit patches for 'other'"):
            connector.emit(EntityPatch(id="s-1", source="other", kind="sensor"))

    def test_rejections_are_counted(self, clock: FakeClock) -> None:
        connector = EchoConnector("echo", EchoConfig(), make_context(clock), type_name="echo")

        result = connector.emit(connector.patch("s-1"))  # no kind: cannot create

        assert result.outcome == "rejected"
        assert connector.health.rejected_total == 1
        assert connector.health.last_error is not None

    async def test_run_is_supervised_and_restarted_after_crashes(self, clock: FakeClock) -> None:
        context = make_context(clock)
        lost = context.bus.subscribe(ConnectorLost)
        connector = EchoConnector(
            "echo", EchoConfig(count=2, crash_first=2), context, type_name="echo"
        )

        await connector.start()
        await settle()

        assert connector.runs == 3
        assert len(context.ingestor.store) == 2
        assert connector.health.state == "stopped"  # run() returned on its own
        # Crashing before ever connecting loses nothing; stopping once connected does.
        assert [getattr(e, "reason", None) for e in lost.drain()] == ["stopped"]
        await connector.stop()

    async def test_stop_cancels_the_running_loop(self, clock: FakeClock) -> None:
        class Forever(EchoConnector):
            async def run(self) -> None:
                self.emit(self.patch("s-0", kind="sensor"))
                await asyncio.Event().wait()

        connector = Forever("echo", EchoConfig(), make_context(clock), type_name="echo")
        await connector.start()
        await settle()
        assert connector.health.state == "connected"

        await connector.stop()

        assert connector.health.snapshot().state == "stopped"

    async def test_a_cancellation_made_an_error_still_stops_it(self, clock: FakeClock) -> None:
        """A library that turns the cancellation into an error of its own (pymodbus does)
        must not get the connector restarted: it would never stop."""

        class Hiding(EchoConnector):
            async def run(self) -> None:
                self.runs += 1
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    raise RuntimeError("request cancelled outside library") from None

        connector = Hiding("echo", EchoConfig(), make_context(clock), type_name="echo")
        await connector.start()
        await settle()

        await asyncio.wait_for(connector.stop(), 2)

        assert connector.runs == 1
        assert connector.health.snapshot().state == "stopped"


class TestOutbound:
    def zone_event(self) -> ZoneEntered:
        return ZoneEntered(ts=at(0), entity_id="agv-1", zone=ZoneRef(id="z", type="danger"))

    async def test_forwards_subscribed_events_only(self, clock: FakeClock) -> None:
        context = make_context(clock)
        connector = RecorderConnector(
            "rec", RecorderConfig(events=("zone.entered",)), context, type_name="recorder"
        )
        await connector.start()
        assert connector.opened
        assert connector.health.state == "connected"

        context.bus.publish(ConnectorLost(ts=at(0), source="x"))
        context.bus.publish(self.zone_event())
        await settle()

        assert [e.type for e in connector.received] == ["zone.entered"]
        assert connector.health.messages_total == 1
        await connector.stop()
        assert connector.closed
        assert context.bus.subscriber_count == 0

    async def test_delivery_failures_are_counted_not_fatal(self, clock: FakeClock) -> None:
        context = make_context(clock)
        config = RecorderConfig(
            events=("zone.entered", "connector.lost"), fail_on=("zone.entered",)
        )
        connector = RecorderConnector("rec", config, context, type_name="recorder")
        await connector.start()

        context.bus.publish(self.zone_event())
        context.bus.publish(ConnectorLost(ts=at(1), source="x"))
        await settle()

        assert [e.type for e in connector.received] == ["connector.lost"]
        assert connector.health.rejected_total == 1
        assert connector.health.last_error == "ConnectionError: destination unreachable"
        await connector.stop()

    async def test_what_came_from_its_system_is_not_sent_back(self, clock: FakeClock) -> None:
        """ADR-0042: an outbound connector telling `mes` gets no change `mes` made."""
        context = make_context(clock)
        events = ("assignment.created", "location.state", "entity.updated")
        config = RecorderConfig(events=events, source="mes")
        connector = RecorderConnector("rec", config, context, type_name="recorder")
        await connector.start()

        def assigned(source: str) -> AssignmentCreated:
            return AssignmentCreated(
                ts=at(0), assignment=uuid.UUID(int=1), revision=1, person=uuid.UUID(int=2),
                target_kind="entity", target="wb-1", start=at(0), source=source,
            )  # fmt: skip

        context.bus.publish(assigned("mes"))
        context.bus.publish(assigned("manual"))
        context.bus.publish(LocationStates(ts=at(0), map="hall", changes=(CLEARED,), source="mes"))
        context.bus.publish(LocationStates(ts=at(0), map="hall", changes=(CLEARED,), source="wms"))
        context.ingestor.ingest(EntityPatch(id="m-1", source="mes", kind="sensor"))
        context.ingestor.ingest(EntityPatch(id="s-1", source="sim", kind="sensor"))
        await settle()

        assert [e.origin() for e in connector.received] == ["manual", "wms", "sim"]
        assert connector.health.messages_total == 3  # the others are not counted
        await connector.stop()

    def test_events_must_be_known(self) -> None:
        with pytest.raises(ValidationError, match=r"unknown event.*zone\.entred"):
            RecorderConfig(events=("zone.entred",))

    def test_events_are_required(self) -> None:
        with pytest.raises(ValidationError, match="events"):
            RecorderConfig(events=())


async def test_the_log_connector_logs_events(clock: FakeClock) -> None:
    context = make_context(clock)
    connector = LogConnector("log", LogConfig(events=("zone.entered",)), context, type_name="log")
    await connector.start()

    with capture_logs() as logs:
        context.bus.publish(
            ZoneEntered(ts=at(0), entity_id="agv-1", zone=ZoneRef(id="z", type="danger"))
        )
        await settle()
    await connector.stop()

    [entry] = [e for e in logs if e["event"] == "zone.entered"]
    assert entry["payload"]["zone"]["type"] == "danger"
    assert connector.health.messages_total == 1
