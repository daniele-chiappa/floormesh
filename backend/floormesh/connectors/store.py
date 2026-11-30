"""Connector instances in the database (ADR 0032).

Each instance is kept as written (a `ConnectorInstance`: its secrets are references)
with a revision for optimistic locking and who manages it: `database` (made or taken
over in FloorMesh) or `file` (`FLOORMESH_CONNECTORS_FILE`'s, written at every start by
`sync_file` and read-only otherwise). Every change is audited with the definition,
which holds no secret. What may be written, and by whom, is `ConnectorService`'s.
"""

import uuid
from dataclasses import dataclass, field
from typing import Literal

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.connectors.manager import ConnectorInstance, ConnectorsFile
from floormesh.core.model import ContractModel
from floormesh.core.types import UtcDatetime
from floormesh.storage import audit
from floormesh.storage.tables import ConnectorInstanceRow
from floormesh.views.errors import ConflictError, NotFoundError, StaleRevisionError

log = structlog.get_logger(__name__)

type ManagedBy = Literal["file", "database"]


class ConnectorInstanceInfo(ContractModel):
    """A connector instance as written, and who manages it."""

    definition: ConnectorInstance
    managed_by: ManagedBy
    """`file`: `FLOORMESH_CONNECTORS_FILE`'s, read-only until it is taken over."""

    revision: int
    created_at: UtcDatetime
    updated_at: UtcDatetime


@dataclass(frozen=True, slots=True)
class SyncReport:
    """What reading the connectors file changed in the database."""

    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)
    """Ids the file has, managed in the database (taken over, or made there)."""


class FileManagedError(ConflictError):
    """The instance is the connectors file's: change the file, or take it over."""


def _info(row: ConnectorInstanceRow) -> ConnectorInstanceInfo:
    return ConnectorInstanceInfo(
        definition=ConnectorInstance.model_validate(row.definition),
        managed_by=row.managed_by,  # type: ignore[arg-type]
        revision=row.revision,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _written(definition: ConnectorInstance) -> dict[str, object]:
    written: dict[str, object] = definition.model_dump(mode="json")
    return written


class ConnectorStore:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], *, workspace_id: str = "default"
    ) -> None:
        self._sessions = sessions
        self.workspace_id = workspace_id

    async def list_instances(self) -> list[ConnectorInstanceInfo]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(ConnectorInstanceRow)
                .where(ConnectorInstanceRow.workspace_id == self.workspace_id)
                .order_by(ConnectorInstanceRow.id)
            )
            return [_info(row) for row in rows]

    async def get(self, instance_id: str) -> ConnectorInstanceInfo:
        async with self._sessions() as session:
            return _info(await self._row(session, instance_id))

    async def create(
        self, definition: ConnectorInstance, actor: uuid.UUID | None
    ) -> ConnectorInstanceInfo:
        row = ConnectorInstanceRow(
            workspace_id=self.workspace_id,
            id=definition.id,
            type=definition.type,
            enabled=definition.enabled,
            definition=_written(definition),
            managed_by="database",
            created_by=actor,
            updated_by=actor,
        )
        exists = ConflictError(f"a connector {definition.id!r} already exists")
        try:
            async with self._sessions.begin() as session:
                if await session.get(ConnectorInstanceRow, (self.workspace_id, definition.id)):
                    raise exists
                session.add(row)
                await session.flush()
                self._audit(session, actor, "connector.create", definition)
        except IntegrityError as error:  # made at the same time by someone else
            if "pk_connector_instances" in str(error.orig):
                raise exists from None
            raise
        return await self.get(definition.id)

    async def update(
        self,
        definition: ConnectorInstance,
        actor: uuid.UUID | None,
        *,
        revision: int | None = None,
    ) -> ConnectorInstanceInfo:
        async with self._sessions.begin() as session:
            row = await self._writable(session, definition.id, revision)
            row.type = definition.type
            row.enabled = definition.enabled
            row.definition = _written(definition)
            row.revision += 1
            row.updated_by = actor
            self._audit(session, actor, "connector.update", definition)
        return await self.get(definition.id)

    async def delete(
        self, instance_id: str, actor: uuid.UUID | None, *, revision: int | None = None
    ) -> None:
        async with self._sessions.begin() as session:
            row = await self._writable(session, instance_id, revision)
            await session.delete(row)
            self._audit(session, actor, "connector.delete", _definition(row))

    async def take_over(self, instance_id: str, actor: uuid.UUID | None) -> ConnectorInstanceInfo:
        """The file's instance becomes the database's: changed here from now on, and the
        file's entry of that id ignored."""
        async with self._sessions.begin() as session:
            row = await self._row(session, instance_id, lock=True)
            if row.managed_by == "file":
                row.managed_by = "database"
                row.revision += 1
                row.updated_by = actor
                self._audit(session, actor, "connector.take_over", _definition(row))
        return await self.get(instance_id)

    async def sync_file(self, file: ConnectorsFile) -> SyncReport:
        """Write the file's instances into the database: added, updated when the file
        changed, removed when it no longer has them. Those managed in the database are
        left alone."""
        report = SyncReport()
        written = {instance.id: instance for instance in file.connectors}
        async with self._sessions.begin() as session:
            rows = {
                row.id: row
                for row in await session.scalars(
                    select(ConnectorInstanceRow)
                    .where(ConnectorInstanceRow.workspace_id == self.workspace_id)
                    .with_for_update()
                )
            }
            for instance_id, definition in written.items():
                row = rows.get(instance_id)
                if row is None:
                    session.add(
                        ConnectorInstanceRow(
                            workspace_id=self.workspace_id,
                            id=instance_id,
                            type=definition.type,
                            enabled=definition.enabled,
                            definition=_written(definition),
                            managed_by="file",
                        )
                    )
                    self._audit(session, None, "connector.sync", definition, {"change": "add"})
                    report.added.append(instance_id)
                elif row.managed_by == "database":
                    report.ignored.append(instance_id)
                elif row.definition != _written(definition):
                    row.type = definition.type
                    row.enabled = definition.enabled
                    row.definition = _written(definition)
                    row.revision += 1
                    self._audit(session, None, "connector.sync", definition, {"change": "update"})
                    report.updated.append(instance_id)
            for instance_id, row in rows.items():
                if row.managed_by == "file" and instance_id not in written:
                    await session.delete(row)
                    self._audit(
                        session, None, "connector.sync", _definition(row), {"change": "remove"}
                    )
                    report.removed.append(instance_id)
        return report

    async def _writable(
        self, session: AsyncSession, instance_id: str, revision: int | None
    ) -> ConnectorInstanceRow:
        row = await self._row(session, instance_id, lock=True)
        if row.managed_by == "file":
            raise FileManagedError(
                f"the connector {instance_id!r} is the connectors file's: change the file,"
                " or take it over to change it here"
            )
        if revision is not None and revision != row.revision:
            raise StaleRevisionError(
                f"the connector changed (revision {row.revision}, not {revision}): reload it"
            )
        return row

    async def _row(
        self, session: AsyncSession, instance_id: str, *, lock: bool = False
    ) -> ConnectorInstanceRow:
        row = await session.get(
            ConnectorInstanceRow, (self.workspace_id, instance_id), with_for_update=lock
        )
        if row is None:
            raise NotFoundError(f"unknown connector {instance_id!r}")
        return row

    def _audit(
        self,
        session: AsyncSession,
        actor: uuid.UUID | None,
        action: str,
        definition: ConnectorInstance,
        extra: dict[str, object] | None = None,
    ) -> None:
        audit.record(
            session,
            workspace_id=self.workspace_id,
            actor_id=actor,
            action=action,
            resource_type="connector",
            resource_id=definition.id,
            details={"definition": _written(definition), **(extra or {})},
        )


def _definition(row: ConnectorInstanceRow) -> ConnectorInstance:
    return ConnectorInstance.model_validate(row.definition)
