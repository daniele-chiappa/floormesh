"""Integrations in the database (ADR-0036), each kept as written with a revision for
optimistic locking. Every change is audited with the definition, which holds no secret.
What may be written, and by whom, is `IntegrationService`'s.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.integrations.models import Integration, IntegrationInfo
from floormesh.storage import audit
from floormesh.storage.tables import IntegrationRow
from floormesh.views.errors import ConflictError, NotFoundError, StaleRevisionError


def _info(row: IntegrationRow) -> IntegrationInfo:
    return IntegrationInfo(
        definition=Integration.model_validate(row.definition),
        revision=row.revision,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class IntegrationStore:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], *, workspace_id: str = "default"
    ) -> None:
        self._sessions = sessions
        self.workspace_id = workspace_id

    async def all(self) -> list[IntegrationInfo]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(IntegrationRow)
                .where(IntegrationRow.workspace_id == self.workspace_id)
                .order_by(IntegrationRow.id)
            )
            return [_info(row) for row in rows]

    async def get(self, integration_id: str) -> IntegrationInfo:
        async with self._sessions() as session:
            return _info(await self._row(session, integration_id))

    async def create(self, definition: Integration, actor: uuid.UUID | None) -> IntegrationInfo:
        row = IntegrationRow(
            workspace_id=self.workspace_id,
            id=definition.id,
            definition=definition.model_dump(mode="json"),
            created_by=actor,
            updated_by=actor,
        )
        exists = ConflictError(f"an integration {definition.id!r} already exists")
        try:
            async with self._sessions.begin() as session:
                if await session.get(IntegrationRow, (self.workspace_id, definition.id)):
                    raise exists
                session.add(row)
                await session.flush()
                self._audit(session, actor, "integration.create", definition)
        except IntegrityError as error:  # made at the same time by someone else
            if "pk_integrations" in str(error.orig):
                raise exists from None
            raise
        return await self.get(definition.id)

    async def update(
        self, definition: Integration, actor: uuid.UUID | None, *, revision: int | None = None
    ) -> IntegrationInfo:
        async with self._sessions.begin() as session:
            row = await self._row(session, definition.id, lock=True)
            _check(row, revision)
            row.definition = definition.model_dump(mode="json")
            row.revision += 1
            row.updated_by = actor
            self._audit(session, actor, "integration.update", definition)
        return await self.get(definition.id)

    async def delete(
        self, integration_id: str, actor: uuid.UUID | None, *, revision: int | None = None
    ) -> None:
        async with self._sessions.begin() as session:
            row = await self._row(session, integration_id, lock=True)
            _check(row, revision)
            await session.delete(row)
            self._audit(
                session, actor, "integration.delete", Integration.model_validate(row.definition)
            )

    async def _row(
        self, session: AsyncSession, integration_id: str, *, lock: bool = False
    ) -> IntegrationRow:
        row = await session.get(
            IntegrationRow, (self.workspace_id, integration_id), with_for_update=lock
        )
        if row is None:
            raise NotFoundError(f"unknown integration {integration_id!r}")
        return row

    def _audit(
        self,
        session: AsyncSession,
        actor: uuid.UUID | None,
        action: str,
        definition: Integration,
    ) -> None:
        audit.record(
            session,
            workspace_id=self.workspace_id,
            actor_id=actor,
            action=action,
            resource_type="integration",
            resource_id=definition.id,
            details={"definition": definition.model_dump(mode="json")},
        )


def _check(row: IntegrationRow, revision: int | None) -> None:
    if revision is not None and revision != row.revision:
        raise StaleRevisionError(
            f"the integration changed (revision {row.revision}, not {revision}): reload it"
        )
