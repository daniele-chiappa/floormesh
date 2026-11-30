"""Assignments in the database (ADR-0041), each with a revision for optimistic locking, and
every change kept as a revision row: the assignment after it, or as it was when it
ended. Who may write what is the service's.
"""

import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.people.assignments import AssignmentRevision, AssignmentTarget, Change
from floormesh.storage import audit
from floormesh.storage.tables import AssignmentRevisionRow, AssignmentRow
from floormesh.views.errors import ConflictError, NotFoundError, StaleRevisionError


@dataclass(frozen=True, slots=True)
class Planned:
    """An assignment as it is to be kept: who, to what, when (resolved), from where."""

    person_id: uuid.UUID
    target_kind: str
    target_id: str
    shift: str | None
    day: date | None
    starts_at: datetime
    ends_at: datetime | None
    source: str
    external_id: str | None

    @property
    def target(self) -> AssignmentTarget:
        return AssignmentTarget(kind=self.target_kind, id=self.target_id)  # type: ignore[arg-type]


@dataclass(frozen=True, slots=True)
class Stored:
    id: uuid.UUID
    planned: Planned
    revision: int
    updated_at: datetime
    updated_by: str | None


def _planned(row: AssignmentRow) -> Planned:
    return Planned(
        person_id=row.person_id,
        target_kind=row.target_kind,
        target_id=row.target_id,
        shift=row.shift,
        day=row.day,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        source=row.source,
        external_id=row.external_id,
    )


def _stored(row: AssignmentRow) -> Stored:
    return Stored(row.id, _planned(row), row.revision, row.updated_at, row.updated_by)


def _data(planned: Planned) -> dict[str, Any]:
    data = asdict(planned)
    data.pop("person_id")
    return {
        key: value.isoformat() if isinstance(value, date | datetime) else value
        for key, value in data.items()
    }


@dataclass(frozen=True, slots=True)
class Audited:
    """A person's change, through a view: audited with its revision (ADR-0073)."""

    actor: uuid.UUID
    view: str


class AssignmentStore:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], *, workspace_id: str = "default"
    ) -> None:
        self._sessions = sessions
        self.workspace_id = workspace_id

    async def between(
        self,
        since: datetime,
        until: datetime,
        *,
        target: AssignmentTarget | None = None,
        person: uuid.UUID | None = None,
        limit: int,
    ) -> list[Stored]:
        """Those running at some time in `[since, until)`, by start."""
        query = self._query().where(
            AssignmentRow.starts_at < until,
            or_(AssignmentRow.ends_at.is_(None), AssignmentRow.ends_at > since),
        )
        if target is not None:
            query = query.where(
                AssignmentRow.target_kind == target.kind, AssignmentRow.target_id == target.id
            )
        if person is not None:
            query = query.where(AssignmentRow.person_id == person)
        query = query.order_by(AssignmentRow.starts_at, AssignmentRow.id).limit(limit)
        async with self._sessions() as session:
            return [_stored(row) for row in await session.scalars(query)]

    async def running(self, at: datetime) -> list[Stored]:
        """Those running at `at`: started, and not ended."""
        query = self._query().where(
            AssignmentRow.starts_at <= at,
            or_(AssignmentRow.ends_at.is_(None), AssignmentRow.ends_at > at),
        )
        async with self._sessions() as session:
            return [_stored(row) for row in await session.scalars(query)]

    async def next_change(self, after: datetime) -> datetime | None:
        """When an assignment starts or ends next, after `after`."""
        starts = select(func.min(AssignmentRow.starts_at)).where(
            AssignmentRow.workspace_id == self.workspace_id, AssignmentRow.starts_at > after
        )
        ends = select(func.min(AssignmentRow.ends_at)).where(
            AssignmentRow.workspace_id == self.workspace_id, AssignmentRow.ends_at > after
        )
        async with self._sessions() as session:
            found = [await session.scalar(starts), await session.scalar(ends)]
        return min((at for at in found if at is not None), default=None)

    async def get(self, assignment_id: uuid.UUID) -> Stored:
        async with self._sessions() as session:
            return _stored(await self._row(session, assignment_id))

    async def find(self, source: str, external_id: str) -> Stored | None:
        query = self._query().where(
            AssignmentRow.source == source, AssignmentRow.external_id == external_id
        )
        async with self._sessions() as session:
            row = await session.scalar(query)
            return _stored(row) if row is not None else None

    async def create(
        self, planned: Planned, by: str | None, *, audited: Audited | None = None
    ) -> Stored:
        try:
            async with self._sessions.begin() as session:
                row = AssignmentRow(
                    workspace_id=self.workspace_id, **asdict(planned), updated_by=by
                )
                session.add(row)
                await session.flush()
                await session.refresh(row)
                self._revision(session, row, "created", by, audited)
                return _stored(row)
        except IntegrityError as error:
            raise _conflict(error) from None

    async def update(
        self,
        assignment_id: uuid.UUID,
        planned: Planned,
        by: str | None,
        *,
        revision: int | None,
        audited: Audited | None = None,
    ) -> Stored:
        """The assignment as planned; the same revision when it already was."""
        try:
            async with self._sessions.begin() as session:
                row = await self._row(session, assignment_id, lock=True)
                _check(row, revision)
                if _planned(row) != planned:
                    for name, value in asdict(planned).items():
                        setattr(row, name, value)
                    row.revision += 1
                    row.updated_by = by
                    await session.flush()
                    await session.refresh(row)
                    self._revision(session, row, "changed", by, audited)
                return _stored(row)
        except IntegrityError as error:
            raise _conflict(error) from None

    async def end(
        self,
        assignment_id: uuid.UUID,
        by: str | None,
        *,
        revision: int | None,
        audited: Audited | None = None,
    ) -> Stored:
        """Removes it; its revisions stay, the last one saying it ended. It, as it was."""
        async with self._sessions.begin() as session:
            row = await self._row(session, assignment_id, lock=True)
            _check(row, revision)
            row.revision += 1
            self._revision(session, row, "ended", by, audited)
            ended = Stored(row.id, _planned(row), row.revision, row.updated_at, by)
            await session.delete(row)
        return ended

    async def of_person(self, person_id: uuid.UUID) -> list[Stored]:
        """A person's assignments, all of them."""
        query = self._query().where(AssignmentRow.person_id == person_id)
        async with self._sessions() as session:
            return [_stored(row) for row in await session.scalars(query)]

    async def revisions(self, assignment_id: uuid.UUID) -> list[AssignmentRevision]:
        """Its history, oldest first: an assignment that ended has one too."""
        query = (
            select(AssignmentRevisionRow)
            .where(AssignmentRevisionRow.assignment_id == assignment_id)
            .order_by(AssignmentRevisionRow.revision)
        )
        async with self._sessions() as session:
            rows = list(await session.scalars(query))
        return [
            AssignmentRevision.model_validate(
                {
                    "revision": row.revision,
                    "change": row.change,
                    "at": row.at,
                    "by": row.by,
                    "person": row.person_id,
                    "target": {"kind": row.data["target_kind"], "id": row.data["target_id"]},
                    "shift": row.data["shift"],
                    "date": row.data["day"],
                    "start": row.data["starts_at"],
                    "end": row.data["ends_at"],
                    "source": row.data["source"],
                    "external_id": row.data["external_id"],
                }
            )
            for row in rows
        ]

    def _query(self) -> Select[AssignmentRow]:
        return select(AssignmentRow).where(AssignmentRow.workspace_id == self.workspace_id)

    async def _row(
        self, session: AsyncSession, assignment_id: uuid.UUID, *, lock: bool = False
    ) -> AssignmentRow:
        row = await session.get(AssignmentRow, assignment_id, with_for_update=lock)
        if row is None or row.workspace_id != self.workspace_id:
            raise NotFoundError(f"unknown assignment {assignment_id}")
        return row

    def _revision(
        self,
        session: AsyncSession,
        row: AssignmentRow,
        change: Change,
        by: str | None,
        audited: Audited | None,
    ) -> None:
        session.add(
            AssignmentRevisionRow(
                assignment_id=row.id,
                person_id=row.person_id,
                revision=row.revision,
                change=change,
                data=_data(_planned(row)),
                by=by,
            )
        )
        if audited is not None:
            # Ids only, as the registry's: the revision holds who, where and when.
            audit.record(
                session,
                workspace_id=self.workspace_id,
                actor_id=audited.actor,
                action=f"assignment.{change}",
                resource_type="assignment",
                resource_id=row.id,
                details={"view": audited.view, "revision": row.revision, "source": row.source},
            )


def _check(row: AssignmentRow, revision: int | None) -> None:
    if revision is not None and revision != row.revision:
        raise StaleRevisionError(
            f"the assignment changed (revision {row.revision}, not {revision}): reload it"
        )


def _conflict(error: IntegrityError) -> Exception:
    text = str(error.orig)
    if "uq_assignments_workspace_id_source_external_id" in text:
        return ConflictError("the source has an assignment with that external_id already")
    if "fk_assignments_person_id_people" in text:
        return ConflictError("the person is no longer in the registry")
    return error
