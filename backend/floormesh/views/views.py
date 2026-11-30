"""Saved views: definitions, access and validation (spec §10.2).

A view only ever references maps its editor can read, and only floors those
maps declare. Views shown to the public cannot show people unless they are
hidden or aggregated, except when an administrator explicitly confirms it
(spec §10.5).
"""

import uuid
from collections.abc import Awaitable, Callable
from typing import Any, Final

import yaml
from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.auth.access import (
    Access,
    Action,
    Principal,
    Resource,
    access_to,
    can,
    can_create_views,
)
from floormesh.mapping.checks import ViewOnMap
from floormesh.storage import audit
from floormesh.storage.tables import Collaborator, Map, MapVersion, View
from floormesh.views.errors import (
    ConflictError,
    ForbiddenError,
    InvalidError,
    NotFoundError,
    StaleRevisionError,
)
from floormesh.views.maps import MapService, access_label, with_collaboration
from floormesh.views.models import ViewInfo, ViewSpec

PUBLIC_PERSONS: Final = frozenset({"hidden", "aggregated"})
"""What a public view may show of people without an administrator's confirmation."""

_HEADER_FIELDS: Final = {"id", "title", "visibility"}

Listener = Callable[[uuid.UUID], Awaitable[None]]


def parse_spec(document: Any) -> ViewSpec:
    try:
        return ViewSpec.model_validate(document)
    except ValidationError as error:
        raise InvalidError(f"invalid view definition: {error}") from None


def spec_to_yaml(spec: ViewSpec) -> str:
    data = spec.model_dump(mode="json", exclude_defaults=False)
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


class ViewService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        maps: MapService,
        *,
        workspace_id: str = "default",
        kind_of: Callable[[str], str | None] | None = None,
    ) -> None:
        self._sessions = sessions
        self._maps = maps
        self.workspace_id = workspace_id
        self._kind_of = kind_of
        """The kind of a live entity, to keep people out of default layouts."""
        self._listeners: list[Listener] = []

    def on_change(self, listener: Listener) -> None:
        """Be told when a view's definition, visibility or existence changes."""
        self._listeners.append(listener)

    # --- reading -----------------------------------------------------------------------

    async def list_views(self, principal: Principal) -> list[ViewInfo]:
        async with self._sessions() as session:
            rows = (
                await session.scalars(
                    select(View).where(View.workspace_id == self.workspace_id).order_by(View.slug)
                )
            ).all()
        infos = [self._info(row, principal) for row in rows]
        return [info for info in infos if info.access != "none"]

    async def views_on(self, principal: Principal, map_slug: str) -> list[ViewOnMap]:
        """The views on a map, with the zones they show only and the floors they list, each
        saying whether `principal` may read it (checks name those, and count the others)."""
        async with self._sessions() as session:
            rows = (
                await session.scalars(
                    select(View).where(View.workspace_id == self.workspace_id).order_by(View.slug)
                )
            ).all()
        found: list[ViewOnMap] = []
        for row in rows:
            spec = spec_of_row(row)
            if map_slug in spec.maps:
                found.append(
                    ViewOnMap(
                        view=row.slug,
                        title=row.title,
                        zones=tuple(spec.filters.zones),
                        readable=can(principal, "view.read", _resource(row)),
                        floors=tuple(spec.floors),
                    )
                )
        return found

    async def get(self, principal: Principal, slug: str) -> ViewInfo:
        async with self._sessions() as session:
            return self._info(await self._view(session, principal, slug, "view.read"), principal)

    async def editable(self, principal: Principal, slug: str) -> uuid.UUID:
        """The id of a view the principal may change (`view.edit`)."""
        async with self._sessions() as session:
            return (await self._view(session, principal, slug, "view.edit")).id

    async def export_yaml(self, principal: Principal, slug: str) -> str:
        return spec_to_yaml((await self.get(principal, slug)).spec)

    async def spec_of(self, view_id: uuid.UUID) -> tuple[View, ViewSpec] | None:
        """A view by id, without access checks (for share links and subscriptions)."""
        async with self._sessions() as session:
            row = await session.get(View, view_id)
        return (row, spec_of_row(row)) if row is not None else None

    async def find(self, slug: str) -> View | None:
        async with self._sessions() as session:
            return await session.scalar(
                select(View).where(View.workspace_id == self.workspace_id, View.slug == slug)
            )

    async def check(
        self, principal: Principal, spec: ViewSpec, *, confirm_public_persons: bool = False
    ) -> None:
        """Validate a definition as saving it would, without saving (`InvalidError` if wrong)."""
        await self._validate(principal, spec, confirm_public_persons)

    # --- writing --------------------------------------------------------------------------

    async def create(
        self, principal: Principal, spec: ViewSpec, *, confirm_public_persons: bool = False
    ) -> ViewInfo:
        if not can_create_views(principal):
            raise ForbiddenError("you may not create views")
        await self._validate(principal, spec, confirm_public_persons)
        row = View(
            workspace_id=self.workspace_id,
            slug=spec.id,
            title=spec.title,
            visibility=spec.visibility,
            definition=_definition(spec),
            created_by=principal.user_id,
        )
        try:
            async with self._sessions.begin() as session:
                session.add(row)
                await session.flush()
                session.add(
                    Collaborator(
                        workspace_id=self.workspace_id,
                        resource_type="view",
                        resource_id=row.id,
                        user_id=principal.user_id,
                        access="admin",
                    )
                )
                self._audit(session, principal, "view.create", row.id, {"slug": spec.id})
        except IntegrityError:
            raise ConflictError(f"a view with id {spec.id!r} already exists") from None
        return await self.get(with_collaboration(principal, "view", row.id), spec.id)

    async def update(
        self,
        principal: Principal,
        slug: str,
        spec: ViewSpec,
        *,
        revision: int | None = None,
        confirm_public_persons: bool = False,
    ) -> ViewInfo:
        if spec.id != slug:
            raise InvalidError(f"the definition's id {spec.id!r} does not match the view {slug!r}")
        await self._validate(principal, spec, confirm_public_persons)
        async with self._sessions.begin() as session:
            current = await self._view(session, principal, slug, "view.read")
            action: Action = "view.manage" if spec.visibility != current.visibility else "view.edit"
            self._require(principal, current, action)
            if revision is not None and revision != current.revision:
                raise StaleRevisionError(
                    f"the view changed (revision {current.revision}, not {revision}): reload it"
                )
            current.title = spec.title
            current.visibility = spec.visibility
            current.definition = _definition(spec)
            current.revision += 1
            view_id = current.id
            self._audit(session, principal, "view.update", view_id, {"revision": current.revision})
        await self._notify(view_id)
        return await self.get(principal, slug)

    async def delete(self, principal: Principal, slug: str) -> None:
        async with self._sessions.begin() as session:
            row = await self._view(session, principal, slug, "view.manage")
            view_id = row.id
            await session.execute(
                delete(Collaborator).where(
                    Collaborator.resource_type == "view", Collaborator.resource_id == view_id
                )
            )
            await session.delete(row)
            self._audit(session, principal, "view.delete", view_id, {"slug": slug})
        await self._notify(view_id)

    # --- internals -------------------------------------------------------------------------

    async def _validate(self, principal: Principal, spec: ViewSpec, confirm: bool) -> None:
        async with self._sessions() as session:
            floors: set[str] = set()
            for map_slug in spec.maps:
                site = await session.scalar(
                    select(Map).where(Map.workspace_id == self.workspace_id, Map.slug == map_slug)
                )
                resource = (
                    Resource("map", site.id, site.visibility)  # type: ignore[arg-type]
                    if site is not None
                    else None
                )
                if resource is None or access_to(principal, resource) is Access.NONE:
                    raise InvalidError(f"unknown map {map_slug!r}")
                if site is not None and site.published_version_id is not None:
                    version = await session.get(MapVersion, site.published_version_id)
                    if version is not None:
                        floors.update(str(f["id"]) for f in version.manifest.get("floors", ()))
            unknown = [floor for floor in spec.floors if floor not in floors]
            if unknown:
                raise InvalidError(f"unknown floor(s) {', '.join(unknown)} for these maps")
        if spec.layout is not None and self._kind_of is not None:
            people = [
                w.entity
                for w in spec.layout.windows
                if w.entity is not None and self._kind_of(w.entity) == "person"
            ]
            if people:
                raise InvalidError(
                    f"a default layout never opens a person's window ({', '.join(people)})"
                )
        if spec.visibility == "public" and spec.privacy.persons not in PUBLIC_PERSONS:
            if not principal.is_admin:
                raise InvalidError(
                    "public views show people hidden or aggregated; "
                    "only an administrator can confirm otherwise"
                )
            if not confirm:
                raise InvalidError(
                    f"a public view showing people {spec.privacy.persons} needs "
                    "confirm_public_persons=true"
                )

    async def _view(
        self, session: AsyncSession, principal: Principal, slug: str, action: Action
    ) -> View:
        row = await session.scalar(
            select(View).where(View.workspace_id == self.workspace_id, View.slug == slug)
        )
        if row is None or access_to(principal, _resource(row)) is Access.NONE:
            raise NotFoundError(f"unknown view {slug!r}")
        self._require(principal, row, action)
        return row

    @staticmethod
    def _require(principal: Principal, row: View, action: Action) -> None:
        if not can(principal, action, _resource(row)):
            raise ForbiddenError(f"{action} needs more access to view {row.slug!r}")

    @staticmethod
    def _info(row: View, principal: Principal) -> ViewInfo:
        return ViewInfo(
            id=row.id,
            slug=row.slug,
            title=row.title,
            visibility=row.visibility,  # type: ignore[arg-type]
            access=access_label(access_to(principal, _resource(row))),
            revision=row.revision,
            spec=spec_of_row(row),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def _notify(self, view_id: uuid.UUID) -> None:
        for listener in self._listeners:
            await listener(view_id)

    def _audit(
        self,
        session: AsyncSession,
        principal: Principal,
        action: str,
        view_id: uuid.UUID,
        details: dict[str, Any] | None = None,
    ) -> None:
        audit.record(
            session,
            workspace_id=self.workspace_id,
            actor_id=principal.user_id,
            action=action,
            resource_type="view",
            resource_id=view_id,
            details=details,
        )


def _resource(row: View) -> Resource:
    return Resource("view", row.id, row.visibility)  # type: ignore[arg-type]


def _definition(spec: ViewSpec) -> dict[str, Any]:
    return spec.model_dump(mode="json", exclude=_HEADER_FIELDS)


def spec_of_row(row: View) -> ViewSpec:
    """A stored view's definition, as a spec."""
    return ViewSpec.model_validate(
        {**row.definition, "id": row.slug, "title": row.title, "visibility": row.visibility}
    )
