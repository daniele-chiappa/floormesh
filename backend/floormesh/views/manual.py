"""Entities placed and moved by people (ADR-0017).

Everything goes one way: the database first, then the ingestor, so that a
manual entity takes the same path as any other (store, zones, bus, history,
live views, outbound connectors). Entities of the system source `manual` live
here entirely and are emitted again at startup. For connectors that accept
manual positions, only the position people gave is kept, and applied again
when the connector brings its entity back.

Who may do what is decided by the caller (the view's API): this service checks
ownership, revisions and ids.
"""

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Self

import structlog
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.core.bus import EventBus, Subscription
from floormesh.core.entity import Entity, EntityPatch, Position
from floormesh.core.events import EntityUpdated
from floormesh.core.ingest import Ingestor
from floormesh.core.state import EntityStore
from floormesh.core.types import EntityId, FloorId, Kind, Status, Tag, utc_now
from floormesh.storage import audit
from floormesh.storage.tables import ManualEntity
from floormesh.views.errors import ConflictError, InvalidError, NotFoundError, StaleRevisionError

log = structlog.get_logger(__name__)

MANUAL_SOURCE: Final = "manual"
"""The system source of entities people create."""


class SeedEntity(BaseModel):
    """A manual entity of a site's `entities.yaml` (demo data)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: EntityId
    kind: Kind
    x: float | None = None
    y: float | None = None
    z: float = 0.0
    """Height above the floor (an access point under the ceiling)."""

    floor: FloorId | None = None
    """The site's first floor when missing."""

    theta: float | None = None
    status: Status | None = None
    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    tags: tuple[Tag, ...] = ()
    parent: EntityId | None = None
    """The entity it is inside (a switch in its cabinet): then it needs no position."""

    @model_validator(mode="after")
    def _placed(self) -> Self:
        if (self.x is None) != (self.y is None):
            raise ValueError("give both x and y, or neither")
        if self.x is None and self.parent is None:
            raise ValueError("give a position (x, y), or a parent to be inside")
        return self


class SeedFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    entities: tuple[SeedEntity, ...] = ()


@dataclass(frozen=True, slots=True)
class ManualRecord:
    entity: Entity
    revision: int
    """Changes with every edit: send it back as `If-Match`."""


class ManualEntityService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        ingestor: Ingestor,
        store: EntityStore,
        bus: EventBus,
        *,
        accepts_manual_positions: Callable[[str], bool] = lambda _: False,
        workspace_id: str = "default",
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._sessions = sessions
        self._ingestor = ingestor
        self._store = store
        self._bus = bus
        self._accepts = accepts_manual_positions
        self.workspace_id = workspace_id
        self._clock = clock
        self._placed: dict[str, dict[str, Any]] = {}
        """Positions people gave to connector entities, by entity id."""

        self._events: Subscription | None = None

    # --- startup ---------------------------------------------------------------------------

    async def load(self) -> int:
        """Emit the manual entities again; remember positions given to connector assets.

        Call it before connectors start, then run `follow()`.
        """
        self._events = self._bus.subscribe(EntityUpdated, name="manual-positions")
        async with self._sessions() as session:
            rows = (
                await session.scalars(
                    select(ManualEntity).where(ManualEntity.workspace_id == self.workspace_id)
                )
            ).all()
        emitted = 0
        for row in rows:
            if row.source == MANUAL_SOURCE:
                result = self._ingestor.ingest(self._patch(row))
                emitted += result.outcome != "rejected"
                if result.outcome == "rejected":
                    log.warning("manual entity not restored", entity=row.id, reason=result.reason)
            elif row.position is not None:
                self._placed[row.id] = row.position
        log.info("manual entities restored", entities=emitted, placed=len(self._placed))
        return emitted

    async def follow(self) -> None:
        """Give connector assets back the position people gave them, when they (re)appear."""
        events = self._events or self._bus.subscribe(EntityUpdated, name="manual-positions")
        with events:
            async for event in events:
                if not isinstance(event, EntityUpdated):
                    continue
                placed = self._placed.get(event.entity.id)
                if placed is None or event.previous is not None or event.entity.position:
                    continue
                self._ingestor.ingest(
                    EntityPatch(
                        id=event.entity.id,
                        source=event.entity.source,
                        position=self._position(placed),
                    )
                )

    async def seed(
        self, actor: uuid.UUID | None, entities: Iterable[SeedEntity], default_floor: str
    ) -> list[str]:
        """Create the entities that do not exist yet (demo data); the ids created."""
        created = []
        now = self._clock()
        for entry in entities:
            if self._store.get(entry.id) is not None:
                continue
            position = (
                Position(
                    x=entry.x,
                    y=entry.y,
                    z=entry.z,
                    floor=entry.floor or default_floor,
                    theta=entry.theta,
                    ts_source=now,
                    ts_received=now,
                )
                if entry.x is not None and entry.y is not None
                else None
            )
            try:
                await self.create(
                    actor,
                    kind=entry.kind,
                    entity_id=entry.id,
                    position=position,
                    status=entry.status,
                    attributes=entry.attributes,
                    tags=entry.tags,
                    parent=entry.parent,
                )
            except ConflictError:
                continue
            created.append(entry.id)
        return created

    # --- changes ---------------------------------------------------------------------------

    def get(self, entity_id: str) -> Entity | None:
        return self._store.get(entity_id)

    def can_be_placed(self, entity: Entity) -> bool:
        """Whether people may give this entity a position (not whether this person may)."""
        return entity.source == MANUAL_SOURCE or self._accepts(entity.source)

    async def revision(self, entity_id: str) -> int:
        async with self._sessions() as session:
            row = await session.get(ManualEntity, (self.workspace_id, entity_id))
            return row.revision if row is not None else 0

    async def create(
        self,
        actor: uuid.UUID | None,
        *,
        kind: str,
        position: Position | None,
        entity_id: str | None = None,
        status: str | None = None,
        attributes: dict[str, JsonValue] | None = None,
        tags: Iterable[str] = (),
        parent: str | None = None,
    ) -> ManualRecord:
        """A new entity, at `position` or inside `parent` (ADR-0021)."""
        entity_id = entity_id or self._new_id(kind)
        if self._store.get(entity_id) is not None:
            raise ConflictError(f"an entity {entity_id!r} already exists")
        async with self._sessions.begin() as session:
            if await session.get(ManualEntity, (self.workspace_id, entity_id)) is not None:
                raise ConflictError(f"an entity {entity_id!r} already exists")
            row = ManualEntity(
                workspace_id=self.workspace_id,
                id=entity_id,
                source=MANUAL_SOURCE,
                kind=kind,
                position=self._stored(position) if position is not None else None,
                status=status,
                attributes=dict(attributes or {}),
                tags=list(dict.fromkeys(tags)),
                parent=parent,
                revision=1,
                created_by=actor,
                updated_by=actor,
            )
            session.add(row)
            self._audit(session, actor, "entity.create", entity_id, {"kind": kind})
            await session.flush()
            result = self._ingestor.ingest(self._patch(row))
            if result.outcome == "rejected":
                raise InvalidError(f"the entity cannot be created: {result.reason}")
        return ManualRecord(self._store.get(entity_id) or result.entity, 1)  # type: ignore[arg-type]

    async def move(
        self,
        actor: uuid.UUID | None,
        entity_id: str,
        position: Position,
        *,
        expected_revision: int | None = None,
        attributes: dict[str, JsonValue] | None = None,
    ) -> ManualRecord:
        """Put an entity somewhere (and set `attributes`, e.g. who moved it)."""
        entity = self._store.get(entity_id)
        if entity is None:
            raise NotFoundError(f"no entity {entity_id!r}")
        if not self.can_be_placed(entity):
            raise ConflictError(
                f"{entity_id!r} is located by its connector: it cannot be moved by hand"
            )
        async with self._sessions.begin() as session:
            row = await session.get(
                ManualEntity, (self.workspace_id, entity_id), with_for_update=True
            )
            if row is None:
                if entity.source == MANUAL_SOURCE:
                    raise NotFoundError(f"no manual entity {entity_id!r}")
                row = ManualEntity(
                    workspace_id=self.workspace_id,
                    id=entity_id,
                    source=entity.source,
                    kind=entity.kind,
                    revision=0,
                    created_by=actor,
                )
                session.add(row)
            self._check_revision(row, expected_revision)
            row.position = self._stored(position)
            if attributes and entity.source == MANUAL_SOURCE:
                row.attributes = {**row.attributes, **attributes}
            row.revision += 1
            row.updated_by = actor
            self._audit(
                session,
                actor,
                "entity.move",
                entity_id,
                {
                    "floor": position.floor,
                    "x": position.x,
                    "y": position.y,
                    "theta": position.theta,
                },
            )
            await session.flush()
            # Only the fields set are applied: leave attributes alone unless there are some.
            patch = EntityPatch.model_validate(
                {
                    "id": entity_id,
                    "source": entity.source,
                    "position": position,
                    **({"attributes": attributes} if attributes else {}),
                }
            )
            result = self._ingestor.ingest(patch)
            if result.outcome == "rejected":
                raise ConflictError(f"the move was refused: {result.reason}")
            if entity.source != MANUAL_SOURCE:
                self._placed[entity_id] = row.position
            revision = row.revision
        return ManualRecord(self._store.get(entity_id) or entity, revision)

    async def update(
        self,
        actor: uuid.UUID | None,
        entity_id: str,
        *,
        expected_revision: int | None = None,
        status: str | None = None,
        clear_status: bool = False,
        attributes: dict[str, JsonValue] | None = None,
        tags: Iterable[str] | None = None,
        parent: str | None = None,
        clear_parent: bool = False,
    ) -> ManualRecord:
        """Change a manual entity's status, attributes (merged), tags or container."""
        async with self._sessions.begin() as session:
            row = await self._manual_row(session, entity_id)
            self._check_revision(row, expected_revision)
            changes: dict[str, Any] = {}
            if status is not None or clear_status:
                row.status = status
                changes["status"] = status
            if attributes is not None:
                merged = {**row.attributes, **attributes}
                row.attributes = {k: v for k, v in merged.items() if v is not None}
                changes["attributes"] = attributes
            if tags is not None:
                row.tags = list(dict.fromkeys(tags))
                changes["tags"] = tuple(row.tags)
            if parent is not None or clear_parent:
                row.parent = parent
                changes["parent"] = parent
            row.revision += 1
            row.updated_by = actor
            self._audit(session, actor, "entity.update", entity_id, {"fields": sorted(changes)})
            await session.flush()
            result = self._ingestor.ingest(
                EntityPatch.model_validate({"id": entity_id, "source": MANUAL_SOURCE, **changes})
            )
            if result.outcome == "rejected":
                raise InvalidError(f"the change was refused: {result.reason}")
            revision = row.revision
        entity = self._store.get(entity_id)
        if entity is None:
            raise NotFoundError(f"no entity {entity_id!r}")
        return ManualRecord(entity, revision)

    async def delete(
        self, actor: uuid.UUID | None, entity_id: str, *, expected_revision: int | None = None
    ) -> None:
        async with self._sessions.begin() as session:
            row = await self._manual_row(session, entity_id)
            self._check_revision(row, expected_revision)
            await session.delete(row)
            self._audit(session, actor, "entity.delete", entity_id, {"kind": row.kind})
            await session.flush()
            self._ingestor.remove(entity_id, source=MANUAL_SOURCE)

    # --- helpers ---------------------------------------------------------------------------

    async def _manual_row(self, session: AsyncSession, entity_id: str) -> ManualEntity:
        row = await session.get(ManualEntity, (self.workspace_id, entity_id), with_for_update=True)
        if row is None or row.source != MANUAL_SOURCE:
            raise NotFoundError(f"no manual entity {entity_id!r}")
        return row

    @staticmethod
    def _check_revision(row: ManualEntity, expected: int | None) -> None:
        if expected is not None and expected != row.revision:
            raise StaleRevisionError(
                f"{row.id!r} changed since you loaded it (revision {row.revision})"
            )

    def _new_id(self, kind: str) -> str:
        for n in range(1, 100_000):
            candidate = f"{kind}-{n}"
            if self._store.get(candidate) is None:
                return candidate
        raise ConflictError(f"no free id for a new {kind}")

    def _stored(self, position: Position) -> dict[str, Any]:
        return position.model_dump(mode="json", exclude={"ts_source", "ts_received"})

    def _position(self, stored: dict[str, Any]) -> Position:
        now = self._clock()
        return Position.model_validate({**stored, "ts_source": now, "ts_received": now})

    def _patch(self, row: ManualEntity) -> EntityPatch:
        return EntityPatch(
            id=row.id,
            source=MANUAL_SOURCE,
            kind=row.kind,
            position=self._position(row.position) if row.position is not None else None,
            status=row.status,
            attributes=row.attributes,
            tags=tuple(row.tags),
            parent=row.parent,
        )

    def _audit(
        self,
        session: AsyncSession,
        actor: uuid.UUID | None,
        action: str,
        entity_id: str,
        details: dict[str, Any],
    ) -> None:
        audit.record(
            session,
            workspace_id=self.workspace_id,
            actor_id=actor,
            action=action,
            resource_type="entity",
            resource_id=entity_id,
            details=details,
        )
