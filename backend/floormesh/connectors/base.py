"""Base classes for connectors (spec §7).

A connector type is a class with a Pydantic `config_model`; each configured
instance gets its own id (the `source` of the entities it creates), its
validated config and a `ConnectorContext`.

- `InboundConnector` translates an external source into `EntityPatch`es. The
  simplest implementation overrides `run()`, a loop that the base class
  supervises: if it crashes, the connector goes to `error` and is restarted
  with exponential backoff. Connectors that manage their own lifecycle
  override `start()` and `stop()` instead.
- `OutboundConnector` subscribes to bus events listed in its config and
  translates each of them in `handle()`.

A connector may also carry out commands for the entities it creates
(ADR-0025), overriding `command()`: an MQTT connector publishes them on a
command topic, the simulator acts them out. An inbound one may write the state of
storage locations too (ADR-0040), through `ConnectorContext.locations`.
"""

import asyncio
import contextlib
import contextvars
import sys
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, ClassVar, Final, Literal, Protocol

import structlog
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, field_validator

from floormesh.aas.package import Shell
from floormesh.connectors.health import Direction, HealthTracker
from floormesh.connectors.opcua.certificates import CertificateStore
from floormesh.core.aio import cancelling
from floormesh.core.bus import DEFAULT_QUEUE_SIZE, EventBus, Subscription
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.events import EVENT_TYPES, BaseEvent, EntityMessage, MessageSeverity
from floormesh.core.geometry import Vec2
from floormesh.core.ingest import Ingestor, IngestResult
from floormesh.core.locations import LocationState, LocationStateEntry
from floormesh.mapping.journeys import Avoid, FloorPoint, Journey
from floormesh.mapping.manifest import Profile
from floormesh.mapping.navigation import Amenity

if TYPE_CHECKING:
    from floormesh.connectors.elevators import SharedLifts

MAX_RESTART_DELAY: Final = 30.0

type CommandOutcome = Literal["done", "accepted", "refused", "timed_out"]
"""`done`: carried out; `accepted`: sent (or taken), not known to be done yet; `refused`
by the device; `timed_out`: no answer in time."""


class CommandsUnsupportedError(Exception):
    """The entity's connector takes no commands."""


class Navigation(Protocol):
    """Walking routes on the published floors (ADR-0028), for simulated people."""

    def path(
        self, floor: str, start: Vec2, goal: Vec2, profile: str | None = None
    ) -> list[Vec2] | None:
        """The way from `start` to `goal`, a point at each turn, for someone or something of
        a profile of the floor's map (`person` unless it says, ADR-0066); `None`: there is
        none."""
        ...

    def amenities(self, floor: str, kind: str | None = None) -> list[Amenity]:
        """The floor's amenities (of a kind: `toilet`, `muster_point`...)."""
        ...

    def profile(self, floor: str, name: str | None) -> Profile:
        """The profile of this name on the published map a floor belongs to (`person` when
        none is said, ADR-0066); a `LookupError` that says why when it has none."""
        ...

    def journey(
        self,
        start: FloorPoint,
        goal: FloorPoint,
        avoid: Collection[Avoid] = (),
        floors: Collection[str] | None = None,
        profile: str | None = None,
    ) -> Journey | None:
        """The quickest way between two points, maybe of two floors (ADR-0065): walks on
        floors and the stairs, ramps or elevators between them, not those `avoid` says nor
        those `profile` does not take (ADR-0066); `None`: there is none."""
        ...

    def nearest(
        self,
        start: FloorPoint,
        kind: str,
        avoid: Collection[Avoid] = (),
        floors: Collection[str] | None = None,
    ) -> tuple[Amenity, Journey] | None:
        """The amenity of a kind people get to the quickest from `start` (on `floors` only,
        when they are said), and the journey there; `None`: they can get to none."""
        ...


class LocationSink(Protocol):
    """Where inbound connectors write the state of storage locations (ADR-0040). Writing
    takes the database, so a write is queued: the answer says what is dropped at once."""

    def submit(
        self, map_slug: str, entries: Sequence[LocationStateEntry], source: str
    ) -> str | None:
        """Queue these states, as `source` says them; why some (or all) are dropped, if
        they are: codes the published map does not have, too many waiting."""

    def submit_clear(self, map_slug: str, code: str, source: str) -> str | None:
        """Queue forgetting a location's state; why not, if not."""

    def known(self, map_slug: str, code: str) -> bool:
        """The published map has this location."""

    def codes(self, map_slug: str) -> list[str]:
        """The published map's locations, by code."""

    def state(self, map_slug: str, code: str) -> LocationState | None:
        """A location's state now, if it has one."""


class NotingLogger:
    """A connector's logger: what it warns about or fails at also goes into the log of
    its instance (`HealthTracker.note`), for the connectors page."""

    def __init__(self, logger: Any, health: HealthTracker) -> None:
        self._logger = logger
        self._health = health

    def bind(self, **values: Any) -> "NotingLogger":
        return NotingLogger(self._logger.bind(**values), self._health)

    def debug(self, event: str, **values: Any) -> None:
        self._logger.debug(event, **values)

    def info(self, event: str, **values: Any) -> None:
        self._logger.info(event, **values)

    def warning(self, event: str, **values: Any) -> None:
        self._logger.warning(event, **values)
        self._health.note("warning", _line(event, values))

    def error(self, event: str, **values: Any) -> None:
        self._logger.error(event, **values)
        self._health.note("error", _line(event, values))

    def exception(self, event: str, **values: Any) -> None:
        self._logger.exception(event, **values)
        failure = sys.exc_info()[1]
        cause = f": {type(failure).__name__}: {failure}" if failure is not None else ""
        self._health.note("error", _line(event, values) + cause)


def _line(event: str, values: dict[str, Any]) -> str:
    shown = ", ".join(f"{key}={value}" for key, value in values.items() if key != "exc_info")
    return f"{event} ({shown})" if shown else event


@dataclass(frozen=True, slots=True)
class AssignmentEntry:
    """An assignment a message says (ADR-0041), as its system's: found by its
    `external_id`, written whole (`fields`, as the API takes them), or ended."""

    external_id: str
    fields: dict[str, Any]
    ended: bool = False


class AssignmentSink(Protocol):
    """Where connectors write assignments, as their source (ADR-0041)."""

    async def push(self, source: str, entries: Sequence[AssignmentEntry]) -> list[str]:
        """Write them; what could not be, one line each."""
        ...


class ShellSink(Protocol):
    async def sync(self, shells: Sequence[Shell], source: str) -> list[str]:
        """Keep the shells `source` has now beside their entities, forget those it no
        longer has, and return their ids (ADR-0049)."""
        ...


@dataclass(frozen=True, slots=True)
class Outgoing:
    """A message taken from an outbox to deliver (ADR-0042)."""

    id: uuid.UUID
    """The delivery's id, which the receiver gets."""

    event_type: str
    message: dict[str, Any]
    attempts: int
    """This one included."""


class Outbox(Protocol):
    """Where an outbound connector keeps what it delivers at least once (ADR-0042)."""

    async def put(self, connector: str, messages: Sequence[tuple[str, dict[str, Any]]]) -> None: ...
    async def claim(self, connector: str, *, limit: int = 20) -> list[Outgoing]: ...
    async def delivered(self, outgoing: Outgoing) -> None: ...
    async def failed(self, outgoing: Outgoing, error: str) -> datetime | None: ...
    async def next_due(self, connector: str) -> datetime | None: ...


@dataclass(frozen=True, slots=True)
class ConnectorContext:
    """What the runtime gives a connector instance."""

    ingestor: Ingestor
    bus: EventBus
    clock: Callable[[], datetime]
    navigation: Navigation | None = None
    """Walking routes, when the maps have been loaded (a database)."""

    locations: LocationSink | None = None
    """The state of storage locations, with a database."""

    outbox: Outbox | None = None
    """What outbound connectors deliver at least once, with a database (ADR-0042)."""

    assignments: AssignmentSink | None = None
    """Assignments of people, with a database (ADR-0041)."""

    shells: ShellSink | None = None
    """Asset Administration Shells beside entities, with a database (ADR-0049)."""

    certificates: CertificateStore | None = None
    """FloorMesh's own certificate as an OPC UA application, kept in the database when
    there is one (ADR-0054)."""

    lifts: "SharedLifts | None" = None
    """The simulators' elevator cars, for who walks in any simulator to take them."""


class ConnectorConfig(BaseModel):
    """Base for connector config models: unknown keys are rejected."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Connector[C: BaseModel](ABC):
    config_model: ClassVar[type[BaseModel]]
    """Pydantic model validating this type's `config` section."""

    direction: ClassVar[Direction]

    def __init__(
        self, instance_id: str, config: C, context: ConnectorContext, *, type_name: str
    ) -> None:
        self.id = instance_id
        self.config = config
        self.context = context
        self.health = HealthTracker(
            instance_id, type_name, self.direction, bus=context.bus, clock=context.clock
        )
        self.log = NotingLogger(
            structlog.get_logger(__name__).bind(connector=instance_id, type=type_name), self.health
        )
        """The server's log; warnings and errors go into the instance's log too."""

    @abstractmethod
    async def start(self) -> None:
        """Start working; return once started (long-running work goes in tasks)."""

    @abstractmethod
    async def stop(self) -> None:
        """Stop working and release resources."""

    @classmethod
    async def probe(cls, config: C, context: "ConnectorContext | None" = None) -> str | None:
        """Try, without starting, what connecting takes (a broker, an API): what was
        reached, or raise saying why not. `None`: nothing of the type's own to try
        (the runtime still tries an MQTT `broker` in the config). `context` is the
        running instances' (their certificates), when there is one."""
        del config, context
        return None

    async def command(
        self, entity: Entity, name: str, args: dict[str, JsonValue]
    ) -> tuple[CommandOutcome, str | None]:
        """Carry out a command for one of its entities: the outcome, and what the device
        said. Connectors that take none raise `CommandsUnsupportedError`."""
        raise CommandsUnsupportedError(f"connector {self.id!r} takes no commands")


class InboundConnector[C: BaseModel](Connector[C]):
    direction = "inbound"
    restart_delay: float = 1.0
    """First delay before restarting a crashed `run()`; doubles up to 30 s."""

    _task: asyncio.Task[None] | None = None

    async def run(self) -> None:
        """Produce patches until cancelled. Override this, or `start` and `stop`."""
        raise NotImplementedError

    async def start(self) -> None:
        self.health.starting()
        # Its own context: started while a request is served (a change on the Connectors
        # page), it must not write that request's id in its lines ever after.
        self._task = asyncio.create_task(
            self._supervise(), name=f"connector:{self.id}", context=contextvars.Context()
        )

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        self.health.stopped()

    def discarded(self) -> None:
        """A message its client discarded, unread: the backend cannot keep up. Counted
        (`dropped_total`), and told of once a minute rather than once a message."""
        if self.health.dropped():
            self.log.warning(
                "messages discarded: the backend cannot keep up",
                discarded=self.health.dropped_total,
            )

    def coalesced(self) -> None:
        """A message replaced, unread, by a newer one on its topic: the backend falls behind
        (ADR-0033). Counted (`coalesced_total`), and told of once a minute."""
        if self.health.coalesced():
            self.log.warning(
                "messages coalesced: the backend falls behind, it keeps the latest of each topic",
                coalesced=self.health.coalesced_total,
            )

    def patch(self, entity_id: str, **fields: Any) -> EntityPatch:
        """Build a patch for an entity of this source."""
        return EntityPatch.model_validate({"id": entity_id, "source": self.id, **fields})

    def emit(self, patch: EntityPatch) -> IngestResult:
        """Hand a patch to ingestion and account for it in the health counters."""
        if patch.source != self.id:
            raise ValueError(f"connector {self.id!r} cannot emit patches for {patch.source!r}")
        result = self.context.ingestor.ingest(patch)
        rejected = result.outcome == "rejected"
        self.health.message(rejected=rejected, reason=result.reason if rejected else None)
        return result

    def remove(self, entity_id: str) -> IngestResult:
        return self.context.ingestor.remove(entity_id, source=self.id)

    def message(
        self,
        entity_id: str,
        text: str,
        *,
        severity: MessageSeverity = "info",
        code: str | None = None,
        data: dict[str, JsonValue] | None = None,
    ) -> EntityMessage | None:
        """Say something about one of this source's entities (its journal of messages);
        `None`, and counted as rejected, for an entity that is not this source's."""
        entity = self.context.ingestor.store.get(entity_id)
        if entity is None or entity.source != self.id:
            self.health.message(rejected=True, reason=f"message for {entity_id!r}: not ours")
            return None
        try:
            message = EntityMessage(
                ts=self.context.clock(),
                entity_id=entity_id,
                severity=severity,
                code=code,
                text=text,
                source=self.id,
                data=data or {},
            )
        except ValidationError as error:
            reason = "; ".join(e["msg"] for e in error.errors(include_input=False))
            self.health.message(rejected=True, reason=f"message for {entity_id!r}: {reason}")
            return None
        self.context.bus.publish(message)
        return message

    async def _supervise(self) -> None:
        delay = self.restart_delay
        while True:
            try:
                await self.run()
            except Exception as error:
                if cancelling():  # stopped, though a library made it an error of its own
                    raise asyncio.CancelledError from error
                self.log.exception("connector crashed, restarting", retry_in=delay)
                self.health.error(f"{type(error).__name__}: {error}")
            else:
                self.health.stopped(on_purpose=False)  # run() finished on its own
                return
            await asyncio.sleep(delay)
            delay = min(delay * 2, MAX_RESTART_DELAY)
            self.health.starting()


class OutboundConfig(ConnectorConfig):
    events: tuple[str, ...] = Field(min_length=1)
    """Bus events to forward, e.g. `[zone.entered, connector.lost]`."""

    queue_size: int = Field(default=DEFAULT_QUEUE_SIZE, ge=1)

    source: str | None = Field(default=None, min_length=1, max_length=200)
    """The system this connector tells, by the name its own changes come with: they are
    not sent back to it (ADR-0042). An assignment's `source`, the connector or the
    `api:` account that wrote a location's state, an entity's connector."""

    @field_validator("events")
    @classmethod
    def _known_events(cls, events: tuple[str, ...]) -> tuple[str, ...]:
        unknown = sorted(set(events) - set(EVENT_TYPES))
        if unknown:
            available = ", ".join(sorted(EVENT_TYPES))
            raise ValueError(f"unknown event(s) {', '.join(unknown)}; available: {available}")
        return events


type Delivery = Literal["at-most-once", "at-least-once"]


class DeliveringConfig(OutboundConfig):
    """An outbound connector that may deliver at least once (ADR-0042)."""

    delivery: Delivery = "at-most-once"
    """`at-least-once`: each message goes through the outbox, tried again until it is
    delivered (or given up), across restarts; `at-most-once`: sent as its event comes,
    lost when the destination is away."""


class OutboundConnector[C: OutboundConfig](Connector[C]):
    direction = "outbound"
    reports_connection: ClassVar[bool] = False
    """Whether the connector reports its connection state itself (`health.connected()`,
    `health.error()`), for destinations that can drop and come back. Otherwise it
    counts as connected once `open()` returns."""

    _subscription: Subscription | None = None
    _task: asyncio.Task[None] | None = None

    async def open(self) -> None:
        """Connect to the destination. Override when there is something to open."""

    async def close(self) -> None:
        """Disconnect from the destination."""

    @abstractmethod
    async def handle(self, event: BaseEvent) -> None:
        """Deliver one event. Raising counts the event as rejected."""

    def wants(self, event: BaseEvent) -> bool:
        """Whether to send it: not when it came from the system this connector tells."""
        return self.config.source is None or event.origin() != self.config.source

    async def start(self) -> None:
        self.health.starting()
        types = tuple(EVENT_TYPES[name] for name in self.config.events)
        self._subscription = self.context.bus.subscribe(
            *types, maxsize=self.config.queue_size, name=self.id
        )
        try:
            await self.open()
        except Exception as error:
            self.health.error(f"{type(error).__name__}: {error}")
            raise
        if not self.reports_connection:
            self.health.connected()
        self._task = asyncio.create_task(
            self._consume(), name=f"connector:{self.id}", context=contextvars.Context()
        )

    async def stop(self) -> None:
        if self._subscription is not None:
            self._subscription.close()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self.close()
        self.health.stopped()

    async def _consume(self) -> None:
        subscription = self._subscription
        if subscription is None:
            raise RuntimeError("outbound connector consumed before start()")
        try:
            async for event in subscription:
                if not self.wants(event):
                    continue
                try:
                    await self.handle(event)
                except Exception as error:
                    # structlog reserves the `event` keyword for the message itself.
                    self.log.exception("event delivery failed", event_type=event.type)
                    self.health.message(rejected=True, reason=f"{type(error).__name__}: {error}")
                else:
                    self.health.message()
                self.health.dropped_total = subscription.dropped
        except Exception as error:
            # Never leave a dead consumer looking healthy.
            self.log.exception("outbound connector crashed")
            self.health.error(f"{type(error).__name__}: {error}")


class DeliveringConnector[C: DeliveringConfig](OutboundConnector[C]):
    """An outbound connector whose messages are JSON (`outgoing`), sent one at a time
    (`send`): at most once as events come, or at least once through the outbox
    (ADR-0042), each with its delivery's id."""

    reports_connection = True

    DUE_CHECK: ClassVar[timedelta] = timedelta(seconds=30)
    """The longest wait before looking at the outbox again."""

    _deliverer: asyncio.Task[None] | None = None

    @abstractmethod
    def outgoing(self, event: BaseEvent) -> list[dict[str, Any]]:
        """The messages an event produces, as JSON: rendered now, sent later."""

    @abstractmethod
    async def send(self, message: dict[str, Any], delivery: str, event_type: str) -> None:
        """Deliver one message; raising counts it as not delivered."""

    @property
    def outbox(self) -> Outbox | None:
        """The outbox, when the instance delivers at least once and there is one."""
        if self.config.delivery == "at-least-once":
            return self.context.outbox
        return None

    async def open(self) -> None:
        if self.config.delivery == "at-least-once" and self.context.outbox is None:
            self.log.warning("no database: messages are delivered at most once")
        self.health.connected()

    async def start(self) -> None:
        await super().start()
        if self.outbox is not None:
            self._wake = asyncio.Event()
            self._deliverer = asyncio.create_task(
                self._deliver(self.outbox),
                name=f"connector:{self.id}:outbox",
                context=contextvars.Context(),
            )

    async def stop(self) -> None:
        if self._deliverer is not None:
            self._deliverer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._deliverer
            self._deliverer = None
        await super().stop()

    async def handle(self, event: BaseEvent) -> None:
        """At most once: each message now, with a delivery id of its own."""
        for message in self.outgoing(event):
            await self._sent(message, str(uuid.uuid4()), event.type)

    async def _consume(self) -> None:
        outbox = self.outbox
        if outbox is None:
            await super()._consume()
            return
        subscription = self._subscription
        if subscription is None:
            raise RuntimeError("outbound connector consumed before start()")
        try:
            async for event in subscription:
                waiting = [event, *subscription.drain()]  # those waiting: one transaction
                events = [each for each in waiting if self.wants(each)]
                messages: list[tuple[str, dict[str, Any]]] = []
                for each in events:
                    try:
                        messages.extend((each.type, m) for m in self.outgoing(each))
                    except Exception as error:
                        self.log.exception("event not rendered", event_type=each.type)
                        self.health.message(
                            rejected=True, reason=f"{type(error).__name__}: {error}"
                        )
                await outbox.put(self.id, messages)
                self._wake.set()
                self.health.dropped_total = subscription.dropped
        except Exception as error:
            self.log.exception("outbound connector crashed")
            self.health.error(f"{type(error).__name__}: {error}")

    async def _deliver(self, outbox: Outbox) -> None:
        """Deliver what is due, in order, until stopped; wait for more or for a retry."""
        while True:
            self._wake.clear()
            wait = self.DUE_CHECK
            try:
                taken = await outbox.claim(self.id)
                for outgoing in taken:
                    await self._one(outbox, outgoing)
                if taken:
                    continue  # perhaps more due
                due = await outbox.next_due(self.id)
                if due is not None:
                    wait = min(max(due - self.context.clock(), timedelta(0)), self.DUE_CHECK)
            except Exception as error:  # the database away for a while: try again
                self.log.exception("outbox not read")
                self.health.error(f"outbox: {type(error).__name__}: {error}")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), max(wait.total_seconds(), 0.05))

    async def _one(self, outbox: Outbox, outgoing: Outgoing) -> None:
        try:
            await self._sent(outgoing.message, str(outgoing.id), outgoing.event_type)
        except Exception as error:
            reason = f"{type(error).__name__}: {error}"
            self.health.message(rejected=True, reason=reason)
            retry_at = await outbox.failed(outgoing, reason)
            if retry_at is None:
                self.log.error(
                    "delivery given up", delivery=str(outgoing.id), attempts=outgoing.attempts
                )
            else:
                self.log.warning(
                    "delivery failed, tried again later",
                    delivery=str(outgoing.id),
                    attempts=outgoing.attempts,
                    retry_at=retry_at.isoformat(),
                )
        else:
            await outbox.delivered(outgoing)
            self.health.message()

    async def _sent(self, message: dict[str, Any], delivery: str, event_type: str) -> None:
        """`send`; the instance is in error while the destination does not take them."""
        try:
            await self.send(message, delivery, event_type)
        except Exception as error:
            self.health.error(f"{type(error).__name__}: {error}")
            raise
        if self.health.state != "connected":
            self.health.connected()
