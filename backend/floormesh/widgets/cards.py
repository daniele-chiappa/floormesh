"""Cards (ADR-0038): entities placed by hand of kind `card`, whose `values` the server works
out from their sources.

A card's attributes hold its content (`CardContent`): its title, its template (Mustache over
`{title, values}`, sanitized by the clients like the popups) and its sources, by name:

- `{entity, path}`: a field of another entity (`status`, `attributes.queue`,
  `metrics.rate`), worked out again when that entity changes; never a person's;
- `{integration, args, result, every}`: one of an integration's results about the card,
  asked again every `every`;
- `{value}`: a fixed value.

Its buttons run actions of entities its view shows, as their widgets offer them (ADR-0025),
for people with `entities:operate`.

The engine keeps each card's `values` (`Ingestor.set_values`): live clients get them like
any change of the entity, ready to show.
"""

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timedelta
from typing import Annotated, Final

import structlog
from pydantic import Field, JsonValue, StringConstraints, ValidationError, field_validator

from floormesh.connectors.definitions import describe
from floormesh.connectors.templates import dotted_lookup, render_value
from floormesh.core.bus import EventBus
from floormesh.core.containment import PERSON_KINDS
from floormesh.core.entity import Entity
from floormesh.core.events import EntityRemoved, EntityUpdated
from floormesh.core.expressions import entity_context
from floormesh.core.ingest import Ingestor
from floormesh.core.model import ContractModel
from floormesh.core.state import EntityStore
from floormesh.core.types import Duration, EntityId, Identifier, utc_now
from floormesh.integrations.models import IntegrationResult, ParamName
from floormesh.widgets.models import PartName

log = structlog.get_logger(__name__)

CARD_KIND: Final = "card"
MAX_SOURCES: Final = 16
MAX_BUTTONS: Final = 8
MIN_EVERY: Final = timedelta(seconds=30)
TICK: Final = 5.0
"""Seconds between two looks at the integration sources due."""

AT_ONCE: Final = 4

type Call = Callable[[str, Mapping[str, JsonValue], str, str], Awaitable[IntegrationResult]]
"""`(integration, values, entity id, by)`: the integration's answer."""


class EntitySource(ContractModel):
    """A field of another entity, as expressions read it."""

    entity: EntityId
    path: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    """`status`, `attributes.queue`, `metrics.rate`, `presence.expected`."""


class IntegrationSource(ContractModel):
    """One of an integration's results, about the card (`{entity.…}` is the card)."""

    integration: Identifier
    args: dict[str, JsonValue] = Field(default_factory=dict)
    """Its parameters: fixed, or templates over the card (`"{attributes.line}"`)."""

    result: ParamName
    every: Duration = timedelta(minutes=1)

    @field_validator("every")
    @classmethod
    def _not_too_often(cls, value: timedelta) -> timedelta:
        if value < MIN_EVERY:
            raise ValueError(f"every is at least {MIN_EVERY.total_seconds():g} seconds")
        return value


class FixedSource(ContractModel):
    value: JsonValue


type CardSource = EntitySource | IntegrationSource | FixedSource


class CardButton(ContractModel):
    """An action of an entity the card's view shows, as its widget offers it now."""

    entity: EntityId
    action: PartName
    label: Annotated[str, StringConstraints(min_length=1, max_length=64)] | None = None
    """The action's own label when missing."""


class CardContent(ContractModel):
    """What a card shows: its attributes `title`, `template`, `sources` and `buttons`."""

    title: Annotated[str, StringConstraints(max_length=120)] = ""
    template: Annotated[str, StringConstraints(max_length=8000)] = ""
    """Mustache over `{title, values}`; sanitized when it is drawn."""

    sources: dict[ParamName, CardSource] = Field(default_factory=dict, max_length=MAX_SOURCES)
    buttons: list[CardButton] = Field(default_factory=list, max_length=MAX_BUTTONS)


CONTENT: Final = ("title", "template", "sources", "buttons")


def _content(attributes: Mapping[str, JsonValue]) -> CardContent:
    return CardContent.model_validate({k: attributes[k] for k in CONTENT if k in attributes})


def content_of(card: Entity) -> CardContent:
    """A card's content as its attributes hold it (what is not valid counts as missing)."""
    try:
        return _content(card.attributes)
    except ValidationError:
        return CardContent()


def card_problems(attributes: Mapping[str, JsonValue]) -> list[str]:
    """What is wrong with a card's content (`[]`: nothing)."""
    try:
        _content(attributes)
    except ValidationError as error:
        return describe(error)
    return []


def entities_read(attributes: Mapping[str, JsonValue]) -> dict[str, str]:
    """The entities a card's content reads, by source name (a content without problems)."""
    sources = _content(attributes).sources
    return {name: s.entity for name, s in sources.items() if isinstance(s, EntitySource)}


def buttons_of(attributes: Mapping[str, JsonValue]) -> list[CardButton]:
    """A card's buttons (a content without problems)."""
    return _content(attributes).buttons


def entity_value(entity: Entity | None, path: str) -> JsonValue:
    """A field of an entity, as expressions read it; nothing of people."""
    if entity is None or entity.kind in PERSON_KINDS:
        return None
    value: JsonValue = dotted_lookup(entity_context(entity))(path)
    return value


class CardEngine:
    def __init__(
        self,
        store: EntityStore,
        bus: EventBus,
        ingestor: Ingestor,
        call: Call | None,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._store = store
        self._bus = bus
        self._ingestor = ingestor
        self._call = call
        self._clock = clock
        self._readers: dict[str, set[str]] = defaultdict(set)
        """The cards that read each entity."""

        self._reads: dict[str, set[str]] = {}
        """The entities each card reads."""

        self._fetched: dict[tuple[str, str], JsonValue] = {}
        """Integration sources' last values, by card and name."""

        self._due: dict[tuple[str, str], datetime] = {}
        self._slots = asyncio.Semaphore(AT_ONCE)
        self._running: set[asyncio.Task[None]] = set()

    async def run(self) -> None:
        for entity in self._store.snapshot():
            if entity.kind == CARD_KIND:
                self.refresh(entity.id)
        ticking = asyncio.create_task(self._tick(), name="card-integrations")
        try:
            with self._bus.subscribe(EntityUpdated, EntityRemoved, name="cards") as events:
                async for event in events:
                    if isinstance(event, EntityUpdated | EntityRemoved):
                        self.changed(event)
        finally:
            ticking.cancel()

    def changed(self, event: EntityUpdated | EntityRemoved) -> None:
        """An entity changed or went: the cards it concerns are worked out again."""
        entity = event.entity
        if isinstance(event, EntityRemoved) and entity.kind == CARD_KIND:
            self._forget(entity.id)
            return
        if entity.kind == CARD_KIND and isinstance(event, EntityUpdated):
            if event.changed != ("values",):  # its content, or its creation
                for key in [k for k in self._due if k[0] == entity.id]:
                    self._due[key] = self._clock()  # its integrations asked again now
                self.refresh(entity.id)
            return
        for card_id in list(self._readers.get(entity.id, ())):
            self.refresh(card_id)

    def refresh(self, card_id: str) -> None:
        """Work a card's values out again, from what is known now."""
        card = self._store.get(card_id)
        if card is None or card.kind != CARD_KIND:
            self._forget(card_id)
            return
        content = content_of(card)
        reads: set[str] = set()
        values: dict[str, JsonValue] = {}
        now = self._clock()
        for name, source in content.sources.items():
            if isinstance(source, EntitySource):
                reads.add(source.entity)
                values[name] = entity_value(self._store.get(source.entity), source.path)
            elif isinstance(source, IntegrationSource):
                self._due.setdefault((card_id, name), now)
                values[name] = self._fetched.get((card_id, name))
            else:
                values[name] = source.value
        for key in [k for k in self._due if k[0] == card_id and k[1] not in content.sources]:
            self._due.pop(key, None)
            self._fetched.pop(key, None)
        self._index(card_id, reads)
        self._ingestor.set_values(card_id, values)

    async def wait(self) -> None:
        """Until the integration calls started have done (tests)."""
        while self._running:
            await asyncio.gather(*self._running, return_exceptions=True)

    def ask_due(self) -> list[tuple[str, str]]:
        """Start the integration sources whose time has come; which."""
        call = self._call
        if call is None:
            return []
        now = self._clock()
        started = []
        for (card_id, name), due in list(self._due.items()):
            if due > now:
                continue
            card = self._store.get(card_id)
            source = content_of(card).sources.get(name) if card is not None else None
            if card is None or not isinstance(source, IntegrationSource):
                self._due.pop((card_id, name), None)
                continue
            self._due[(card_id, name)] = now + source.every
            task = asyncio.create_task(self._ask(call, card, name, source), name=f"card:{card_id}")
            self._running.add(task)
            task.add_done_callback(self._running.discard)
            started.append((card_id, name))
        return started

    async def _tick(self) -> None:
        while True:
            self.ask_due()
            await asyncio.sleep(TICK)

    async def _ask(self, call: Call, card: Entity, name: str, source: IntegrationSource) -> None:
        lookup = dotted_lookup(entity_context(card))
        args = {
            key: render_value(value, lookup) if isinstance(value, str) else value
            for key, value in source.args.items()
        }
        async with self._slots:
            try:
                result = await call(source.integration, args, card.id, f"card:{card.id}")
            except Exception as error:  # an integration gone: the value stays as it was
                log.warning("card source failed", card=card.id, source=name, error=str(error))
                return
        if result.outcome in ("ok", "cached"):
            self._fetched[(card.id, name)] = result.values.get(source.result)
            self.refresh(card.id)

    def _index(self, card_id: str, reads: set[str]) -> None:
        for entity_id in self._reads.get(card_id, set()) - reads:
            self._readers[entity_id].discard(card_id)
        for entity_id in reads:
            self._readers[entity_id].add(card_id)
        self._reads[card_id] = reads

    def _forget(self, card_id: str) -> None:
        self._index(card_id, set())
        self._reads.pop(card_id, None)
        for key in [k for k in self._due if k[0] == card_id]:
            self._due.pop(key, None)
            self._fetched.pop(key, None)
