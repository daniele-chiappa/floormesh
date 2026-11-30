"""Widget resolution: which states and events are active, and what the entity looks like.

The engine listens to the bus for the events that widgets react to. An event
occurrence starts when its rule's `when` holds (checked when the event
happens, with `event.*` and the entity), and ends after its `duration` or at
the clearing event (`zone.exited` of the same zone, `connector.restored` of
the same source, or the rule's `until`). Connector events concern every entity
of their source.

`resolve()` then merges, for one entity: the widget's base, a view's override,
the active states (increasing priority) and the active events (oldest to
newest). Clients receive the result and never evaluate anything (spec §9.4).
"""

import asyncio
import contextlib
import math
import re
import secrets
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any, Final, Protocol

import structlog

from floormesh.core.bus import EventBus, Subscription
from floormesh.core.entity import Entity
from floormesh.core.events import (
    EVENT_TYPES,
    BaseEvent,
    ConnectorLost,
    ConnectorRestored,
    EntityRemoved,
    EntityUpdated,
    ZoneEntered,
    ZoneExited,
)
from floormesh.core.expressions import Expression, entity_context, event_context
from floormesh.core.recorders import WidgetEventEnded, WidgetEventStarted
from floormesh.core.state import EntityStore
from floormesh.core.types import utc_now
from floormesh.widgets.models import (
    SEVERITIES,
    AutoOpen,
    Fallback,
    Interaction,
    PartStyle,
    ResolvedInteraction,
    ResolvedLine,
    ResolvedLinkWidget,
    ResolvedView2D,
    ResolvedView3D,
    ResolvedWidget,
    Severity,
    State,
    Variant,
)
from floormesh.widgets.package import WidgetPackage
from floormesh.widgets.registry import WidgetRegistry

log = structlog.get_logger(__name__)

DRAGGABLE_TAG: Final = "draggable"
"""On an entity: it can be moved by hand whatever its widget says."""

LOCKED_TAG: Final = "locked"
"""On an entity: it cannot be moved by hand, whatever its widget says."""

MAX_ROUTE: Final = 500
"""Points of a route drawn: a vehicle's order, not a survey."""

FLOOR: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
"""A floor's id (`FloorId`), as a route's point may say it."""

MAX_SIZE: Final = 100.0
"""Metres: a footprint larger than this is a mistake, not a vehicle."""

LOOKS_KEPT: Final = 8192
"""Resolved looks kept: an update of each entity of a big site, for all its views' feeds."""

_LookKey = tuple[int, int, int, tuple[tuple[int, str, datetime], ...]]


@dataclass(slots=True, frozen=True)
class _Look:
    """A look, with what it was resolved from: an id is reused once its object goes."""

    entity: Entity
    package: WidgetPackage
    override: Variant | None
    look: ResolvedWidget


@dataclass(slots=True)
class _Occurrence:
    widget: str
    rule: int
    on: str
    """The rule's event, to tell whether the rule is still the same after a reload."""

    instance: str
    started: datetime
    expires: datetime | None
    clear_on: str | None
    key: str | None
    """What must match on the clearing event: the zone id or the source."""


def _key(event: BaseEvent) -> str | None:
    if isinstance(event, ZoneEntered | ZoneExited):
        return event.zone.id
    if isinstance(event, ConnectorLost | ConnectorRestored):
        return event.source
    return None


def _entity_id(event: BaseEvent) -> str | None:
    """The entity an event is about: zones, doors, badges, sirens, alarms name it."""
    if isinstance(event, EntityUpdated | EntityRemoved):
        return event.entity.id
    entity_id = getattr(event, "entity_id", None)
    return entity_id if isinstance(entity_id, str) else None


def _merge(into: dict[str, Any], layer: dict[str, Any]) -> None:
    """Deep-merge `layer` into `into`, never sharing dicts with `layer`.

    The layers belong to the widget package and serve every entity: aliasing one
    of them into a result would let the next merge rewrite the package itself.
    """
    for key, value in layer.items():
        if isinstance(value, dict):
            target = into.get(key)
            if not isinstance(target, dict):
                target = into[key] = {}
            _merge(target, value)
        else:
            into[key] = value


@lru_cache(maxsize=1024)
def _expression(source: str) -> Expression:
    return Expression(source)


class WidgetEngine:
    def __init__(
        self,
        registry: WidgetRegistry,
        store: EntityStore,
        bus: EventBus,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.registry = registry
        self._store = store
        self._bus = bus
        self._clock = clock
        self._by_entity: dict[str, list[_Occurrence]] = {}
        self._by_source: dict[str, list[_Occurrence]] = {}
        self._changed: set[str] = set()
        self.listeners: list[Callable[[WidgetEventStarted | WidgetEventEnded], None]] = []
        """Told of every event as it starts, and as it ends before expiring (the history
        records them, ADR-0023)."""
        self._subscription: Subscription | None = None
        self._task: asyncio.Task[None] | None = None
        self._types = self._listened_types()
        self._looks: OrderedDict[_LookKey, _Look] = OrderedDict()
        """The looks resolved last: the feeds of different views with the same
        overrides, the usual case, resolve each update once between them."""
        self.looks_resolved = 0
        """Live looks worked out so far, not found among those kept (the server's load)."""

    def _listened_types(self) -> set[str]:
        types = {"entity.removed"}
        for package in self.registry.packages():
            for rule in package.spec.events:
                types.add(rule.on)
                if rule.clearing_event:
                    types.add(rule.clearing_event)
        return types

    # --- lifecycle ------------------------------------------------------------------

    async def start(self) -> None:
        self._subscribe()

    def _subscribe(self) -> None:
        classes = tuple(EVENT_TYPES[name] for name in sorted(self._types))
        self._subscription = self._bus.subscribe(*classes, maxsize=4096, name="widgets")
        self._task = asyncio.create_task(self._consume(), name="widget-engine")

    def set_registry(self, registry: WidgetRegistry) -> None:
        """Draw with another set of widgets (one was published, rolled back or deleted).

        Event occurrences whose rule is still there are kept; the others end.
        Every entity is marked changed, so that subscribers get its new look.
        """
        self.registry = registry
        for table in (self._by_entity, self._by_source):
            for owner, occurrences in list(table.items()):
                kept = [o for o in occurrences if self._still_valid(o)]
                self._ended(
                    [o for o in occurrences if o not in kept],
                    self._clock(),
                    **self._owner(table, owner),
                )
                if kept:
                    table[owner] = kept
                else:
                    del table[owner]
        self._changed.update(entity.id for entity in self._store.snapshot())
        types = self._listened_types()
        if types != self._types:
            self._types = types
            if self._subscription is not None:  # started: listen to the new set of events
                subscription, task = self._subscription, self._task
                self._subscribe()
                subscription.close()
                if task is not None:
                    task.cancel()

    def _still_valid(self, occurrence: _Occurrence) -> bool:
        package = self.registry.get(occurrence.widget)
        if package is None or occurrence.rule >= len(package.spec.events):
            return False
        rule = package.spec.events[occurrence.rule]
        return rule.on == occurrence.on and rule.clearing_event == occurrence.clear_on

    async def stop(self) -> None:
        if self._subscription is not None:
            self._subscription.close()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _consume(self) -> None:
        if self._subscription is None:
            return
        async for event in self._subscription:
            try:
                self.handle(event)
            except Exception:
                log.exception("widget event handling failed", event_type=event.type)

    # --- events ------------------------------------------------------------------------

    def handle(self, event: BaseEvent) -> None:
        """Start and clear event occurrences for one bus event (also callable directly)."""
        now = self._clock()
        entity_id = _entity_id(event)
        if isinstance(event, EntityRemoved):
            if gone := self._by_entity.pop(event.entity.id, None):
                self._ended(gone, now, entity_id=event.entity.id)
                self._changed.add(event.entity.id)
            return
        if isinstance(event, ConnectorLost | ConnectorRestored):
            self._clear(self._by_source, event.source, event)
            self._start_source_events(event, now)
            self._changed.update(e.id for e in self._store.by_source(event.source))
            return
        if entity_id is None:
            return
        entity = self._store.get(entity_id)
        cleared = self._clear(self._by_entity, entity_id, event)
        started = entity is not None and self._start_entity_events(entity, event, now)
        if cleared or started:
            self._changed.add(entity_id)

    def _clear(self, table: dict[str, list[_Occurrence]], owner: str, event: BaseEvent) -> bool:
        occurrences = table.get(owner, [])
        key = _key(event)
        kept = [o for o in occurrences if not (o.clear_on == event.type and o.key == key)]
        if len(kept) == len(occurrences):
            return False
        table[owner] = kept
        self._ended(
            [o for o in occurrences if o not in kept], self._clock(), **self._owner(table, owner)
        )
        return True

    def _owner(self, table: dict[str, list[_Occurrence]], owner: str) -> dict[str, str | None]:
        by_entity = table is self._by_entity
        return {"entity_id": owner if by_entity else None, "source": None if by_entity else owner}

    def _ended(
        self,
        occurrences: Iterable[_Occurrence],
        now: datetime,
        *,
        entity_id: str | None = None,
        source: str | None = None,
    ) -> None:
        """Tell the listeners of occurrences ending before they expire."""
        for occurrence in occurrences:
            if not self.listeners or (occurrence.expires is not None and occurrence.expires <= now):
                continue
            package = self.registry.get(occurrence.widget)
            rule = (
                package.spec.event_id(occurrence.rule)
                if package is not None and occurrence.rule < len(package.spec.events)
                else f"{occurrence.on}#{occurrence.rule}"
            )
            ended = WidgetEventEnded(
                ts=now,
                widget=occurrence.widget,
                rule=rule,
                instance=occurrence.instance,
                entity_id=entity_id,
                source=source,
            )
            for listener in self.listeners:
                listener(ended)

    def _start_entity_events(self, entity: Entity, event: BaseEvent, now: datetime) -> bool:
        package = self.registry.match(entity)
        context = {**entity_context(entity), "event": event_context(event)}
        return self._start(self._by_entity, entity.id, package, event, context, now)

    def _start_source_events(self, event: ConnectorLost | ConnectorRestored, now: datetime) -> None:
        """The source's events, for the widgets of its entities only (not one for every
        widget there is, each time a connector stops)."""
        context: dict[str, Any] = {"event": event_context(event)}
        widgets = {self.registry.match(e).id for e in self._store.by_source(event.source)}
        for package in self.registry.packages():
            if package.id in widgets:
                self._start(self._by_source, event.source, package, event, context, now)

    def _start(
        self,
        table: dict[str, list[_Occurrence]],
        owner: str,
        package: WidgetPackage,
        event: BaseEvent,
        context: dict[str, Any],
        now: datetime,
    ) -> bool:
        started = False
        key = _key(event)
        for index, rule in enumerate(package.spec.events):
            if rule.on != event.type or (rule.when is not None and not rule.when.matches(context)):
                continue
            before = table.get(owner, [])
            occurrences = [
                o
                for o in before
                if not (o.widget == package.id and o.rule == index and o.key == key)
            ]  # a repeated event restarts its occurrence
            self._ended(
                [o for o in before if o not in occurrences], now, **self._owner(table, owner)
            )
            expires = None if rule.duration == "until_cleared" else now + rule.duration
            occurrence = _Occurrence(
                widget=package.id,
                rule=index,
                on=rule.on,
                instance=secrets.token_hex(6),
                started=now,
                expires=expires,
                clear_on=rule.clearing_event,
                key=key,
            )
            started_event = WidgetEventStarted(
                ts=now,
                widget=package.id,
                rule=package.spec.event_id(index),
                on=rule.on,
                expires=expires,
                instance=occurrence.instance,
                index=index,
                **self._owner(table, owner),
            )
            for listener in self.listeners:
                listener(started_event)
            occurrences.append(occurrence)
            table[owner] = occurrences
            started = True
        return started

    def drain_changed(self) -> set[str]:
        """Entities whose events started, ended or expired since the last call."""
        now = self._clock()
        for owner, occurrences in list(self._by_entity.items()):
            if self._expire(self._by_entity, owner, occurrences, now):
                self._changed.add(owner)
        for source, occurrences in list(self._by_source.items()):
            if self._expire(self._by_source, source, occurrences, now):
                self._changed.update(e.id for e in self._store.by_source(source))
        changed, self._changed = self._changed, set()
        return changed

    @staticmethod
    def _expire(
        table: dict[str, list[_Occurrence]],
        owner: str,
        occurrences: list[_Occurrence],
        now: datetime,
    ) -> bool:
        live = [o for o in occurrences if o.expires is None or o.expires > now]
        if len(live) == len(occurrences):
            return False
        if live:
            table[owner] = live
        else:
            del table[owner]
        return True

    # --- resolution -------------------------------------------------------------------------

    def person_attributes(self, entity: Entity) -> frozenset[str]:
        """The entity's attributes that name people, as its widget declares them."""
        if not self.registry.person_attributes & entity.attributes.keys():
            return frozenset()
        return self.registry.match(entity).spec.person_attributes() & entity.attributes.keys()

    def resolve(
        self,
        entity: Entity,
        *,
        overrides: Mapping[str, Variant] | None = None,
        events_of: str | None = None,
        events: Iterable["WidgetOccurrence"] | None = None,
    ) -> ResolvedWidget:
        """The entity's look; `overrides` are a view's per-widget tweaks, by widget id.

        `events_of` is the id whose events apply, when `entity` is a pseudonymized
        copy: its conditions are evaluated on the copy, its events come from the original.
        `events`: those under way, instead of those under way now (a replay's).
        """
        package = self.registry.match(entity)
        now = self._clock()
        occurrences: list[ActiveEvent]
        if events is not None:
            occurrences = [o for o in events if o.widget == package.id]
        else:
            occurrences = [
                o
                for o in [
                    *self._by_entity.get(events_of or entity.id, []),
                    *self._by_source.get(entity.source, []),
                ]
                if o.widget == package.id and (o.expires is None or o.expires > now)
            ]
        override = (overrides or {}).get(package.id)
        if events is not None:  # a replay's: kept apart from the live looks
            return resolve_package(package, entity, occurrences, override=override)
        # An update is a new entity, and a pseudonymized subject a copy of its own: by
        # identity, a look is shared only by those who resolve the very same thing.
        key = (
            id(entity),
            id(package),
            id(override),
            tuple((o.rule, o.instance, o.started) for o in occurrences),
        )
        kept = self._looks.get(key)
        if (
            kept is not None
            and kept.entity is entity
            and kept.package is package
            and kept.override is override
        ):
            return kept.look
        look = resolve_package(package, entity, occurrences, override=override)
        self.looks_resolved += 1
        self._looks[key] = _Look(entity, package, override, look)
        if len(self._looks) > LOOKS_KEPT:
            self._looks.popitem(last=False)
        return look

    def resolve_link(
        self,
        context: Mapping[str, Any],
        *,
        widget: str | None = None,
        overrides: Mapping[str, Variant] | None = None,
    ) -> ResolvedLinkWidget:
        """A link's look, from its context (`widgets.links.link_context`)."""
        package = self.registry.match_link(context, widget)
        return resolve_link_package(package, context, override=(overrides or {}).get(package.id))


class ActiveEvent(Protocol):
    """An event occurrence under way: which rule, which occurrence, since when."""

    @property
    def rule(self) -> int: ...
    @property
    def instance(self) -> str: ...
    @property
    def started(self) -> datetime: ...


class WidgetOccurrence(ActiveEvent, Protocol):
    """An occurrence and the widget whose rule it is."""

    @property
    def widget(self) -> str: ...


def _worst(states: Iterable[State]) -> Severity | None:
    found = [s.severity for s in states if s.severity is not None]
    return max(found, key=SEVERITIES.index) if found else None


LINE_DEFAULTS: Final[dict[str, Any]] = {
    "color": "#5d6773",
    "width": 1.0,
    "unit": "px",
    "dash": (),
    "casing": None,
    "opacity": 1.0,
    "arrows": "none",
    "flow": 0.0,
    "effect": "none",
}


def resolve_link_package(
    package: WidgetPackage, context: Mapping[str, Any], *, override: Variant | None = None
) -> ResolvedLinkWidget:
    """How `package` draws a link: its base line, the override, then the active states."""
    spec = package.spec
    states = sorted((s for s in spec.states if s.when.matches(context)), key=lambda s: s.priority)
    merged: dict[str, Any] = {}
    _merge(merged, package.layers["base"])
    if override is not None:
        _merge(merged, override.model_dump(exclude_none=True))
    for state in states:
        _merge(merged, package.layers[f"state:{state.id}"])
    return ResolvedLinkWidget(
        widget=package.id,
        states=tuple(s.id for s in reversed(states)),
        line=ResolvedLine.model_validate({**LINE_DEFAULTS, **merged.get("line", {})}),
        templates=dict(merged.get("templates", {})),
        severity=_worst(states),
    )


def _numbers(value: Any, count: int) -> tuple[float, ...] | None:
    """The first `count` numbers of a list, if it starts with as many finite ones."""
    if not isinstance(value, list | tuple) or len(value) < count:
        return None
    head = value[:count]
    if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in head):
        return None
    numbers = tuple(float(v) for v in head)
    return numbers if all(math.isfinite(v) for v in numbers) else None


def _size(source: Any, context: Mapping[str, Any]) -> tuple[float, float] | None:
    """A footprint from the entity (`size_from`): length and width, metres."""
    if not source:
        return None
    found = _numbers(_expression(str(source)).evaluate(context), 2)
    if found is None or not all(0 < v <= MAX_SIZE for v in found):
        return None
    return found[0], found[1]


def _route(
    source: Any, context: Mapping[str, Any]
) -> tuple[tuple[tuple[float, float], ...], tuple[str | None, ...]]:
    """Points of a route from the entity (`route_from`), and their floors when some say
    theirs (`[x, y, floor]`; none when none does); what is not a point is skipped."""
    if not source:
        return (), ()
    value = _expression(str(source)).evaluate(context)
    if not isinstance(value, list | tuple):
        return (), ()
    points: list[tuple[float, float]] = []
    floors: list[str | None] = []
    for item in value[:MAX_ROUTE]:
        point = _numbers(item, 2)
        if point is None:
            continue
        points.append((point[0], point[1]))
        floor = item[2] if len(item) > 2 else None
        floors.append(floor if isinstance(floor, str) and FLOOR.fullmatch(floor) else None)
    return tuple(points), tuple(floors) if any(floors) else ()


def resolve_package(
    package: WidgetPackage,
    entity: Entity,
    events: Iterable[ActiveEvent] = (),
    *,
    override: Variant | None = None,
) -> ResolvedWidget:
    """How `package` draws `entity`, with these event occurrences under way.

    The widget's base, then the override, the active states (increasing
    priority) and the events (oldest to newest), merged key by key.
    """
    spec = package.spec
    context = entity_context(entity)
    states = sorted((s for s in spec.states if s.when.matches(context)), key=lambda s: s.priority)
    occurrences = sorted(events, key=lambda o: o.started)

    merged: dict[str, Any] = {}
    _merge(merged, package.layers["base"])
    if override is not None:
        _merge(merged, override.model_dump(exclude_none=True))
    for state in states:
        _merge(merged, package.layers[f"state:{state.id}"])
    for occurrence in occurrences:
        _merge(merged, package.layers[f"event:{occurrence.rule}"])

    view2d: dict[str, Any] = merged.get("view2d", {})
    view3d: dict[str, Any] = merged.get("view3d", {})
    fallback = Fallback.model_validate(view3d["fallback"]) if "fallback" in view3d else None
    # A procedural model: the widget's own, or a variant with the entity's parameters.
    procedural, slots = (
        package.variants.resolve(fallback, entity) if fallback is not None else (None, None)
    )
    model = view3d.get("model") or procedural
    trail = view2d.get("trail", timedelta(0))
    route, route_floors = _route(view2d.get("route_from"), context)
    opener = next(
        (o for o in reversed(occurrences) if spec.events[o.rule].auto_open is not None), None
    )
    return ResolvedWidget(
        widget=package.id,
        states=tuple(s.id for s in reversed(states)),
        events=tuple(spec.event_id(o.rule) for o in reversed(occurrences)),
        parts={name: PartStyle(**style) for name, style in merged.get("parts", {}).items()},
        view2d=ResolvedView2D(
            icon=view2d["icon"],
            size=_size(view2d.get("size_from"), context) or view2d["size"],
            rotate=view2d.get("rotate", True),
            trail=trail.total_seconds() if isinstance(trail, timedelta) else float(trail),
            opacity=view2d.get("opacity", 1.0),
            badge=view2d.get("badge"),
            route=route,
            route_floors=route_floors,
        ),
        view3d=ResolvedView3D(
            model=model,
            rotation_offset=view3d.get("rotation_offset", 0.0),
            fallback=fallback,
            bindings={
                target: _expression(str(source)).evaluate(context)
                for target, source in (view3d.get("bindings") or {}).items()
            },
            slots=slots,
        ),
        templates=dict(merged.get("templates", {})),
        auto_open=(
            AutoOpen(template=spec.events[opener.rule].auto_open, event=opener.instance)  # type: ignore[arg-type]
            if opener is not None
            else None
        ),
        interaction=resolve_interaction(spec.interaction, entity.tags),
        severity=_worst(states),
    )


def resolve_interaction(
    interaction: Interaction | None, tags: tuple[str, ...]
) -> ResolvedInteraction | None:
    """The widget's capability with the entity's tags: `draggable` allows, `locked` forbids."""
    base = interaction or Interaction()
    draggable = (base.draggable or DRAGGABLE_TAG in tags) and LOCKED_TAG not in tags
    if not draggable:
        return None
    return ResolvedInteraction(
        draggable=True,
        rotatable=base.rotatable,
        snap=base.snap,
        within=base.within,
        floors=base.floors,
    )
