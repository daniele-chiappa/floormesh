"""`mqtt-generic` and `mqtt-generic-out`: MQTT in and out, configured declaratively.

Inbound, each subscription names a topic pattern (`site/{site}/tags/{tag}`)
and maps its messages to entity fields (see `floormesh.connectors.mapping`):

    - id: badges
      type: mqtt-generic
      config:
        broker: { host: mosquitto, username: floormesh, password: "${MQTT_PASSWORD}" }
        subscriptions:
          - topic: "rtls/{zone}/badge/{badge}"
            mapping:
              id: "badge-{badge}"
              kind: person
              position: { x: $.pos.x, y: $.pos.y, floor: A1, ts_source: { path: $.ts, unit: ms } }
              attributes: { battery: $.batt }

A subscription may write the state of storage locations instead (ADR-0040): each
message says one location's whole state, or one per match of `each`:

          - topic: "wms/{map}/locations/{code}"
            location:
              map: "{map}"
              code: "{code}"
              occupancy: $.status
              occupancy_values: { "0": empty, "1": partial, "2": full, "9": blocked }
              items: { each: "$.stock[*]", article: $.sku, qty: $.qty, lot: $.lot }
              at: $.updated

Inbound connectors may also carry commands to the devices of their entities
(ADR-0025), published as JSON (`{"id", "command", "args", "entity", "ts"}`) on
a topic made from the entity; with `replies`, the device answers on its own
topic with `{"id", "outcome", "message"}` (`done`, `accepted` or `refused`):

        commands:
          topic: "plant/commands/{kind}/{id}"
          replies: "plant/commands/+/+/reply"
          timeout: 10s

Outbound, each publication turns bus events into a topic and a payload made of
placeholders (`{event.zone.id}`, `{entity.kind}`), with an optional condition
in the expression language:

    - id: alerts
      type: mqtt-generic-out
      config:
        broker: { host: mosquitto }
        events: [zone.entered]
        publications:
          - when: "event.zone.type == 'danger'"
            topic: "alerts/{event.zone.id}/{event.entity_id}"
            payload: { entity: "{event.entity_id}", zone: "{event.zone.id}", at: "{event.ts}" }
"""

import asyncio
import contextlib
import contextvars
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Self

import aiomqtt
from pydantic import Field, JsonValue, model_validator

from floormesh.connectors.base import (
    MAX_RESTART_DELAY,
    AssignmentEntry,
    CommandOutcome,
    CommandsUnsupportedError,
    ConnectorConfig,
    ConnectorContext,
    DeliveringConfig,
    DeliveringConnector,
    InboundConnector,
)
from floormesh.connectors.mapping import (
    AssignmentMapping,
    EntityMapping,
    JsonPathStr,
    LocationMapping,
    MappingError,
    MessageContext,
    MessageMapping,
    compile_path,
    decode,
)
from floormesh.connectors.mqtt import (
    BrokerConfig,
    TopicPatternStr,
    client,
    payload_bytes,
    topic_pattern,
)
from floormesh.connectors.outgoing import (
    EventCondition,
    check_template,
    event_view,
    render_payload,
    strings_in,
)
from floormesh.connectors.templates import dotted_lookup, placeholders, render
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.events import BaseEvent
from floormesh.core.ingest import IngestResult
from floormesh.core.locations import LocationStateEntry
from floormesh.core.types import Duration

type QoS = Literal[0, 1, 2]

REPLY_OUTCOMES: Final = frozenset({"done", "accepted", "refused"})

# --- inbound ---------------------------------------------------------------------------


class MqttSubscription(ConnectorConfig):
    topic: TopicPatternStr
    """Topic pattern: MQTT filter whose levels can be named captures, `{name}`."""

    qos: QoS = 0
    format: Literal["json", "text"] = "json"
    """`text`: the payload is a string, read with `$`."""

    each: JsonPathStr | None = None
    """Map every match of this JSONPath (e.g. `$.tags[*]`) to its own entity (or
    location); the mapping's paths are then relative to each match."""

    remove_on_empty: bool = False
    """An empty payload (a cleared retained message) removes the entity named by `id`, or
    forgets the location's state, which must then come from the topic alone."""

    mapping: EntityMapping | None = None
    """What the message says of an entity."""

    location: LocationMapping | None = None
    """Or the state of a storage location (ADR-0040), in place of `mapping`."""

    assignment: AssignmentMapping | None = None
    """Or an assignment of a person (ADR-0041), in place of `mapping`."""

    message: MessageMapping | None = None
    """Also a message about the entity (its journal), when this one tells something."""

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        given = [t for t in (self.mapping, self.location, self.assignment) if t is not None]
        if len(given) != 1:
            raise ValueError("give one of mapping (an entity), location and assignment")
        if self.message is not None and self.mapping is None:
            raise ValueError("message: only with an entity's mapping")
        if self.remove_on_empty and self.assignment is not None:
            raise ValueError("remove_on_empty: not for assignments (`ended` ends one)")
        return self

    @property
    def target(self) -> EntityMapping | LocationMapping | AssignmentMapping:
        """What its messages become: an entity's patch, a location's state, an assignment."""
        target = self.mapping or self.location or self.assignment
        if target is None:  # pragma: no cover - `_one_target` sees to it
            raise ValueError("no mapping")
        return target

    @model_validator(mode="after")
    def _known_captures(self) -> Self:
        available = set(topic_pattern(self.topic).captures)
        target = self.mapping or self.location or self.assignment
        sources = [
            *(target.sources() if target is not None else []),
            *(self.message.sources() if self.message else []),
        ]
        used = {name for source in sources for name in source.captures()}
        if unknown := sorted(used - available):
            raise ValueError(
                f"placeholder(s) {', '.join(unknown)} are not captures of {self.topic!r}"
            )
        return self


class MqttCommands(ConnectorConfig):
    """Commands to the entities' devices (ADR-0025)."""

    topic: str = Field(min_length=1, max_length=1024)
    """Where a command goes: `{id}`, `{kind}` and `{command}` are the entity's and the
    command's."""

    replies: TopicPatternStr | None = None
    """Where devices answer, if they do; without it, a command sent is `accepted`."""

    timeout: Duration = timedelta(seconds=10)
    qos: QoS = 1

    @model_validator(mode="after")
    def _topic(self) -> Self:
        check_template(self.topic)
        if unknown := {p.split(".")[0] for p in placeholders(self.topic)} - {
            "id",
            "kind",
            "command",
        }:
            raise ValueError(f"commands.topic: unknown placeholder(s) {', '.join(sorted(unknown))}")
        return self


class MqttInboundConfig(ConnectorConfig):
    broker: BrokerConfig = BrokerConfig()
    subscriptions: tuple[MqttSubscription, ...] = Field(min_length=1)
    max_payload: int = Field(default=256 * 1024, ge=1)
    """Longer messages are refused, in bytes."""

    commands: MqttCommands | None = None


class MqttInboundConnector(InboundConnector[MqttInboundConfig]):
    config_model = MqttInboundConfig

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._client: aiomqtt.Client | None = None
        self._waiting: dict[str, asyncio.Future[tuple[CommandOutcome, str | None]]] = {}
        self._assignments: list[AssignmentEntry] = []
        """Assignments the messages said, written by `run()` in order."""

    async def run(self) -> None:
        broker = self.config.broker
        async with client(
            broker, self.id, discarded=self.discarded, coalesced=self.coalesced
        ) as mqtt:
            for subscription in self.config.subscriptions:
                await mqtt.subscribe(topic_pattern(subscription.topic).filter, qos=subscription.qos)
            commands = self.config.commands
            if commands is not None and commands.replies is not None:
                await mqtt.subscribe(topic_pattern(commands.replies).filter, qos=commands.qos)
            self._client = mqtt
            self.health.connected()
            self.log.info("subscribed", topics=[s.topic for s in self.config.subscriptions])
            try:
                async for message in mqtt.messages:
                    self.receive(str(message.topic), payload_bytes(message.payload))
                    if self._assignments:
                        await self.write_assignments()
            finally:
                self._client = None

    async def command(
        self, entity: Entity, name: str, args: dict[str, JsonValue]
    ) -> tuple[CommandOutcome, str | None]:
        """Publish a command for the entity's device; wait for its answer, if it gives one."""
        commands = self.config.commands
        if commands is None:
            raise CommandsUnsupportedError(f"connector {self.id!r} takes no commands")
        mqtt = self._client
        if mqtt is None:
            return "refused", "the broker is not connected"
        command_id = uuid.uuid4().hex
        topic = render(
            commands.topic,
            dotted_lookup({"id": entity.id, "kind": entity.kind, "command": name}),
        )
        body = {
            "id": command_id,
            "command": name,
            "args": args,
            "entity": entity.id,
            "ts": self.context.clock().isoformat(),
        }
        if commands.replies is None:
            await mqtt.publish(str(topic), json.dumps(body), qos=commands.qos)
            return "accepted", None
        answer: asyncio.Future[tuple[CommandOutcome, str | None]]
        answer = asyncio.get_running_loop().create_future()
        self._waiting[command_id] = answer
        try:
            await mqtt.publish(str(topic), json.dumps(body), qos=commands.qos)
            async with asyncio.timeout(commands.timeout.total_seconds()):
                return await answer
        except TimeoutError:
            return "timed_out", f"no answer within {commands.timeout.total_seconds():g} s"
        finally:
            self._waiting.pop(command_id, None)

    def _reply(self, payload: bytes) -> None:
        """A device's answer to a command: `{"id", "outcome", "message"}`."""
        try:
            data = json.loads(payload)
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        answer = self._waiting.get(str(data.get("id")))
        outcome = data.get("outcome")
        if answer is None or answer.done() or outcome not in REPLY_OUTCOMES:
            return
        message = data.get("message")
        answer.set_result((outcome, str(message)[:200] if message is not None else None))

    def receive(self, topic: str, payload: bytes) -> list[IngestResult]:
        """Handle one message: the first subscription whose pattern matches maps it."""
        replies = self.config.commands.replies if self.config.commands is not None else None
        if replies is not None and topic_pattern(replies).match(topic) is not None:
            self._reply(payload)
            return []
        mapped = map_message(self.config, self.id, topic, payload, self.context.clock())
        if mapped.problem is not None:
            self.health.message(rejected=True, reason=mapped.problem)
            self.log.debug("message refused", topic=topic, reason=mapped.problem)
            return []
        if mapped.removes is not None:
            return [self.remove(mapped.removes)]
        if mapped.clears is not None or mapped.locations:
            self._locations(topic, mapped)
            return []
        if mapped.assignments:
            self._assignments.extend(mapped.assignments)
            return []
        results = [self.emit(patch) for patch in mapped.patches]
        for entity_id, told in mapped.messages:
            self.message(entity_id, **told)
        return results

    async def write_assignments(self) -> list[str]:
        """Write the assignments the messages said, as this connector's (ADR-0041); what
        could not be."""
        entries, self._assignments = self._assignments, []
        problems = await push_assignments(self.context, self.id, entries)
        reason = "; ".join(problems)[:500] or None
        self.health.message(rejected=reason is not None, reason=reason)
        if reason is not None:
            self.log.debug("assignments refused", reason=reason)
        return problems

    def _locations(self, topic: str, mapped: "Mapped") -> None:
        """Hand the locations' states over to be written (ADR-0040), and count the message."""
        sink = self.context.locations
        problems: list[str | None]
        if sink is None:
            problems = ["the state of storage locations needs a database"]
        elif mapped.clears is not None:
            problems = [sink.submit_clear(*mapped.clears, self.id)]
        else:
            by_map: dict[str, list[LocationStateEntry]] = {}
            for map_slug, entry in mapped.locations:
                by_map.setdefault(map_slug, []).append(entry)
            problems = [sink.submit(m, entries, self.id) for m, entries in by_map.items()]
        reason = "; ".join(p for p in problems if p) or None
        self.health.message(rejected=reason is not None, reason=reason)
        if reason is not None:
            self.log.debug("locations refused", topic=topic, reason=reason)


async def push_assignments(
    context: ConnectorContext, source: str, entries: Sequence[AssignmentEntry]
) -> list[str]:
    """Hand assignments over to be written as `source`'s; what could not be."""
    if not entries:
        return []
    if context.assignments is None:
        return ["assignments need a database"]
    return await context.assignments.push(source, entries)


@dataclass(frozen=True, slots=True)
class Mapped:
    """What one message becomes: patches of entities, or the removal of one; or the
    states of storage locations, or forgetting one."""

    subscription: int | None = None
    """The index of the first subscription whose topic pattern matches; `None`: none."""

    captures: dict[str, str] = field(default_factory=dict)
    patches: tuple[EntityPatch, ...] = ()
    messages: tuple[tuple[str, dict[str, Any]], ...] = ()
    """Messages about the entities patched: their id, and the message's fields."""

    removes: str | None = None
    locations: tuple[tuple[str, LocationStateEntry], ...] = ()
    """The states of locations: their map's slug, and what the message says of them."""

    assignments: tuple[AssignmentEntry, ...] = ()
    """Assignments of people, as the message says them."""

    clears: tuple[str, str] | None = None
    """The location (map, code) whose state the message forgets (`remove_on_empty`)."""

    problem: str | None = None
    """Why the message is refused (it is ignored, without one, when no pattern matches)."""


def map_message(
    config: MqttInboundConfig, source: str, topic: str, payload: bytes, now: datetime
) -> Mapped:
    """The patches a message becomes, as the connector would make them."""
    return map_route(config.subscriptions, config.max_payload, source, topic, payload, now)


def map_route(
    routes: Sequence[MqttSubscription],
    max_payload: int,
    source: str,
    topic: str,
    payload: bytes,
    now: datetime,
) -> Mapped:
    """What a message on `topic` (or a push to a path) becomes: by the first route whose
    pattern matches it."""
    matches = (
        (index, subscription, captures)
        for index, subscription in enumerate(routes)
        if (captures := topic_pattern(subscription.topic).match(topic)) is not None
    )
    matched = next(matches, None)
    if matched is None:
        return Mapped()
    index, subscription, captures = matched
    if len(payload) > max_payload:
        return Mapped(index, captures, problem=f"payload over {max_payload} B")
    target = subscription.target
    try:
        if not payload:
            if not subscription.remove_on_empty:
                return Mapped(index, captures)
            context = MessageContext(None, captures, topic)
            if isinstance(target, LocationMapping):
                code = (target.map_of(context), target.code_of(context))
                return Mapped(index, captures, clears=code)
            if isinstance(target, AssignmentMapping):  # pragma: no cover - refused by config
                return Mapped(index, captures)
            return Mapped(index, captures, removes=target.entity_id(context))
        data = decode(payload, subscription.format)
        items = compile_path(subscription.each).findall(data) if subscription.each else [data]
        if isinstance(target, LocationMapping):
            states = tuple(target.build(MessageContext(i, captures, topic)) for i in items)
            return Mapped(index, captures, locations=states)
        if isinstance(target, AssignmentMapping):
            said = tuple(target.build(MessageContext(i, captures, topic)) for i in items)
            return Mapped(index, captures, assignments=said)
        patches, messages = [], []
        for item in items:
            context = MessageContext(item, captures, topic)
            patch = target.patch(context, source=source, now=now)
            patches.append(patch)
            if subscription.message is not None:
                told = subscription.message.build(context)
                if told is not None:
                    messages.append((patch.id, told))
    except MappingError as error:
        return Mapped(index, captures, problem=f"{topic}: {error}")
    return Mapped(index, captures, tuple(patches), tuple(messages))


# --- outbound --------------------------------------------------------------------------


class MqttPublication(ConnectorConfig):
    on: tuple[str, ...] = ()
    """Events this publication is for; all the connector's events by default."""

    when: EventCondition | None = None
    """Condition over `event` and `entity` (the entity's current state)."""

    topic: str = Field(min_length=1)
    """Topic template, e.g. `alerts/{event.zone.id}`; substituted values have `/`, `+`
    and `#` replaced by `_`."""

    payload: JsonValue = None
    """A JSON template (strings may hold placeholders; a lone placeholder keeps its
    type), a text template, or nothing for the event as JSON."""

    qos: QoS = 0
    retain: bool = False

    @model_validator(mode="after")
    def _templates(self) -> Self:
        check_template(self.topic)
        literal = render(self.topic, lambda _: "")
        if any(c in literal for c in "+#"):
            raise ValueError(f"topic {self.topic!r} cannot contain the wildcards + and #")
        for text in strings_in(self.payload):
            check_template(text)
        return self


class MqttOutboundConfig(DeliveringConfig):
    broker: BrokerConfig = BrokerConfig()
    publications: tuple[MqttPublication, ...] = Field(min_length=1)
    publish_timeout: Duration = timedelta(seconds=5)
    """How long an event waits for the broker connection before it counts as failed."""

    @model_validator(mode="after")
    def _events_covered(self) -> Self:
        for publication in self.publications:
            if extra := sorted(set(publication.on) - set(self.events)):
                raise ValueError(
                    f"publication for {', '.join(extra)}: add them to the connector's events"
                )
        return self


_TOPIC_UNSAFE: Final = str.maketrans("/+#\x00", "____")


def _topic_safe(value: str) -> str:
    return value.translate(_TOPIC_UNSAFE)


class MqttOutboundConnector(DeliveringConnector[MqttOutboundConfig]):
    config_model = MqttOutboundConfig
    reports_connection = True

    _keeper: asyncio.Task[None] | None = None
    _client: aiomqtt.Client | None = None

    async def open(self) -> None:
        if self.config.delivery == "at-least-once" and self.context.outbox is None:
            self.log.warning("no database: messages are delivered at most once")
        self._ready = asyncio.Event()
        self._keeper = asyncio.create_task(
            self._keep_connected(), name=f"mqtt:{self.id}", context=contextvars.Context()
        )

    async def close(self) -> None:
        if self._keeper is not None:
            self._keeper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._keeper
            self._keeper = None

    async def _keep_connected(self) -> None:
        delay = 1.0
        while True:
            try:
                async with client(self.config.broker, self.id) as mqtt:
                    self._client = mqtt
                    self._ready.set()
                    self.health.connected()
                    delay = 1.0
                    async for _ in mqtt.messages:  # returns (raises) when the connection drops
                        pass
            except (aiomqtt.MqttError, OSError) as error:
                self.health.error(f"MqttError: {error}")
                self.log.warning("broker connection lost", retry_in=delay, error=str(error))
            finally:
                self._ready.clear()
                self._client = None
            await asyncio.sleep(delay)
            delay = min(delay * 2, MAX_RESTART_DELAY)

    async def _connected(self) -> aiomqtt.Client:
        try:
            async with asyncio.timeout(self.config.publish_timeout.total_seconds()):
                await self._ready.wait()
        except TimeoutError:
            raise ConnectionError("not connected to the broker") from None
        if self._client is None:  # pragma: no cover - dropped in between
            raise ConnectionError("not connected to the broker")
        return self._client

    def context_of(self, event: BaseEvent) -> dict[str, Any]:
        """What placeholders and conditions see: the event and its entity's current state."""
        return event_view(self.context, self.id, event)

    def messages(self, event: BaseEvent) -> list[tuple[str, bytes, MqttPublication]]:
        """The (topic, payload) pairs an event produces."""
        publications = [p for p in self.config.publications if not p.on or event.type in p.on]
        if not publications:
            return []
        context = self.context_of(event)
        lookup = dotted_lookup(context)
        produced = []
        for publication in publications:
            if publication.when is not None and not publication.when.matches(context):
                continue
            topic = str(render(publication.topic, lookup, escape=_topic_safe))
            produced.append((topic, render_payload(publication.payload, context), publication))
        return produced

    def outgoing(self, event: BaseEvent) -> list[dict[str, Any]]:
        return [
            {
                "topic": topic,
                "payload": payload.decode(),
                "qos": publication.qos,
                "retain": publication.retain,
            }
            for topic, payload, publication in self.messages(event)
        ]

    async def send(self, message: dict[str, Any], delivery: str, event_type: str) -> None:
        mqtt = await self._connected()
        await mqtt.publish(
            message["topic"],
            message["payload"].encode(),
            qos=message["qos"],
            retain=message["retain"],
        )

    async def _sent(self, message: dict[str, Any], delivery: str, event_type: str) -> None:
        # The broker connection tells the instance's state, not each publication.
        await self.send(message, delivery, event_type)
