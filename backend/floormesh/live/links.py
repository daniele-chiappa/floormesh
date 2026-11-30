"""Links one live session shows (ADR-0021): cables, and relations derived from the entities.

A cable is sent while the session presents both its ends (a switch inside a
cabinet is presented where its cabinet is) and the view draws its kind; its
route is the service's, on the view's floors.

An entity widget's `relations` name other entities in the entity's attributes
(an AGV's access point). The session draws a relation only while it presents
**both** entities, under the ids it presented them with, and only when the
view draws that relation (`ViewSpec.links`). People take part in relations
only when the view shows them in `full`: a pseudonym must never be tied to
anything its attributes could have named. Relations across floors are not
drawn (risers between floors come later).

The session keeps, for every entity it evaluated, the entities it names, so
that when one of those moves, appears or disappears, the links pointing at it
are evaluated again.
"""

import hashlib
import math
from collections.abc import Iterable, Mapping
from typing import Final, Protocol

from floormesh.core.entity import Entity
from floormesh.core.links import LinkSegment
from floormesh.core.state import EntityStore
from floormesh.links.service import LinkRecord
from floormesh.live.privacy import is_person
from floormesh.live.protocol import LiveEntity, LiveLink, LiveLinkEnd
from floormesh.live.view import LiveView
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.links import RelationTarget, end_context, link_context, relation_targets

MAX_ID: Final = 128


def relation_link_id(relation: str, a: str, b: str) -> str:
    """`<relation>:<a>:<b>`, or a digest of it when that would be too long for an id."""
    link_id = f"{relation}:{a}:{b}"
    if len(link_id) <= MAX_ID:
        return link_id
    return f"{relation}:{hashlib.sha256(link_id.encode()).hexdigest()[:32]}"


def _end(shown: LiveEntity) -> LiveLinkEnd:
    p = shown.position
    return LiveLinkEnd(id=shown.id, anchor=(p.x, p.y, p.z), floor=p.floor)


class RelationLinks:
    """The relations one session shows, and which entities each of them depends on."""

    def __init__(self, view: LiveView) -> None:
        self.view = view
        self._links: dict[str, dict[str, LiveLink]] = {}
        """Links shown, by the original id of the entity they come from."""

        self._named: dict[str, frozenset[str]] = {}
        """The entities each source names (drawn relations only), shown or not."""

        self._sources: dict[str, set[str]] = {}
        """The reverse: the sources naming each entity."""

    def clear(self) -> None:
        self._links.clear()
        self._named.clear()
        self._sources.clear()

    @property
    def shown(self) -> list[LiveLink]:
        return [link for links in self._links.values() for link in links.values()]

    def affected(self, changed: Iterable[str]) -> set[str]:
        """The sources to evaluate again when these entities changed: them, and those
        naming them."""
        sources: set[str] = set()
        for entity_id in changed:
            sources.add(entity_id)
            sources |= self._sources.get(entity_id, set())
        return sources

    def update(
        self,
        sources: Iterable[str],
        sent: Mapping[str, LiveEntity],
        store: EntityStore,
        widgets: WidgetEngine,
    ) -> tuple[list[LiveLink], list[str]]:
        """Evaluate the relations of `sources` again: (links new or changed, ids gone)."""
        upserts: list[LiveLink] = []
        removed: list[str] = []
        for source_id in sorted(sources):
            before = self._links.pop(source_id, {})
            after = self._evaluate(source_id, sent, store, widgets)
            if after:
                self._links[source_id] = after
            upserts += [link for link_id, link in after.items() if before.get(link_id) != link]
            removed += sorted(before.keys() - after.keys())
        return upserts, removed

    def _may_relate(self, entity: Entity) -> bool:
        return not is_person(entity) or self.view.persons == "full"

    def _evaluate(
        self,
        source_id: str,
        sent: Mapping[str, LiveEntity],
        store: EntityStore,
        widgets: WidgetEngine,
    ) -> dict[str, LiveLink]:
        entity = store.get(source_id)
        shown = sent.get(source_id)
        targets: list[RelationTarget] = []
        if entity is not None and shown is not None and self._may_relate(entity):
            package = widgets.registry.get(shown.widget.widget)
            if package is not None:
                targets = [
                    t
                    for t in relation_targets(package.spec, entity)
                    if self.view.spec.links.draws(t.relation.id)
                ]
        self._reindex(source_id, frozenset(t.target for t in targets))
        links: dict[str, LiveLink] = {}
        for target in targets:
            other = store.get(target.target)
            other_shown = sent.get(target.target)
            if other is None or other_shown is None or not self._may_relate(other):
                continue
            if entity is None or shown is None:
                continue
            if other_shown.position.floor != shown.position.floor:
                continue
            link = self._link(target, entity, shown, other, other_shown, widgets)
            links[link.id] = link
        return links

    def _reindex(self, source_id: str, named: frozenset[str]) -> None:
        for target in self._named.get(source_id, frozenset()) - named:
            sources = self._sources.get(target)
            if sources is not None:
                sources.discard(source_id)
                if not sources:
                    del self._sources[target]
        for target in named:
            self._sources.setdefault(target, set()).add(source_id)
        if named:
            self._named[source_id] = named
        else:
            self._named.pop(source_id, None)

    def _link(
        self,
        target: RelationTarget,
        entity: Entity,
        shown: LiveEntity,
        other: Entity,
        other_shown: LiveEntity,
        widgets: WidgetEngine,
    ) -> LiveLink:
        relation = target.relation
        a, b = _end(shown), _end(other_shown)
        length = round(math.dist(a.anchor, b.anchor), 3)
        link_id = relation_link_id(relation.id, shown.id, other_shown.id)
        context = link_context(
            id=link_id,
            kind=relation.id,
            origin="relation",
            a={**end_context(entity), "id": shown.id},
            b={**end_context(other), "id": other_shown.id},
            length=length,
            relation=target.details,
        )
        return LiveLink(
            id=link_id,
            origin="relation",
            kind=relation.id,
            a=a,
            b=b,
            segments=(LinkSegment(floor=a.floor, points=(a.anchor, b.anchor)),),
            length=length,
            widget=widgets.resolve_link(
                context, widget=relation.widget, overrides=self.view.overrides
            ),
        )


class LinkRecords(Protocol):
    """Where cables are found by id: the link service, or a replay's cables of then."""

    def get(self, link_id: str, /) -> LinkRecord | None: ...


class CableLinks:
    """The cables one session shows."""

    def __init__(self, view: LiveView) -> None:
        self.view = view
        self._links: dict[str, LiveLink] = {}

    def clear(self) -> None:
        self._links.clear()

    @property
    def shown(self) -> list[LiveLink]:
        return [self._links[i] for i in sorted(self._links)]

    def update(
        self,
        link_ids: Iterable[str],
        sent: Mapping[str, LiveEntity],
        cables: LinkRecords,
        store: EntityStore,
        widgets: WidgetEngine,
    ) -> tuple[list[LiveLink], list[str]]:
        """Evaluate these cables again: (links new or changed, ids gone)."""
        upserts: list[LiveLink] = []
        removed: list[str] = []
        for link_id in sorted(set(link_ids)):
            record = cables.get(link_id)
            link = self.present(record, sent, store, widgets) if record is not None else None
            before = self._links.get(link_id)
            if link is None:
                if before is not None:
                    del self._links[link_id]
                    removed.append(link_id)
                continue
            self._links[link_id] = link
            if link != before:
                upserts.append(link)
        return upserts, removed

    def present(
        self,
        record: LinkRecord,
        sent: Mapping[str, LiveEntity],
        store: EntityStore,
        widgets: WidgetEngine,
    ) -> LiveLink | None:
        """The cable as this session sees it, or `None` when it must not know of it."""
        spec = record.spec
        if not self.view.spec.links.draws(spec.kind):
            return None
        ends = []
        for end in (spec.a, spec.b):
            entity = store.get(end.entity) if end.entity is not None else None
            shown = sent.get(end.entity) if end.entity is not None else None
            if entity is None or shown is None or is_person(entity):
                return None
            ends.append((entity, shown, end.port))
        segments = tuple(s for s in record.route.segments if s.floor in self.view.floors)
        if not segments:
            return None
        (a_entity, a_shown, a_port), (b_entity, b_shown, b_port) = ends
        first, last = segments[0].points[0], segments[-1].points[-1]
        a = LiveLinkEnd(id=a_shown.id, port=a_port, anchor=first, floor=segments[0].floor)
        b = LiveLinkEnd(id=b_shown.id, port=b_port, anchor=last, floor=segments[-1].floor)
        context = link_context(
            id=spec.id,
            kind=spec.kind,
            origin="link",
            status=spec.status,
            length=record.route.length,
            a={**end_context(a_entity, a_port), "id": a_shown.id},
            b={**end_context(b_entity, b_port), "id": b_shown.id},
            attributes=spec.attributes,
            tags=spec.tags,
        )
        return LiveLink(
            id=spec.id,
            origin="link",
            kind=spec.kind,
            status=spec.status,
            a=a,
            b=b,
            segments=segments,
            length=record.route.length,
            widget=widgets.resolve_link(context, widget=spec.widget, overrides=self.view.overrides),
            name=spec.name,
            attributes=spec.attributes,
        )
