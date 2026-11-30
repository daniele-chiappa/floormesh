import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.auth.directory import Directory
from floormesh.auth.sessions import SessionStore, hash_token
from floormesh.storage.tables import UserSession
from tests.support import FakeClock

Sessions = async_sessionmaker[AsyncSession]


async def make_user(sessions: Sessions) -> uuid.UUID:
    info = await Directory(sessions).create_user(username="ada", password="correct horse")
    return info.id


def store(sessions: Sessions, clock: FakeClock) -> SessionStore:
    return SessionStore(
        sessions, idle_timeout=timedelta(hours=1), max_age=timedelta(hours=8), clock=clock
    )


async def test_tokens_resolve_and_only_their_hash_is_stored(
    sessions: Sessions, clock: FakeClock
) -> None:
    user_id = await make_user(sessions)
    token = await store(sessions, clock).create(user_id, "Firefox" * 100)

    assert await store(sessions, clock).resolve(token) == user_id
    assert await store(sessions, clock).resolve("not-a-token") is None
    async with sessions() as session:
        [row] = (await session.scalars(select(UserSession))).all()
    assert row.token_hash == hash_token(token) != token
    assert row.user_agent is not None
    assert len(row.user_agent) == 256


async def test_idle_sessions_expire(sessions: Sessions, clock: FakeClock) -> None:
    user_id = await make_user(sessions)
    sessions_store = store(sessions, clock)
    token = await sessions_store.create(user_id)

    clock.advance(50 * 60)
    assert await sessions_store.resolve(token) == user_id  # activity extends the session
    clock.advance(50 * 60)
    assert await sessions_store.resolve(token) == user_id
    clock.advance(61 * 60)
    assert await sessions_store.resolve(token) is None
    assert await sessions_store.count_for_user(user_id) == 0  # expired sessions are deleted


async def test_sessions_end_at_max_age_despite_activity(
    sessions: Sessions, clock: FakeClock
) -> None:
    user_id = await make_user(sessions)
    sessions_store = store(sessions, clock)
    token = await sessions_store.create(user_id)

    for _ in range(8):  # 7 h 20 min of steady activity: still alive
        clock.advance(55 * 60)
        assert await sessions_store.resolve(token) == user_id
    clock.advance(55 * 60)  # 8 h 15 min after sign-in: past max_age

    assert await sessions_store.resolve(token) is None


async def test_rotate_replaces_the_token(sessions: Sessions, clock: FakeClock) -> None:
    user_id = await make_user(sessions)
    sessions_store = store(sessions, clock)
    token = await sessions_store.create(user_id)

    new_token = await sessions_store.rotate(token)

    assert new_token is not None
    assert await sessions_store.resolve(token) is None
    assert await sessions_store.resolve(new_token) == user_id
    assert await sessions_store.rotate("unknown") is None


async def test_delete_for_user_can_keep_the_current_session(
    sessions: Sessions, clock: FakeClock
) -> None:
    user_id = await make_user(sessions)
    sessions_store = store(sessions, clock)
    kept, *others = [await sessions_store.create(user_id) for _ in range(3)]

    assert await sessions_store.delete_for_user(user_id, keep=kept) == 2
    assert await sessions_store.resolve(kept) == user_id
    assert [await sessions_store.resolve(t) for t in others] == [None, None]


async def test_purge_removes_expired_sessions(sessions: Sessions, clock: FakeClock) -> None:
    user_id = await make_user(sessions)
    sessions_store = store(sessions, clock)
    await sessions_store.create(user_id)
    clock.advance(2 * 3600)
    await sessions_store.create(user_id)

    assert await sessions_store.purge_expired() == 1
    assert await sessions_store.count_for_user(user_id) == 1
