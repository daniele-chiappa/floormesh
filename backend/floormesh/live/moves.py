"""Placing and moving entities by hand, through a view (ADR-0017).

The view decides everything the mover may reach: an entity it does not show
(filtered out, on another floor, a person it hides or anonymizes) is not
found. Then the widget must allow it (`interaction`, the entity's tags), the
entity's source must accept positions from people, the target must respect
the widget's constraints (floors, zone types, grid), and the user must hold
`entities:move` on the view. Cards (ADR-0038) are the view's writers': they add
them, write their content and delete them; holders of `entities:move` only place
them. The WebSocket stays read only: everyone sees the move as an ordinary delta.
"""

import math
import time
from collections import deque
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Annotated, Final

from pydantic import Field, JsonValue

from floormesh.auth.access import ENTITIES_MOVE, Principal, Resource, has_permission
from floormesh.core.containment import anchor
from floormesh.core.entity import Entity, Position
from floormesh.core.model import ContractModel
from floormesh.core.state import EntityStore
from floormesh.core.types import EntityId, FloorId, Status, WidgetId, utc_now
from floormesh.core.zones import ZoneEngine
from floormesh.links.service import LinkService
from floormesh.live.access import Grant, ViewAccess
from floormesh.live.privacy import is_person
from floormesh.live.protocol import LiveEntity
from floormesh.views.errors import (
    ConflictError,
    ForbiddenError,
    InvalidError,
    NotFoundError,
    RateLimitedError,
)
from floormesh.views.manual import MANUAL_SOURCE, ManualEntityService, ManualRecord
from floormesh.widgets.cards import CARD_KIND, CONTENT, buttons_of, card_problems, entities_read
from floormesh.widgets.engine import LOCKED_TAG, WidgetEngine
from floormesh.widgets.models import ResolvedInteraction

FLOOR_MARGIN: Final = 1.0
"""Metres an entity may be put beyond the floor's drawn extent."""


class EntityMove(ContractModel):
    x: float
    y: float
    floor: FloorId | None = None
    """Another floor of the view; the entity's own by default."""

    theta: float | None = None
    """Heading in radians (widgets that are `rotatable`); the current one otherwise."""


class EntityRack(ContractModel):
    """Put a device in a unit of a container with slots: a switch in a cabinet (ADR-0022)."""

    container: EntityId
    """Its cabinet: the same one (another unit) or another one the view shows."""

    slot: Annotated[int, Field(ge=1)]
    """Its lowest unit; it takes `units` from there (its attribute, 1 by default)."""


class EntityCreate(ContractModel):
    widget: WidgetId
    """A widget whose `interaction` allows `create`; it gives the entity's kind."""

    x: float
    y: float
    floor: FloorId
    theta: float | None = None
    id: EntityId | None = None
    """Chosen by the server (`<kind>-<n>`) when missing."""

    status: Status | None = None
    attributes: dict[str, JsonValue] = Field(default_factory=dict)


class EntityChange(ContractModel):
    """Only the fields sent change (`status: null` clears the status)."""

    status: Status | None = None
    attributes: dict[str, JsonValue] | None = None
    """Merged; `null` removes a key. Only attributes the widget declares."""

    locked: bool | None = None
    """Adds or removes the `locked` tag: nobody moves a locked entity."""


class PlacedEntity(ContractModel):
    entity: LiveEntity
    """As the view shows it."""

    revision: int
    """Send it back as `If-Match` (also in the `ETag` header)."""


class RateLimit:
    """At most `limit` operations per user in `window` seconds."""

    def __init__(
        self,
        limit: int = 30,
        window: float = 10.0,
        message: str = "too many changes in a short time: wait a moment",
    ) -> None:
        self.limit = limit
        self.window = window
        self.message = message
        self._times: dict[str, deque[float]] = {}

    def check(self, key: str, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        times = self._times.setdefault(key, deque())
        while times and now - times[0] > self.window:
            times.popleft()
        if len(times) >= self.limit:
            raise RateLimitedError(self.message)
        times.append(now)


class MoveService:
    def __init__(
        self,
        access: ViewAccess,
        manual: ManualEntityService,
        store: EntityStore,
        zones: ZoneEngine,
        widgets: WidgetEngine,
        *,
        rate: RateLimit | None = None,
        clock: Callable[[], datetime] = utc_now,
        links: LinkService | None = None,
    ) -> None:
        self._access = access
        self._manual = manual
        self._links = links
        self._store = store
        self._zones = zones
        self._widgets = widgets
        self._rate = rate or RateLimit()
        self._clock = clock

    async def can_move(self, principal: Principal, view: str) -> bool:
        """Whether the user holds `entities:move` on the view (for clients: show the tools)."""
        info = await self._access.services.views.get(principal, view)
        return has_permission(principal, ENTITIES_MOVE, Resource("view", info.id, info.visibility))

    async def move(
        self,
        principal: Principal,
        view: str,
        entity_id: str,
        body: EntityMove,
        *,
        if_match: int | None = None,
    ) -> PlacedEntity:
        grant = await self._grant(principal, view, writers=self._is_card(entity_id))
        entity, interaction = self._movable(grant, entity_id)
        current = entity.position  # the view shows it, so it has one
        floor = body.floor or (current.floor if current is not None else "")
        theta = body.theta if interaction.rotatable and body.theta is not None else None
        if theta is None and current is not None:
            theta = current.theta
        # On the same floor it keeps its height (an access point under the ceiling).
        z = current.z if current is not None and current.floor == floor else 0.0
        position = await self._placement(grant, interaction, floor, body.x, body.y, theta, z)
        record = await self._manual.move(
            principal.user_id,
            entity.id,
            position,
            expected_revision=if_match,
            attributes=self._mover(principal),
        )
        return self._placed(grant, record)

    async def create(self, principal: Principal, view: str, body: EntityCreate) -> PlacedEntity:
        package = self._widgets.registry.get(body.widget)
        spec = package.spec if package is not None else None
        card = spec is not None and spec.match.kind == CARD_KIND
        grant = await self._grant(principal, view, writers=card, movers=not card)
        if spec is None or spec.interaction is None or not spec.interaction.create:
            raise InvalidError(f"widget {body.widget!r} does not let people add entities")
        kind = spec.match.kind
        if kind is None:
            raise InvalidError(f"widget {body.widget!r} does not say which kind it draws")
        filters = grant.view.spec.filters
        if filters.kinds and kind not in filters.kinds:
            raise InvalidError(f"this view does not show entities of kind {kind!r}")
        problems = spec.attribute_problems(body.attributes)
        if kind == CARD_KIND:
            problems += card_problems(body.attributes)
        if problems:
            raise InvalidError("; ".join(problems))
        if kind == CARD_KIND:
            self._card_reaches(grant, body.attributes)
        resolved = ResolvedInteraction(
            draggable=True,
            rotatable=spec.interaction.rotatable,
            snap=spec.interaction.snap,
            within=spec.interaction.within,
            floors=spec.interaction.floors,
        )
        position = await self._placement(grant, resolved, body.floor, body.x, body.y, body.theta)
        record = await self._manual.create(
            principal.user_id,
            kind=kind,
            entity_id=body.id,
            position=position,
            status=body.status,
            attributes={**body.attributes, **self._mover(principal)},
        )
        return self._placed(grant, record)

    async def change(
        self,
        principal: Principal,
        view: str,
        entity_id: str,
        body: EntityChange,
        *,
        if_match: int | None = None,
    ) -> PlacedEntity:
        card = self._is_card(entity_id)
        content = card and bool(body.attributes and set(body.attributes) & set(CONTENT))
        grant = await self._grant(principal, view, writers=card, movers=not content)
        entity = self._shown(grant, entity_id)
        if entity.source != MANUAL_SOURCE:
            raise ConflictError(f"{entity_id!r} comes from a connector: it is changed there")
        spec = self._widgets.registry.match(entity).spec
        fields = body.model_fields_set
        if body.attributes:
            if unknown := sorted(set(body.attributes) - set(spec.attributes_schema)):
                raise InvalidError(
                    f"attribute(s) the widget does not declare: {', '.join(unknown)}"
                )
            present = {k: v for k, v in body.attributes.items() if v is not None}
            problems = spec.attribute_problems(present)
            merged = {**entity.attributes, **body.attributes}
            merged = {k: v for k, v in merged.items() if v is not None}
            if entity.kind == CARD_KIND:
                problems += card_problems(merged)
            if problems:
                raise InvalidError("; ".join(problems))
            if entity.kind == CARD_KIND and {"sources", "buttons"} & set(body.attributes):
                self._card_reaches(grant, merged)
        tags = None
        if body.locked is not None:
            others = [t for t in entity.tags if t != LOCKED_TAG]
            tags = [*others, LOCKED_TAG] if body.locked else others
        record = await self._manual.update(
            principal.user_id,
            entity.id,
            expected_revision=if_match,
            status=body.status,
            clear_status="status" in fields and body.status is None,
            attributes=body.attributes,
            tags=tags,
        )
        return self._placed(grant, record)

    async def rack(
        self,
        principal: Principal,
        view: str,
        entity_id: str,
        body: EntityRack,
        *,
        if_match: int | None = None,
    ) -> PlacedEntity:
        """Put a device in a unit of a cabinet the view shows: its `slot` and its container
        change together, its cables follow (their ends are the device and its port)."""
        grant = await self._grant(principal, view)
        entity = self._shown(grant, entity_id)
        if entity.source != MANUAL_SOURCE:
            raise ConflictError(f"{entity_id!r} comes from a connector: it is placed there")
        if LOCKED_TAG in entity.tags:
            raise ConflictError(f"{entity_id!r} is locked")
        if entity.position is not None:
            raise ConflictError(f"{entity_id!r} stands on its own: it is not in a cabinet")
        if "slot" not in self._widgets.registry.match(entity).spec.attributes_schema:
            raise InvalidError(f"{entity_id!r} has no slot: its widget does not declare one")
        if body.container == entity.id:
            raise InvalidError(f"{entity_id!r} cannot go inside itself")
        container = self._shown(grant, body.container)
        slots = self._widgets.resolve(container, overrides=grant.view.overrides).view3d.slots
        if slots is None:
            raise InvalidError(f"{body.container!r} has no units to put things in")
        units = _units(entity)
        last = body.slot + units - 1
        if last > slots.count:
            raise InvalidError(
                f"{_span(body.slot, last)} is beyond the {slots.count} units of {body.container!r}"
            )
        for other in self._store.snapshot():
            if other.parent != container.id or other.id == entity.id:
                continue
            slot = other.attributes.get("slot")
            if not isinstance(slot, int) or isinstance(slot, bool):
                continue
            end = slot + _units(other) - 1
            if slot <= last and body.slot <= end:
                raise ConflictError(f"{other.id!r} is in {_span(slot, end)} of {container.id!r}")
        record = await self._manual.update(
            principal.user_id,
            entity.id,
            expected_revision=if_match,
            attributes={"slot": body.slot, **self._mover(principal)},
            parent=container.id,
        )
        return self._placed(grant, record)

    async def delete(
        self, principal: Principal, view: str, entity_id: str, *, if_match: int | None = None
    ) -> None:
        card = self._is_card(entity_id)
        grant = await self._grant(principal, view, writers=card, movers=not card)
        entity = self._shown(grant, entity_id)
        if entity.source != MANUAL_SOURCE:
            raise ConflictError(f"{entity_id!r} comes from a connector: it cannot be deleted")
        if self._links is not None and (cables := self._links.of_entity(entity.id)):
            names = ", ".join(r.spec.id for r in cables[:5])
            raise ConflictError(f"{entity_id!r} has cables ({names}): remove them first")
        await self._manual.delete(principal.user_id, entity.id, expected_revision=if_match)

    async def revision(self, entity_id: str) -> int:
        return await self._manual.revision(entity_id)

    # --- checks ----------------------------------------------------------------------------

    async def writes(self, principal: Principal, view: str) -> bool:
        """Whether the user may change the view, and so write its cards (ADR-0038)."""
        info = await self._access.services.views.get(principal, view)
        return info.access in ("write", "admin")

    async def _grant(
        self, principal: Principal, view: str, *, writers: bool = False, movers: bool = True
    ) -> Grant:
        """The view's grant, for holders of `entities:move` (`movers`) or for the view's
        writers (`writers`: cards are theirs)."""
        allowed = (movers and await self.can_move(principal, view)) or (
            writers and await self.writes(principal, view)
        )
        if not allowed:
            if not movers:
                raise ForbiddenError("cards are written by those who may change the view")
            raise ForbiddenError("moving things in this view needs the permission entities:move")
        self._rate.check(str(principal.user_id))
        return await self._access.for_user(principal, view)

    def _is_card(self, entity_id: str) -> bool:
        entity = self._store.get(entity_id)
        return entity is not None and entity.kind == CARD_KIND

    def _card_reaches(self, grant: Grant, attributes: Mapping[str, JsonValue]) -> None:
        """A card reads, and its buttons act on, only entities its view shows its author;
        its buttons run actions their widgets have."""
        reached = [(f"sources.{name}", e) for name, e in entities_read(attributes).items()]
        buttons = buttons_of(attributes)
        reached += [(f"buttons.{i}", b.entity) for i, b in enumerate(buttons)]
        shown = {}
        for where, entity_id in reached:
            try:
                shown[entity_id] = self._shown(grant, entity_id)
            except NotFoundError:
                raise InvalidError(f"{where}: no entity {entity_id!r} in this view") from None
        for i, button in enumerate(buttons):
            actions = self._widgets.registry.match(shown[button.entity]).spec.actions
            if button.action not in {a.id for a in actions}:
                problem = f"buttons.{i}: {button.entity!r} has no action {button.action!r}"
                raise InvalidError(problem)

    def _evaluate(self, grant: Grant, entity: Entity) -> object:
        """What the view makes of an entity; one inside a container without a position of
        its own is where the container is (as live sessions show it)."""
        where = (anchor(self._store, entity) if entity.position is None else entity) or entity
        return grant.view.evaluate(
            entity,
            self._zones.membership(where.id),
            self._widgets,
            where.position if where is not entity else None,
        )

    def _shown(self, grant: Grant, entity_id: str) -> Entity:
        """The entity, if the view shows it as itself; otherwise as if it did not exist."""
        entity = self._store.get(entity_id)
        if entity is None or is_person(entity):
            raise NotFoundError(f"no entity {entity_id!r} in this view")
        shown = self._evaluate(grant, entity)
        if not isinstance(shown, LiveEntity) or shown.id != entity.id:
            raise NotFoundError(f"no entity {entity_id!r} in this view")
        return entity

    def _movable(self, grant: Grant, entity_id: str) -> tuple[Entity, ResolvedInteraction]:
        entity = self._shown(grant, entity_id)
        if entity.position is None:  # where its container is: that is what moves
            raise ConflictError(f"{entity_id!r} is inside {entity.parent!r}: move that instead")
        resolved = self._widgets.resolve(entity, overrides=grant.view.overrides).interaction
        if resolved is None:
            locked = LOCKED_TAG in entity.tags
            raise ConflictError(
                f"{entity_id!r} {'is locked' if locked else 'cannot be moved by hand'}"
            )
        if not self._manual.can_be_placed(entity):
            raise ConflictError(
                f"{entity_id!r} is located by its connector: it cannot be moved by hand"
            )
        return entity, resolved

    async def _placement(
        self,
        grant: Grant,
        interaction: ResolvedInteraction,
        floor: str,
        x: float,
        y: float,
        theta: float | None,
        z: float = 0.0,
    ) -> Position:
        if floor not in grant.view.floors:
            raise InvalidError(f"floor {floor!r} is not one of this view's floors")
        if interaction.floors and floor not in interaction.floors:
            raise InvalidError(f"it may only be put on floor(s) {', '.join(interaction.floors)}")
        if not (math.isfinite(x) and math.isfinite(y)):
            raise InvalidError("coordinates must be finite numbers")
        if interaction.snap > 0:
            step = interaction.snap
            x, y = round(round(x / step) * step, 6), round(round(y / step) * step, 6)
        bounds = await self._floor_bounds(floor)
        if bounds is not None:
            (x0, y0), (x1, y1) = bounds
            if not (x0 - FLOOR_MARGIN <= x <= x1 + FLOOR_MARGIN) or not (
                y0 - FLOOR_MARGIN <= y <= y1 + FLOOR_MARGIN
            ):
                raise InvalidError("that is outside the floor")
        now = self._clock()
        position = Position(x=x, y=y, z=z, floor=floor, theta=theta, ts_source=now, ts_received=now)
        if interaction.within:
            types = {z.type for z in self._zones.zones if z.id in self._zones.locate(position)}
            if not types & set(interaction.within):
                raise InvalidError(
                    f"it must be put in a zone of type {' or '.join(interaction.within)}"
                )
        return position

    async def _floor_bounds(
        self, floor: str
    ) -> tuple[tuple[float, float], tuple[float, float]] | None:
        maps = self._access.services.maps
        slug = (await maps.floor_maps()).get(floor)
        if slug is None:
            return None
        scene = await maps.scene(None, slug, floor)
        return scene.bounds.min, scene.bounds.max

    def _mover(self, principal: Principal) -> dict[str, JsonValue]:
        """Who moved it and when: shown to viewers who may see people (ADR-0017)."""
        return {"moved_by": principal.display_name, "moved_at": self._clock().isoformat()}

    def _placed(self, grant: Grant, record: ManualRecord) -> PlacedEntity:
        entity = self._store.get(record.entity.id) or record.entity
        shown = self._evaluate(grant, entity)
        if not isinstance(shown, LiveEntity):
            # It left what the view shows (another floor, a filter): present it anyway.
            where = anchor(self._store, entity) if entity.position is None else None
            subject = entity.model_copy(update={"position": where.position}) if where else entity
            shown = grant.view.present(subject, entity.id, self._widgets)
        return PlacedEntity(entity=shown, revision=record.revision)


def _units(entity: Entity) -> int:
    """How many units a device takes (its `units`, 1 by default)."""
    units = entity.attributes.get("units")
    if isinstance(units, int | float) and not isinstance(units, bool) and units >= 1:
        return round(units)
    return 1


def _span(first: int, last: int) -> str:
    return f"U{first}" if first == last else f"U{first}-U{last}"
