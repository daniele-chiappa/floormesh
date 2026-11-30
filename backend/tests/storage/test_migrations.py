import io
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import CheckConstraint, Connection, inspect, text
from sqlalchemy.ext.asyncio import AsyncEngine

from floormesh.cli import main
from floormesh.storage.database import Base, create_engine
from floormesh.storage.migrate import current_revision, downgrade, head_revision, upgrade
from floormesh.storage.partitions import include_name
from tests.conftest import create_database, drop_database, throwaway_name


async def test_session_database_is_at_head(engine: AsyncEngine) -> None:
    assert await current_revision(engine) == head_revision()


async def test_migrations_match_the_models(engine: AsyncEngine) -> None:
    def diff(connection: Connection) -> list[Any]:
        context = MigrationContext.configure(
            connection, opts={"compare_server_default": True, "include_name": include_name}
        )
        return list(compare_metadata(context, Base.metadata))

    async with engine.connect() as connection:
        differences = await connection.run_sync(diff)

    assert differences == [], "models and migrations differ: write a migration"


async def test_the_default_workspace_exists(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        rows = (await connection.execute(text("SELECT id, name FROM workspaces"))).all()

    assert [tuple(row) for row in rows] == [("default", "Default workspace")]


async def test_migrations_downgrade_and_upgrade_cleanly(admin_database_url: str) -> None:
    name = throwaway_name()
    engine = create_engine(await create_database(admin_database_url, name))
    try:
        await upgrade(engine)
        await downgrade(engine, "base")
        assert await current_revision(engine) is None
        async with engine.connect() as connection:
            result = await connection.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            assert set(result.scalars()) == {"alembic_version"}
        await upgrade(engine)
        assert await current_revision(engine) == head_revision()
    finally:
        await engine.dispose()
        await drop_database(admin_database_url, name)


def test_cli_reports_the_current_revision(
    database_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FLOORMESH_DATABASE_URL", database_url)

    assert main(["db", "current"]) == 0
    assert f"database at {head_revision()}" in capsys.readouterr().out


def test_cli_needs_a_database_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("FLOORMESH_DATABASE_URL", raising=False)

    assert main(["db", "upgrade"]) == 2
    assert "FLOORMESH_DATABASE_URL is not set" in capsys.readouterr().err


async def test_check_constraints_match_the_models(engine: AsyncEngine) -> None:
    """Alembic autogenerate does not compare CHECK constraints, so compare their names here."""

    def names_in_database(connection: Connection) -> set[str]:
        inspector = inspect(connection)
        return {
            check["name"]
            for table in inspector.get_table_names()
            for check in inspector.get_check_constraints(table)
            if check["name"]
        }

    expected = {
        str(constraint.name)
        for table in Base.metadata.sorted_tables
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }
    async with engine.connect() as connection:
        actual = await connection.run_sync(names_in_database)

    assert actual == expected


def test_cli_manages_users(
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    engine: AsyncEngine,  # empties the tables afterwards
) -> None:
    monkeypatch.setenv("FLOORMESH_DATABASE_URL", database_url)
    monkeypatch.setattr("sys.stdin", io.StringIO("correct horse\n"))
    assert main(["users", "create", "Ada", "--admin", "--password-stdin"]) == 0

    monkeypatch.setattr("sys.stdin", io.StringIO("short\n"))
    assert main(["users", "password", "ada", "--password-stdin"]) == 1
    assert main(["users", "list"]) == 0

    output = capsys.readouterr()
    assert "created ada" in output.out
    assert "error: password must be at least 8 characters" in output.err
    assert "ada" in output.out.splitlines()[-1]
    assert "admin" in output.out.splitlines()[-1]
