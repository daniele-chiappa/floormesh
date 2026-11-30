"""Server-side browser sessions.

The cookie carries a random token; the database stores only its SHA-256, so a
leaked database does not leak usable sessions. A session ends when it is idle
for longer than `idle_timeout`, or `max_age` after sign-in at the latest.
Deleting the row revokes it immediately.
"""

import hashlib
import secrets
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, Final, cast

from sqlalchemy import CursorResult, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.auth.changes import AccessChange, AccessChanges, publish
from floormesh.core.types import utc_now
from floormesh.storage.tables import UserSession

TOUCH_EVERY: Final = timedelta(minutes=1)
"""`last_seen_at` is written at most this often, not on every request."""


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class SessionStore:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        idle_timeout: timedelta = timedelta(hours=12),
        max_age: timedelta = timedelta(days=7),
        clock: Callable[[], datetime] = utc_now,
        changes: AccessChanges | None = None,
    ) -> None:
        self._sessions = sessions
        self.idle_timeout = idle_timeout
        self.max_age = max_age
        self._clock = clock
        self._changes = changes
        """Told of the sessions that end, so that what they hold open closes (DS3)."""

    async def create(
        self, user_id: uuid.UUID, user_agent: str | None = None, *, until: datetime | None = None
    ) -> str:
        """A new session; `until`, an earlier end than `max_age` (a token's, ADR 0034)."""
        token = secrets.token_urlsafe(32)
        now = self._clock()
        end = now + self.max_age if until is None else min(now + self.max_age, until)
        async with self._sessions.begin() as session:
            session.add(
                UserSession(
                    token_hash=hash_token(token),
                    user_id=user_id,
                    created_at=now,
                    expires_at=end,
                    last_seen_at=now,
                    user_agent=(user_agent or "")[:256] or None,
                )
            )
        return token

    async def resolve(self, token: str) -> uuid.UUID | None:
        """The user of a live session, or `None`; expired sessions are deleted."""
        now = self._clock()
        key = hash_token(token)
        async with self._sessions.begin() as session:
            row = await session.get(UserSession, key)
            if row is None:
                return None
            if row.expires_at <= now or row.last_seen_at + self.idle_timeout <= now:
                await session.delete(row)
                return None
            if now - row.last_seen_at >= TOUCH_EVERY:
                row.last_seen_at = now
            return row.user_id

    async def extend(self, token: str, user_id: uuid.UUID, until: datetime) -> datetime | None:
        """Keep a live session of `user_id` at least `until`, never past `max_age` after it
        began (a newer token's, ADR 0034); its end, or `None` when it is not one."""
        now = self._clock()
        async with self._sessions.begin() as session:
            row = await session.get(UserSession, hash_token(token))
            if row is None or row.user_id != user_id or row.expires_at <= now:
                return None
            if row.last_seen_at + self.idle_timeout <= now:
                return None
            row.expires_at = min(row.created_at + self.max_age, max(row.expires_at, until))
            row.last_seen_at = now
            return row.expires_at

    async def rotate(self, token: str) -> str | None:
        """Replace a live session's token (same user, same expiry); `None` if not live."""
        user_id = await self.resolve(token)
        if user_id is None:
            return None
        new_token = secrets.token_urlsafe(32)
        async with self._sessions.begin() as session:
            await session.execute(
                update(UserSession)
                .where(UserSession.token_hash == hash_token(token))
                .values(token_hash=hash_token(new_token), last_seen_at=self._clock())
            )
        return new_token

    async def delete(self, token: str) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                delete(UserSession).where(UserSession.token_hash == hash_token(token))
            )
        await publish(self._changes, AccessChange(credential=token))

    async def delete_for_user(self, user_id: uuid.UUID, *, keep: str | None = None) -> int:
        """End every session of a user, except the one holding `keep`."""
        statement = delete(UserSession).where(UserSession.user_id == user_id)
        if keep is not None:
            statement = statement.where(UserSession.token_hash != hash_token(keep))
        async with self._sessions.begin() as session:
            result = await session.execute(statement)
        await publish(self._changes, AccessChange.of([user_id]))
        return cast(CursorResult[Any], result).rowcount

    async def purge_expired(self) -> int:
        now = self._clock()
        async with self._sessions.begin() as session:
            result = await session.execute(
                delete(UserSession).where(
                    (UserSession.expires_at <= now)
                    | (UserSession.last_seen_at <= now - self.idle_timeout)
                )
            )
        return cast(CursorResult[Any], result).rowcount

    async def count_for_user(self, user_id: uuid.UUID) -> int:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(UserSession.token_hash).where(UserSession.user_id == user_id)
            )
            return len(rows.all())
