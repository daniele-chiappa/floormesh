"""`/graphql`: read-only GraphQL over configuration, maps, views, live entities and history.

Every resolver goes through the same services and checks as REST and the
WebSocket: maps and views the caller cannot read are `null`, live entities and
history pass through the view's filters and privacy (`floormesh.live`), and
share links open their view without signing in. There are no mutations and no
subscriptions (live updates are on `/ws`).
"""

import argparse
import functools
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Final, cast

import strawberry
from fastapi import Depends, Request
from graphql import GraphQLError
from strawberry.extensions import MaskErrors, MaxAliasesLimiter, MaxTokensLimiter, QueryDepthLimiter
from strawberry.fastapi import BaseContext, GraphQLRouter
from strawberry.scalars import JSON
from strawberry.types import ExecutionContext, Info

from floormesh.alarms.lifecycle import AlarmService
from floormesh.api import replay as replays
from floormesh.api.deps import credential, csrf_protect
from floormesh.api.places import places, snapshot
from floormesh.api.widgets import widget_info
from floormesh.auth.access import Principal
from floormesh.auth.service import current_user
from floormesh.connectors.health import ConnectorHealth as ConnectorHealthModel
from floormesh.core.entity import Position as PositionModel
from floormesh.live.access import Grant, ViewAccess
from floormesh.live.heatmap import HeatmapMetric
from floormesh.live.history import Replay as ReplayModel
from floormesh.live.history import ReplayError, replay
from floormesh.live.links import CableLinks, RelationLinks
from floormesh.live.protocol import LiveEntity as LiveEntityModel
from floormesh.runtime import Runtime
from floormesh.views.errors import DomainError, NotFoundError, PasswordRequiredError
from floormesh.views.models import MapInfo, MapVersionInfo, ViewInfo

MAX_DEPTH: Final = 8
MAX_ALIASES: Final = 15
MAX_TOKENS: Final = 2000


class PublicError(GraphQLError):
    """An error meant for the client; every other error is masked."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message, extensions={"code": code})


def _should_mask(error: GraphQLError) -> bool:
    original = error.original_error
    return original is not None and not isinstance(original, GraphQLError)


class Context(BaseContext):
    def __init__(self, runtime: Runtime, principal: Principal | None) -> None:
        super().__init__()
        self.runtime = runtime
        self.principal = principal
        self.grants: dict[tuple[str, ...], Grant] = {}
        """Grants already made in this request (a view's `live` and `history` share one)."""

    def user(self) -> Principal:
        if self.principal is None:
            raise PublicError("not signed in", "UNAUTHENTICATED")
        return self.principal

    def access(self) -> ViewAccess:
        if self.runtime.view_access is None:
            raise PublicError("views need a database", "UNAVAILABLE")
        return self.runtime.view_access


async def get_context(request: Request) -> Context:
    runtime: Runtime = request.app.state.runtime
    principal = None
    if runtime.auth is not None:
        principal = await runtime.auth.principal(credential(request))
    return Context(runtime, principal)


type Ctx = Info[Context, None]


# --- plain data ----------------------------------------------------------------------------


@strawberry.type
class User:
    id: strawberry.ID
    username: str
    display_name: str
    email: str | None
    is_admin: bool
    can_create_maps: bool
    can_create_views: bool
    teams: list[str]


@strawberry.type
class AuthConfig:
    login_field: str
    providers: list[str]


@strawberry.type
class ConnectorHealth:
    id: str
    type: str
    direction: str
    state: str
    last_error: str | None
    last_message_at: datetime | None
    messages_total: int
    rejected_total: int
    dropped_total: int
    messages_per_second: float

    @classmethod
    def of(cls, health: ConnectorHealthModel) -> "ConnectorHealth":
        return cls(**health.model_dump())


@strawberry.type
class Widget:
    id: str
    version: str
    name: str | None
    parts: list[str]
    spec: JSON
    meshes: JSON
    assets: JSON


@strawberry.type
class MapVersion:
    number: int
    status: str
    floors: list[str]
    created_at: datetime
    published_at: datetime | None

    @classmethod
    def of(cls, version: MapVersionInfo | None) -> "MapVersion | None":
        if version is None:
            return None
        return cls(
            number=version.number,
            status=version.status,
            floors=list(version.floors),
            created_at=version.created_at,
            published_at=version.published_at,
        )


@strawberry.type
class Position:
    x: float
    y: float
    z: float
    theta: float | None
    floor: str
    ts_source: datetime
    ts_received: datetime

    @classmethod
    def of(cls, position: PositionModel) -> "Position":
        return cls(
            x=position.x,
            y=position.y,
            z=position.z,
            theta=position.theta,
            floor=position.floor,
            ts_source=position.ts_source,
            ts_received=position.ts_received,
        )


@strawberry.type
class Entity:
    """An entity as the view shows it: filtered, privacy applied, look resolved."""

    id: str
    kind: str
    position: Position
    status: str | None
    attributes: JSON
    tags: list[str]
    widget: JSON
    metrics: JSON = strawberry.field(
        description="Derived by the server over time, as its widget says (ADR-0026)."
    )
    alarm: JSON | None = strawberry.field(
        description="Its open alarms: the most pressing priority, active, acknowledged, "
        "count (ADR-0027)."
    )
    presence: JSON | None = strawberry.field(
        description="Since when it is offline for its silence, and whether it should be "
        "heard from now (ADR-0037)."
    )
    values: JSON = strawberry.field(
        description="A card's values, worked out by the server from its sources (ADR-0038); "
        "empty for other entities."
    )

    @classmethod
    def of(cls, entity: LiveEntityModel) -> "Entity":
        return cls(
            id=entity.id,
            kind=entity.kind,
            position=Position.of(entity.position),
            status=entity.status,
            attributes=JSON(entity.attributes),
            tags=list(entity.tags),
            widget=JSON(entity.widget.model_dump(mode="json")),
            metrics=JSON(entity.metrics),
            alarm=JSON(entity.alarm.model_dump(mode="json")) if entity.alarm else None,
            presence=JSON(entity.presence.model_dump(mode="json")) if entity.presence else None,
            values=JSON(entity.values),
        )


@strawberry.type
class PersonCount:
    floor: str
    zone: str | None
    count: int


@strawberry.type
class LiveState:
    floors: list[str]
    persons: str
    """How people are shown: hidden, anonymized, aggregated or full."""

    entities: list[Entity]
    person_counts: list[PersonCount] | None
    links: JSON
    """Links between entities the view shows (`LiveLink` JSON, ADR-0021): cables, relations."""


@strawberry.type
class TrailPoint:
    ts: datetime
    x: float
    y: float
    z: float
    theta: float | None
    floor: str


@strawberry.type
class Trail:
    entity_id: str
    kind: str
    points: list[TrailPoint]


@strawberry.type
class Replay:
    since: datetime
    until: datetime
    trails: list[Trail]
    truncated: bool

    @classmethod
    def of(cls, result: ReplayModel) -> "Replay":
        return cls(
            since=result.since,
            until=result.until,
            truncated=result.truncated,
            trails=[
                Trail(
                    entity_id=t.entity_id,
                    kind=t.kind,
                    points=[TrailPoint(**p.model_dump()) for p in t.points],
                )
                for t in result.trails
            ],
        )


# --- live data through a grant ---------------------------------------------------------------


def _live(info: Ctx, grant: Grant) -> LiveState:
    runtime = info.context.runtime
    view = grant.view
    store = runtime.store
    now = snapshot(runtime, grant)
    sent = now.entities
    relations = RelationLinks(view)
    relations.update(sent, sent, store, runtime.widget_engine)
    links = [link.model_dump(mode="json") for link in relations.shown]
    if runtime.links is not None:
        cables = CableLinks(view)
        ids = [record.spec.id for record in runtime.links.records()]
        cables.update(ids, sent, runtime.links, store, runtime.widget_engine)
        links = [*(link.model_dump(mode="json") for link in cables.shown), *links]
    return LiveState(
        floors=sorted(view.floors),
        persons=view.persons,
        entities=[Entity.of(e) for e in now.entities.values()],
        person_counts=(
            [PersonCount(floor=c.floor, zone=c.zone, count=c.count) for c in now.persons]
            if now.persons is not None
            else None
        ),
        links=JSON(links),
    )


async def _history(
    info: Ctx,
    grant: Grant,
    key: str,
    since: datetime,
    until: datetime | None,
    entity_ids: list[str] | None,
) -> Replay:
    runtime = info.context.runtime
    end = until or runtime.clock()
    try:
        # As every look at the past: share links only where the view says so, at the
        # replay's pace, and in the audit log when it shows people as they are.
        replays.allowed(grant)
        runtime.replay_rate.check(key)
    except DomainError as error:
        raise PublicError(str(error), _code(error)) from None
    try:
        result = await replay(
            grant.view,
            entities=runtime.store.snapshot(),
            membership=runtime.zones.membership,
            locate=runtime.zones.locate,
            widgets=runtime.widget_engine,
            history=runtime.history_sink,
            since=since,
            until=end,
            entity_ids=entity_ids,
        )
    except ReplayError as error:
        raise PublicError(str(error), "BAD_USER_INPUT") from None
    await replays.audited(runtime, grant, "history", since, end)
    return Replay.of(result)


async def _replay_frame(info: Ctx, grant: Grant, key: str, at: datetime) -> JSON:
    try:
        chunk = await replays.chunk(info.context.runtime, grant, key, at, None)
    except DomainError as error:
        raise PublicError(str(error), _code(error)) from None
    return JSON(chunk.start.model_dump(mode="json"))


async def _events(
    info: Ctx,
    grant: Grant,
    key: str,
    since: datetime,
    until: datetime | None,
    types: list[str] | None,
) -> JSON:
    try:
        found = await replays.events(info.context.runtime, grant, key, since, until, types)
    except DomainError as error:
        raise PublicError(str(error), _code(error)) from None
    return JSON(found.model_dump(mode="json"))


async def _heatmap(
    info: Ctx,
    grant: Grant,
    key: str,
    floor: str,
    metric: str,
    since: datetime,
    until: datetime | None,
    cell: float,
) -> JSON:
    maps = info.context.runtime.maps
    if maps is None:
        raise PublicError("heatmaps need a database", "NOT_FOUND")
    try:
        # An unknown metric is refused by the heatmaps themselves.
        found = await replays.heatmap(
            info.context.runtime,
            grant,
            key,
            maps,
            floor,
            cast("HeatmapMetric", metric),
            since,
            until,
            cell=cell,
        )
    except DomainError as error:
        raise PublicError(str(error), _code(error)) from None
    return JSON(found.model_dump(mode="json"))


async def _analysis(
    info: Ctx, grant: Grant, key: str, since: datetime, until: datetime | None
) -> JSON:
    try:
        found = await replays.analysis(info.context.runtime, grant, key, since, until)
    except DomainError as error:
        raise PublicError(str(error), _code(error)) from None
    return JSON(found.model_dump(mode="json"))


def _code(error: DomainError) -> str:
    return {403: "FORBIDDEN", 404: "NOT_FOUND", 429: "RATE_LIMITED"}.get(
        error.status, "BAD_USER_INPUT"
    )


# --- maps, views, share links ----------------------------------------------------------------


@strawberry.type
class Map:
    id: strawberry.ID
    slug: str
    title: str
    visibility: str
    access: str
    published: MapVersion | None
    draft: MapVersion | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, map_info: MapInfo) -> "Map":
        return cls(
            id=strawberry.ID(str(map_info.id)),
            slug=map_info.slug,
            title=map_info.title,
            visibility=map_info.visibility,
            access=map_info.access,
            published=MapVersion.of(map_info.published),
            draft=MapVersion.of(map_info.draft),
            created_at=map_info.created_at,
            updated_at=map_info.updated_at,
        )

    @strawberry.field(description="The published scene of one floor (FloorScene JSON).")
    async def scene(self, info: Ctx, floor: str) -> JSON | None:
        maps = info.context.runtime.maps
        if maps is None:
            return None
        try:
            scene = await maps.scene(info.context.user(), self.slug, floor)
        except NotFoundError:
            return None
        return JSON(scene.model_dump(mode="json"))


@strawberry.type
class View:
    id: strawberry.ID
    slug: str
    title: str
    visibility: str
    access: str
    revision: int
    spec: JSON
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, view: ViewInfo) -> "View":
        return cls(
            id=strawberry.ID(str(view.id)),
            slug=view.slug,
            title=view.title,
            visibility=view.visibility,
            access=view.access,
            revision=view.revision,
            spec=JSON(view.spec.model_dump(mode="json")),
            created_at=view.created_at,
            updated_at=view.updated_at,
        )

    async def _grant(self, info: Ctx) -> Grant:
        context = info.context
        key = ("view", self.slug)
        if key not in context.grants:
            try:
                context.grants[key] = await context.access().for_user(context.user(), self.slug)
            except NotFoundError:
                raise PublicError(f"unknown view {self.slug!r}", "NOT_FOUND") from None
        return context.grants[key]

    @strawberry.field(description="What the view shows now, as the WebSocket snapshot.")
    async def live(self, info: Ctx) -> LiveState:
        return _live(info, await self._grant(info))

    @strawberry.field(
        description="Whether you may place and move entities by hand here (`entities:move`)."
    )
    async def can_move(self, info: Ctx) -> bool:
        return (await self._grant(info)).view.can_move

    @strawberry.field(
        description="Whether you may run the actions widgets offer here (`entities:operate`)."
    )
    async def can_operate(self, info: Ctx) -> bool:
        return (await self._grant(info)).view.can_operate

    @strawberry.field(
        description="Trails of the entities the view shows now, within `[since, until]`."
    )
    async def history(
        self,
        info: Ctx,
        since: datetime,
        until: datetime | None = None,
        entity_ids: list[str] | None = None,
    ) -> Replay:
        grant = await self._grant(info)
        return await _history(info, grant, f"user:{grant.user_id}", since, until, entity_ids)

    @strawberry.field(
        description="The view as it was at `at` (ADR-0023): its entities, head counts and "
        "links then, with the rights of now."
    )
    async def replay_frame(self, info: Ctx, at: datetime) -> JSON:
        grant = await self._grant(info)
        return await _replay_frame(info, grant, f"user:{grant.user_id}", at)

    @strawberry.field(
        description="Events of `[since, until]` (at most a day) of the entities the view "
        "showed then: zones, doors, connectors, widget events."
    )
    async def events(
        self,
        info: Ctx,
        since: datetime,
        until: datetime | None = None,
        types: list[str] | None = None,
    ) -> JSON:
        grant = await self._grant(info)
        return await _events(info, grant, f"user:{grant.user_id}", since, until, types)

    @strawberry.field(
        description="A heatmap of one of the view's floors over `[since, until]` (at most a "
        "day): `occupancy`, `rssi`, `dead_zones` or `roaming`, per cell (as REST)."
    )
    async def heatmap(
        self,
        info: Ctx,
        floor: str,
        since: datetime,
        until: datetime | None = None,
        metric: str = "occupancy",
        cell: float = 1.0,
    ) -> JSON:
        grant = await self._grant(info)
        key = f"user:{grant.user_id}"
        return await _heatmap(info, grant, key, floor, metric, since, until, cell)

    @strawberry.field(
        description="Stays in zones, roaming between access points, doors and gates over "
        "`[since, until]` (at most a day), through the view (as REST)."
    )
    async def analysis(self, info: Ctx, since: datetime, until: datetime | None = None) -> JSON:
        grant = await self._grant(info)
        return await _analysis(info, grant, f"user:{grant.user_id}", since, until)

    @strawberry.field(
        description="The tree of the places the view shows, with what it shows in each (as REST)."
    )
    async def places(self, info: Ctx) -> JSON:
        return JSON(_places(info, await self._grant(info)))

    @strawberry.field(
        description="The open alarms the view shows, and whether you may acknowledge and "
        "shelve them (as REST, ADR-0027)."
    )
    async def alarms(self, info: Ctx) -> JSON:
        service = _alarm_service(info)
        return JSON(service.alarms_of(await self._grant(info)).model_dump(mode="json"))

    @strawberry.field(description="An alarm the view shows, open or closed, with its journal.")
    async def alarm(self, info: Ctx, id: strawberry.ID) -> JSON | None:
        service = _alarm_service(info)
        grant = await self._grant(info)
        try:
            detail = await service.detail_of(grant, uuid.UUID(str(id)))
        except (NotFoundError, ValueError):
            return None
        return JSON(detail.model_dump(mode="json"))


@strawberry.type
class SharedView:
    """A view opened through a share link: its layout, never its filters."""

    title: str
    maps: list[str]
    floors: list[str]
    mode: str
    camera: JSON | None
    walls: JSON = strawberry.field(description="How the view draws walls in 3D.")
    layers: JSON
    embed: bool
    replay: bool
    """Whether the view's past may be replayed through the link."""
    layout: JSON | None = strawberry.field(description="The windows the view opens with.")
    _token: strawberry.Private[str]
    _password: strawberry.Private[str | None]

    async def _grant(self, info: Ctx) -> Grant:
        context = info.context
        key = ("share", self._token)
        if key not in context.grants:
            context.grants[key] = await _share_grant(context, self._token, self._password)
        return context.grants[key]

    @strawberry.field(description="What the view shows now, as the WebSocket snapshot.")
    async def live(self, info: Ctx) -> LiveState:
        return _live(info, await self._grant(info))

    @strawberry.field(
        description="Trails of the entities the view shows now, within `[since, until]`."
    )
    async def history(
        self,
        info: Ctx,
        since: datetime,
        until: datetime | None = None,
        entity_ids: list[str] | None = None,
    ) -> Replay:
        grant = await self._grant(info)
        return await _history(info, grant, f"share:{grant.link_id}", since, until, entity_ids)

    @strawberry.field(description="The view as it was at `at`, when it is replayed (`replay`).")
    async def replay_frame(self, info: Ctx, at: datetime) -> JSON:
        grant = await self._grant(info)
        return await _replay_frame(info, grant, f"share:{grant.link_id}", at)

    @strawberry.field(description="Events of the view's past, when it is replayed (`replay`).")
    async def events(
        self,
        info: Ctx,
        since: datetime,
        until: datetime | None = None,
        types: list[str] | None = None,
    ) -> JSON:
        grant = await self._grant(info)
        return await _events(info, grant, f"share:{grant.link_id}", since, until, types)

    @strawberry.field(description="A heatmap of the view's past, when it is replayed (`replay`).")
    async def heatmap(
        self,
        info: Ctx,
        floor: str,
        since: datetime,
        until: datetime | None = None,
        metric: str = "occupancy",
        cell: float = 1.0,
    ) -> JSON:
        grant = await self._grant(info)
        key = f"share:{grant.link_id}"
        return await _heatmap(info, grant, key, floor, metric, since, until, cell)

    @strawberry.field(description="Analyses of the view's past, when it is replayed (`replay`).")
    async def analysis(self, info: Ctx, since: datetime, until: datetime | None = None) -> JSON:
        grant = await self._grant(info)
        return await _analysis(info, grant, f"share:{grant.link_id}", since, until)

    @strawberry.field(description="The places of the view, with what it shows in each.")
    async def places(self, info: Ctx) -> JSON:
        return JSON(_places(info, await self._grant(info)))


def _alarm_service(info: Ctx) -> AlarmService:
    service = info.context.runtime.alarm_service
    if service is None:
        raise PublicError("alarms need a database", "UNAVAILABLE")
    return service


def _places(info: Ctx, grant: Grant) -> dict[str, object]:
    return places(info.context.runtime, grant).model_dump(mode="json")


async def _share_grant(context: Context, token: str, password: str | None) -> Grant:
    try:
        return await context.access().for_share(token, password)
    except PasswordRequiredError as error:
        raise PublicError(str(error), "PASSWORD_REQUIRED") from None
    except NotFoundError:
        raise PublicError("unknown or expired share link", "NOT_FOUND") from None


# --- root ------------------------------------------------------------------------------------


@strawberry.type
class Query:
    @strawberry.field(description="The signed-in user, or null.")
    def me(self, info: Ctx) -> User | None:
        principal = info.context.principal
        if principal is None:
            return None
        user = current_user(principal)
        return User(
            id=strawberry.ID(str(user.id)),
            username=user.username,
            display_name=user.display_name,
            email=user.email,
            is_admin=user.is_admin,
            can_create_maps=user.can_create_maps,
            can_create_views=user.can_create_views,
            teams=[team.name for team in user.teams],
        )

    @strawberry.field
    def auth_config(self, info: Ctx) -> AuthConfig | None:
        auth = info.context.runtime.auth
        if auth is None:
            return None
        config = auth.config()
        return AuthConfig(login_field=config.login_field, providers=list(config.providers))

    @strawberry.field(description="Widget packages (public, like `/api/widgets`).")
    def widgets(self, info: Ctx) -> list[Widget]:
        found = []
        for package in info.context.runtime.widgets.packages():
            data = widget_info(package)
            found.append(
                Widget(
                    id=data.id,
                    version=data.version,
                    name=data.name,
                    parts=list(data.parts),
                    spec=JSON(data.spec.model_dump(mode="json")),
                    meshes=JSON(data.meshes),
                    assets=JSON(data.assets),
                )
            )
        return found

    @strawberry.field(description="The alarm rules (signed-in users, ADR-0027).")
    async def alarm_rules(self, info: Ctx) -> list[JSON]:
        service = _alarm_service(info)
        rules = await service.rules(info.context.user())
        return [JSON(rule.model_dump(mode="json")) for rule in rules]

    @strawberry.field(description="Health of every connector instance (signed-in users).")
    def connectors(self, info: Ctx) -> list[ConnectorHealth]:
        info.context.user()
        return [ConnectorHealth.of(h) for h in info.context.runtime.connectors.health()]

    @strawberry.field
    async def maps(self, info: Ctx) -> list[Map]:
        maps = info.context.runtime.maps
        if maps is None:
            return []
        return [Map.of(m) for m in await maps.list_maps(info.context.user())]

    @strawberry.field(description="A map you can read, or null.")
    async def map(self, info: Ctx, slug: str) -> Map | None:
        maps = info.context.runtime.maps
        if maps is None:
            return None
        try:
            return Map.of(await maps.get(info.context.user(), slug))
        except NotFoundError:
            return None

    @strawberry.field
    async def views(self, info: Ctx) -> list[View]:
        views = info.context.runtime.views
        if views is None:
            return []
        return [View.of(v) for v in await views.list_views(info.context.user())]

    @strawberry.field(description="A view you can read, or null.")
    async def view(self, info: Ctx, slug: str) -> View | None:
        views = info.context.runtime.views
        if views is None:
            return None
        try:
            return View.of(await views.get(info.context.user(), slug))
        except NotFoundError:
            return None

    @strawberry.field(description="The view of a share link, without signing in.")
    async def share(self, info: Ctx, token: str, password: str | None = None) -> SharedView:
        grant = await _share_grant(info.context, token, password)
        info.context.grants[("share", token)] = grant
        spec = grant.view.spec
        return SharedView(
            title=spec.title,
            maps=list(spec.maps),
            floors=list(spec.floors),
            mode=spec.mode,
            camera=JSON(spec.camera.model_dump(mode="json")) if spec.camera else None,
            walls=JSON(spec.walls.model_dump(mode="json")),
            layers=JSON(spec.layers.model_dump(mode="json")),
            embed=grant.embed,
            replay=spec.replay,
            layout=JSON(spec.layout.model_dump(mode="json")) if spec.layout else None,
            _token=token,
            _password=password,
        )


class _Schema(strawberry.Schema):
    def process_errors(
        self, errors: list[GraphQLError], execution_context: ExecutionContext | None = None
    ) -> None:
        """Log unexpected errors only: public errors and invalid queries are the client's."""
        unexpected = [e for e in errors if _should_mask(e)]
        if unexpected:
            super().process_errors(unexpected, execution_context)


schema = _Schema(
    query=Query,
    extensions=[
        functools.partial(QueryDepthLimiter, max_depth=MAX_DEPTH),
        functools.partial(MaxAliasesLimiter, max_alias_count=MAX_ALIASES),
        functools.partial(MaxTokensLimiter, max_token_count=MAX_TOKENS),
        functools.partial(MaskErrors, should_mask_error=_should_mask),
    ],
)


def router(*, ide: bool) -> GraphQLRouter[Context, None]:
    return GraphQLRouter(
        schema,
        context_getter=get_context,
        graphql_ide="graphiql" if ide else None,
        allow_queries_via_get=False,
        subscription_protocols=(),
        dependencies=[Depends(csrf_protect)],
    )


def main(argv: list[str] | None = None) -> int:
    """Write the schema's SDL (`contracts/floormesh.graphql`), or check it is up to date."""
    parser = argparse.ArgumentParser(prog="python -m floormesh.api.graphql")
    parser.add_argument("output", type=Path)
    parser.add_argument("--check", action="store_true", help="fail if the file differs")
    args = parser.parse_args(argv)
    sdl = render_sdl()
    if args.check:
        current = args.output.read_text(encoding="utf-8") if args.output.exists() else ""
        if current != sdl:
            print(f"{args.output} is out of date: regenerate the contracts", file=sys.stderr)
            return 1
        return 0
    args.output.write_text(sdl, encoding="utf-8")
    return 0


def render_sdl() -> str:
    header = (
        "# FloorMesh GraphQL schema (read-only). Generated by "
        "`python -m floormesh.api.graphql`; do not edit by hand.\n\n"
    )
    return header + schema.as_str() + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
