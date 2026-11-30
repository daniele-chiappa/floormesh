"""Make the backup of an earlier version that `test_backup.py` restores into the current
one (whose migrations then bring it up to date). Run it only to make that fixture again:

    docker compose run --rm tools bash -c 'cd backend && uv run python -m tests.storage.old_backup'

It needs the test database server (`FLOORMESH_TEST_DATABASE_URL`, as the tests do).
"""

import asyncio
import os
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from floormesh.auth.passwords import hash_password
from floormesh.storage.assets import FilesystemAssetStorage
from floormesh.storage.backup import create_backup
from floormesh.storage.database import create_engine
from floormesh.storage.migrate import upgrade
from floormesh.storage.partitions import create_partitions, day_start
from floormesh.storage.tables import (
    AuditEntry,
    Membership,
    PositionSample,
    Team,
    TeamMember,
    User,
)
from tests.conftest import create_database, drop_database, throwaway_name

REVISION: Final = "a7d3e9c41f20"
"""Release 0.17.0's schema: the next release's migrations must bring it up to date."""

FIXTURE: Final = Path(__file__).parent / "data" / f"backup-{REVISION}.tgz"

ADMIN: Final = uuid.UUID("01a0e000-0000-7000-8000-000000000001")
ADA: Final = uuid.UUID("01a0e000-0000-7000-8000-000000000002")
TEAM: Final = uuid.UUID("01a0e000-0000-7000-8000-000000000003")
DAY: Final = datetime(2026, 9, 28, tzinfo=UTC)
SOURCE: Final = b"0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n"  # a (tiny) DXF


async def fill(engine: AsyncEngine) -> None:
    """What an instance of that version held, in the columns it had."""
    async with engine.begin() as connection:
        await connection.execute(
            insert(User),
            [
                {"id": ADMIN, "username": "admin", "email": "admin@floormesh.local",
                 "display_name": "Administrator", "password_hash": hash_password("segreta"),
                 "is_admin": True},
                {"id": ADA, "username": "ada", "email": "ada@example.com",
                 "display_name": "Ada", "password_hash": hash_password("analytical engine"),
                 "is_admin": False},
            ],
        )  # fmt: skip
        await connection.execute(
            insert(Membership), [{"workspace_id": "default", "user_id": u} for u in (ADMIN, ADA)]
        )
        await connection.execute(
            insert(Team).values(
                id=TEAM, workspace_id="default", name="Line 3", access="read", permissions=[]
            )
        )
        await connection.execute(insert(TeamMember).values(team_id=TEAM, user_id=ADA))
        await connection.execute(
            insert(AuditEntry).values(
                workspace_id="default", actor_id=ADMIN, action="user.create",
                resource_type="user", resource_id=str(ADA), details={"username": "ada"},
            )
        )  # fmt: skip
        await create_partitions(connection, "position_history", [DAY.date()])
        await connection.execute(
            insert(PositionSample),
            [
                {"entity_id": "agv-01", "ts": day_start(DAY.date()) + timedelta(minutes=m),
                 "kind": "agv", "floor": "A1", "x": float(m), "y": 2.0, "z": 0.0,
                 "theta": None, "received_at": DAY}
                for m in (1, 2)
            ],
        )  # fmt: skip


async def main() -> None:
    admin_url = os.environ["FLOORMESH_TEST_DATABASE_URL"]
    name = throwaway_name()
    engine = create_engine(await create_database(admin_url, name))
    try:
        await upgrade(engine, REVISION)
        await fill(engine)
        with tempfile.TemporaryDirectory() as root:
            assets = FilesystemAssetStorage(Path(root))
            await assets.put("maps/plant/source.dxf", SOURCE)
            FIXTURE.parent.mkdir(exist_ok=True)
            with FIXTURE.open("wb") as out:
                summary = await create_backup(engine, assets, out, at=REVISION)
        print(f"{FIXTURE}: {summary.rows} rows, {summary.assets} assets")
    finally:
        await engine.dispose()
        await drop_database(admin_url, name)


if __name__ == "__main__":
    asyncio.run(main())
