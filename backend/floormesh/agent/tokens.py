"""Delegated tokens (ADR-0071, ADR-0072): the agent acts with one as the person who talks
with it, on `/mcp` only: in a map's editor on that map alone, in a live view reading that
view and its maps.

A token is `fma_` and 43 random characters, made for one session of a conversation; only
its SHA-256 is kept. Its bearer's access is worked out again at every request from the
person's own (their teams, their collaborations, the map's visibility), capped at
`write` on a map: the agent edits, publishes and rolls back as the person may, and never
manages the map (deletion, visibility, collaborators). On a view it is capped at `read`,
and gives no permission: the agent sees people as anyone who opens the view does, never by
name through `persons:full`. A person taken out of a team, deactivated or asked for a new
password loses the agent at its next call.
"""

import secrets
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.auth.access import (
    Access,
    Principal,
    Resource,
    ResourceType,
    TeamGrant,
    access_to,
)
from floormesh.auth.directory import Directory
from floormesh.auth.sessions import hash_token
from floormesh.core.types import utc_now
from floormesh.storage.tables import AgentToken, Map, View
from floormesh.views.views import spec_of_row

PREFIX: Final = "fma_"
"""What delegated tokens start with: tells them from API tokens (`fmt_`) and sessions."""

LIFETIME: Final = timedelta(hours=12)
"""How long a token lasts at most: a session of the agent ends sooner, and revokes it."""

TOUCH_EVERY: Final = timedelta(minutes=1)
"""`last_used_at` is written at most this often, not on every call."""

CEILING: Final = Access.WRITE
"""The most a delegated token gives on a map: never `admin`, which manages and deletes it."""

VIEW_CEILING: Final = Access.READ
"""The most it gives on a view and on its maps: the agent in a view only reads."""


def is_agent_token(credential: str) -> bool:
    return credential.startswith(PREFIX)


class AgentTokens:
    """Make, check and revoke the agent's delegated tokens."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        directory: Directory,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._sessions = sessions
        self._directory = directory
        self._clock = clock
        self._touched: dict[uuid.UUID, datetime] = {}

    async def issue(
        self,
        *,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        map_id: uuid.UUID | None = None,
        view_id: uuid.UUID | None = None,
        lifetime: timedelta = LIFETIME,
    ) -> str:
        """A token for a session of `conversation_id`, on a map or on a view: the secret,
        which is never kept."""
        if (map_id is None) == (view_id is None):
            raise ValueError("a delegated token is on a map or on a view, one of the two")
        secret = PREFIX + secrets.token_urlsafe(32)
        async with self._sessions.begin() as session:
            session.add(
                AgentToken(
                    token_hash=hash_token(secret),
                    user_id=user_id,
                    map_id=map_id,
                    view_id=view_id,
                    conversation_id=conversation_id,
                    expires_at=self._clock() + min(lifetime, LIFETIME),
                )
            )
        return secret

    async def principal(self, secret: str) -> Principal | None:
        """Who the bearer of `secret` acts as, while the token is good and the person may
        still reach its map, or read its view; `None` otherwise."""
        if not is_agent_token(secret):
            return None
        now = self._clock()
        async with self._sessions() as session:
            token = await session.scalar(
                select(AgentToken).where(
                    AgentToken.token_hash == hash_token(secret),
                    AgentToken.revoked_at.is_(None),
                )
            )
            if token is None or token.expires_at <= now:
                return None
            person = await self._directory.principal(token.user_id)
            if person is None or person.password_change_required:
                return None
            if token.map_id is not None:
                site = await session.get(Map, token.map_id)
                reach = _on_map(person, site) if site is not None else None
            else:
                view = await session.get(View, token.view_id)
                reach = await _on_view(session, person, view) if view is not None else None
        if reach is None:
            return None
        access, resources = reach
        await self._touch(token.id, now)
        grant = TeamGrant(
            team_id=token.id,
            name="the agent's conversation",
            access=access,
            resources=resources,
        )
        return Principal(
            user_id=person.user_id,
            username=person.username,
            display_name=person.display_name,
            email=person.email,
            is_member=False,
            has_password=False,
            teams=(grant,),
            agent_conversation=token.conversation_id,
        )

    async def revoke(self, conversation_id: uuid.UUID) -> int:
        """Revoke the conversation's tokens still good: how many."""
        async with self._sessions.begin() as session:
            result = await session.execute(
                update(AgentToken)
                .where(
                    AgentToken.conversation_id == conversation_id,
                    AgentToken.revoked_at.is_(None),
                )
                .values(revoked_at=self._clock())
            )
        return result.rowcount or 0  # type: ignore[attr-defined]

    async def _touch(self, token_id: uuid.UUID, now: datetime) -> None:
        last = self._touched.get(token_id)
        if last is not None and now - last < TOUCH_EVERY:
            return
        self._touched[token_id] = now
        async with self._sessions.begin() as session:
            await session.execute(
                update(AgentToken).where(AgentToken.id == token_id).values(last_used_at=now)
            )


type Reach = tuple[Access, frozenset[tuple[ResourceType, uuid.UUID]]]
"""What a delegated token gives, and on what."""


def _on_map(person: Principal, site: Map) -> Reach | None:
    """The person's access to the map, up to `write`."""
    resource = Resource("map", site.id, site.visibility)  # type: ignore[arg-type]
    access = min(access_to(person, resource), CEILING)
    return (access, frozenset({("map", site.id)})) if access != Access.NONE else None


async def _on_view(session: AsyncSession, person: Principal, view: View) -> Reach | None:
    """`read` on the view, if the person may read it, and on those of its maps they may."""
    resource = Resource("view", view.id, view.visibility)  # type: ignore[arg-type]
    if access_to(person, resource) == Access.NONE:
        return None
    spec = spec_of_row(view)
    if not spec.agent:
        return None  # turned off in the view since: no call more
    slugs = spec.maps
    sites = await session.scalars(
        select(Map).where(Map.workspace_id == view.workspace_id, Map.slug.in_(slugs))
    )
    readable: set[tuple[ResourceType, uuid.UUID]] = {
        ("map", site.id)
        for site in sites
        if access_to(person, Resource("map", site.id, site.visibility))  # type: ignore[arg-type]
        != Access.NONE
    }
    return VIEW_CEILING, frozenset({("view", view.id), *readable})
