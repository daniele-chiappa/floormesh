"""Alembic environment.

Migrations run on an existing connection when one is handed over in
`config.attributes["connection"]` (see floormesh.storage.migrate), which lets
async code run them inside its own event loop. Otherwise, as for the Alembic
command line, this module connects to `config.attributes["url"]` or to
`FLOORMESH_DATABASE_URL`.
"""

import asyncio

from alembic import context
from sqlalchemy import Connection, pool
from sqlalchemy.ext.asyncio import create_async_engine

from floormesh.settings import Settings
from floormesh.storage import tables  # noqa: F401  (registers the tables)
from floormesh.storage.database import Base
from floormesh.storage.partitions import include_name

config = context.config
target_metadata = Base.metadata


def _url() -> str:
    if url := config.attributes.get("url"):
        return str(url)
    if (secret := Settings().database_url) is None:
        raise RuntimeError("set FLOORMESH_DATABASE_URL to run migrations")
    return secret.get_secret_value()


def _configure(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_server_default=True,
        transaction_per_migration=True,
        include_name=include_name,
    )


def _run(connection: Connection) -> None:
    _configure(connection)
    with context.begin_transaction():
        context.run_migrations()


async def _run_async() -> None:
    engine = create_async_engine(_url(), poolclass=pool.NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
elif (connection := config.attributes.get("connection")) is not None:
    _run(connection)
else:
    asyncio.run(_run_async())
