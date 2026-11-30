"""Cables of the workspace (ADR-0021): their intent in the database, their routes in memory.

People describe a cable (its ends, waypoints, route policy); the service keeps
it in the `links` table with a revision and an audit trail, computes its route
from where its ends are, and publishes `link.updated` or `link.removed`. When
an end moves, or the container it inherits its position from, the cable's
route is computed again (at most once per `debounce` seconds), and a
`link.updated` follows if it changed. Who may do what is decided by the caller
(the view's API): this service checks ids, ends and revisions.
"""

import asyncio
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final

import structlog
from pydantic import BaseModel, ConfigDict, ValidationError
from shapely.geometry import Polygon
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.bus import EventBus, Subscription
from floormesh.core.containment import PERSON_KINDS, ancestors, anchor
from floormesh.core.entity import Entity
from floormesh.core.events import EntityRemoved, EntityUpdated, LinkRemoved, LinkUpdated
from floormesh.core.geometry import Vec2
from floormesh.core.links import LinkEndpoint, LinkSpec, Waypoint
from floormesh.core.state import EntityStore
from floormesh.core.types import utc_now
from floormesh.links.routing import (
    Anchor,
    Hop,
    Obstacles,
    Route,
    RoutingGraph,
    Tray,
    along_walls,
    build_route,
    obstacles_of,
    stops_of,
    straight_route,
)
from floormesh.mapping.primitives import ExtrusionPrimitive
from floormesh.mapping.scene import FloorScene
from floormesh.storage import audit
from floormesh.storage.tables import Link
from floormesh.views.errors import ConflictError, InvalidError, NotFoundError, StaleRevisionError

log = structlog.get_logger(__name__)

MANUAL_SOURCE: Final = "manual"
"""Cables people described."""

MAX_LEGS: Final = 4096
"""Automatic legs remembered: when an end moves, only the legs next to it are routed again."""


class LinkSeedFile(BaseModel):
    """The cables of a site's `links.yaml` (demo data)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    links: tuple[LinkSpec, ...] = ()


@dataclass(frozen=True, slots=True)
class LinkRecord:
    spec: LinkSpec
    revision: int
    """Changes with every edit: send it back as `If-Match`."""

    route: Route
    source: str = MANUAL_SOURCE


class LinkService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        store: EntityStore,
        bus: EventBus,
        *,
        workspace_id: str = "default",
        clock: Callable[[], datetime] = utc_now,
        debounce: float = 0.5,
        heights: Callable[[Entity, Entity], float | None] | None = None,
    ) -> None:
        """`heights(device, container)`: how high above its container a device without a
        position of its own is, when its container's model has slots (ADR-0022)."""
        self._heights = heights
        self._sessions = sessions
        self._store = store
        self._bus = bus
        self.workspace_id = workspace_id
        self._clock = clock
        self._debounce = debounce
        self._records: dict[str, LinkRecord] = {}
        self._depends: dict[str, frozenset[str]] = {}
        """The entities each route depends on: its ends and the containers above them."""

        self._dirty: set[str] = set()
        self._events: Subscription | None = None
        self._floors: dict[str, tuple[list[Polygon], Polygon | None, list[Tray]]] = {}
        """What cables go around, by floor (from the published scenes)."""

        self._scenes: dict[str, FloorScene] = {}
        self._graphs: dict[tuple[str, float], RoutingGraph | None] = {}
        self._legs: dict[tuple[object, ...], tuple[Hop, ...] | None] = {}

    def set_floors(
        self, scenes: Mapping[str, FloorScene], obstacles: Mapping[str, Obstacles] | None = None
    ) -> list[str]:
        """Route on these floors (the published maps changed): every cable again; with the
        floors' `obstacles` when worked out already (in a thread: a large floor takes long)."""
        self._scenes = dict(scenes)
        self._floors = (
            dict(obstacles)
            if obstacles is not None
            else {floor: obstacles_of(scene) for floor, scene in scenes.items()}
        )
        self._graphs.clear()
        self._legs.clear()
        self._dirty.update(self._records)
        return self.flush()

    # --- startup ---------------------------------------------------------------------------

    async def load(self) -> int:
        """Read the cables; call it once the entities are there, then run `follow()`."""
        self._events = self._bus.subscribe(EntityUpdated, EntityRemoved, name="links")
        async with self._sessions() as session:
            rows = (
                await session.scalars(select(Link).where(Link.workspace_id == self.workspace_id))
            ).all()
        for row in rows:
            try:
                spec = LinkSpec.model_validate(row.spec)
            except ValidationError as error:
                log.warning("link not loaded", link=row.id, reason=str(error))
                continue
            self._records[spec.id] = LinkRecord(spec, row.revision, self._route(spec), row.source)
            self._depends[spec.id] = self._dependencies(spec)
        log.info("links loaded", links=len(self._records))
        return len(self._records)

    async def follow(self) -> None:
        """Compute routes again when the entities they depend on move."""
        events = self._events or self._bus.subscribe(EntityUpdated, EntityRemoved, name="links")
        with events:
            while True:
                await asyncio.sleep(self._debounce)
                for event in events.drain():
                    self.touch(event)
                self.flush()

    def touch(self, event: object) -> None:
        """Mark the cables an entity event may move (also callable directly)."""
        if isinstance(event, EntityUpdated):
            # Attributes too: a device's slot in its cabinet, a cabinet's units.
            if event.previous is not None and not {"position", "parent", "attributes"} & set(
                event.changed
            ):
                return
            entity_id = event.entity.id
        elif isinstance(event, EntityRemoved):
            entity_id = event.entity.id
        else:
            return
        self._dirty.update(i for i, depends in self._depends.items() if entity_id in depends)

    def flush(self) -> list[str]:
        """Compute the marked routes again; publish `link.updated` for those that changed."""
        dirty, self._dirty = self._dirty, set()
        changed = []
        for link_id in sorted(dirty):
            record = self._records.get(link_id)
            if record is None:
                continue
            self._depends[link_id] = self._dependencies(record.spec)
            route = self._route(record.spec)
            if route == record.route:
                continue
            self._records[link_id] = replace(record, route=route)
            self._publish(record.spec, record.spec, route)
            changed.append(link_id)
        return changed

    async def seed(self, actor: uuid.UUID | None, links: Iterable[LinkSpec]) -> list[str]:
        """Create the cables that do not exist yet (demo data); the ids created."""
        created = []
        for spec in links:
            if spec.id in self._records:
                continue
            try:
                await self.create(actor, spec)
            except (ConflictError, InvalidError) as error:
                log.warning("link not seeded", link=spec.id, reason=str(error))
                continue
            created.append(spec.id)
        return created

    # --- reading ---------------------------------------------------------------------------

    def records(self) -> list[LinkRecord]:
        return [self._records[i] for i in sorted(self._records)]

    def get(self, link_id: str) -> LinkRecord | None:
        return self._records.get(link_id)

    def affected(self, entity_ids: Iterable[str]) -> set[str]:
        """The cables whose route depends on any of these entities (ends, containers)."""
        ids = set(entity_ids)
        return {link_id for link_id, depends in self._depends.items() if depends & ids}

    def preview(self, spec: LinkSpec) -> Route:
        """The route a cable would have now (to try a change before saving it)."""
        return self._route(spec)

    def follow_walls(
        self, a: LinkEndpoint, b: LinkEndpoint, walls: Sequence[str], clearance: float
    ) -> tuple[Waypoint, ...]:
        """Waypoints along these walls (or racks, columns: any volume of the floor), in this
        order, from end `a` towards `b`: to follow them, as straight legs."""
        start, end = self.anchor(a), self.anchor(b)
        if start is None or end is None:
            raise InvalidError("both ends must be placed to follow walls between them")
        floor = start[1].floor
        scene = self._scenes.get(floor)
        solids = {
            p.id: Polygon(p.shape, p.holes)
            for p in (scene.primitives if scene is not None else ())
            if isinstance(p, ExtrusionPrimitive) and p.kind != "tray"
        }
        if unknown := [w for w in walls if w not in solids]:
            raise InvalidError(f"no wall {', '.join(map(repr, unknown))} on floor {floor!r}")
        anchor_a, anchor_b = start[1], end[1]
        points = along_walls(
            [solids[w] for w in walls],
            (anchor_a.x, anchor_a.y),
            (anchor_b.x, anchor_b.y),
            clearance,
        )
        return tuple(
            Waypoint(at=(x, y, anchor_a.z), floor=floor, leg="straight") for x, y in points
        )

    async def pin(
        self, actor: uuid.UUID | None, link_id: str, *, expected_revision: int | None = None
    ) -> LinkRecord:
        """Freeze a cable's route as it is ("as built"): its points become waypoints."""
        record = self._records.get(link_id)
        if record is None:
            raise NotFoundError(f"no link {link_id!r}")
        if not record.route.segments:
            raise InvalidError(f"link {link_id!r} has no route to freeze")
        stops: list[Waypoint] = []
        for segment in record.route.segments:
            for point in segment.points[1:] if stops else segment.points:
                waypoint = Waypoint(
                    at=point, floor=segment.floor, leg="straight", tray=segment.tray
                )
                if not stops or stops[-1].at != point or stops[-1].floor != segment.floor:
                    stops.append(waypoint)
        route = record.spec.route.model_copy(
            update={"mode": "straight", "pinned": True, "waypoints": tuple(stops[1:-1])}
        )
        spec = record.spec.model_copy(update={"route": route})
        return await self.update(actor, spec, expected_revision=expected_revision)

    def of_entity(self, entity_id: str) -> list[LinkRecord]:
        """The cables with an end at this entity."""
        return [r for r in self.records() if entity_id in (r.spec.a.entity, r.spec.b.entity)]

    def anchor(self, end: LinkEndpoint) -> tuple[Entity, Anchor] | None:
        """The entity whose position an end has (itself or a container), and the anchor."""
        entity = self._store.get(end.entity) if end.entity is not None else None
        placed = anchor(self._store, entity) if entity is not None else None
        if entity is None or placed is None or placed.position is None:
            return None
        p = placed.position
        # A device in a slot of its cabinet: the cable starts at its height.
        above = self._heights(entity, placed) if self._heights and placed is not entity else None
        return placed, Anchor(x=p.x, y=p.y, z=p.z + (above or 0.0), floor=p.floor)

    # --- changes ---------------------------------------------------------------------------

    async def create(
        self, actor: uuid.UUID | None, spec: LinkSpec, *, source: str = MANUAL_SOURCE
    ) -> LinkRecord:
        self._check_ends(spec)
        if spec.id in self._records:
            raise ConflictError(f"a link {spec.id!r} already exists")
        async with self._sessions.begin() as session:
            if await session.get(Link, (self.workspace_id, spec.id)) is not None:
                raise ConflictError(f"a link {spec.id!r} already exists")
            session.add(
                Link(
                    workspace_id=self.workspace_id,
                    id=spec.id,
                    spec=spec.model_dump(mode="json"),
                    a_entity=spec.a.entity or "",
                    b_entity=spec.b.entity or "",
                    source=source,
                    revision=1,
                    created_by=actor,
                    updated_by=actor,
                )
            )
            self._audit(session, actor, "link.create", spec, {"kind": spec.kind})
        record = LinkRecord(spec, 1, self._route(spec), source)
        self._records[spec.id] = record
        self._depends[spec.id] = self._dependencies(spec)
        self._publish(spec, None, record.route)
        return record

    async def update(
        self,
        actor: uuid.UUID | None,
        spec: LinkSpec,
        *,
        expected_revision: int | None = None,
    ) -> LinkRecord:
        """Replace a cable's description (its id stays)."""
        self._check_ends(spec)
        async with self._sessions.begin() as session:
            row = await self._row(session, spec.id)
            self._check_revision(row, expected_revision)
            previous = LinkSpec.model_validate(row.spec)
            row.spec = spec.model_dump(mode="json")
            row.a_entity = spec.a.entity or ""
            row.b_entity = spec.b.entity or ""
            row.revision += 1
            row.updated_by = actor
            revision = row.revision
            changed = sorted(
                k for k in LinkSpec.model_fields if getattr(previous, k) != getattr(spec, k)
            )
            self._audit(session, actor, "link.update", spec, {"fields": changed})
        record = LinkRecord(spec, revision, self._route(spec), self._source(spec.id))
        self._records[spec.id] = record
        self._depends[spec.id] = self._dependencies(spec)
        self._publish(spec, previous, record.route)
        return record

    async def delete(
        self, actor: uuid.UUID | None, link_id: str, *, expected_revision: int | None = None
    ) -> None:
        async with self._sessions.begin() as session:
            row = await self._row(session, link_id)
            self._check_revision(row, expected_revision)
            spec = LinkSpec.model_validate(row.spec)
            await session.delete(row)
            self._audit(session, actor, "link.delete", spec, {"kind": spec.kind})
        self._records.pop(link_id, None)
        self._depends.pop(link_id, None)
        self._bus.publish(LinkRemoved(ts=self._clock(), link=spec))

    # --- helpers ---------------------------------------------------------------------------

    def _check_ends(self, spec: LinkSpec) -> None:
        for name, end in (("a", spec.a), ("b", spec.b)):
            entity = self._store.get(end.entity) if end.entity is not None else None
            if entity is None:
                raise InvalidError(f"end {name}: no entity {end.entity!r}")
            if entity.kind in PERSON_KINDS:
                raise InvalidError(f"end {name}: cables do not end at people")

    def _route(self, spec: LinkSpec) -> Route:
        a = self.anchor(spec.a)
        b = self.anchor(spec.b)
        if a is None or b is None:
            return straight_route(a[1] if a else None, b[1] if b else None, spec.route.waypoints)
        elevations = {floor: scene.floor.elevation for floor, scene in self._scenes.items()}
        router = None if spec.route.pinned else self._router(spec)  # pinned: the waypoints
        return build_route(stops_of(a[1], b[1], spec.route), router, elevations)

    def _router(self, spec: LinkSpec) -> Callable[[str, Vec2, Vec2], tuple[Hop, ...] | None]:
        policy = spec.route

        def route(floor: str, a: Vec2, b: Vec2) -> tuple[Hop, ...] | None:
            key = (floor, a, b, policy.prefer, policy.orthogonal, policy.clearance)
            if key in self._legs:
                return self._legs[key]
            graph = self._graph(floor, policy.clearance)
            found = (
                graph.plan(a, b, prefer=policy.prefer, orthogonal=policy.orthogonal)
                if graph is not None
                else None
            )
            if len(self._legs) >= MAX_LEGS:
                self._legs.clear()
            self._legs[key] = tuple(found) if found is not None else None
            return self._legs[key]

        return route

    def _graph(self, floor: str, clearance: float) -> RoutingGraph | None:
        key = (floor, clearance)
        if key not in self._graphs:
            found = self._floors.get(floor)
            self._graphs[key] = (
                RoutingGraph(found[0], clearance, floor=found[1], trays=found[2])
                if found is not None
                else None
            )
        return self._graphs[key]

    def _dependencies(self, spec: LinkSpec) -> frozenset[str]:
        ids: set[str] = set()
        for end in (spec.a, spec.b):
            if end.entity is None:
                continue
            ids.add(end.entity)
            entity = self._store.get(end.entity)
            if entity is not None:
                ids.update(c.id for c in ancestors(self._store, entity))
        return frozenset(ids)

    def _source(self, link_id: str) -> str:
        record = self._records.get(link_id)
        return record.source if record is not None else MANUAL_SOURCE

    def _publish(self, spec: LinkSpec, previous: LinkSpec | None, route: Route) -> None:
        self._bus.publish(
            LinkUpdated(
                ts=self._clock(),
                link=spec,
                previous=previous,
                segments=route.segments,
                length=route.length,
            )
        )

    async def _row(self, session: AsyncSession, link_id: str) -> Link:
        row = await session.get(Link, (self.workspace_id, link_id), with_for_update=True)
        if row is None:
            raise NotFoundError(f"no link {link_id!r}")
        return row

    @staticmethod
    def _check_revision(row: Link, expected: int | None) -> None:
        if expected is not None and expected != row.revision:
            raise StaleRevisionError(
                f"link {row.id!r} changed since you loaded it (revision {row.revision})"
            )

    def _audit(
        self,
        session: AsyncSession,
        actor: uuid.UUID | None,
        action: str,
        spec: LinkSpec,
        details: dict[str, Any],
    ) -> None:
        audit.record(
            session,
            workspace_id=self.workspace_id,
            actor_id=actor,
            action=action,
            resource_type="link",
            resource_id=spec.id,
            details={"a": spec.a.entity, "b": spec.b.entity, **details},
        )
