"""The alarm engine (ADR-0027): rules watched, occurrences raised, returned and closed.

Every step (a second, in the runtime) the engine reads what changed since the
last one: entities (entity rules read their state and metrics), the events
event rules wait for, and every place's summary (place rules). A condition
must hold for its rule's `delay` before an occurrence is raised, and no longer
hold for its `clear_delay` before the occurrence returns; with `in_shift`, it
holds only while its subject's place works (in a shift, in no planned stop).
An event rule's condition holds for `clear_after` from its last event. A
returned occurrence closes at once, unless its rule is latched and nobody
acknowledged it yet; it is active again if its condition holds before it
closed. A rule disabled or deleted is out of service: its occurrences close.

Each change goes through `AlarmStore` (with the journal) and is published on
the bus (`alarm.*`). After a restart the open occurrences are taken back;
their subjects have a grace period to report again before they return.
"""

import asyncio
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

import structlog
from pydantic import JsonValue

from floormesh.alarms.models import (
    PRIORITIES,
    AlarmOccurrence,
    AlarmRuleInfo,
    AlarmRuleSpec,
    Subject,
)
from floormesh.alarms.store import AlarmStore
from floormesh.connectors.templates import dotted_lookup, render
from floormesh.core.bus import EventBus, Subscription
from floormesh.core.entity import Entity, EntityAlarm
from floormesh.core.events import (
    EVENT_TYPES,
    PERSON_FIELDS,
    AlarmClosed,
    AlarmEvent,
    AlarmRaised,
    AlarmReactivated,
    AlarmReturned,
    AlarmUnshelved,
    BaseEvent,
    EntityRemoved,
    EntityUpdated,
)
from floormesh.core.expressions import Expression, entity_context, event_context, same
from floormesh.core.places import PlaceTree
from floormesh.core.shifts import Schedule, working
from floormesh.core.state import EntityStore
from floormesh.energy.indicators import PlacedMeter, counts_for, place_energy
from floormesh.energy.meters import MeterTree, meter_of
from floormesh.live.privacy import PERSON_KINDS
from floormesh.views.errors import ConflictError
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.metrics import PlaceValue, aggregate, place_values

log = structlog.get_logger(__name__)

RESTART_GRACE: Final = timedelta(seconds=60)
"""After a restart, how long subjects have to report again before their alarms return."""


_FORMATTED: Final = re.compile(
    r"^(?P<name>[^:]+):(?P<spec>[<>=^]?[+ -]?#?0?\d*[,_]?(?:\.\d+)?[%fFeEgGd])$"
)
"""A placeholder with a number's format after a colon: `{metrics.vs_shift:.0%}`."""


def message_of(template: str | None, context: Mapping[str, Any]) -> str | None:
    """`"{id} runs at {metrics.vs_shift:.0%}"` with the context's values (`?` for none). A
    number may say its format after a colon, as Python's format specification does (`.0%`,
    `.1f`); another value, or a format that does not fit it, is written as it is."""
    if template is None:
        return None
    lookup = dotted_lookup(context)

    def known(name: str) -> Any:
        formatted = _FORMATTED.match(name)
        value = lookup(formatted["name"] if formatted else name)
        if value is None:
            return "?"
        if formatted and isinstance(value, int | float) and not isinstance(value, bool):
            try:
                return format(value, formatted["spec"])
            except ValueError:
                return value
        return value

    return str(render(template, known))


def holds(condition: Expression | None, context: Mapping[str, Any]) -> bool:
    """Whether a condition holds (none always does)."""
    return condition is None or condition.matches(context)


KEYED: Final = ("attributes", "metrics")
"""An entity's fields read key by key (`attributes.phase`): changes to other keys pass by."""


@dataclass(frozen=True, slots=True)
class Reads:
    """What of an entity an entity rule reads (its kinds, tags, filter and condition): an
    update that changes none of it leaves the rule as it was."""

    fields: frozenset[str]
    keys: frozenset[tuple[str, str]]
    """Of the `KEYED` fields: `("attributes", "phase")`."""

    def of(self, changed: "Changes") -> bool:
        return bool(self.fields & changed.fields or self.keys & changed.keys)


@dataclass(frozen=True, slots=True)
class Changes:
    """What an update changed: fields, and keys of the `KEYED` ones."""

    fields: frozenset[str]
    keys: frozenset[tuple[str, str]]

    @classmethod
    def between(cls, before: Entity, after: Entity, changed: Iterable[str]) -> "Changes":
        fields = frozenset(changed)
        keys: set[tuple[str, str]] = set()
        for field in KEYED:
            if field in fields:
                old, new = getattr(before, field), getattr(after, field)
                keys.update(
                    (field, key) for key in old.keys() | new.keys()
                    if not same(old.get(key), new.get(key))
                )  # fmt: skip
        return cls(fields, frozenset(keys))  # a rule reading all of a field: its name


def reads(rule: AlarmRuleSpec) -> Reads:
    fields = {"kind", "tags"}
    keys: set[tuple[str, str]] = set()
    for expression in (rule.where, rule.when):
        for path in expression.paths if expression is not None else ():
            root = str(path[0])
            if root in KEYED and len(path) > 1 and isinstance(path[1], str):
                keys.add((root, path[1]))
            else:
                fields.add(root)  # all of it (`'x' in attributes`), or not keyed
    return Reads(frozenset(fields), frozenset(keys))


def place_summaries(
    tree: PlaceTree,
    entities: Iterable[Entity],
    membership: Callable[[str], frozenset[str]],
    widgets: WidgetEngine,
    *,
    placed: Callable[[Entity], Entity | None] | None = None,
    present: dict[str, int] | None = None,
    place_schedule: Callable[[str], Schedule | None] | None = None,
    now: datetime | None = None,
) -> dict[str, dict[str, Any]]:
    """Every place's summary, as place rules read it: what it holds (in it and under it)
    by kind, its head count, its entities' metrics, who clocked in, what it uses now by
    carrier (its meters' rates, branches counted once; ADR-0048) and whether it works.
    Like a view's places (`live.places`) with nothing hidden: rules watch places, people
    only as counts."""
    kinds: dict[str, Counter[str]] = {p: Counter() for p in tree.places}
    people: Counter[str] = Counter()
    metrics: dict[str, dict[str, list[PlaceValue]]] = {p: {} for p in tree.places}
    meters: list[PlacedMeter] = []
    for entity in entities:
        where = placed(entity) if placed is not None and entity.position is None else entity
        zones = membership((where or entity).id)
        holding = tree.holding(zones)
        if entity.kind not in PERSON_KINDS:
            meter = meter_of(entity, widgets.registry.match(entity).spec)
            if meter is not None:
                meters.append(
                    PlacedMeter(meter, entity.metrics, counts_for(meter, zones, tree, membership))
                )
        if not holding:
            continue
        if entity.kind in PERSON_KINDS:
            if entity.position is not None:  # none in a privacy zone (ADR-0028)
                people.update(holding)
            continue
        spec = widgets.registry.match(entity).spec
        # Meters' metrics are not added up: a hall's main meter and its lines would count
        # twice (ADR-0048).
        values = place_values(spec.metrics, entity.metrics) if spec.meter is None else {}
        for place in holding:
            kinds[place][entity.kind] += 1
            for name, value in values.items():
                metrics[place].setdefault(name, []).append(value)
    present = present or {}
    meter_tree = MeterTree(m.meter for m in meters)
    summaries = {}
    for place in tree.places:
        zone = tree.zone(place)
        schedule = place_schedule(place) if place_schedule is not None else None
        shift = schedule.shift_at(now) if schedule is not None and now is not None else None
        summaries[place] = {
            "id": zone.id,
            "name": zone.name,
            "level": zone.level,
            "type": zone.type,
            "floor": zone.floor,
            "entities": dict(kinds[place]),
            "people": people[place],
            "present": present.get(place),
            "metrics": {name: aggregate(values) for name, values in metrics[place].items()},
            "energy": {
                e.carrier: e.rate
                for e in place_energy(meters, meter_tree, place)
                if e.rate is not None
            },
            "shift": shift.id if shift is not None else None,
            "working": working(schedule, now) if now is not None else True,
        }
    return summaries


@dataclass(slots=True)
class _Watch:
    """A rule's watch on a subject: its condition, since when, its open occurrence."""

    subject_type: Subject
    condition: bool = False
    """As the last update of its subject made it."""

    true_since: datetime | None = None
    """When it last became true."""

    seen_true: bool = False
    """It was true at some update since the last step (maybe only for a moment)."""

    since: datetime | None = None
    """The alarm's condition has held since (in shift, for `in_shift` rules)."""

    cleared: datetime | None = None
    """It has no longer held since."""

    last_event: datetime | None = None
    context: Mapping[str, Any] | None = None
    """What the condition read when it last held (for the message)."""

    occurrence: AlarmOccurrence | None = None
    restored: bool = False
    """Taken back after a restart, its subject not seen yet."""


class AlarmEngine:
    def __init__(
        self,
        store: AlarmStore,
        bus: EventBus,
        entities: EntityStore,
        widgets: WidgetEngine,
        *,
        membership: Callable[[str], frozenset[str]],
        places: Callable[[], PlaceTree],
        schedule_of: Callable[[str], Schedule | None],
        place_schedule: Callable[[str], Schedule | None],
        present: Callable[[], dict[str, int]] = dict,
        placed: Callable[[Entity], Entity | None] | None = None,
        system_rules: Callable[[], Iterable[AlarmRuleSpec]] = tuple,
    ) -> None:
        """`schedule_of` gives an entity's calendar, `place_schedule` a place's (ADR-0026);
        `present` who clocked in, by place (ADR-0025); `placed` the entity whose position
        an entity inside another has; `system_rules` FloorMesh's own rules (a siren out of
        order), in service next to the database's (which win on the same id)."""
        self._store = store
        self._bus = bus
        self._entities = entities
        self._widgets = widgets
        self._membership = membership
        self._places = places
        self._schedule_of = schedule_of
        self._place_schedule = place_schedule
        self._present = present
        self._placed = placed
        self._system_rules = system_rules
        self._rules: dict[str, AlarmRuleSpec] = {}
        self._reads: dict[str, Reads] = {}
        self._watches: dict[tuple[str, str], _Watch] = {}
        self._holding: dict[str, frozenset[str]] = {}
        """The places each entity was in when last looked at."""

        self._dirty: set[str] = set()
        self._dropped = 0
        self._retired: set[str] = set()
        self._events: Subscription | None = None
        self._grace_until: datetime | None = None
        self.lock = asyncio.Lock()
        """Held by each step, and by whoever else changes occurrences (the lifecycle)."""

    @property
    def rules(self) -> dict[str, AlarmRuleSpec]:
        """The rules in service, by id."""
        return dict(self._rules)

    @property
    def open(self) -> list[AlarmOccurrence]:
        """The occurrences not closed yet, oldest first."""
        found = [w.occurrence for w in self._watches.values() if w.occurrence is not None]
        return sorted(found, key=lambda o: o.raised_at)

    def occurrence(self, rule: str, subject: str) -> AlarmOccurrence | None:
        watch = self._watches.get((rule, subject))
        return watch.occurrence if watch is not None else None

    async def load(self, now: datetime) -> None:
        """The rules and the open occurrences, from the database."""
        self.set_rules(await self._store.rules())
        for occurrence in await self._store.open_occurrences():
            key = (occurrence.rule, occurrence.subject)
            watch = self._watches.setdefault(key, _Watch(occurrence.subject_type))
            watch.occurrence = occurrence
            watch.since = occurrence.raised_at if occurrence.active else None
            rule = self._rules.get(occurrence.rule)
            if rule is None:
                self._retired.add(occurrence.rule)
            elif rule.scope == "event":
                # Its last event is not known: it returns `clear_after` from now.
                watch.last_event = now if occurrence.active else None
            else:
                watch.condition = occurrence.active
                watch.true_since = occurrence.raised_at if occurrence.active else None
                watch.restored = True
        self._grace_until = now + RESTART_GRACE
        self._subscribe()

    def set_rules(self, rules: Iterable[AlarmRuleInfo]) -> None:
        """The rules now. Those gone, disabled or of another scope close their occurrences
        at the next step; every entity is looked at again."""
        stored = list(rules)
        fresh = {r.id: r.spec for r in stored if r.enabled and r.spec.enabled}
        written = {r.id for r in stored}
        for spec in self._system_rules():
            if spec.id not in written:
                fresh[spec.id] = spec
        self._retired |= {
            rule_id
            for rule_id, rule in self._rules.items()
            if rule_id not in fresh or fresh[rule_id].scope != rule.scope
        }
        self._rules = fresh
        self._reads = {rule_id: reads(rule) for rule_id, rule in fresh.items()}
        self._dirty = {entity.id for entity in self._entities.snapshot()}
        if self._events is not None:
            self._subscribe()

    def changed(self, occurrence: AlarmOccurrence) -> None:
        """An occurrence changed elsewhere (acknowledged, shelved...): keep it up to date."""
        watch = self._watches.get((occurrence.rule, occurrence.subject))
        if watch is None or watch.occurrence is None or watch.occurrence.id != occurrence.id:
            return
        watch.occurrence = occurrence if occurrence.closed_at is None else None

    def _subscribe(self) -> None:
        types: set[type[BaseEvent]] = {EntityUpdated, EntityRemoved}
        types.update(
            EVENT_TYPES[rule.on]
            for rule in self._rules.values()
            if rule.scope == "event" and rule.on in EVENT_TYPES
        )
        if self._events is not None:
            self._events.close()
        self._events = self._bus.subscribe(*types, maxsize=16_384, name="alarms")
        self._dropped = 0

    # --- a step --------------------------------------------------------------------------

    async def step(self, now: datetime) -> None:
        """Read what changed and the time gone by: raise, return, reactivate, close; end
        the shelves that are due."""
        async with self.lock:
            await self._step(now)

    async def _step(self, now: datetime) -> None:
        for rule_id in sorted(self._retired):
            await self._retire(rule_id, now)
        self._retired.clear()
        if self._grace_until is not None and now >= self._grace_until:
            self._grace_until = None
            for watch in self._watches.values():
                if watch.restored:
                    watch.restored = False
                    watch.condition = False
        tree = self._places()
        entity_rules = [r for r in self._rules.values() if r.scope == "entity"]
        events = self._events.drain() if self._events is not None else []
        if self._events is not None and self._events.dropped != self._dropped:
            # Updates lost: what rules made of the ones before is no longer to be trusted.
            self._dropped = self._events.dropped
            self._dirty |= {entity.id for entity in self._entities.snapshot()}
        # Every update, not only the last: a condition that stopped holding for a moment
        # holds again since then, and one holding for a moment is seen.
        for event in events:
            if isinstance(event, EntityUpdated):
                if event.changed != ("alarm",):  # its alarms: what rules never read
                    changed = (
                        Changes.between(event.previous, event.entity, event.changed)
                        if event.previous is not None and event.entity.id not in self._dirty
                        else None
                    )
                    self._look_at_entity(entity_rules, event.entity, event.ts, tree, changed)
            elif isinstance(event, EntityRemoved):
                self._holding.pop(event.entity.id, None)
                for gone in (self._watches.get((r.id, event.entity.id)) for r in entity_rules):
                    if gone is not None:
                        self._observe(gone, False, event.ts, None)
            else:
                self._event(event, tree)
        dirty, self._dirty = self._dirty, set()
        for entity_id in sorted(dirty):
            if (entity := self._entities.get(entity_id)) is not None:
                self._look_at_entity(entity_rules, entity, now, tree)
        place_rules = [r for r in self._rules.values() if r.scope == "place"]
        if place_rules:
            self._look_at_places(place_rules, tree, now)
        for (rule_id, subject), watch in list(self._watches.items()):
            if (watched := self._rules.get(rule_id)) is not None:
                held = self._held(watched, subject, watch, now)
                watch.seen_true = False
                await self._transition(watched, subject, watch, held, now)
        for watch in list(self._watches.values()):
            shelved = watch.occurrence
            if shelved is not None and shelved.shelved_until and shelved.shelved_until <= now:
                watch.occurrence = await self._store.change(
                    shelved.id, "unshelved", now, note="the shelf ended", shelved_until=None
                )
                self._publish(AlarmUnshelved, watch.occurrence, now)

    @staticmethod
    def _observe(
        watch: _Watch, condition: bool, at: datetime, context: Mapping[str, Any] | None
    ) -> None:
        if condition:
            if not watch.condition:
                watch.true_since = at
            watch.seen_true = True
            watch.context = context
        watch.condition = condition
        watch.restored = False

    def _look_at_entity(
        self,
        rules: list[AlarmRuleSpec],
        entity: Entity,
        at: datetime,
        tree: PlaceTree,
        changed: Changes | None = None,
    ) -> None:
        """What each rule makes of the entity now. With what the update `changed` (the
        update before it was looked at), the rules reading none of it are as they were."""
        cached: Mapping[str, Any] | None = None

        def context() -> Mapping[str, Any]:
            nonlocal cached
            if cached is None:
                cached = self._context(entity)
            return cached

        holding = self._holding_of(entity, tree) if any(r.places for r in rules) else None
        moved = holding != self._holding.get(entity.id)
        if holding is not None:
            self._holding[entity.id] = holding
        for rule in rules:
            key = (rule.id, entity.id)
            watch = self._watches.get(key)
            if (
                changed is not None
                and not self._reads[rule.id].of(changed)
                and not (rule.places and moved)
                and (watch is None or not watch.restored)
            ):
                condition = watch is not None and watch.condition  # nothing it reads changed
            else:
                condition = self._watches_entity(rule, entity, context, holding) and holds(
                    rule.when, context()
                )
            if watch is None:
                if not condition:
                    continue
                watch = self._watches[key] = _Watch("entity")
            self._observe(watch, condition, at, context() if condition else None)

    def _look_at_places(self, rules: list[AlarmRuleSpec], tree: PlaceTree, now: datetime) -> None:
        summaries = place_summaries(
            tree,
            self._entities.snapshot(),
            self._membership,
            self._widgets,
            placed=self._placed,
            present=self._present(),
            place_schedule=self._place_schedule,
            now=now,
        )
        for rule in rules:
            for place, summary in summaries.items():
                key = (rule.id, place)
                condition = self._watches_place(rule, place, tree) and holds(rule.when, summary)
                watch = self._watches.get(key)
                if watch is None:
                    if not condition:
                        continue
                    watch = self._watches[key] = _Watch("place")
                self._observe(watch, condition, now, summary if condition else None)
        in_service = {rule.id for rule in rules}
        for (rule_id, subject), watch in self._watches.items():
            if rule_id in in_service and subject not in summaries and not watch.restored:
                watch.condition = False  # a place no longer on the maps

    def _event(self, event: BaseEvent, tree: PlaceTree) -> None:
        entity_id = getattr(event, "entity_id", None)
        entity = self._entities.get(entity_id) if isinstance(entity_id, str) else None
        if entity is None:
            return
        people = PERSON_FIELDS.get(event.type, ())  # rules never read people (ADR-0027)
        data = {k: v for k, v in event_context(event).items() if k not in people}
        context = {**self._context(entity), "event": data}
        for rule in self._rules.values():
            if rule.scope != "event" or rule.on != event.type:
                continue
            holding = self._holding_of(entity, tree) if rule.places else None
            if not self._watches_entity(rule, entity, lambda: context, holding):
                continue
            if not holds(rule.when, context):
                continue
            if rule.in_shift and not working(self._schedule_of(entity.id), event.ts):
                continue
            watch = self._watches.setdefault((rule.id, entity.id), _Watch("entity"))
            watch.restored = False
            watch.last_event = event.ts
            watch.context = context

    def _context(self, entity: Entity) -> Mapping[str, Any]:
        """The entity as rules read it: without the attributes naming people."""
        context = entity_context(entity)
        people = self._widgets.registry.match(entity).spec.person_attributes()
        if not people:
            return context
        attributes = {k: v for k, v in context["attributes"].items() if k not in people}
        return {**context, "attributes": attributes}

    def _held(self, rule: AlarmRuleSpec, subject: str, watch: _Watch, now: datetime) -> bool:
        if rule.scope == "event":
            return watch.last_event is not None and now - watch.last_event < rule.clear_after
        if not (watch.condition or watch.seen_true):
            return False
        if not rule.in_shift:
            return True
        schedule = (
            self._schedule_of(subject) if rule.scope == "entity" else self._place_schedule(subject)
        )
        return working(schedule, now)

    def _holding_of(self, entity: Entity, tree: PlaceTree) -> frozenset[str]:
        """The places an entity is in (where the one holding it is, if it has no position)."""
        where = self._placed(entity) if self._placed and entity.position is None else entity
        return tree.holding(self._membership((where or entity).id))

    @staticmethod
    def _watches_entity(
        rule: AlarmRuleSpec,
        entity: Entity,
        context: Callable[[], Mapping[str, Any]],
        holding: frozenset[str] | None,
    ) -> bool:
        """`holding`: the places the entity is in (needed for rules with places)."""
        if entity.kind in PERSON_KINDS:
            return False
        if rule.kinds and entity.kind not in rule.kinds:
            return False
        if rule.tags_any and not set(rule.tags_any) & set(entity.tags):
            return False
        if rule.places and not (holding or frozenset()) & set(rule.places):
            return False
        return rule.where is None or holds(rule.where, context())

    @staticmethod
    def _watches_place(rule: AlarmRuleSpec, place: str, tree: PlaceTree) -> bool:
        if rule.levels and tree.zone(place).level not in rule.levels:
            return False
        return not rule.places or bool({place, *tree.ancestors(place)} & set(rule.places))

    # --- transitions ---------------------------------------------------------------------

    async def _transition(
        self, rule: AlarmRuleSpec, subject: str, watch: _Watch, held: bool, now: datetime
    ) -> None:
        occurrence = watch.occurrence
        if held:
            watch.cleared = None
            if watch.since is None:
                watch.since = now
            elif watch.true_since is not None and watch.true_since > watch.since:
                watch.since = watch.true_since  # it stopped holding for a moment
            if now - watch.since < rule.delay:
                return
            if occurrence is None:
                await self._raise(rule, subject, watch, now)
            elif not occurrence.active:
                watch.occurrence = await self._store.change(
                    occurrence.id, "reactivated", now, active=True, returned_at=None,
                    silenced_at=None,
                )  # fmt: skip
                self._publish(AlarmReactivated, watch.occurrence, now)
            return
        watch.since = None
        if occurrence is None:
            if not watch.condition:
                del self._watches[(rule.id, subject)]
            return
        if not occurrence.active:
            return
        if watch.cleared is None:
            watch.cleared = now
        if now - watch.cleared < rule.clear_delay:
            return
        closes = occurrence.acknowledged or not rule.latched
        changes: dict[str, Any] = {"active": False, "returned_at": now}
        if closes:
            changes["closed_at"] = now
        returned = await self._store.change(occurrence.id, "returned", now, **changes)
        self._publish(AlarmReturned, returned, now)
        watch.cleared = None
        if not closes:
            watch.occurrence = returned
            return
        self._publish(AlarmClosed, returned, now)
        watch.occurrence = None
        if not watch.condition:
            del self._watches[(rule.id, subject)]

    async def _raise(self, rule: AlarmRuleSpec, subject: str, watch: _Watch, now: datetime) -> None:
        message = message_of(rule.message, watch.context or {"id": subject})
        try:
            occurrence = await self._store.raise_occurrence(
                rule,
                subject,
                watch.subject_type,
                now,
                message=message,
                data=self._where(watch, subject),
            )
        except ConflictError:
            # Open already (raised by another instance, or before a restart): take it on.
            found = [
                o
                for o in await self._store.open_occurrences()
                if o.rule == rule.id and o.subject == subject
            ]
            watch.occurrence = found[0] if found else None
            return
        watch.occurrence = occurrence
        self._publish(AlarmRaised, occurrence, now)
        log.info("alarm raised", rule=rule.id, subject=subject, priority=rule.priority)

    def _where(self, watch: _Watch, subject: str) -> dict[str, JsonValue]:
        """Where the subject is, for views to find its alarm once it is gone."""
        if watch.subject_type == "place":
            tree = self._places()
            return {"floor": tree.zone(subject).floor} if subject in tree.places else {}
        entity = self._entities.get(subject)
        if entity is None:
            return {}
        where = self._placed(entity) if self._placed and entity.position is None else entity
        where = where or entity
        zones: list[JsonValue] = [*sorted(self._membership(where.id))]
        floor = where.position.floor if where.position is not None else None
        return {"floor": floor, "zones": zones}

    async def _retire(self, rule_id: str, now: datetime) -> None:
        """A rule gone or out of service: its occurrences close."""
        for key, watch in list(self._watches.items()):
            if key[0] != rule_id:
                continue
            del self._watches[key]
            occurrence = watch.occurrence
            if occurrence is None:
                continue
            closed = await self._store.change(
                occurrence.id,
                "closed",
                now,
                note="the rule is out of service",
                active=False,
                returned_at=occurrence.returned_at or now,
                closed_at=now,
            )
            self._publish(AlarmClosed, closed, now)

    def _publish(self, kind: type[AlarmEvent], occurrence: AlarmOccurrence, now: datetime) -> None:
        self._bus.publish(event_of(kind, occurrence, now))


def entity_alarms(open: Iterable[AlarmOccurrence], now: datetime) -> dict[str, EntityAlarm]:
    """What each entity's open alarms are, for its widget (`alarm.*`): shelved ones
    left out, the most pressing priority, whether one is active, whether all were taken
    in charge."""
    by_entity: dict[str, list[AlarmOccurrence]] = {}
    for occurrence in open:
        if occurrence.subject_type != "entity":
            continue
        if occurrence.shelved_until is not None and occurrence.shelved_until > now:
            continue
        by_entity.setdefault(occurrence.subject, []).append(occurrence)
    return {
        entity_id: EntityAlarm(
            priority=min((o.priority for o in alarms), key=PRIORITIES.index),
            active=any(o.active for o in alarms),
            acknowledged=all(o.acknowledged for o in alarms),
            count=len(alarms),
        )
        for entity_id, alarms in by_entity.items()
    }


def event_of(
    kind: type[AlarmEvent], occurrence: AlarmOccurrence, now: datetime, **fields: Any
) -> AlarmEvent:
    """The `alarm.*` event of an occurrence as it is now."""
    floor = occurrence.data.get("floor")
    return kind(
        ts=now,
        occurrence=occurrence.id,
        rule=occurrence.rule,
        title=occurrence.title,
        floor=floor if isinstance(floor, str) else None,
        priority=occurrence.priority,
        subject=occurrence.subject,
        subject_type=occurrence.subject_type,
        active=occurrence.active,
        acknowledged=occurrence.acknowledged,
        shelved=occurrence.shelved_until is not None and occurrence.shelved_until > now,
        silenced=occurrence.silenced_at is not None,
        message=occurrence.message,
        **fields,
    )
