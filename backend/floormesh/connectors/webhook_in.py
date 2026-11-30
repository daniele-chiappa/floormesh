"""`webhook-in` (ADR-0042): another system pushes JSON to FloorMesh over HTTP.

An instance takes `POST /api/connectors/{instance}/push/{path}` from the accounts it lists
(`accounts`, API tokens' service accounts), which must also hold `connectors:push`. Its
`routes` map a push as `mqtt-generic`'s subscriptions map a message, the path in place of
the topic (`{name}` captures a level): entities and their messages, the state of storage
locations, assignments of people. What it writes is the instance's: its id is the source
of its entities, of the locations' states and of the assignments it writes. The answer
says what the push became, and what could not be mapped or written.
"""

import asyncio
from typing import Any, Self

from pydantic import ConfigDict, Field, model_validator

from floormesh.connectors.base import ConnectorConfig, InboundConnector
from floormesh.connectors.mqtt import TopicPatternStr
from floormesh.connectors.mqtt_generic import MqttSubscription, map_route, push_assignments
from floormesh.core.locations import LocationStateEntry
from floormesh.core.model import ContractModel


def _without_qos(schema: dict[str, Any]) -> None:
    schema.get("properties", {}).pop("qos", None)


class WebhookRoute(MqttSubscription):
    """What a push to a path becomes: an MQTT subscription's mapping, its topic a path."""

    model_config = ConfigDict(json_schema_extra=_without_qos)

    topic: TopicPatternStr = Field(alias="path")
    """The path after `/push/`, as a pattern: `assignments`, `entities/{kind}`; `+` and `#`
    as in MQTT."""


class WebhookInConfig(ConnectorConfig):
    accounts: tuple[str, ...] = Field(min_length=1)
    """The accounts that may push here (an API token's, `token-mes`), each holding
    `connectors:push`."""

    routes: tuple[WebhookRoute, ...] = Field(min_length=1)
    max_payload: int = Field(default=1024 * 1024, ge=1, le=16 * 1024 * 1024)
    """Longer bodies are refused, in bytes."""

    @model_validator(mode="after")
    def _paths_differ(self) -> Self:
        paths = [route.topic for route in self.routes]
        if repeated := sorted({p for p in paths if paths.count(p) > 1}):
            raise ValueError(f"routes for the same path: {', '.join(repeated)}")
        return self


class PushResult(ContractModel):
    """What a push became (`POST /api/connectors/{instance}/push/{path}`)."""

    route: int | None
    """The route that took it (from 0); `None`: none matches the path."""

    entities: int = 0
    """Entities created or changed."""

    messages: int = 0
    locations: int = 0
    """States of storage locations handed over (written a moment later)."""

    assignments: int = 0
    """Assignments written or ended."""

    problems: tuple[str, ...] = ()
    """What could not be mapped or written."""


class WebhookInConnector(InboundConnector[WebhookInConfig]):
    config_model = WebhookInConfig

    async def run(self) -> None:
        """Nothing to connect to: pushes come through the API."""
        self.health.connected()
        await asyncio.Event().wait()

    def accepts(self, username: str) -> bool:
        return username in self.config.accounts

    async def push(self, path: str, payload: bytes) -> PushResult:
        """Map and write one push, as the instance's."""
        mapped = map_route(
            self.config.routes, self.config.max_payload, self.id, path, payload,
            self.context.clock(),
        )  # fmt: skip
        if mapped.subscription is None:
            return PushResult(route=None, problems=(f"no route for {path!r}",))
        route = mapped.subscription
        if mapped.problem is not None:
            self.health.message(rejected=True, reason=mapped.problem)
            return PushResult(route=route, problems=(mapped.problem,))
        problems: list[str] = []
        result: dict[str, int] = {}
        if mapped.removes is not None:
            outcome = self.remove(mapped.removes)
            result["entities"] = int(outcome.outcome != "rejected")
        elif mapped.clears is not None or mapped.locations:
            problems += self._locations(mapped.locations, mapped.clears)
            result["locations"] = len(mapped.locations) or 1
        elif mapped.assignments:
            told = await push_assignments(self.context, self.id, mapped.assignments)
            problems += told
            result["assignments"] = len(mapped.assignments) - len(told)
            self.health.message(rejected=bool(told), reason="; ".join(told)[:500] or None)
        else:
            outcomes = [self.emit(patch) for patch in mapped.patches]
            problems += [o.reason or "refused" for o in outcomes if o.outcome == "rejected"]
            result["entities"] = sum(o.outcome != "rejected" for o in outcomes)
            for entity_id, told_message in mapped.messages:
                self.message(entity_id, **told_message)
            result["messages"] = len(mapped.messages)
        return PushResult(route=route, problems=tuple(problems), **result)

    def _locations(
        self,
        states: tuple[tuple[str, LocationStateEntry], ...],
        clears: tuple[str, str] | None,
    ) -> list[str]:
        sink = self.context.locations
        if sink is None:
            problems: list[str | None] = ["the state of storage locations needs a database"]
        elif clears is not None:
            problems = [sink.submit_clear(*clears, self.id)]
        else:
            by_map: dict[str, list[LocationStateEntry]] = {}
            for map_slug, entry in states:
                by_map.setdefault(map_slug, []).append(entry)
            problems = [sink.submit(m, entries, self.id) for m, entries in by_map.items()]
        told = [p for p in problems if p]
        self.health.message(rejected=bool(told), reason="; ".join(told)[:500] or None)
        return told
