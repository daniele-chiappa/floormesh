"""Shared fixtures.

Tests that need PostgreSQL, S3 or MQTT use the services named by
`FLOORMESH_TEST_DATABASE_URL` (a URL to a maintenance database such as
`postgres`), `FLOORMESH_TEST_S3_ENDPOINT` (with
`FLOORMESH_TEST_S3_ACCESS_KEY` / `FLOORMESH_TEST_S3_SECRET_KEY`) and
`FLOORMESH_TEST_MQTT_HOST` (and `FLOORMESH_TEST_MQTT_PORT`). Without them those tests are
skipped, unless `FLOORMESH_REQUIRE_TEST_SERVICES` is set (as in the dev
container and CI), which turns a missing service into a failure.
"""

import asyncio
import os
import secrets
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager

import pytest
from argon2 import PasswordHasher
from hypothesis import HealthCheck, settings
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from floormesh.auth import passwords
from floormesh.connectors.mqtt import BrokerConfig
from floormesh.storage.assets import S3AssetStorage
from floormesh.storage.database import Base, create_engine, session_factory
from floormesh.storage.migrate import upgrade
from tests.support import FakeClock

# The suite runs on shared machines (the development LXC, the CI runner): how fast
# Hypothesis draws its inputs is not what its tests check, and a busy machine made a
# draw take seconds (CI, 2026-09-30).
settings.register_profile("floormesh", deadline=None, suppress_health_check=[HealthCheck.too_slow])
settings.load_profile("floormesh")


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture(autouse=True)
def _no_capacity_measure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Measuring the capacity takes about a second at every start (ADR-0033): the tests of
    the measure ask for it."""
    monkeypatch.setenv("FLOORMESH_CAPACITY_CHECK", "false")


@pytest.fixture(autouse=True)
def _cheap_password_hashing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Production Argon2 parameters cost tens of milliseconds per hash; tests need speed only."""
    monkeypatch.setattr(
        passwords, "_hasher", PasswordHasher(time_cost=1, memory_cost=64, parallelism=1)
    )


@pytest.fixture(autouse=True)
def _isolate_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's or container's FLOORMESH_* configuration out of the tests."""
    for name in list(os.environ):
        if name.startswith("FLOORMESH_") and not name.startswith(
            ("FLOORMESH_TEST_", "FLOORMESH_REQUIRE_TEST_SERVICES")
        ):
            monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def _map_jobs_here(_isolate_settings: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Map jobs in the backend's own process: one each would add a second to every build.
    The tests of the processes ask for them (tests/mapping/test_jobs.py)."""
    monkeypatch.setenv("FLOORMESH_BUILD_WORKERS", "0")


def require_service(variable: str) -> str:
    value = os.environ.get(variable)
    if value:
        return value
    message = f"{variable} is not set"
    if os.environ.get("FLOORMESH_REQUIRE_TEST_SERVICES"):
        pytest.fail(message)
    pytest.skip(message)


# --- PostgreSQL ------------------------------------------------------------------


async def create_database(admin_url: str, name: str) -> str:
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            await connection.execute(text(f'CREATE DATABASE "{name}"'))
    finally:
        await engine.dispose()
    return make_url(admin_url).set(database=name).render_as_string(hide_password=False)


async def drop_database(admin_url: str, name: str) -> None:
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            await connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    finally:
        await engine.dispose()


def throwaway_name() -> str:
    return f"floormesh_test_{secrets.token_hex(4)}"


@pytest.fixture(scope="session")
def admin_database_url() -> str:
    return require_service("FLOORMESH_TEST_DATABASE_URL")


@pytest.fixture(scope="session")
def database_url(admin_database_url: str) -> Iterator[str]:
    """A throwaway database migrated to head, shared by the whole session."""
    name = throwaway_name()

    async def setup() -> str:
        url = await create_database(admin_database_url, name)
        engine = create_engine(url)
        try:
            await upgrade(engine)
        finally:
            await engine.dispose()
        return url

    url = asyncio.run(setup())
    yield url
    asyncio.run(drop_database(admin_database_url, name))


@pytest.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    """Engine on the session database; every table is emptied after the test."""
    engine = create_engine(database_url)
    yield engine
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables if t.name != "workspaces")
    async with engine.begin() as connection:
        await connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        await connection.execute(text("DELETE FROM workspaces WHERE id <> 'default'"))
    await engine.dispose()


@pytest.fixture
def sessions(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return session_factory(engine)


# --- S3 ----------------------------------------------------------------------------


@asynccontextmanager
async def throwaway_bucket() -> AsyncIterator[S3AssetStorage]:
    """A fresh bucket on the test S3 service, deleted with its content afterwards."""
    storage = S3AssetStorage(
        bucket=f"floormesh-test-{secrets.token_hex(4)}",
        endpoint=require_service("FLOORMESH_TEST_S3_ENDPOINT"),
        access_key=os.environ.get("FLOORMESH_TEST_S3_ACCESS_KEY"),
        secret_key=os.environ.get("FLOORMESH_TEST_S3_SECRET_KEY"),
    )
    await storage.open()
    try:
        yield storage
    finally:
        for key in await storage.keys():
            await storage.delete(key)
        await storage.client.delete_bucket(Bucket=storage.bucket)
        await storage.close()


@pytest.fixture
async def s3_storage() -> AsyncIterator[S3AssetStorage]:
    async with throwaway_bucket() as storage:
        yield storage


# --- MQTT ------------------------------------------------------------------------


@pytest.fixture
def mqtt_broker() -> BrokerConfig:
    """The test broker. Tests use topics of their own, so they can share it."""
    host = require_service("FLOORMESH_TEST_MQTT_HOST")
    return BrokerConfig(host=host, port=int(os.environ.get("FLOORMESH_TEST_MQTT_PORT", "1883")))
