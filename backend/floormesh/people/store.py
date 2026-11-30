"""The registry of people in the database (ADR-0041), each person with a revision for
optimistic locking. Changes are audited by person and field names, without the values:
the audit log is not a second copy of the registry. Who may write is the service's.
"""

import uuid
from collections.abc import Iterable, Sequence
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.people.imports import WRITTEN, Plan
from floormesh.people.models import Person, PersonWrite
from floormesh.storage import audit
from floormesh.storage.tables import PersonRow
from floormesh.views.errors import ConflictError, NotFoundError, StaleRevisionError

CHUNK: Final = 5000
"""Ids per `IN (…)` when reading back what an import wrote."""


def _person(row: PersonRow) -> Person:
    return Person(
        id=row.id,
        external_id=row.external_id,
        display_name=row.display_name,
        badge=row.badge,
        department=row.department,
        active=row.active,
        attributes=row.attributes,
        revision=row.revision,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _columns(write: PersonWrite) -> dict[str, Any]:
    return write.model_dump(mode="json", include=WRITTEN)


def _changed(row: PersonRow, write: PersonWrite) -> list[str]:
    """The fields a write changes."""
    return [name for name, value in _columns(write).items() if getattr(row, name) != value]


class PeopleStore:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], *, workspace_id: str = "default"
    ) -> None:
        self._sessions = sessions
        self.workspace_id = workspace_id

    async def all(self) -> list[Person]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(PersonRow).where(PersonRow.workspace_id == self.workspace_id)
            )
            return [_person(row) for row in rows]

    async def create(self, write: PersonWrite, actor: uuid.UUID | None) -> Person:
        try:
            async with self._sessions.begin() as session:
                row = PersonRow(
                    workspace_id=self.workspace_id,
                    **_columns(write),
                    created_by=actor,
                    updated_by=actor,
                )
                session.add(row)
                await session.flush()
                await session.refresh(row)
                self._audit(session, actor, "person.create", row)
                return _person(row)
        except IntegrityError as error:
            raise _conflict(error) from None

    async def update(
        self,
        person_id: uuid.UUID,
        write: PersonWrite,
        actor: uuid.UUID | None,
        *,
        revision: int | None = None,
    ) -> Person:
        """The person as written; unchanged (the same revision) when the write says what
        they already are."""
        try:
            async with self._sessions.begin() as session:
                row = await self._row(session, person_id, lock=True)
                _check(row, revision)
                if changed := _changed(row, write):
                    for name, value in _columns(write).items():
                        setattr(row, name, value)
                    row.revision += 1
                    row.updated_by = actor
                    await session.flush()
                    await session.refresh(row)
                    self._audit(session, actor, "person.update", row, changed)
                return _person(row)
        except IntegrityError as error:
            raise _conflict(error) from None

    async def delete(
        self, person_id: uuid.UUID, actor: uuid.UUID | None, *, revision: int | None = None
    ) -> None:
        async with self._sessions.begin() as session:
            row = await self._row(session, person_id, lock=True)
            _check(row, revision)
            await session.delete(row)
            self._audit(session, actor, "person.delete", row)

    async def apply(self, plan: Plan, actor: uuid.UUID | None) -> list[Person]:
        """An import's plan, in one transaction: the people it created or changed."""
        ids = [p.id for p, _ in plan.updates] + [p.id for p in plan.deactivations]
        try:
            async with self._sessions.begin() as session:
                rows: dict[uuid.UUID, PersonRow] = {}
                for chunk in _chunks(ids):
                    found = await session.scalars(
                        select(PersonRow).where(PersonRow.id.in_(chunk)).with_for_update()
                    )
                    rows.update((row.id, row) for row in found)
                if missing := [i for i in ids if i not in rows]:
                    raise ConflictError(f"{len(missing)} people were removed meanwhile: retry")
                # Badges passed from one person to another are freed first, so that a swap
                # never holds a badge twice on the way.
                moving = [
                    rows[p.id] for p, w in plan.updates if rows[p.id].badge not in (None, w.badge)
                ]
                for row in moving:
                    row.badge = None
                if moving:
                    await session.flush()
                for person, write in plan.updates:
                    row = rows[person.id]
                    for name, value in _columns(write).items():
                        setattr(row, name, value)
                for person in plan.deactivations:
                    rows[person.id].active = False
                for row in rows.values():
                    row.revision += 1
                    row.updated_by = actor
                made = [
                    PersonRow(
                        workspace_id=self.workspace_id,
                        **_columns(write),
                        created_by=actor,
                        updated_by=actor,
                    )
                    for write in plan.creates
                ]
                session.add_all(made)
                await session.flush()
                ids += [row.id for row in made]
                audit.record(
                    session,
                    workspace_id=self.workspace_id,
                    actor_id=actor,
                    action="people.import",
                    resource_type="people",
                    details={
                        "created": len(plan.creates),
                        "updated": len(plan.updates),
                        "deactivated": len(plan.deactivations),
                    },
                )
        except IntegrityError as error:
            raise _conflict(error) from None
        return await self._read(ids)

    async def _read(self, ids: Sequence[uuid.UUID]) -> list[Person]:
        people: list[Person] = []
        async with self._sessions() as session:
            for chunk in _chunks(ids):
                rows = await session.scalars(select(PersonRow).where(PersonRow.id.in_(chunk)))
                people.extend(_person(row) for row in rows)
        return people

    async def _row(
        self, session: AsyncSession, person_id: uuid.UUID, *, lock: bool = False
    ) -> PersonRow:
        row = await session.get(PersonRow, person_id, with_for_update=lock)
        if row is None or row.workspace_id != self.workspace_id:
            raise NotFoundError(f"unknown person {person_id}")
        return row

    def _audit(
        self,
        session: AsyncSession,
        actor: uuid.UUID | None,
        action: str,
        row: PersonRow,
        fields: list[str] | None = None,
    ) -> None:
        details: dict[str, Any] = {"external_id": row.external_id}
        if fields is not None:
            details["fields"] = fields
        audit.record(
            session,
            workspace_id=self.workspace_id,
            actor_id=actor,
            action=action,
            resource_type="person",
            resource_id=row.id,
            details=details,
        )


def _chunks(ids: Sequence[uuid.UUID]) -> Iterable[Sequence[uuid.UUID]]:
    for start in range(0, len(ids), CHUNK):
        yield ids[start : start + CHUNK]


def _check(row: PersonRow, revision: int | None) -> None:
    if revision is not None and revision != row.revision:
        raise StaleRevisionError(
            f"the person changed (revision {row.revision}, not {revision}): reload them"
        )


def _conflict(error: IntegrityError) -> Exception:
    text = str(error.orig)
    if "uq_people_workspace_id_badge" in text:
        return ConflictError("the badge is someone else's")
    if "uq_people_workspace_id_external_id" in text:
        return ConflictError("the external_id is someone else's")
    return error
