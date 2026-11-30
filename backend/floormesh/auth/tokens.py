"""API tokens: credentials for machines (ADR 0031).

A token is `fmt_` and 43 random characters, sent as `Authorization: Bearer ...` on
REST, GraphQL and the WebSocket. Only its SHA-256 is stored. Its bearer acts as the
token's own service account (a user that never signs in, so that the audit log and
everything else that records who did something has someone to name), with what the
token grants: an access level on all or on selected maps and views, and permissions,
the way a team would. Nothing else: a service account is no member of the workspace,
so what is shared with the workspace is not shared with it.
"""

import re
import secrets
import unicodedata
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Final

import structlog
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.auth.access import (
    CREATE_PERMISSIONS,
    KNOWN_PERMISSIONS,
    Access,
    Principal,
    TeamGrant,
)
from floormesh.auth.changes import AccessChange, AccessChanges, publish
from floormesh.auth.directory import DEFAULT_WORKSPACE, DirectoryError, NotFoundError
from floormesh.auth.models import (
    ApiTokenCreate,
    ApiTokenCreated,
    ApiTokenInfo,
    ResourceRef,
    UserRef,
)
from floormesh.auth.sessions import hash_token
from floormesh.core.types import utc_now
from floormesh.storage import audit
from floormesh.storage.tables import ApiToken, ApiTokenResource, Map, User, View

log = structlog.get_logger(__name__)

PREFIX: Final = "fmt_"
"""What API tokens start with: tells them from session tokens, and secret scanners
what they are."""

SHOWN: Final = 12
"""Characters of the secret kept to tell tokens apart (`fmt_` and 8 random ones)."""

TOUCH_EVERY: Final = timedelta(minutes=1)
"""`last_used_at` is written at most this often, not on every request."""


def is_api_token(credential: str) -> bool:
    return credential.startswith(PREFIX)


class TokenStore:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        workspace_id: str = DEFAULT_WORKSPACE,
        clock: Callable[[], datetime] = utc_now,
        changes: AccessChanges | None = None,
    ) -> None:
        self._sessions = sessions
        self.workspace_id = workspace_id
        self._clock = clock
        self._changes = changes
        self._touched: dict[uuid.UUID, datetime] = {}

    async def create(self, request: ApiTokenCreate, *, actor: uuid.UUID) -> ApiTokenCreated:
        """A new token and its service account; the secret is in the result only."""
        permissions = sorted(set(request.permissions))
        if unknown := [p for p in permissions if p not in KNOWN_PERMISSIONS]:
            raise DirectoryError(f"unknown permission(s) {', '.join(unknown)}")
        if creating := [p for p in permissions if p in CREATE_PERMISSIONS]:
            raise DirectoryError(f"a token creates no maps or views ({', '.join(creating)})")
        if request.expires_at is not None and request.expires_at <= self._clock():
            raise DirectoryError("expires_at is in the past")
        resources = sorted(set(request.resources), key=lambda r: (r.type, str(r.id)))
        if request.includes_all and resources:
            raise DirectoryError("a token on every map and view lists no resources")
        secret = PREFIX + secrets.token_urlsafe(32)
        base = f"token-{_slug(request.name)}"
        for attempt in range(1, 100):
            suffix = f"-{attempt}" if attempt > 1 else ""
            username = base[: 64 - len(suffix)] + suffix
            try:
                async with self._sessions.begin() as session:
                    if await session.scalar(select(User.id).where(User.username == username)):
                        continue
                    await self._check_resources(session, resources)
                    account = User(
                        username=username,
                        display_name=request.name,
                        password_hash=None,
                        is_service=True,
                    )
                    session.add(account)
                    await session.flush()
                    token = ApiToken(
                        workspace_id=self.workspace_id,
                        user_id=account.id,
                        name=request.name,
                        token_hash=hash_token(secret),
                        prefix=secret[:SHOWN],
                        access=request.access,
                        includes_all=request.includes_all,
                        permissions=permissions,
                        created_by=actor,
                        expires_at=request.expires_at,
                    )
                    session.add(token)
                    await session.flush()
                    session.add_all(
                        ApiTokenResource(token_id=token.id, resource_type=r.type, resource_id=r.id)
                        for r in resources
                    )
                    details = request.model_dump(mode="json", exclude={"resources"})
                    details |= {
                        "permissions": permissions,
                        "resources": [r.model_dump(mode="json") for r in resources],
                    }
                    self._audit(session, actor, "token.create", token.id, details)
            except IntegrityError:
                continue  # the username was taken meanwhile
            return ApiTokenCreated(token=await self.get(token.id), secret=secret)
        raise DirectoryError(f"no free username like {base!r}")

    async def list_tokens(self) -> list[ApiTokenInfo]:
        async with self._sessions() as session:
            ids = await session.scalars(
                select(ApiToken.id)
                .where(ApiToken.workspace_id == self.workspace_id)
                .order_by(ApiToken.created_at.desc())
            )
            return [await self._info(session, token_id) for token_id in ids.all()]

    async def get(self, token_id: uuid.UUID) -> ApiTokenInfo:
        async with self._sessions() as session:
            return await self._info(session, token_id)

    async def revoke(self, token_id: uuid.UUID, *, actor: uuid.UUID) -> ApiTokenInfo:
        """The token stops working, for good; its service account is deactivated."""
        async with self._sessions.begin() as session:
            token = await self._token(session, token_id)
            if token.revoked_at is None:
                token.revoked_at = self._clock()
                await session.execute(
                    update(User).where(User.id == token.user_id).values(is_active=False)
                )
                self._audit(session, actor, "token.revoke", token.id, {"name": token.name})
            account = token.user_id
        self._touched.pop(token_id, None)
        await publish(self._changes, AccessChange.of([account]))
        return await self.get(token_id)

    async def principal(self, secret: str) -> Principal | None:
        """Who the bearer of `secret` is, while the token is good; `None` otherwise."""
        if not is_api_token(secret):
            return None
        now = self._clock()
        async with self._sessions() as session:
            row = (
                await session.execute(
                    select(ApiToken, User)
                    .join(User, User.id == ApiToken.user_id)
                    .where(
                        ApiToken.token_hash == hash_token(secret),
                        ApiToken.revoked_at.is_(None),
                        User.is_active,
                    )
                )
            ).first()
            if row is None:
                return None
            token, account = row
            if token.expires_at is not None and token.expires_at <= now:
                return None
            resources = (
                await session.execute(
                    select(ApiTokenResource.resource_type, ApiTokenResource.resource_id).where(
                        ApiTokenResource.token_id == token.id
                    )
                )
            ).all()
        await self._touch(token.id, now)
        grant = TeamGrant(
            team_id=token.id,
            name=f"token {token.name}",
            access=Access.parse(token.access),
            includes_all=token.includes_all,
            permissions=frozenset(token.permissions),
            resources=frozenset((kind, resource_id) for kind, resource_id in resources),  # type: ignore[misc]
        )
        return Principal(
            user_id=account.id,
            username=account.username,
            display_name=account.display_name,
            is_member=False,
            has_password=False,
            teams=(grant,),
        )

    async def _touch(self, token_id: uuid.UUID, now: datetime) -> None:
        last = self._touched.get(token_id)
        if last is not None and now - last < TOUCH_EVERY:
            return
        self._touched[token_id] = now
        async with self._sessions.begin() as session:
            await session.execute(
                update(ApiToken).where(ApiToken.id == token_id).values(last_used_at=now)
            )

    async def _check_resources(self, session: AsyncSession, resources: list[ResourceRef]) -> None:
        for resource in resources:
            table = Map if resource.type == "map" else View
            found = await session.scalar(
                select(table.id).where(
                    table.id == resource.id, table.workspace_id == self.workspace_id
                )
            )
            if found is None:
                raise DirectoryError(f"no {resource.type} {resource.id}")

    async def _token(self, session: AsyncSession, token_id: uuid.UUID) -> ApiToken:
        token = await session.get(ApiToken, token_id)
        if token is None or token.workspace_id != self.workspace_id:
            raise NotFoundError(f"unknown token {token_id}")
        return token

    async def _info(self, session: AsyncSession, token_id: uuid.UUID) -> ApiTokenInfo:
        token = await self._token(session, token_id)
        account = await session.get(User, token.user_id)
        creator = await session.get(User, token.created_by) if token.created_by else None
        resources = (
            await session.execute(
                select(ApiTokenResource.resource_type, ApiTokenResource.resource_id)
                .where(ApiTokenResource.token_id == token.id)
                .order_by(ApiTokenResource.resource_type, ApiTokenResource.resource_id)
            )
        ).all()
        if account is None:  # the token's own: deleted with it
            raise NotFoundError(f"unknown token {token_id}")
        return ApiTokenInfo(
            id=token.id,
            name=token.name,
            prefix=token.prefix,
            access=token.access,  # type: ignore[arg-type]
            includes_all=token.includes_all,
            resources=tuple(ResourceRef(type=kind, id=rid) for kind, rid in resources),  # type: ignore[arg-type]
            permissions=tuple(token.permissions),  # type: ignore[arg-type]
            account=_ref(account),
            created_by=_ref(creator) if creator else None,
            created_at=token.created_at,
            expires_at=token.expires_at,
            last_used_at=token.last_used_at,
            revoked_at=token.revoked_at,
        )

    def _audit(
        self,
        session: AsyncSession,
        actor: uuid.UUID | None,
        action: str,
        token_id: uuid.UUID,
        details: dict[str, object],
    ) -> None:
        audit.record(
            session,
            workspace_id=self.workspace_id,
            actor_id=actor,
            action=action,
            resource_type="token",
            resource_id=token_id,
            details=details,
        )


def _ref(user: User) -> UserRef:
    return UserRef(id=user.id, username=user.username, display_name=user.display_name)


def _slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name).strip("-")[:50] or "api"
