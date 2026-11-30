"""Asset Administration Shells in the database (ADR-0049): `asset_shells`."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.storage import audit
from floormesh.storage.tables import AssetShellRow


@dataclass(frozen=True, slots=True)
class StoredShell:
    id: str
    id_short: str | None
    global_asset_id: str | None
    source: str
    environment: dict[str, Any]
    files: list[dict[str, Any]]
    updated_at: datetime


def _stored(row: AssetShellRow) -> StoredShell:
    return StoredShell(
        row.id,
        row.id_short,
        row.global_asset_id,
        row.source,
        row.environment,
        row.files,
        row.updated_at,
    )


class ShellStore:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], *, workspace_id: str = "default"
    ) -> None:
        self._sessions = sessions
        self.workspace_id = workspace_id

    async def all(self) -> list[StoredShell]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(AssetShellRow)
                .where(AssetShellRow.workspace_id == self.workspace_id)
                .order_by(AssetShellRow.id)
            )
            return [_stored(row) for row in rows]

    async def get(self, shell_id: str) -> StoredShell | None:
        async with self._sessions() as session:
            row = await session.get(AssetShellRow, (self.workspace_id, shell_id))
            return _stored(row) if row is not None else None

    async def of_asset(self, global_asset_id: str) -> StoredShell | None:
        """The shell of an asset (the latest, should two say they are)."""
        async with self._sessions() as session:
            row = await session.scalar(
                select(AssetShellRow)
                .where(
                    AssetShellRow.workspace_id == self.workspace_id,
                    AssetShellRow.global_asset_id == global_asset_id,
                )
                .order_by(AssetShellRow.updated_at.desc())
                .limit(1)
            )
            return _stored(row) if row is not None else None

    async def put(
        self,
        shells: Sequence[StoredShell],
        actor: uuid.UUID | None,
        action: str,
    ) -> None:
        """Add or replace shells, audited together."""
        async with self._sessions.begin() as session:
            await self._upsert(session, shells, actor)
            audit.record(
                session,
                workspace_id=self.workspace_id,
                actor_id=actor,
                action=action,
                resource_type="asset_shell",
                details={"shells": [s.id for s in shells]},
            )

    async def sync(self, source: str, shells: Sequence[StoredShell]) -> list[str]:
        """Make `source`'s shells these: add or replace them, delete the others it gave
        before. Audited when some were deleted; the ids of those are returned."""
        async with self._sessions.begin() as session:
            await self._upsert(session, shells, None)
            gone = list(
                await session.scalars(
                    delete(AssetShellRow)
                    .where(
                        AssetShellRow.workspace_id == self.workspace_id,
                        AssetShellRow.source == source,
                        AssetShellRow.id.not_in([s.id for s in shells]),
                    )
                    .returning(AssetShellRow.id)
                )
            )
            if gone:
                audit.record(
                    session,
                    workspace_id=self.workspace_id,
                    actor_id=None,
                    action="asset_shell.sync",
                    resource_type="asset_shell",
                    details={"source": source, "deleted": sorted(gone)},
                )
            return sorted(gone)

    async def _upsert(
        self, session: AsyncSession, shells: Sequence[StoredShell], actor: uuid.UUID | None
    ) -> None:
        for shell in shells:
            values = {
                "workspace_id": self.workspace_id,
                "id": shell.id,
                "id_short": shell.id_short,
                "global_asset_id": shell.global_asset_id,
                "source": shell.source,
                "environment": shell.environment,
                "files": shell.files,
                "created_by": actor,
            }
            statement = insert(AssetShellRow).values(values)
            await session.execute(
                statement.on_conflict_do_update(
                    index_elements=[AssetShellRow.workspace_id, AssetShellRow.id],
                    set_={
                        k: statement.excluded[k]
                        for k in ("id_short", "global_asset_id", "source", "environment", "files")
                    }
                    | {"updated_at": func.now()},
                )
            )

    async def delete(self, shell_id: str, actor: uuid.UUID | None) -> StoredShell | None:
        async with self._sessions.begin() as session:
            row = await session.get(AssetShellRow, (self.workspace_id, shell_id))
            if row is None:
                return None
            gone = _stored(row)
            await session.execute(
                delete(AssetShellRow).where(
                    AssetShellRow.workspace_id == self.workspace_id,
                    AssetShellRow.id == shell_id,
                )
            )
            audit.record(
                session,
                workspace_id=self.workspace_id,
                actor_id=actor,
                action="asset_shell.delete",
                resource_type="asset_shell",
                resource_id=shell_id,
            )
            return gone
