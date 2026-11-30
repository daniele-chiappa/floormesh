"""Widgets defined in the web client: drafts, files, publishing, rollback (ADR-0018).

Versions work like those of maps: a widget has at most one draft, created from
the published version on the first change; publishing archives the previous
version; a rollback publishes an archived one again. Files are stored by
content in the asset storage, so versions share them.

Packages on disk are system widgets: read only, but they can be cloned, and a
published widget of the database with the same id replaces them. Every
version goes through the same `build_package` as they do; a draft that does
not build can be saved, not published.
"""

import asyncio
import hashlib
import json
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

from pydantic import Field, JsonValue, NonNegativeFloat, ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm.attributes import set_committed_value

from floormesh.auth.access import Principal, can_manage_widgets
from floormesh.core.entity import Entity
from floormesh.core.model import ContractModel
from floormesh.core.types import EntityId, Kind, Status, Tag, WidgetId, utc_now
from floormesh.mapping.primitives import ModelPrimitive
from floormesh.storage import audit
from floormesh.storage.assets import AssetStorage
from floormesh.storage.tables import View, Widget, WidgetFile, WidgetVersion
from floormesh.views.errors import (
    ConflictError,
    ForbiddenError,
    InvalidError,
    NotFoundError,
    StaleRevisionError,
    TooLargeError,
)
from floormesh.views.maps import MapService
from floormesh.views.views import ViewService
from floormesh.widgets.engine import resolve_package
from floormesh.widgets.files import MAX_FILES, content_type, file_problems, size_limit
from floormesh.widgets.models import ResolvedWidget, WidgetInfo, WidgetSpec, WidgetType
from floormesh.widgets.package import WidgetError, WidgetPackage, build_package

MAX_SPEC_BYTES: Final = 256 * 1024
BUILD_CACHE: Final = 32
"""Built versions kept in memory, by version and revision."""

STARTER_ICON: Final = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
  <rect x="5" y="5" width="90" height="90" rx="14" fill="#5b8def"/>
  <path d="M60 30 L82 50 L60 70 Z" fill="#ffffff"/>
</svg>
"""
"""The icon of a widget made from scratch: a square that points to its front (+x)."""

type Listener = Callable[[], Awaitable[None]]


# --- models --------------------------------------------------------------------------------


class WidgetCreate(ContractModel):
    id: WidgetId
    name: str | None = None
    kind: Kind | None = None
    """The kind of entity it draws (`match.kind`), for a widget made from scratch."""

    clone: WidgetId | None = None
    """Start from this widget (system or not) instead of from scratch. Needed to
    replace a system widget: create a widget with its id, cloning it."""

    type: WidgetType = "entity"
    """`link` for a widget that draws links (ADR-0021): it starts with a line, no icon."""


class WidgetEntry(ContractModel):
    """A widget of the catalog: system, defined in the web client, or both."""

    id: WidgetId
    name: str | None
    kind: Kind | None
    """What it draws (`match.kind`), from the definition in use."""

    type: WidgetType = "entity"
    """`link` for widgets that draw links (ADR-0021)."""

    system: bool
    """A package on disk has this id."""

    custom: bool
    """Defined in the web client; when published, it replaces the system one."""

    published: int | None
    """The number of the published version of the custom widget."""

    draft: int | None
    """The number of its draft, if it has one."""

    updated_at: datetime | None


class WidgetCatalog(ContractModel):
    can_manage: bool
    """Whether you may create, change and publish widgets (`widgets:manage`)."""

    widgets: tuple[WidgetEntry, ...]


class WidgetFileInfo(ContractModel):
    name: str
    size: int
    sha256: str
    content_type: str


class WidgetVersionInfo(ContractModel):
    number: int
    status: str
    revision: int
    created_at: datetime
    published_at: datetime | None


class WidgetDraft(ContractModel):
    widget: WidgetId
    version: WidgetVersionInfo
    spec: dict[str, JsonValue]
    """The definition as saved (`widget.yaml` as JSON)."""

    files: tuple[WidgetFileInfo, ...]
    problems: tuple[str, ...]
    """Why it cannot be published yet; empty when it builds."""

    etag: str
    """Send it back as `If-Match` to refuse a change if someone else changed the draft."""


class WidgetRollback(ContractModel):
    version: int


class PreviewEntity(ContractModel):
    """The entity to preview a draft on; every field is optional."""

    id: EntityId = "preview"
    kind: Kind | None = None
    """Defaults to the kind the widget draws (`match.kind`), or `thing`."""

    status: Status | None = None
    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    tags: tuple[Tag, ...] = ()


class PreviewEvent(ContractModel):
    rule: str
    """An event rule of the draft, by its id (`id`, or `<on>#<index>` without one)."""

    age: NonNegativeFloat = 0.0
    """Seconds since the event happened: a rule with a `duration` ends after it."""


class WidgetPreviewRequest(ContractModel):
    entity: PreviewEntity = PreviewEntity()
    events: tuple[PreviewEvent, ...] = ()
    """Events as if they had happened (their `when` is not checked)."""


class WidgetPreview(ContractModel):
    """How the draft draws the entity, and where its draft meshes and files are."""

    info: WidgetInfo
    """The draft as a library entry: its definition, and the URLs of its meshes and files."""

    resolved: ResolvedWidget
    ended: tuple[str, ...]
    """Events of the request already over at their age."""


@dataclass(frozen=True, slots=True)
class _Simulated:
    rule: int
    instance: str
    started: datetime


class MapUsage(ContractModel):
    map: str
    floors: tuple[str, ...]
    fixtures: int
    """Fixtures of the widget on its published floors."""


class WidgetUsage(ContractModel):
    """Where a widget is used, among what you can see."""

    maps: tuple[MapUsage, ...]
    views: tuple[str, ...]
    """Views that tweak it (`widget_overrides`) or show only some kinds, its among them."""

    entities: int
    """Live entities it draws now."""

    hidden: int
    """Maps and views that use it but that you cannot see."""


def version_etag(version: WidgetVersion) -> str:
    return f"{version.number}.{version.revision}"


def _version_info(version: WidgetVersion) -> WidgetVersionInfo:
    return WidgetVersionInfo(
        number=version.number,
        status=version.status,
        revision=version.revision,
        created_at=version.created_at,
        published_at=version.published_at,
    )


def _spec_fields(spec: Mapping[str, Any]) -> tuple[str | None, str | None]:
    name = spec.get("name")
    match = spec.get("match")
    kind = match.get("kind") if isinstance(match, dict) else None
    return (name if isinstance(name, str) else None, kind if isinstance(kind, str) else None)


def _spec_type(spec: Mapping[str, Any]) -> WidgetType:
    return "link" if spec.get("type") == "link" else "entity"


class WidgetService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        assets: AssetStorage,
        system: Mapping[str, WidgetPackage],
        *,
        maps: MapService | None = None,
        views: ViewService | None = None,
        drawn: Callable[[str], int] | None = None,
        workspace_id: str = "default",
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._sessions = sessions
        self._assets = assets
        self.system = dict(system)
        """System widgets (packages on disk) by id."""

        self._maps = maps
        self._views = views
        self._drawn = drawn
        self.workspace_id = workspace_id
        self._clock = clock
        self._builds: OrderedDict[tuple[uuid.UUID, int], WidgetPackage | WidgetError] = (
            OrderedDict()
        )
        self._listeners: list[Listener] = []

    def on_published_change(self, listener: Listener) -> None:
        """Be told when the published widgets change (publish, rollback, delete)."""
        self._listeners.append(listener)

    # --- reading -------------------------------------------------------------------------

    async def catalog(self, principal: Principal) -> WidgetCatalog:
        """Every widget, for any signed-in user (read only without `widgets:manage`)."""
        return WidgetCatalog(
            can_manage=can_manage_widgets(principal), widgets=tuple(await self._entries())
        )

    async def versions(self, principal: Principal, widget_id: str) -> list[WidgetVersionInfo]:
        self._require(principal)
        async with self._sessions() as session:
            widget = await self._widget(session, widget_id)
            rows = (
                await session.scalars(
                    select(WidgetVersion)
                    .where(WidgetVersion.widget_id == widget.id)
                    .order_by(WidgetVersion.number)
                )
            ).all()
        return [_version_info(row) for row in rows]

    async def draft_file(
        self, principal: Principal, widget_id: str, name: str
    ) -> tuple[bytes, str]:
        """A file of the draft, with its media type (for the studio)."""
        self._require(principal)
        async with self._sessions.begin() as session:
            widget = await self._widget(session, widget_id)
            draft = await self._ensure_draft(session, widget)
            row = await session.get(WidgetFile, (draft.id, name))
            if row is None:
                raise NotFoundError(f"the draft of {widget_id!r} has no file {name!r}")
            key, media_type = row.asset_key, row.content_type
        return await self._assets.get(key), media_type

    async def usage(self, principal: Principal, widget_id: str) -> WidgetUsage:
        self._require(principal)
        maps, hidden_maps = await self._map_usage(widget_id, principal)
        views, hidden_views = await self._view_usage(widget_id, principal)
        return WidgetUsage(
            maps=tuple(maps),
            views=tuple(views),
            entities=self._drawn(widget_id) if self._drawn is not None else 0,
            hidden=hidden_maps + hidden_views,
        )

    # --- lifecycle -------------------------------------------------------------------------

    async def create(self, principal: Principal, body: WidgetCreate) -> WidgetDraft:
        self._require(principal)
        if body.id in self.system and body.clone is None:
            raise ConflictError(
                f"{body.id!r} is a system widget: clone it to replace it with your own"
            )
        async with self._sessions() as session:
            if await self._find(session, body.id) is not None:
                raise ConflictError(f"a widget with id {body.id!r} already exists")
            if body.clone is not None:
                spec, files = await self._source(session, body.clone)
            else:
                spec, files = self._starter(body)
        spec = {**spec, "id": body.id}
        if body.name is not None:
            spec["name"] = body.name
        spec = self._validated(spec)
        widget = Widget(workspace_id=self.workspace_id, slug=body.id, created_by=principal.user_id)
        async with self._sessions.begin() as session:
            session.add(widget)
            try:
                await session.flush()
            except IntegrityError:
                raise ConflictError(f"a widget with id {body.id!r} already exists") from None
            draft = WidgetVersion(
                widget_id=widget.id,
                number=1,
                status="draft",
                revision=1,
                spec=spec,
                created_by=principal.user_id,
            )
            session.add(draft)
            await session.flush()
            for name, data in files.items():
                await self._store_file(session, widget, draft, name, data)
            self._audit(session, principal, "widget.create", widget, {"clone": body.clone})
            return await self._draft_info(session, widget, draft)

    async def delete(self, principal: Principal, widget_id: str) -> None:
        """Delete a widget defined in the web client, with all its versions.

        The system widget with its id, if any, is used again. Refused while
        published maps place it as a fixture and nothing would replace it.
        """
        self._require(principal)
        if widget_id not in self.system:
            maps, hidden = await self._map_usage(widget_id, None)
            if maps or hidden:
                names = ", ".join(m.map for m in maps)
                raise ConflictError(
                    f"{widget_id!r} is placed on published maps ({names}): remove it there first"
                )
        async with self._sessions.begin() as session:
            widget = await self._widget(session, widget_id)
            row_id = widget.id
            was_published = widget.published_version_id is not None
            self._audit(session, principal, "widget.delete", widget)
            await session.delete(widget)
        for key in await self._assets.keys(f"widgets/{row_id}/"):
            await self._assets.delete(key)
        if was_published:
            await self._notify()

    # --- the draft ---------------------------------------------------------------------------

    async def draft(self, principal: Principal, widget_id: str) -> WidgetDraft:
        self._require(principal)
        async with self._sessions.begin() as session:
            widget = await self._widget(session, widget_id)
            draft = await self._ensure_draft(session, widget)
            return await self._draft_info(session, widget, draft)

    async def set_spec(
        self,
        principal: Principal,
        widget_id: str,
        document: Mapping[str, Any],
        *,
        if_match: str | None = None,
    ) -> WidgetDraft:
        """Replace the draft's definition. Its `id` is always the widget's."""
        self._require(principal)
        spec = self._validated({**document, "id": widget_id})
        async with self._sessions.begin() as session:
            widget = await self._widget(session, widget_id)
            draft = await self._ensure_draft(session, widget)
            await self._edit(session, draft, if_match)
            draft.spec = spec
            self._audit(session, principal, "widget.spec", widget, {"version": draft.number})
            return await self._draft_info(session, widget, draft)

    async def put_file(
        self,
        principal: Principal,
        widget_id: str,
        name: str,
        data: bytes,
        *,
        if_match: str | None = None,
    ) -> WidgetDraft:
        self._require(principal)
        if len(data) > size_limit(name):
            raise TooLargeError(f"{name!r} is larger than {size_limit(name) // 1024} KiB")
        if problems := file_problems(name, data):
            raise InvalidError("; ".join(problems))
        async with self._sessions.begin() as session:
            widget = await self._widget(session, widget_id)
            draft = await self._ensure_draft(session, widget)
            await self._edit(session, draft, if_match)
            count = await session.scalar(
                select(func.count())
                .select_from(WidgetFile)
                .where(WidgetFile.version_id == draft.id, WidgetFile.name != name)
            )
            if (count or 0) >= MAX_FILES:
                raise InvalidError(f"a widget has at most {MAX_FILES} files")
            digest = await self._store_file(session, widget, draft, name, data)
            self._audit(
                session,
                principal,
                "widget.file_put",
                widget,
                {"version": draft.number, "name": name, "sha256": digest},
            )
            return await self._draft_info(session, widget, draft)

    async def delete_file(
        self, principal: Principal, widget_id: str, name: str, *, if_match: str | None = None
    ) -> WidgetDraft:
        self._require(principal)
        async with self._sessions.begin() as session:
            widget = await self._widget(session, widget_id)
            draft = await self._ensure_draft(session, widget)
            row = await session.get(WidgetFile, (draft.id, name))
            if row is None:
                raise NotFoundError(f"the draft of {widget_id!r} has no file {name!r}")
            await self._edit(session, draft, if_match)
            await session.delete(row)
            self._audit(
                session,
                principal,
                "widget.file_delete",
                widget,
                {"version": draft.number, "name": name},
            )
            await session.flush()
            return await self._draft_info(session, widget, draft)

    async def draft_package(self, principal: Principal, widget_id: str) -> WidgetPackage:
        """The draft, built (for previews); `InvalidError` with its problems if it does not."""
        self._require(principal)
        async with self._sessions.begin() as session:
            widget = await self._widget(session, widget_id)
            draft = await self._ensure_draft(session, widget)
            built = await self._build(session, draft)
        if isinstance(built, WidgetError):
            raise InvalidError(str(built))
        return built

    async def preview(
        self, principal: Principal, widget_id: str, request: WidgetPreviewRequest
    ) -> tuple[WidgetPackage, ResolvedWidget, tuple[str, ...]]:
        """The draft on a sample entity, with simulated events; nothing reaches the runtime."""
        package = await self.draft_package(principal, widget_id)
        spec = package.spec
        rules = {spec.event_id(index): index for index in range(len(spec.events))}
        now = self._clock()
        active: list[_Simulated] = []
        ended: list[str] = []
        for number, event in enumerate(request.events):
            index = rules.get(event.rule)
            if index is None:
                known = ", ".join(rules) or "none"
                raise InvalidError(f"the draft has no event rule {event.rule!r} (it has: {known})")
            duration = spec.events[index].duration
            if duration != "until_cleared" and event.age >= duration.total_seconds():
                ended.append(event.rule)
                continue
            started = now - timedelta(seconds=event.age)
            active.append(_Simulated(rule=index, instance=f"preview-{number}", started=started))
        sample = request.entity
        entity = Entity(
            id=sample.id,
            kind=sample.kind or spec.match.kind or "thing",
            source="preview",
            status=sample.status,
            attributes=sample.attributes,
            tags=sample.tags,
        )
        return package, resolve_package(package, entity, active), tuple(ended)

    async def publish(self, principal: Principal, widget_id: str) -> WidgetEntry:
        self._require(principal)
        async with self._sessions.begin() as session:
            widget = await self._widget(session, widget_id)
            draft = await self._current_draft(session, widget)
            if draft is None:
                raise ConflictError("there is no draft to publish")
            if isinstance(built := await self._build(session, draft), WidgetError):
                raise InvalidError(f"it cannot be published: {built}")
            await self._switch_published(session, widget, draft)
            self._audit(session, principal, "widget.publish", widget, {"version": draft.number})
        await self._notify()
        return await self._entry(widget_id)

    async def rollback(self, principal: Principal, widget_id: str, number: int) -> WidgetEntry:
        self._require(principal)
        async with self._sessions.begin() as session:
            widget = await self._widget(session, widget_id)
            version = await session.scalar(
                select(WidgetVersion).where(
                    WidgetVersion.widget_id == widget.id, WidgetVersion.number == number
                )
            )
            if version is None or version.status != "archived":
                raise ConflictError(f"version {number} is not an archived version of this widget")
            if isinstance(built := await self._build(session, version), WidgetError):
                raise InvalidError(f"version {number} no longer builds: {built}")
            await self._switch_published(session, widget, version)
            self._audit(session, principal, "widget.rollback", widget, {"version": number})
        await self._notify()
        return await self._entry(widget_id)

    # --- for the runtime ---------------------------------------------------------------------

    async def published_packages(self) -> list[WidgetPackage]:
        """Every published widget of the database, built (those that fail are left out)."""
        async with self._sessions() as session:
            rows = (
                await session.scalars(
                    select(WidgetVersion)
                    .join(Widget, Widget.published_version_id == WidgetVersion.id)
                    .where(Widget.workspace_id == self.workspace_id)
                )
            ).all()
            packages = []
            for version in rows:
                built = await self._build(session, version)
                if isinstance(built, WidgetPackage):
                    packages.append(built)
        return packages

    # --- helpers -----------------------------------------------------------------------------

    def _require(self, principal: Principal) -> None:
        if not can_manage_widgets(principal):
            raise ForbiddenError("managing widgets needs the permission widgets:manage")

    async def _widgets(self, session: AsyncSession) -> list[Widget]:
        return list(
            (
                await session.scalars(
                    select(Widget).where(Widget.workspace_id == self.workspace_id)
                )
            ).all()
        )

    async def _find(self, session: AsyncSession, widget_id: str) -> Widget | None:
        return await session.scalar(
            select(Widget).where(Widget.workspace_id == self.workspace_id, Widget.slug == widget_id)
        )

    async def _widget(self, session: AsyncSession, widget_id: str) -> Widget:
        widget = await self._find(session, widget_id)
        if widget is None:
            if widget_id in self.system:
                raise ConflictError(
                    f"{widget_id!r} is a system widget: it cannot be changed, only cloned"
                )
            raise NotFoundError(f"no widget {widget_id!r}")
        return widget

    async def _entries(self) -> list[WidgetEntry]:
        async with self._sessions() as session:
            widgets = {w.slug: w for w in await self._widgets(session)}
            versions = {
                v.id: v
                for v in (
                    await session.scalars(
                        select(WidgetVersion).where(
                            WidgetVersion.widget_id.in_([w.id for w in widgets.values()])
                        )
                    )
                ).all()
            }
        drafts = {v.widget_id: v for v in versions.values() if v.status == "draft"}
        entries = []
        for widget_id in sorted({*self.system, *widgets}):
            row = widgets.get(widget_id)
            published = (
                versions.get(row.published_version_id)
                if row is not None and row.published_version_id is not None
                else None
            )
            draft = drafts.get(row.id) if row is not None else None
            if published is not None:
                name, kind = _spec_fields(published.spec)
                widget_type = _spec_type(published.spec)
            elif widget_id in self.system:
                spec = self.system[widget_id].spec
                name, kind, widget_type = spec.name, spec.match.kind, spec.type
            else:
                name, kind = _spec_fields(draft.spec if draft is not None else {})
                widget_type = _spec_type(draft.spec if draft is not None else {})
            entries.append(
                WidgetEntry(
                    id=widget_id,
                    name=name,
                    kind=kind,
                    type=widget_type,
                    system=widget_id in self.system,
                    custom=row is not None,
                    published=published.number if published is not None else None,
                    draft=draft.number if draft is not None else None,
                    updated_at=row.updated_at if row is not None else None,
                )
            )
        return entries

    async def _entry(self, widget_id: str) -> WidgetEntry:
        return next(entry for entry in await self._entries() if entry.id == widget_id)

    @staticmethod
    def _validated(document: Mapping[str, Any]) -> dict[str, Any]:
        try:
            raw = json.dumps(document)
        except (TypeError, ValueError) as error:
            raise InvalidError(f"the definition must be plain JSON data: {error}") from None
        if len(raw.encode()) > MAX_SPEC_BYTES:
            raise TooLargeError(f"definitions are limited to {MAX_SPEC_BYTES // 1024} KiB")
        try:
            WidgetSpec.model_validate(document)
        except ValidationError as error:
            raise InvalidError(f"invalid widget definition: {error}") from None
        spec: dict[str, Any] = json.loads(raw)
        return spec

    @staticmethod
    def _starter(body: WidgetCreate) -> tuple[dict[str, Any], dict[str, bytes]]:
        if body.type == "link":
            line = {"color": "#378add", "width": 2, "unit": "px"}
            link: dict[str, Any] = {"id": body.id, "type": "link", "base": {"line": line}}
            if body.kind is not None:
                link["match"] = {"kind": body.kind}
            return link, {}
        spec: dict[str, Any] = {
            "id": body.id,
            "base": {"view2d": {"icon": "icon.svg", "size": [1.0, 1.0], "rotate": True}},
        }
        if body.kind is not None:
            spec["match"] = {"kind": body.kind}
        return spec, {"icon.svg": STARTER_ICON}

    async def _source(
        self, session: AsyncSession, widget_id: str
    ) -> tuple[dict[str, Any], dict[str, bytes]]:
        """The definition and files to clone: a custom widget's published version (its
        draft if it was never published), or else the system widget."""
        widget = await self._find(session, widget_id)
        if widget is not None:
            version = (
                await session.get(WidgetVersion, widget.published_version_id)
                if widget.published_version_id is not None
                else await self._current_draft(session, widget)
            )
            if version is not None:
                return dict(version.spec), await self._files(session, version)
        package = self.system.get(widget_id)
        if package is None:
            raise NotFoundError(f"no widget {widget_id!r} to clone")
        return dict(package.document), dict(package.sources)

    async def _files(self, session: AsyncSession, version: WidgetVersion) -> dict[str, bytes]:
        rows = (
            await session.scalars(select(WidgetFile).where(WidgetFile.version_id == version.id))
        ).all()
        return {row.name: await self._assets.get(row.asset_key) for row in rows}

    @staticmethod
    async def _current_draft(session: AsyncSession, widget: Widget) -> WidgetVersion | None:
        return await session.scalar(
            select(WidgetVersion).where(
                WidgetVersion.widget_id == widget.id, WidgetVersion.status == "draft"
            )
        )

    async def _ensure_draft(self, session: AsyncSession, widget: Widget) -> WidgetVersion:
        draft = await self._current_draft(session, widget)
        if draft is not None:
            return draft
        # Two requests may both find none (a page reading the draft and its preview right
        # after a publication): the widget's row, locked, lets one make it and the other find it.
        await session.execute(select(Widget.id).where(Widget.id == widget.id).with_for_update())
        draft = await self._current_draft(session, widget)
        if draft is not None:
            return draft
        number = await session.scalar(
            select(func.coalesce(func.max(WidgetVersion.number), 0)).where(
                WidgetVersion.widget_id == widget.id
            )
        )
        published = (
            await session.get(WidgetVersion, widget.published_version_id)
            if widget.published_version_id is not None
            else None
        )
        draft = WidgetVersion(
            widget_id=widget.id,
            number=(number or 0) + 1,
            status="draft",
            revision=1,
            spec=dict(published.spec) if published is not None else {"id": widget.slug},
        )
        session.add(draft)
        await session.flush()
        if published is not None:
            for row in (
                await session.scalars(
                    select(WidgetFile).where(WidgetFile.version_id == published.id)
                )
            ).all():
                session.add(
                    WidgetFile(
                        version_id=draft.id,
                        name=row.name,
                        asset_key=row.asset_key,
                        sha256=row.sha256,
                        size=row.size,
                        content_type=row.content_type,
                    )
                )
            await session.flush()
        return draft

    @staticmethod
    async def _edit(session: AsyncSession, draft: WidgetVersion, if_match: str | None) -> None:
        """Count one more edit of the draft, refusing it if `if_match` is not the current ETag
        (one conditional UPDATE, as for maps)."""
        stale = "the draft changed since you loaded it: reload it before saving"
        if if_match is not None and if_match != version_etag(draft):
            raise StaleRevisionError(stale)
        statement = update(WidgetVersion).where(WidgetVersion.id == draft.id)
        if if_match is not None:
            statement = statement.where(WidgetVersion.revision == draft.revision)
        revision = await session.scalar(
            statement.values(revision=WidgetVersion.revision + 1).returning(WidgetVersion.revision)
        )
        if revision is None:
            raise StaleRevisionError(stale)
        set_committed_value(draft, "revision", revision)

    async def _store_file(
        self,
        session: AsyncSession,
        widget: Widget,
        draft: WidgetVersion,
        name: str,
        data: bytes,
    ) -> str:
        media_type = content_type(name) or "application/octet-stream"
        digest = hashlib.sha256(data).hexdigest()
        key = f"widgets/{widget.id}/{digest}"
        if not await self._assets.exists(key):
            await self._assets.put(key, data, media_type)
        existing = await session.get(WidgetFile, (draft.id, name))
        if existing is not None:
            await session.delete(existing)
            await session.flush()
        session.add(
            WidgetFile(
                version_id=draft.id,
                name=name,
                asset_key=key,
                sha256=digest,
                size=len(data),
                content_type=media_type,
            )
        )
        await session.flush()
        return digest

    async def _build(
        self, session: AsyncSession, version: WidgetVersion
    ) -> WidgetPackage | WidgetError:
        key = (version.id, version.revision)
        if (cached := self._builds.get(key)) is not None:
            self._builds.move_to_end(key)
            return cached
        files = await self._files(session, version)
        slug = str(version.spec.get("id", "widget"))
        try:
            built: WidgetPackage | WidgetError = await asyncio.to_thread(
                build_package, version.spec, files, label=slug, system=False
            )
        except WidgetError as error:
            built = error
        self._builds[key] = built
        while len(self._builds) > BUILD_CACHE:
            self._builds.popitem(last=False)
        return built

    async def _draft_info(
        self, session: AsyncSession, widget: Widget, draft: WidgetVersion
    ) -> WidgetDraft:
        rows = (
            await session.scalars(
                select(WidgetFile)
                .where(WidgetFile.version_id == draft.id)
                .order_by(WidgetFile.name)
            )
        ).all()
        built = await self._build(session, draft)
        problems = built.problems if isinstance(built, WidgetError) else ()
        return WidgetDraft(
            widget=widget.slug,
            version=_version_info(draft),
            spec=draft.spec,
            files=tuple(
                WidgetFileInfo(
                    name=row.name, size=row.size, sha256=row.sha256, content_type=row.content_type
                )
                for row in rows
            ),
            problems=problems,
            etag=version_etag(draft),
        )

    async def _switch_published(
        self, session: AsyncSession, widget: Widget, version: WidgetVersion
    ) -> None:
        if widget.published_version_id is not None and widget.published_version_id != version.id:
            previous = await session.get(WidgetVersion, widget.published_version_id)
            if previous is not None:
                previous.status = "archived"
        await session.flush()  # the single-draft index must not see two drafts meanwhile
        version.status = "published"
        version.published_at = self._clock()
        widget.published_version_id = version.id
        widget.updated_at = self._clock()

    async def _map_usage(
        self, widget_id: str, principal: Principal | None
    ) -> tuple[list[MapUsage], int]:
        """Published maps placing the widget as a fixture: those `principal` can read
        (all of them for `None`), and how many others."""
        if self._maps is None:
            return [], 0
        ref = f"widget:{widget_id}"
        floors: dict[str, list[str]] = {}
        counts: dict[str, int] = {}
        for floor, slug in sorted((await self._maps.floor_maps()).items()):
            scene = await self._maps.scene(None, slug, floor)
            placed = sum(
                1 for p in scene.primitives if isinstance(p, ModelPrimitive) and p.ref == ref
            )
            if placed:
                floors.setdefault(slug, []).append(floor)
                counts[slug] = counts.get(slug, 0) + placed
        visible = (
            set(floors)
            if principal is None
            else {m.slug for m in await self._maps.list_maps(principal)}
        )
        usages = [
            MapUsage(map=slug, floors=tuple(floors[slug]), fixtures=counts[slug])
            for slug in sorted(floors)
            if slug in visible
        ]
        return usages, len(floors) - len(usages)

    async def _view_usage(self, widget_id: str, principal: Principal) -> tuple[list[str], int]:
        kind = None
        if (package := self.system.get(widget_id)) is not None:
            kind = package.spec.match.kind
        async with self._sessions() as session:
            if (row := await self._find(session, widget_id)) is not None:
                version = (
                    await session.get(WidgetVersion, row.published_version_id)
                    if row.published_version_id is not None
                    else None
                )
                if version is not None:
                    kind = _spec_fields(version.spec)[1]
            views = (
                await session.scalars(select(View).where(View.workspace_id == self.workspace_id))
            ).all()
        using = set()
        for view in views:
            spec = view.definition or {}
            overrides = spec.get("widget_overrides") or {}
            kinds = (spec.get("filters") or {}).get("kinds") or []
            if widget_id in overrides or (kind is not None and kind in kinds):
                using.add(view.slug)
        visible = (
            {v.slug for v in await self._views.list_views(principal)}
            if self._views is not None
            else set()
        )
        shown = sorted(using & visible)
        return shown, len(using) - len(shown)

    async def _notify(self) -> None:
        for listener in self._listeners:
            await listener()

    def _audit(
        self,
        session: AsyncSession,
        principal: Principal,
        action: str,
        widget: Widget,
        details: dict[str, Any] | None = None,
    ) -> None:
        audit.record(
            session,
            workspace_id=self.workspace_id,
            actor_id=principal.user_id,
            action=action,
            resource_type="widget",
            resource_id=widget.id,
            details={"widget": widget.slug, **(details or {})},
        )
