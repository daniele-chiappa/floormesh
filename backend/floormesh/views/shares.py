"""Share links: anonymous, read-only access to a public view (spec §10.5).

The token is 256 random bits, returned once; only its SHA-256 is stored. A link
works while it is neither expired nor revoked and its view stays public.
Passwords are Argon2-hashed, and wrong guesses are throttled per link.
Revoking a link notifies listeners, so that open connections can be closed.
"""

import hashlib
import secrets
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.auth.access import Access, Principal, Resource, access_to, can
from floormesh.auth.passwords import hash_password, verify_password
from floormesh.auth.throttle import LoginThrottle, LoginThrottledError
from floormesh.core.types import utc_now
from floormesh.storage import audit
from floormesh.storage.tables import ShareLink, View
from floormesh.views.errors import (
    ConflictError,
    ForbiddenError,
    InvalidError,
    NotFoundError,
    PasswordRequiredError,
)
from floormesh.views.models import ShareCreate, ShareCreated, ShareLinkInfo, ViewSpec
from floormesh.views.views import ViewService

Listener = Callable[[uuid.UUID], Awaitable[None]]


def hash_share_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class ShareAccess:
    link_id: uuid.UUID
    view_id: uuid.UUID
    spec: ViewSpec
    embed: bool


class ShareService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        views: ViewService,
        *,
        throttle: LoginThrottle | None = None,
        workspace_id: str = "default",
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._sessions = sessions
        self._views = views
        self._throttle = throttle or LoginThrottle(clock=clock)
        self.workspace_id = workspace_id
        self._clock = clock
        self._revoked: list[Listener] = []

    def on_revoke(self, listener: Listener) -> None:
        self._revoked.append(listener)

    async def create(self, principal: Principal, view_slug: str, body: ShareCreate) -> ShareCreated:
        view = await self._shareable_view(principal, view_slug)
        if view.visibility != "public":
            raise ConflictError(
                "only public views can be shared: change the view's visibility first"
            )
        if body.expires_at is not None and body.expires_at <= self._clock():
            raise InvalidError("expires_at is in the past")
        token = secrets.token_urlsafe(32)
        link = ShareLink(
            view_id=view.id,
            token_hash=hash_share_token(token),
            label=body.label,
            embed=body.embed,
            password_hash=hash_password(body.password) if body.password else None,
            expires_at=body.expires_at,
            created_by=principal.user_id,
        )
        async with self._sessions.begin() as session:
            session.add(link)
            await session.flush()
            self._audit(session, principal, "share_link.create", link.id, {"view": view_slug})
            info = self._info(link)
        path = f"/s/{token}" + ("?embed=1" if body.embed else "")
        return ShareCreated(link=info, token=token, path=path)

    async def list_links(self, principal: Principal, view_slug: str) -> list[ShareLinkInfo]:
        view = await self._shareable_view(principal, view_slug)
        async with self._sessions() as session:
            links = (
                await session.scalars(
                    select(ShareLink)
                    .where(ShareLink.view_id == view.id)
                    .order_by(ShareLink.created_at)
                )
            ).all()
        return [self._info(link) for link in links]

    async def revoke(self, principal: Principal, view_slug: str, link_id: uuid.UUID) -> None:
        view = await self._shareable_view(principal, view_slug)
        async with self._sessions.begin() as session:
            link = await session.get(ShareLink, link_id)
            if link is None or link.view_id != view.id:
                raise NotFoundError("unknown share link")
            if link.revoked_at is None:
                link.revoked_at = self._clock()
                self._audit(session, principal, "share_link.revoke", link_id, {"view": view_slug})
        for listener in self._revoked:
            await listener(link_id)

    async def open(
        self, token: str, password: str | None = None, *, record: bool = True
    ) -> ShareAccess:
        """Check a share link and, with `record`, count the visit.

        Raises `NotFoundError` for any dead link (unknown, expired, revoked, view no
        longer public) and `PasswordRequiredError` when the password is missing or wrong.
        """
        key = f"share:{hash_share_token(token)}"
        try:
            self._throttle.check([key])
        except LoginThrottledError as error:
            raise PasswordRequiredError(str(error)) from None
        async with self._sessions.begin() as session:
            link = await session.scalar(
                select(ShareLink).where(ShareLink.token_hash == hash_share_token(token))
            )
            if link is None or self._status(link) != "active":
                raise NotFoundError("unknown or expired share link")
            view = await session.get(View, link.view_id)
            if view is None or view.visibility != "public":
                raise NotFoundError("unknown or expired share link")
            protected = link.password_hash is not None
            if protected and not (password and verify_password(link.password_hash, password)):
                if password:
                    self._throttle.failed([key])
                raise PasswordRequiredError(
                    "wrong password for this link"
                    if password
                    else "this link is password protected"
                )
            if record:
                await session.execute(
                    update(ShareLink)
                    .where(ShareLink.id == link.id)
                    .values(last_access_at=self._clock(), access_count=ShareLink.access_count + 1)
                )
            link_id, view_id, embed = link.id, view.id, link.embed
        found = await self._views.spec_of(view_id)
        if found is None:  # pragma: no cover - deleted in between
            raise NotFoundError("unknown or expired share link")
        return ShareAccess(link_id=link_id, view_id=view_id, spec=found[1], embed=embed)

    async def is_active(self, link_id: uuid.UUID) -> bool:
        async with self._sessions() as session:
            link = await session.get(ShareLink, link_id)
            if link is None or self._status(link) != "active":
                return False
            view = await session.get(View, link.view_id)
        return view is not None and view.visibility == "public"

    # --- internals ---------------------------------------------------------------------

    async def _shareable_view(self, principal: Principal, slug: str) -> View:
        view = await self._views.find(slug)
        if view is None:
            raise NotFoundError(f"unknown view {slug!r}")
        resource = Resource("view", view.id, view.visibility)  # type: ignore[arg-type]
        if access_to(principal, resource) is Access.NONE:
            raise NotFoundError(f"unknown view {slug!r}")
        if not can(principal, "view.share", resource):
            raise ForbiddenError(f"sharing needs admin access to view {slug!r}")
        return view

    def _status(self, link: ShareLink) -> Literal["active", "expired", "revoked"]:
        if link.revoked_at is not None:
            return "revoked"
        if link.expires_at is not None and link.expires_at <= self._clock():
            return "expired"
        return "active"

    def _info(self, link: ShareLink) -> ShareLinkInfo:
        return ShareLinkInfo(
            id=link.id,
            label=link.label,
            embed=link.embed,
            has_password=link.password_hash is not None,
            status=self._status(link),
            expires_at=link.expires_at,
            created_at=link.created_at,
            last_access_at=link.last_access_at,
            access_count=link.access_count,
        )

    def _audit(
        self,
        session: AsyncSession,
        principal: Principal,
        action: str,
        link_id: uuid.UUID,
        details: dict[str, str],
    ) -> None:
        audit.record(
            session,
            workspace_id=self.workspace_id,
            actor_id=principal.user_id,
            action=action,
            resource_type="share_link",
            resource_id=link_id,
            details=details,
        )
