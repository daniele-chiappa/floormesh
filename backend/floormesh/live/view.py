"""A view compiled for one subscriber: which entities pass, and how they are shown.

For each entity the server first builds the **subject**, the entity as the
view may know it: nothing without a position on one of the view's floors,
people hidden or pseudonymized according to the privacy. The view's filters
(`kinds`, `tags_any`, `where`, `zones`) are evaluated on the subject, never on
the original, so a filter cannot single out a person by a stripped attribute.
"""

import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final, NamedTuple

from floormesh.core.entity import ASSIGNED, Entity, Position
from floormesh.core.events import PERSON_FIELDS
from floormesh.core.expressions import entity_context
from floormesh.live.privacy import (
    anonymize,
    count_people,
    is_person,
    people_in_attributes,
    pseudonym,
)
from floormesh.live.protocol import LiveEntity, PersonCount, WsView
from floormesh.views.manual import MANUAL_SOURCE
from floormesh.views.models import PersonsPrivacy, ViewSpec
from floormesh.widgets.actions import offered
from floormesh.widgets.engine import WidgetEngine, WidgetOccurrence
from floormesh.widgets.models import Variant

MOVED_BY: Final = "moved_by"
"""Attribute naming who last moved an entity by hand (a person's name)."""


def _unnamed(person: str) -> str | None:
    return None


class Counted(NamedTuple):
    """A person the view counts instead of showing: where it is."""

    floor: str
    zones: frozenset[str]


@dataclass(frozen=True, slots=True)
class Snapshot:
    entities: dict[str, LiveEntity]
    """What the view shows, by original entity id."""

    persons: tuple[PersonCount, ...] | None
    """Head counts, when the view aggregates people."""


@dataclass(frozen=True, slots=True)
class LiveView:
    view_id: uuid.UUID
    spec: ViewSpec
    floors: frozenset[str]
    """The view's floors among those its maps publish."""

    persons: PersonsPrivacy
    """Effective privacy for this subscriber."""

    pseudonym_key: bytes = field(repr=False)
    can_move: bool = False
    """The subscriber holds `entities:move` on the view (ADR-0017)."""

    can_edit_links: bool = False
    """The subscriber holds `links:edit` on the view (ADR-0021)."""

    can_operate: bool = False
    """The subscriber holds `entities:operate` on the view: widgets offer it their actions."""

    can_acknowledge_alarms: bool = False
    """The subscriber holds `alarms:ack` on the view (ADR-0027)."""

    can_shelve_alarms: bool = False
    """The subscriber holds `alarms:shelve` on the view (ADR-0027)."""

    can_call_evacuation: bool = False
    """The subscriber holds `evacuation:call` on the view (ADR-0028)."""

    can_assign: bool = False
    """The subscriber holds `assignments:edit` on the view (ADR-0041)."""

    holds_persons_full: bool = False
    """The subscriber holds `persons:full` on the view, whatever its privacy says: what
    reading the history of assignments takes (ADR-0041)."""

    anonymous: bool = False
    """A share-link visitor: who moved an entity is never shown to them."""

    zone_filter: frozenset[str] = frozenset()
    """The `zones` filter with the places under them (ADR-0025); empty: the filter as is."""

    elevations: Mapping[str, float] = field(default_factory=dict)
    """The elevation of each of its floors, metres: which is above which."""

    people_names: Callable[[str], str | None] = field(default=_unnamed, repr=False, compare=False)
    """A person's name by their id in the registry (ADR-0041), for `full` views."""

    overrides: Mapping[str, Variant] = field(init=False)

    def __post_init__(self) -> None:
        overrides = {widget: o.base for widget, o in self.spec.widget_overrides.items()}
        object.__setattr__(self, "overrides", overrides)

    @property
    def aggregates_people(self) -> bool:
        return self.persons == "aggregated"

    @property
    def min_count(self) -> int:
        """Fewer people than this are never told apart."""
        return self.spec.privacy.min_count

    def info(self) -> WsView:
        return WsView(
            view=self.spec.id,
            title=self.spec.title,
            maps=self.spec.maps,
            floors=tuple(sorted(self.floors)),
            elevations=dict(self.elevations),
            persons=self.persons,
            can_move=self.can_move,
            can_edit_links=self.can_edit_links,
            can_operate=self.can_operate,
            can_acknowledge_alarms=self.can_acknowledge_alarms,
            can_shelve_alarms=self.can_shelve_alarms,
            can_assign=self.can_assign,
        )

    def subject(
        self,
        entity: Entity,
        inherited: Position | None = None,
        widgets: WidgetEngine | None = None,
    ) -> Entity | None:
        """The entity as the view may know it, or `None` when the view never shows it.

        `inherited` is the position of the container an entity without one is in
        (ADR-0021): it is shown there. With `widgets`, the attributes its widget says
        name people are shown as the view shows people.
        """
        if entity.position is None and inherited is not None and entity.parent is not None:
            entity = entity.model_copy(update={"position": inherited})
        if entity.position is None or entity.position.floor not in self.floors:
            return None
        if self.anonymous and entity.alarm is not None:
            entity = entity.model_copy(update={"alarm": None})  # share links get no alarms
        if ASSIGNED in entity.attributes and not is_person(entity):
            entity = entity.model_copy(update={"attributes": self._assigned(entity.attributes)})
        if not is_person(entity):
            names = widgets.person_attributes(entity) if widgets is not None else frozenset()
            names -= {ASSIGNED}  # shown above, as people are
            if names and self.persons != "full":
                attributes = people_in_attributes(
                    entity.attributes, names, self.persons, self.pseudonym_key, self.view_id
                )
                entity = entity.model_copy(update={"attributes": attributes})
            return entity
        if self.persons == "full":
            return entity
        if self.persons == "hidden":
            return None
        return anonymize(entity, self.pseudonym_key, self.view_id)

    def assigned(self, people: Iterable[str]) -> list[str] | None:
        """Who is assigned to something (their ids in the registry), as the view shows
        people (ADR-0041): their names in `full`, pseudonyms when `anonymized`, never the
        same as those of the people it tracks; nothing otherwise."""
        if self.persons == "full":
            return sorted(name for person in people if (name := self.people_names(person)))
        if self.persons == "anonymized":
            key, view = self.pseudonym_key, self.view_id
            return sorted(pseudonym(key, view, f"assigned:{person}") for person in people)
        return None

    def _assigned(self, attributes: dict[str, Any]) -> dict[str, Any]:
        value = attributes[ASSIGNED]
        rest = {k: v for k, v in attributes.items() if k != ASSIGNED}
        shown = self.assigned([str(v) for v in value] if isinstance(value, list) else [])
        return rest if shown is None else {**rest, ASSIGNED: shown}

    def admits(self, subject: Entity, zones: frozenset[str]) -> bool:
        """Whether the subject passes the view's filters, being in `zones`."""
        filters = self.spec.filters
        if filters.kinds and subject.kind not in filters.kinds:
            return False
        if filters.tags_any and not set(filters.tags_any) & set(subject.tags):
            return False
        if filters.zones and not (self.zone_filter or set(filters.zones)) & zones:
            return False
        return filters.where is None or filters.where.matches(entity_context(subject))

    def event_data(self, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        """An event's fields, those naming people shown as the view shows people."""
        names = PERSON_FIELDS.get(event_type, ())
        if not names:
            return data
        return people_in_attributes(data, names, self.persons, self.pseudonym_key, self.view_id)

    def present(
        self,
        subject: Entity,
        original_id: str,
        widgets: WidgetEngine,
        events: Iterable[WidgetOccurrence] | None = None,
    ) -> LiveEntity:
        """The message payload: no connector id, the look resolved on the subject (with
        `events` under way instead of today's, in a replay)."""
        if subject.position is None:
            raise ValueError("only subjects (entities with a position) can be presented")
        attributes = subject.attributes
        if self.anonymous and MOVED_BY in attributes:
            attributes = {k: v for k, v in attributes.items() if k != MOVED_BY}
        widget = widgets.resolve(
            subject, overrides=self.overrides, events_of=original_id, events=events
        )
        if widget.view2d.trail and is_person(subject) and self.persons != "full":
            # Where someone went is theirs: no trail unless people are shown as they are.
            widget = widget.model_copy(
                update={"view2d": widget.view2d.model_copy(update={"trail": 0.0})}
            )
        if self.can_operate and not is_person(subject):
            actions = offered(widgets.registry.match(subject).spec, subject)
            if actions:
                widget = widget.model_copy(update={"actions": actions})
        return LiveEntity(
            id=subject.id,
            kind=subject.kind,
            position=subject.position,
            status=subject.status,
            attributes=attributes,
            tags=subject.tags,
            widget=widget,
            manual=subject.source == MANUAL_SOURCE,
            parent=subject.parent,
            metrics=subject.metrics,
            alarm=subject.alarm,
            presence=subject.presence,
            values=subject.values,
        )

    def shows(
        self,
        entity: Entity,
        zones: frozenset[str],
        widgets: WidgetEngine,
        inherited: Position | None = None,
    ) -> Entity | None:
        """The subject, when the view shows the entity itself: not left out, not counted."""
        subject = self.subject(entity, inherited, widgets)
        if subject is None or subject.position is None or not self.admits(subject, zones):
            return None
        return None if self.aggregates_people and is_person(subject) else subject

    def evaluate(
        self,
        entity: Entity,
        zones: frozenset[str],
        widgets: WidgetEngine,
        inherited: Position | None = None,
    ) -> LiveEntity | Counted | None:
        """What the view makes of one entity (in `zones`): shown, counted, or nothing."""
        subject = self.subject(entity, inherited, widgets)
        if subject is None or subject.position is None or not self.admits(subject, zones):
            return None
        if self.aggregates_people and is_person(subject):
            return Counted(subject.position.floor, zones)
        return self.present(subject, entity.id, widgets)

    def snapshot(
        self,
        entities: Iterable[Entity],
        membership: Callable[[str], frozenset[str]],
        widgets: WidgetEngine,
        placed: Callable[[Entity], Entity | None] | None = None,
    ) -> Snapshot:
        """Everything the view shows now (the same pipeline as the WebSocket).

        `placed` finds the container an entity without a position is in.
        """
        shown: dict[str, LiveEntity] = {}
        counted: list[Counted] = []
        for entity in entities:
            container = placed(entity) if placed is not None and entity.position is None else None
            where = container or entity
            outcome = self.evaluate(
                entity,
                membership(where.id),
                widgets,
                container.position if container is not None else None,
            )
            if isinstance(outcome, Counted):
                counted.append(outcome)
            elif outcome is not None:
                shown[entity.id] = outcome
        return Snapshot(
            entities=shown,
            persons=count_people(counted, self.min_count) if self.aggregates_people else None,
        )
