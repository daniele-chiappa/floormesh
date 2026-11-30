"""Automatic probes (iteration 11, DN5): integrations the server calls about an entity when
a condition of its widget's `probes` becomes true.

The runner watches entities' updates. A probe starts when its `when` holds on the entity
as it is now and did not before (an entity that appears holding it counts), unless:

- the entity is offline (its status, or its presence): a device that does not answer is
  not asked anything;
- it was offline just before: a device back from silence reports how it is, and what it
  says then (an error it had all along) is no change seen live, so no probe starts;
- the probe ran for that entity less than its `cooldown` ago.

It calls the integration with `args` made from the entity (`{attributes.lot}`), as
`probe:<id>` in the integration's log. Once it answered, its `post` goes into the entity's
journal of messages and its `attributes` are set; a call that failed says so in the
journal only with `failures: true`. A few calls run at a time; the others wait.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import Any, Final

import structlog
from pydantic import JsonValue

from floormesh.connectors.templates import dotted_lookup, render_value
from floormesh.core.bus import EventBus
from floormesh.core.entity import Entity
from floormesh.core.events import EntityMessage, EntityUpdated
from floormesh.core.expressions import entity_context
from floormesh.core.types import utc_now
from floormesh.integrations.models import IntegrationResult
from floormesh.widgets.actions import fill, message_of
from floormesh.widgets.models import ProbeSpec

log = structlog.get_logger(__name__)

AT_ONCE: Final = 4
"""Probes calling at the same time, at most."""

type Call = Callable[[str, Mapping[str, JsonValue], str, str], Awaitable[IntegrationResult]]
"""`(integration, values, entity id, by)`: the integration's answer."""


def offline(entity: Entity) -> bool:
    return entity.status == "offline" or bool(entity.presence and entity.presence.offline_since)


class ProbeRunner:
    def __init__(
        self,
        bus: EventBus,
        probes_of: Callable[[Entity], tuple[ProbeSpec, ...]],
        call: Call,
        post: Callable[[EntityMessage], None],
        set_attributes: Callable[[Entity, dict[str, JsonValue]], Awaitable[None]] | None = None,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._bus = bus
        self._probes_of = probes_of
        self._call = call
        self._post = post
        self._set_attributes = set_attributes
        self._clock = clock
        self._last: dict[tuple[str, str], datetime] = {}
        """When each probe last called, by entity."""

        self._slots = asyncio.Semaphore(AT_ONCE)
        self._running: set[asyncio.Task[None]] = set()

    async def run(self) -> None:
        with self._bus.subscribe(EntityUpdated, name="probes") as updates:
            async for event in updates:
                if isinstance(event, EntityUpdated):
                    self.consider(event.entity, event.previous)

    def consider(self, entity: Entity, previous: Entity | None) -> list[str]:
        """Start the probes that this change of the entity sets off; their ids."""
        probes = self._probes_of(entity)
        if not probes or offline(entity) or (previous is not None and offline(previous)):
            return []
        now = self._clock()
        context = entity_context(entity)
        before = entity_context(previous) if previous is not None else None
        started = []
        for probe in probes:
            if not probe.when.matches(context):
                continue
            if before is not None and probe.when.matches(before):
                continue  # it held already: started then, if at all
            last = self._last.get((probe.id, entity.id))
            if last is not None and now - last < probe.cooldown:
                continue
            self._last[(probe.id, entity.id)] = now
            task = asyncio.create_task(self._probe(probe, entity), name=f"probe:{probe.id}")
            self._running.add(task)
            task.add_done_callback(self._running.discard)
            started.append(probe.id)
        return started

    async def wait(self) -> None:
        """Until the probes started have done (tests)."""
        while self._running:
            await asyncio.gather(*self._running, return_exceptions=True)

    async def _probe(self, probe: ProbeSpec, entity: Entity) -> None:
        source = f"probe:{probe.id}"
        lookup = dotted_lookup(entity_context(entity))
        values = {name: _value(template, lookup) for name, template in probe.args.items()}
        async with self._slots:
            try:
                result = await self._call(probe.integration, values, entity.id, source)
            except Exception as error:  # an integration gone, a database away: logged
                log.warning("probe failed", probe=probe.id, entity=entity.id, error=str(error))
                return
        if result.outcome not in ("ok", "cached"):
            if probe.failures:
                self._post(
                    EntityMessage(
                        ts=self._clock(),
                        entity_id=entity.id,
                        severity="warning",
                        text=f"{probe.id}: {result.error or result.outcome}",
                        source=source,
                    )
                )
            return
        if probe.post is not None:
            self._post(message_of(probe.post, result.values, entity.id, source))
        if probe.attributes and self._set_attributes is not None:
            filled = fill(probe.attributes, result.values)
            if isinstance(filled, dict):
                try:
                    await self._set_attributes(entity, filled)
                except Exception as error:  # refused by its widget's schema, say
                    reason = str(error)
                    log.warning("probe attributes refused", probe=probe.id, error=reason)


def _value(template: JsonValue, lookup: Callable[[str], Any]) -> JsonValue:
    if isinstance(template, str):
        value: JsonValue = render_value(template, lookup)
        return value
    return template
