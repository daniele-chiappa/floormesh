"""Backups of an instance, and restoring them elsewhere (`floormesh.storage.backup`)."""

import io
import json
import tarfile
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from floormesh.auth.directory import Directory
from floormesh.auth.passwords import verify_password
from floormesh.core.types import utc_now
from floormesh.storage.assets import FilesystemAssetStorage
from floormesh.storage.backup import MANIFEST, BackupError, create_backup, restore_backup
from floormesh.storage.database import create_engine, session_factory
from floormesh.storage.migrate import current_revision, head_revision
from floormesh.storage.partitions import create_partitions, day_start, partitions_of
from floormesh.storage.tables import AuditEntry, PositionSample, UserSession
from tests.api.conftest import AppFactory
from tests.conftest import create_database, drop_database, throwaway_name
from tests.live.conftest import EXAMPLES

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


@pytest.fixture
async def elsewhere(admin_database_url: str) -> AsyncIterator[AsyncEngine]:
    """Another database, empty: where a backup is restored."""
    name = throwaway_name()
    url = await create_database(admin_database_url, name)
    engine = create_engine(url)
    yield engine
    await engine.dispose()
    await drop_database(admin_database_url, name)


async def counts(engine: AsyncEngine, tables: list[str]) -> dict[str, int]:
    async with engine.connect() as connection:
        return {
            table: int(await connection.scalar(text(f'SELECT count(*) FROM "{table}"')) or 0)  # noqa: S608
            for table in tables
        }


async def test_an_instance_comes_back_whole_in_another_database(
    running_app: AppFactory, engine: AsyncEngine, elsewhere: AsyncEngine, tmp_path: Path
) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=EXAMPLES) as api:
        await api.login("admin")
        assert (await api.get("/api/maps")).status_code == 200
    # History on two days (two partitions), and a session, which is left out.
    now = utc_now()
    days = [(now - timedelta(days=3)).date(), now.date()]
    async with engine.begin() as connection:
        await create_partitions(connection, "position_history", days)
        await connection.execute(
            insert(PositionSample),
            [
                {"entity_id": "agv-01", "ts": day_start(day) + timedelta(hours=9), "kind": "agv",
                 "floor": "A1", "x": 1.0, "y": 2.0, "z": 0.0, "theta": None, "received_at": now}
                for day in days
            ],
        )  # fmt: skip
    assets = FilesystemAssetStorage(tmp_path / "assets")  # the app's own (running_app)
    stored = {key: await assets.get(key) for key in await assets.keys("")}
    assert stored, "the demo's maps put their sources into the storage"

    archive = io.BytesIO()
    made = await create_backup(engine, assets, archive)
    assert (made.revision, made.assets) == (head_revision(), len(stored))
    tables = [t for t in json.loads(_manifest(archive.getvalue()))["tables"]]
    names = [t["name"] for t in tables]
    assert "sessions" not in names
    [history] = [t for t in tables if t["name"] == "position_history"]
    assert {d.isoformat() for d in days} <= set(history["days"])  # and those made ahead

    target = FilesystemAssetStorage(tmp_path / "restored")
    archive.seek(0)
    restored = await restore_backup(elsewhere, target, archive)
    assert (restored.rows, restored.assets) == (made.rows, made.assets)
    assert await current_revision(elsewhere) == head_revision()
    assert await counts(elsewhere, names) == await counts(engine, names)
    assert {key: await target.get(key) for key in await target.keys("")} == stored
    async with elsewhere.begin() as connection:
        partitions = await partitions_of(connection, "position_history")
        assert sorted(day.isoformat() for day in partitions) == history["days"]
        assert await connection.scalar(select(UserSession.token_hash).limit(1)) is None
        # Sequences go on after the rows loaded.
        await connection.execute(insert(AuditEntry).values(**_audit()))
    users = "SELECT username, password_hash FROM users ORDER BY username"
    async with engine.connect() as a, elsewhere.connect() as b:
        assert (await a.execute(text(users))).all() == (await b.execute(text(users))).all()


async def test_restoring_over_an_instance_needs_replace(
    engine: AsyncEngine, running_app: AppFactory, tmp_path: Path
) -> None:
    async with running_app():
        pass
    assets = FilesystemAssetStorage(tmp_path / "assets")
    await assets.put("left/over.txt", b"from before")
    archive = io.BytesIO()
    await create_backup(engine, FilesystemAssetStorage(tmp_path / "empty"), archive)
    archive.seek(0)
    with pytest.raises(BackupError, match="--replace"):
        await restore_backup(engine, assets, archive)
    archive.seek(0)
    await restore_backup(engine, assets, archive, replace=True)
    assert await assets.keys("") == []  # the storage emptied first
    assert await current_revision(engine) == head_revision()


async def test_what_is_not_a_backup_of_this_version_is_refused(
    elsewhere: AsyncEngine, tmp_path: Path
) -> None:
    assets = FilesystemAssetStorage(tmp_path)
    with pytest.raises(BackupError, match="not a FloorMesh backup"):
        await restore_backup(elsewhere, assets, _archive({"notes.txt": b"hello"}))
    newer = {"format": 1, "version": "9.0.0", "revision": "ffffffffffff",
             "created_at": utc_now().isoformat(), "tables": [], "assets": 0}  # fmt: skip
    with pytest.raises(BackupError, match="newer than this version knows"):
        await restore_backup(elsewhere, assets, _archive({MANIFEST: json.dumps(newer).encode()}))


async def test_a_database_behind_its_migrations_is_not_backed_up(
    admin_database_url: str, tmp_path: Path
) -> None:
    name = throwaway_name()
    url = await create_database(admin_database_url, name)
    engine = create_engine(url)
    try:
        with pytest.raises(BackupError, match="floormesh db upgrade"):
            await create_backup(engine, FilesystemAssetStorage(tmp_path), io.BytesIO())
    finally:
        await engine.dispose()
        await drop_database(admin_database_url, name)


def _manifest(data: bytes) -> str:
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        handle = archive.extractfile(MANIFEST)
        assert handle is not None
        return handle.read().decode()


def _archive(members: dict[str, bytes]) -> io.BytesIO:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    out.seek(0)
    return out


def _audit() -> dict[str, Any]:
    return {"workspace_id": "default", "action": "test.restored", "resource_type": "view",
            "resource_id": None, "details": {}}  # fmt: skip


async def test_a_backup_of_the_previous_version_comes_back_migrated_whole(
    elsewhere: AsyncEngine, tmp_path: Path
) -> None:
    """The backup `old_backup.py` made at an earlier schema: every migration since runs
    on its rows, and nothing is lost."""
    from tests.storage.old_backup import ADA, FIXTURE, REVISION, SOURCE, TEAM

    assets = FilesystemAssetStorage(tmp_path)
    with FIXTURE.open("rb") as source:
        summary = await restore_backup(elsewhere, assets, source)
    assert (summary.revision, summary.rows, summary.assets) == (REVISION, 10, 1)
    assert await current_revision(elsewhere) == head_revision()
    assert await assets.get("maps/plant/source.dxf") == SOURCE
    async with elsewhere.connect() as connection:
        users = (
            await connection.execute(
                text("SELECT username, is_admin, password_change_required FROM users ORDER BY 1")
            )
        ).all()
        assert [tuple(u) for u in users] == [("ada", False, False), ("admin", True, False)]
        member = await connection.scalar(
            text("SELECT user_id FROM team_members WHERE team_id = :team"), {"team": TEAM}
        )
        assert member == ADA
        assert await connection.scalar(text("SELECT count(*) FROM position_history")) == 2
        assert await connection.scalar(text("SELECT count(*) FROM audit_log")) == 1
    # The passwords still work: signing in reads the migrated users.
    directory = Directory(session_factory(elsewhere))
    user = await directory.find_login("ada", "username")
    assert user is not None
    assert verify_password(user.password_hash, "analytical engine")
