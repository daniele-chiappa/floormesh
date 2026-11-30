import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from floormesh.connectors.manager import (
    ConnectorConfigError,
    ConnectorInstance,
    ConnectorManager,
    ConnectorsFile,
)
from floormesh.connectors.registry import ConnectorRegistry
from floormesh.core.bus import EventBus
from floormesh.core.entity import EntityPatch
from floormesh.core.events import ConnectorLost, ConnectorRestored
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from tests.connectors.support import EchoConnector, RecorderConnector
from tests.support import FakeClock


@pytest.fixture
def registry() -> ConnectorRegistry:
    registry = ConnectorRegistry()
    registry.register("echo", EchoConnector)
    registry.register("recorder", RecorderConnector)
    return registry


@pytest.fixture
def bus() -> EventBus:
    return EventBus()


@pytest.fixture
def manager(registry: ConnectorRegistry, bus: EventBus, clock: FakeClock) -> ConnectorManager:
    ingestor = Ingestor(store=EntityStore(), bus=bus, clock=clock)
    return ConnectorManager(registry, ingestor=ingestor, bus=bus, clock=clock)


def file(*instances: dict[str, Any]) -> ConnectorsFile:
    return ConnectorsFile.model_validate({"connectors": list(instances)})


def test_loads_yaml(tmp_path: Path) -> None:
    path = tmp_path / "connectors.yaml"
    path.write_text(
        "connectors:\n"
        "  - id: sim\n"
        "    type: simulator\n"
        "    lost_after: 10s\n"
        "    config: {floor: A1}\n",
        encoding="utf-8",
    )

    [instance] = ConnectorsFile.load(path).connectors

    assert (instance.id, instance.type) == ("sim", "simulator")
    assert instance.lost_after == timedelta(seconds=10)
    assert instance.config == {"floor": "A1"}


def test_an_empty_file_declares_no_connectors(tmp_path: Path) -> None:
    path = tmp_path / "connectors.yaml"
    path.write_text("", encoding="utf-8")

    assert ConnectorsFile.load(path).connectors == ()


def test_instance_ids_are_unique() -> None:
    with pytest.raises(ValidationError, match="duplicate connector id"):
        file({"id": "a", "type": "echo"}, {"id": "a", "type": "echo"})


def test_configure_reports_every_problem_at_once(manager: ConnectorManager) -> None:
    with pytest.raises(ConnectorConfigError) as caught:
        manager.configure(
            file(
                {"id": "a", "type": "nope"},
                {"id": "b", "type": "echo", "config": {"count": "many"}},
                {"id": "c", "type": "recorder", "config": {"events": ["zone.entered"]}},
            )
        )

    message = str(caught.value)
    assert "a: unknown connector type 'nope'" in message
    assert "b: count: Input should be a valid integer" in message
    assert "many" not in message  # what was written could be a secret
    assert "c:" not in message
    assert manager.connectors == []


def test_disabled_instances_are_skipped(manager: ConnectorManager) -> None:
    manager.configure(
        file({"id": "a", "type": "echo"}, {"id": "b", "type": "echo", "enabled": False})
    )

    assert [c.id for c in manager.connectors] == ["a"]


def test_connectors_may_accept_positions_from_people(manager: ConnectorManager) -> None:
    manager.configure(
        file(
            {"id": "assets", "type": "echo", "manual_positions": True},
            {"id": "fleet", "type": "echo"},
        )
    )

    assert manager.accepts_manual_positions("assets")
    assert not manager.accepts_manual_positions("fleet")
    assert not manager.accepts_manual_positions("unknown")


async def test_lifecycle_and_health(manager: ConnectorManager) -> None:
    manager.configure(
        file(
            {"id": "echo", "type": "echo", "config": {"count": 3}},
            {"id": "rec", "type": "recorder", "config": {"events": ["entity.updated"]}},
        )
    )

    await manager.start()
    await asyncio.sleep(0.02)
    health = {h.id: h for h in manager.health()}
    await manager.stop()

    assert health["echo"].messages_total == 3
    assert health["rec"].messages_total == 3  # it saw the three entity.updated events
    assert {h.state for h in manager.health()} == {"stopped"}


async def test_a_connector_that_cannot_start_does_not_block_the_others(
    manager: ConnectorManager,
) -> None:
    class Broken(RecorderConnector):
        async def open(self) -> None:
            raise ConnectionRefusedError("no broker")

    manager.registry.register("broken", Broken)
    manager.configure(
        file(
            {"id": "down", "type": "broken", "config": {"events": ["zone.entered"]}},
            {"id": "echo", "type": "echo"},
        )
    )

    await manager.start()
    await asyncio.sleep(0.02)
    states = {h.id: h.state for h in manager.health()}
    await manager.stop()

    assert states["down"] == "error"
    assert states["echo"] in ("connected", "stopped")


async def test_watchdog_marks_silent_connectors_stale(
    manager: ConnectorManager, bus: EventBus, clock: FakeClock
) -> None:
    lost = bus.subscribe(ConnectorLost)

    class Quiet(EchoConnector):
        async def run(self) -> None:
            self.emit(self.patch("s-0", kind="sensor"))
            await asyncio.Event().wait()

    manager.registry.register("quiet", Quiet)
    manager.configure(file({"id": "q", "type": "quiet", "lost_after": "5s"}))
    await manager.start()
    await asyncio.sleep(0.01)

    clock.advance(6)
    manager.check()

    assert manager.health()[0].state == "stale"
    assert [getattr(e, "source", None) for e in lost.drain()] == ["q"]
    await manager.stop()


# --- one instance at a time, while running (DC2) --------------------------------------------


class Steady(EchoConnector):
    """Emits its sensors, then stays connected (a broker that is up)."""

    async def run(self) -> None:
        for i in range(self.config.count):
            self.emit(self.patch(f"{self.id}-{i}", kind="sensor", status="ok"))
        await asyncio.Event().wait()


def steady(instance_id: str, **fields: Any) -> ConnectorInstance:
    return ConnectorInstance.model_validate({"id": instance_id, "type": "steady"} | fields)


@pytest.fixture
def running(manager: ConnectorManager) -> ConnectorManager:
    manager.registry.register("steady", Steady)
    return manager


def entity_ids(manager: ConnectorManager) -> list[str]:
    return sorted(e.id for e in manager._context.ingestor.store.snapshot())


async def test_an_instance_starts_changes_and_stops_alone(
    running: ConnectorManager, bus: EventBus
) -> None:
    lost = bus.subscribe(ConnectorLost)
    running.configure(file({"id": "other", "type": "steady"}))
    await running.start()
    other = running.connectors[0]

    await running.apply(steady("a", config={"count": 2}))
    await asyncio.sleep(0.01)
    assert {h.id: h.state for h in running.health()} == {"other": "connected", "a": "connected"}
    assert entity_ids(running) == ["a-0", "a-1", "other-0"]

    first = running.connectors[1]
    await running.apply(steady("a", config={"count": 2}))  # the same: left running
    assert running.connectors[1] is first
    await running.apply(steady("a", config={"count": 3}))  # changed: restarted, alone
    await asyncio.sleep(0.01)
    assert running.connectors[1] is not first
    assert running.connectors[0] is other
    assert entity_ids(running) == ["a-0", "a-1", "a-2", "other-0"]

    await running.apply(steady("a", enabled=False, config={"count": 3}))
    assert [h.id for h in running.health()] == ["other"]
    assert entity_ids(running) == ["a-0", "a-1", "a-2", "other-0"]  # they stay
    assert lost.drain() == []  # and are not offline: stopping on purpose is no loss
    await running.stop()


async def test_removing_an_instance_takes_its_entities(running: ConnectorManager) -> None:
    await running.apply(steady("a", config={"count": 2}))
    await running.apply(steady("b"))
    await asyncio.sleep(0.01)
    assert await running.remove("a") == 2
    assert entity_ids(running) == ["b-0"]
    assert [h.id for h in running.health()] == ["b"]
    await running.stop()


async def test_a_restart_follows_a_loss_with_the_news_of_the_return(
    running: ConnectorManager, bus: EventBus
) -> None:
    lost, restored = bus.subscribe(ConnectorLost), bus.subscribe(ConnectorRestored)
    await running.apply(steady("a"))
    await asyncio.sleep(0.01)
    running.connectors[0].health.error("the broker went away")
    assert [e.source for e in lost.drain()] == ["a"]  # type: ignore[attr-defined]

    assert await running.restart("a") is True
    await asyncio.sleep(0.01)
    assert running.health()[0].state == "connected"
    assert [e.source for e in restored.drain()] == ["a"]  # type: ignore[attr-defined]
    assert await running.restart("nope") is False
    await running.stop()


async def test_the_instances_of_a_type_restart_together(running: ConnectorManager) -> None:
    running.registry.register("other", Steady)
    for instance in (steady("a"), steady("b"), steady("c", type="other")):
        await running.apply(instance)
    before = {c.id: c for c in running.connectors}
    assert await running.restart_type("steady") == ["a", "b"]  # a new certificate, say
    after = {c.id: c for c in running.connectors}
    assert after["a"] is not before["a"]
    assert after["b"] is not before["b"]
    assert after["c"] is before["c"]
    assert await running.restart_type("nope") == []
    await running.stop()


async def test_an_instance_that_cannot_be_built_leaves_the_others_alone(
    running: ConnectorManager,
) -> None:
    await running.apply(steady("a"))
    await running.apply(steady("b", config={"count": "many"}))
    await asyncio.sleep(0.01)
    health = {h.id: h for h in running.health()}
    assert health["a"].state == "connected"
    assert health["b"].state == "error"
    assert health["b"].last_error == (
        "cannot be built: count: Input should be a valid integer, unable to parse string"
        " as an integer"
    )
    await running.apply(steady("b"))  # fixed
    await asyncio.sleep(0.01)
    assert {h.id: h.state for h in running.health()} == {"a": "connected", "b": "connected"}
    await running.stop()


async def test_an_instances_log_counts_repeats_and_outlives_its_restarts(
    running: ConnectorManager,
) -> None:
    class Grumpy(Steady):
        async def run(self) -> None:
            self.log.warning("odd reading", sensor="t-1")
            for _ in range(3):  # an entity of another source: refused, three times
                self.emit(self.patch("x", kind="sensor"))
            await asyncio.Event().wait()

    running.registry.register("grumpy", Grumpy)
    running._context.ingestor.ingest(EntityPatch(id="x", source="other", kind="sensor"))
    await running.apply(ConnectorInstance.model_validate({"id": "g", "type": "grumpy"}))
    await asyncio.sleep(0.01)
    await running.restart("g")
    await asyncio.sleep(0.01)
    lines = [(e.level, e.message, e.count) for e in running.log("g")]
    refused = [line for line in lines if line[1].startswith("message refused")]
    assert lines[:3] == [("info", "made", 1), ("info", "starting", 1),
                         ("warning", "odd reading (sensor=t-1)", 1)]  # fmt: skip
    assert refused[0] == (
        "warning", "message refused: entity 'x' is owned by source 'other'", 3,
    )  # counted, not repeated  # fmt: skip
    assert ("info", "restart asked", 1) in lines  # and the log goes on after it
    assert lines.count(("warning", "odd reading (sensor=t-1)", 1)) == 2
    await running.remove("g")
    assert running.log("g") == []
    await running.stop()
