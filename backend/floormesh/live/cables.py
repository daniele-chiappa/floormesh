"""Cables through a view (ADR-0021): read by who reads the view, edited with `links:edit`.

The view decides what the caller may reach, as for moves (ADR-0017): a cable
is found only when the view shows both its ends (a switch inside a cabinet is
shown where its cabinet is) and draws its kind. An end the view does not show
is not found. Editing needs the team permission `links:edit` on the view,
never implied by write access or by being an administrator, and share links
never edit. Changes carry the cable's revision as `If-Match`.
"""

from collections.abc import Mapping
from typing import Annotated, Final, Literal

from pydantic import Field, JsonValue, NonNegativeFloat, StringConstraints

from floormesh.auth.access import LINKS_EDIT, Principal, Resource, has_permission
from floormesh.core.containment import anchor
from floormesh.core.links import (
    LinkEndpoint,
    LinkSegment,
    LinkSpec,
    LinkStatus,
    RoutePolicy,
    Waypoint,
)
from floormesh.core.model import ContractModel
from floormesh.core.state import EntityStore
from floormesh.core.types import Identifier, Kind, Tag, WidgetId
from floormesh.core.zones import ZoneEngine
from floormesh.links.routing import Route
from floormesh.links.service import LinkRecord, LinkService
from floormesh.live.access import Grant, ViewAccess
from floormesh.live.links import CableLinks
from floormesh.live.moves import RateLimit
from floormesh.live.protocol import LiveEntity, LiveLink
from floormesh.views.errors import ForbiddenError, InvalidError, NotFoundError
from floormesh.widgets.engine import WidgetEngine
from floormesh.widgets.links import link_context


class LinkRoute(ContractModel):
    segments: tuple[LinkSegment, ...]
    length: NonNegativeFloat
    problem: Literal["dangling"] | None
    """`dangling`: an end is gone."""


class CableInfo(ContractModel):
    spec: LinkSpec
    revision: int
    """Send it back as `If-Match` (also in the `ETag` header)."""

    route: LinkRoute
    link: LiveLink | None
    """As the view draws it; `null` while its route has nothing on the view's floors."""


class CableList(ContractModel):
    can_edit: bool
    """Whether you may create, route and remove cables here (`links:edit`)."""

    links: tuple[CableInfo, ...]


class LinkChange(ContractModel):
    """Only the fields sent change."""

    a: LinkEndpoint | None = None
    b: LinkEndpoint | None = None
    kind: Kind | None = None
    status: LinkStatus | None = None
    route: RoutePolicy | None = None
    widget: WidgetId | None = None
    name: Annotated[str, StringConstraints(max_length=200)] | None = None
    attributes: dict[str, JsonValue] | None = None
    tags: tuple[Tag, ...] | None = None


class RoutePreview(ContractModel):
    """A route to try before saving it."""

    a: LinkEndpoint
    b: LinkEndpoint
    route: RoutePolicy = Field(default_factory=RoutePolicy)


class FollowWalls(ContractModel):
    """ "Follow these walls": between two ends, along walls (racks, columns) in this order."""

    a: LinkEndpoint
    b: LinkEndpoint
    walls: tuple[Identifier, ...] = Field(min_length=1, max_length=50)
    """Ids of volumes of the published floor (walls, racks, columns), in order."""

    clearance: NonNegativeFloat = 0.1


class WaypointList(ContractModel):
    waypoints: tuple[Waypoint, ...]
    """Straight legs along the walls' faces: put them in the cable's route."""


SLACK: Final = 0.10
"""Added to every route in the bill of materials: service loops and terminations."""

COPPER_LIMIT: Final = 90.0
"""Metres of a copper permanent link at most (ISO/IEC 11801, TIA-568)."""


def is_copper(kind: str) -> bool:
    return kind in ("ethernet", "copper") or kind.startswith("cat")


class CableRow(ContractModel):
    """A cable in the report, with its lengths."""

    id: Identifier
    name: str | None
    kind: Kind
    status: LinkStatus
    a: Identifier
    a_port: str | None
    b: Identifier
    b_port: str | None
    length: NonNegativeFloat
    """Metres along the route."""

    with_slack: NonNegativeFloat
    """With the slack of the bill of materials (`SLACK`)."""

    too_long: bool
    """A copper cable longer than 90 m."""

    problem: Literal["dangling"] | None


class MaterialLine(ContractModel):
    kind: Kind
    cables: int
    length: NonNegativeFloat
    with_slack: NonNegativeFloat


class CableReport(ContractModel):
    """The cables a view shows, and how much of each kind they take (bill of materials)."""

    cables: tuple[CableRow, ...]
    materials: tuple[MaterialLine, ...]
    slack: float
    """The ratio added to every route in `with_slack`."""


def _route(route: Route) -> LinkRoute:
    return LinkRoute(segments=route.segments, length=route.length, problem=route.problem)


class CableService:
    def __init__(
        self,
        access: ViewAccess,
        links: LinkService,
        store: EntityStore,
        zones: ZoneEngine,
        widgets: WidgetEngine,
        *,
        rate: RateLimit | None = None,
    ) -> None:
        self._access = access
        self._links = links
        self._store = store
        self._zones = zones
        self._widgets = widgets
        self._rate = rate or RateLimit()

    async def can_edit(self, principal: Principal, view: str) -> bool:
        info = await self._access.services.views.get(principal, view)
        return has_permission(principal, LINKS_EDIT, Resource("view", info.id, info.visibility))

    # --- reading ---------------------------------------------------------------------------

    async def list(self, principal: Principal, view: str) -> CableList:
        grant = await self._access.for_user(principal, view)
        sent = self._sent(grant)
        cables = CableLinks(grant.view)
        links = tuple(
            self._info(cables, record, sent)
            for record in self._links.records()
            if self._visible(grant, record.spec, sent)
        )
        return CableList(can_edit=await self.can_edit(principal, view), links=links)

    async def get(self, principal: Principal, view: str, link_id: str) -> CableInfo:
        grant = await self._access.for_user(principal, view)
        sent = self._sent(grant)
        return self._info(CableLinks(grant.view), self._found(grant, link_id, sent), sent)

    async def report(self, principal: Principal, view: str) -> CableReport:
        """Lengths of the cables the view shows, and the totals by kind."""
        grant = await self._access.for_user(principal, view)
        sent = self._sent(grant)
        rows = []
        for record in self._links.records():
            spec = record.spec
            if not self._visible(grant, spec, sent):
                continue
            length = record.route.length
            rows.append(
                CableRow(
                    id=spec.id,
                    name=spec.name,
                    kind=spec.kind,
                    status=spec.status,
                    a=spec.a.entity or "",
                    a_port=spec.a.port,
                    b=spec.b.entity or "",
                    b_port=spec.b.port,
                    length=length,
                    with_slack=round(length * (1 + SLACK), 3),
                    too_long=is_copper(spec.kind) and length > COPPER_LIMIT,
                    problem=record.route.problem,
                )
            )
        kinds = sorted({row.kind for row in rows})
        materials = tuple(
            MaterialLine(
                kind=kind,
                cables=sum(1 for r in rows if r.kind == kind),
                length=round(sum(r.length for r in rows if r.kind == kind), 3),
                with_slack=round(sum(r.with_slack for r in rows if r.kind == kind), 3),
            )
            for kind in kinds
        )
        return CableReport(cables=tuple(rows), materials=materials, slack=SLACK)

    async def geojson(self, principal: Principal, view: str) -> dict[str, object]:
        """The routes of the cables the view shows, as GeoJSON (site metres)."""
        grant = await self._access.for_user(principal, view)
        sent = self._sent(grant)
        features = []
        for record in self._links.records():
            spec = record.spec
            if not self._visible(grant, spec, sent) or not record.route.segments:
                continue
            features.append(
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "MultiLineString",
                        "coordinates": [
                            [list(p) for p in segment.points] for segment in record.route.segments
                        ],
                    },
                    "properties": {
                        "id": spec.id,
                        "kind": spec.kind,
                        "status": spec.status,
                        "a": spec.a.entity,
                        "b": spec.b.entity,
                        "length": record.route.length,
                        "floors": sorted({s.floor for s in record.route.segments}),
                    },
                }
            )
        return {"type": "FeatureCollection", "features": features}

    async def preview(self, principal: Principal, view: str, body: RoutePreview) -> LinkRoute:
        grant = await self._grant(principal, view)
        sent = self._sent(grant)
        spec = LinkSpec(id="preview", a=body.a, b=body.b, route=body.route)
        self._check(grant, spec, sent)
        return _route(self._links.preview(spec))

    async def follow_walls(
        self, principal: Principal, view: str, body: FollowWalls
    ) -> WaypointList:
        grant = await self._grant(principal, view)
        sent = self._sent(grant)
        for name, end in (("a", body.a), ("b", body.b)):
            if not self._shows(sent, end.entity):
                raise NotFoundError(f"end {name}: no entity {end.entity!r} in this view")
        waypoints = self._links.follow_walls(body.a, body.b, body.walls, body.clearance)
        return WaypointList(waypoints=waypoints)

    # --- changes ---------------------------------------------------------------------------

    async def pin(
        self, principal: Principal, view: str, link_id: str, *, if_match: int | None = None
    ) -> CableInfo:
        """Freeze the cable's route as it runs now (as built)."""
        grant = await self._grant(principal, view)
        self._found(grant, link_id, self._sent(grant))
        record = await self._links.pin(principal.user_id, link_id, expected_revision=if_match)
        return self._info(CableLinks(grant.view), record, self._sent(grant))

    async def create(self, principal: Principal, view: str, spec: LinkSpec) -> CableInfo:
        grant = await self._grant(principal, view)
        sent = self._sent(grant)
        self._check(grant, spec, sent)
        record = await self._links.create(principal.user_id, spec)
        return self._info(CableLinks(grant.view), record, self._sent(grant))

    async def change(
        self,
        principal: Principal,
        view: str,
        link_id: str,
        change: LinkChange,
        *,
        if_match: int | None = None,
    ) -> CableInfo:
        grant = await self._grant(principal, view)
        sent = self._sent(grant)
        current = self._found(grant, link_id, sent)
        fields = {name: getattr(change, name) for name in change.model_fields_set}
        spec = LinkSpec.model_validate({**current.spec.model_dump(), **fields})
        self._check(grant, spec, sent)
        record = await self._links.update(principal.user_id, spec, expected_revision=if_match)
        return self._info(CableLinks(grant.view), record, self._sent(grant))

    async def delete(
        self, principal: Principal, view: str, link_id: str, *, if_match: int | None = None
    ) -> None:
        grant = await self._grant(principal, view)
        self._found(grant, link_id, self._sent(grant))
        await self._links.delete(principal.user_id, link_id, expected_revision=if_match)

    # --- checks ----------------------------------------------------------------------------

    async def _grant(self, principal: Principal, view: str) -> Grant:
        if not await self.can_edit(principal, view):
            raise ForbiddenError("changing cables in this view needs the permission links:edit")
        self._rate.check(str(principal.user_id))
        return await self._access.for_user(principal, view)

    def _sent(self, grant: Grant) -> dict[str, LiveEntity]:
        """What the view shows now, by entity id (contained entities where their container is)."""
        snapshot = grant.view.snapshot(
            self._store.snapshot(),
            self._zones.membership,
            self._widgets,
            placed=lambda entity: anchor(self._store, entity),
        )
        return snapshot.entities

    @staticmethod
    def _shows(sent: Mapping[str, LiveEntity], entity_id: str | None) -> bool:
        shown = sent.get(entity_id) if entity_id is not None else None
        return shown is not None and shown.id == entity_id  # people are never cable ends

    def _visible(self, grant: Grant, spec: LinkSpec, sent: Mapping[str, LiveEntity]) -> bool:
        return (
            grant.view.spec.links.draws(spec.kind)
            and self._shows(sent, spec.a.entity)
            and self._shows(sent, spec.b.entity)
        )

    def _found(self, grant: Grant, link_id: str, sent: Mapping[str, LiveEntity]) -> LinkRecord:
        record = self._links.get(link_id)
        if record is None or not self._visible(grant, record.spec, sent):
            raise NotFoundError(f"no link {link_id!r} in this view")
        return record

    def _check(self, grant: Grant, spec: LinkSpec, sent: Mapping[str, LiveEntity]) -> None:
        """What the view and the link widget allow: visible ends of accepted kinds."""
        for name, end in (("a", spec.a), ("b", spec.b)):
            if not self._shows(sent, end.entity):
                raise NotFoundError(f"end {name}: no entity {end.entity!r} in this view")
        if not grant.view.spec.links.draws(spec.kind):
            raise InvalidError(f"this view does not draw links of kind {spec.kind!r}")
        for waypoint in spec.route.waypoints:
            if waypoint.floor is not None and waypoint.floor not in grant.view.floors:
                raise InvalidError(f"floor {waypoint.floor!r} is not one of this view's floors")
        kinds = {sent[e].kind for e in (spec.a.entity, spec.b.entity) if e is not None}
        context = link_context(id=spec.id, kind=spec.kind, origin="link", a={}, b={})
        widget = self._widgets.registry.match_link(context, spec.widget).spec
        if widget.endpoints and (wrong := sorted(kinds - set(widget.endpoints))):
            raise InvalidError(
                f"{widget.id} links join {', '.join(widget.endpoints)}, not {', '.join(wrong)}"
            )

    def _info(
        self, cables: CableLinks, record: LinkRecord, sent: Mapping[str, LiveEntity]
    ) -> CableInfo:
        return CableInfo(
            spec=record.spec,
            revision=record.revision,
            route=_route(record.route),
            link=cables.present(record, sent, self._store, self._widgets),
        )
