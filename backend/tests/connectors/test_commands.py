"""Commands to the devices of entities (ADR-0025): over MQTT, to the simulator, routed by source."""

import asyncio
import json
from datetime import timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from floormesh.connectors.base import CommandsUnsupportedError
from floormesh.connectors.manager import ConnectorManager, ConnectorsFile
from floormesh.connectors.mqtt_generic import MqttInboundConfig, MqttInboundConnector
from floormesh.connectors.registry import ConnectorRegistry
from floormesh.connectors.simulator import SimulatorConnector
from floormesh.core.entity import Entity
from tests.connectors.support import make_context
from tests.connectors.test_simulator import config as simulator_config
from tests.support import FakeClock, pos


class FakeClient:
    def __init__(self) -> None:
        self.published: list[tuple[str, dict[str, Any], int]] = []

    async def publish(self, topic: str, payload: str, qos: int = 0) -> None:
        self.published.append((topic, json.loads(payload), qos))


def entity(id: str = "agv-7", kind: str = "agv", source: str = "mqtt-in") -> Entity:
    return Entity.model_validate({"id": id, "kind": kind, "source": source, "position": pos(1, 1)})


def mqtt(clock: FakeClock, **commands: Any) -> tuple[MqttInboundConnector, FakeClient]:
    settings = MqttInboundConfig.model_validate(
        {
            "subscriptions": [{"topic": "plant/{kind}/{id}", "mapping": {"id": "{id}"}}],
            **({"commands": commands} if commands else {}),
        }
    )
    connector = MqttInboundConnector("mqtt-in", settings, make_context(clock), type_name="mqtt")
    fake = FakeClient()
    connector._client = fake  # type: ignore[assignment]  # connected
    return connector, fake


async def test_a_command_goes_out_and_its_answer_comes_back(clock: FakeClock) -> None:
    connector, client = mqtt(clock, topic="plant/cmd/{kind}/{id}", replies="plant/cmd/+/+/reply")
    running = asyncio.create_task(connector.command(entity(), "stop", {"why": "test"}))
    await asyncio.sleep(0)
    [(topic, body, qos)] = client.published
    assert (topic, qos) == ("plant/cmd/agv/agv-7", 1)
    assert {k: body[k] for k in ("command", "args", "entity")} == {
        "command": "stop",
        "args": {"why": "test"},
        "entity": "agv-7",
    }
    # Answers to other commands, and ones that are not answers, change nothing.
    assert (
        connector.receive("plant/cmd/agv/agv-7/reply", b'{"id": "other", "outcome": "done"}') == []
    )
    connector.receive("plant/cmd/agv/agv-7/reply", b"not json")
    reply = {"id": body["id"], "outcome": "refused", "message": "brakes engaged"}
    assert connector.receive("plant/cmd/agv/agv-7/reply", json.dumps(reply).encode()) == []
    assert await running == ("refused", "brakes engaged")
    assert connector._waiting == {}


async def test_without_answers_a_command_sent_is_accepted_and_silence_times_out(
    clock: FakeClock,
) -> None:
    fire, client = mqtt(clock, topic="plant/cmd/{id}/{command}")
    assert await fire.command(entity(), "resume", {}) == ("accepted", None)
    assert client.published[0][0] == "plant/cmd/agv-7/resume"
    waiting, _ = mqtt(clock, topic="plant/cmd/{id}", replies="plant/reply/+", timeout="0.05s")
    assert await waiting.command(entity(), "stop", {}) == ("timed_out", "no answer within 0.05 s")
    waiting._client = None
    assert await waiting.command(entity(), "stop", {}) == ("refused", "the broker is not connected")
    silent, _ = mqtt(clock)
    with pytest.raises(CommandsUnsupportedError):
        await silent.command(entity(), "stop", {})


def test_command_topics_say_what_they_use() -> None:
    with pytest.raises(ValidationError, match="unknown placeholder"):
        MqttInboundConfig.model_validate(
            {
                "subscriptions": [{"topic": "plant/{id}", "mapping": {"id": "{id}"}}],
                "commands": {"topic": "plant/{site}/{id}"},
            }
        )


async def test_simulated_agvs_stop_and_resume(clock: FakeClock) -> None:
    sim = SimulatorConnector("sim", simulator_config(), make_context(clock), type_name="simulator")
    tick = timedelta(seconds=1)
    first = {p.id: p for p in sim.step(tick)}["agv-01"]
    assert await sim.command(entity("agv-01", source="sim"), "stop", {}) == ("done", None)
    stopped = {p.id: p for p in sim.step(tick)}["agv-01"]
    still = {p.id: p for p in sim.step(tick)}["agv-01"]
    assert stopped.status == "stopped"
    assert (still.position.x, still.position.y) == (stopped.position.x, stopped.position.y)  # type: ignore[union-attr]
    assert await sim.command(entity("agv-01", source="sim"), "resume", {}) == ("done", None)
    moving = {p.id: p for p in sim.step(tick)}["agv-01"]
    assert moving.status == "moving"
    assert moving.position != still.position
    assert first.status == "moving"
    assert await sim.command(entity("agv-01", source="sim"), "fly", {}) == (
        "refused",
        "unknown command 'fly'",
    )
    assert await sim.command(entity("person-01", "person", "sim"), "stop", {}) == (
        "refused",
        "person-01 takes no commands",
    )


async def test_commands_go_through_the_connector_the_entity_comes_from(clock: FakeClock) -> None:
    context = make_context(clock)
    manager = ConnectorManager(
        ConnectorRegistry.discover(), ingestor=context.ingestor, bus=context.bus, clock=clock
    )
    manager.configure(
        ConnectorsFile.model_validate(
            {
                "connectors": [
                    {
                        "id": "sim",
                        "type": "simulator",
                        "config": simulator_config().model_dump(mode="json"),
                    }
                ]
            }
        )
    )
    [sim] = manager.connectors
    assert isinstance(sim, SimulatorConnector)
    sim.step(timedelta(seconds=1))
    assert await manager.command(entity("agv-02", source="sim"), "stop", {}) == ("done", None)
    with pytest.raises(CommandsUnsupportedError, match="no connector 'elsewhere'"):
        await manager.command(entity(source="elsewhere"), "stop", {})
