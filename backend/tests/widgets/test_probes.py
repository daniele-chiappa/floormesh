"""Automatic probes (iteration 11, DN5): an integration called when a condition becomes true
on an entity, its answer kept in the entity's journal and attributes."""

from collections.abc import Mapping
from typing import Any

import pytest
from pydantic import JsonValue, ValidationError

from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity, EntityPresence
from floormesh.core.events import EntityMessage
from floormesh.integrations.models import IntegrationResult
from floormesh.widgets.models import ProbeSpec, WidgetSpec
from floormesh.widgets.probes import ProbeRunner
from tests.support import FakeClock

DIAGNOSE = {
    "id": "diagnose",
    "when": "status == 'error'",
    "integration": "agv-diagnosis",
    "args": {"lot": "{attributes.lot}", "label": "AGV {id}"},
    "cooldown": "1m",
    "post": {"text": "Diagnosis: {cause}", "severity": "{severity}"},
    "attributes": {"diagnosis": "{cause}"},
}


def probe(**changes: Any) -> ProbeSpec:
    return ProbeSpec.model_validate({**DIAGNOSE, **changes})


def agv(status: str, **fields: Any) -> Entity:
    return Entity(id="agv-03", kind="agv", source="sim", status=status, **fields)


class Site:
    def __init__(self, clock: FakeClock, spec: ProbeSpec, answer: IntegrationResult) -> None:
        self.calls: list[tuple[str, Mapping[str, JsonValue], str, str]] = []
        self.posted: list[EntityMessage] = []
        self.set: list[tuple[str, dict[str, JsonValue]]] = []
        self.answer = answer

        async def call(
            integration: str, values: Mapping[str, JsonValue], entity: str, by: str
        ) -> IntegrationResult:
            self.calls.append((integration, values, entity, by))
            return self.answer

        async def set_attributes(entity: Entity, values: dict[str, JsonValue]) -> None:
            self.set.append((entity.id, values))

        self.runner = ProbeRunner(
            EventBus(),
            lambda entity: (spec,) if entity.kind == "agv" else (),
            call,
            self.posted.append,
            set_attributes,
            clock=clock,
        )

    async def change(self, entity: Entity, previous: Entity | None) -> list[str]:
        started = self.runner.consider(entity, previous)
        await self.runner.wait()
        return started


ANSWERED = IntegrationResult(
    integration="agv-diagnosis",
    outcome="ok",
    status=200,
    values={"cause": "Encoder lost its index", "severity": "warning"},
)


async def test_a_probe_starts_as_its_condition_becomes_true(clock: FakeClock) -> None:
    site = Site(clock, probe(), ANSWERED)
    moving, error = agv("moving", attributes={"lot": 42}), agv("error", attributes={"lot": 42})

    assert await site.change(error, moving) == ["diagnose"]
    assert await site.change(error, error) == []  # it held already
    clock.advance(30)
    assert await site.change(error, moving) == []  # within its cooldown
    clock.advance(31)
    assert await site.change(error, moving) == ["diagnose"]

    assert site.calls[0] == (
        "agv-diagnosis",
        {"lot": 42, "label": "AGV agv-03"},  # a lone placeholder keeps its type
        "agv-03",
        "probe:diagnose",
    )
    message = site.posted[0]
    assert (message.entity_id, message.severity, message.text, message.source) == (
        "agv-03",
        "warning",
        "Diagnosis: Encoder lost its index",
        "probe:diagnose",
    )
    assert site.set[0] == ("agv-03", {"diagnosis": "Encoder lost its index"})


async def test_nobody_asks_an_offline_device(clock: FakeClock) -> None:
    site = Site(clock, probe(when="status != 'moving'"), ANSWERED)
    silent = agv("ok", presence=EntityPresence(offline_since=clock.now, status_before="ok"))

    assert await site.change(agv("offline"), agv("moving")) == []
    assert await site.change(silent, agv("moving")) == []
    # Back from silence already in error: no change seen live, nobody is asked.
    assert await site.change(agv("error"), agv("offline")) == []
    assert await site.change(agv("error"), silent) == []
    assert site.calls == []


async def test_failures_say_so_only_when_asked(clock: FakeClock) -> None:
    failed = IntegrationResult(integration="agv-diagnosis", outcome="timed_out", error="no answer")
    quiet = Site(clock, probe(), failed)
    told = Site(clock, probe(failures=True), failed)

    await quiet.change(agv("error"), None)
    await told.change(agv("error"), None)

    assert (quiet.posted, quiet.set) == ([], [])
    [warning] = told.posted
    assert (warning.severity, warning.text) == ("warning", "diagnose: no answer")
    assert told.set == []


def test_probes_are_checked() -> None:
    with pytest.raises(ValidationError, match="at least 10 seconds"):
        probe(cooldown="5s")
    base = {
        "id": "agv",
        "base": {"view2d": {"icon": "icon.svg", "size": [1, 1]}},
        "attributes_schema": {"battery": "number"},
    }
    with pytest.raises(ValidationError, match="undeclared attribute"):
        WidgetSpec.model_validate({**base, "probes": [DIAGNOSE]})
    with pytest.raises(ValidationError, match="probe ids must be unique"):
        WidgetSpec.model_validate({**base, "probes": [DIAGNOSE, DIAGNOSE]})
