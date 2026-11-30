"""Test doubles for connector tests."""

from datetime import timedelta
from typing import Any

from floormesh.connectors.base import (
    ConnectorConfig,
    ConnectorContext,
    InboundConnector,
    OutboundConfig,
    OutboundConnector,
)
from floormesh.core.bus import EventBus
from floormesh.core.events import BaseEvent
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from tests.support import FakeClock


def make_context(clock: FakeClock) -> ConnectorContext:
    bus = EventBus()
    return ConnectorContext(
        ingestor=Ingestor(store=EntityStore(), bus=bus, clock=clock), bus=bus, clock=clock
    )


class EchoConfig(ConnectorConfig):
    count: int = 1
    crash_first: int = 0
    """Crash that many times before behaving."""


class EchoConnector(InboundConnector[EchoConfig]):
    """Emits `count` sensors once, optionally crashing a few times first."""

    config_model = EchoConfig
    restart_delay = 0.001

    runs = 0

    async def run(self) -> None:
        self.runs += 1
        if self.runs <= self.config.crash_first:
            raise RuntimeError(f"boom {self.runs}")
        for i in range(self.config.count):
            self.emit(self.patch(f"s-{i}", kind="sensor", status="ok"))


class RecorderConfig(OutboundConfig):
    fail_on: tuple[str, ...] = ()


class RecorderConnector(OutboundConnector[RecorderConfig]):
    """Records the events it receives; fails on the event types listed in `fail_on`."""

    config_model = RecorderConfig

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.received: list[BaseEvent] = []
        self.opened = self.closed = False

    async def open(self) -> None:
        self.opened = True

    async def close(self) -> None:
        self.closed = True

    async def handle(self, event: BaseEvent) -> None:
        if event.type in self.config.fail_on:
            raise ConnectionError("destination unreachable")
        self.received.append(event)


ONE_SECOND = timedelta(seconds=1)
