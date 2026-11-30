"""The registry of people as FloorMesh uses it (ADR-0041).

Reading and writing it needs `people:manage`. It is kept in memory too, since one
process serves a site: listing and searching need no query, and FloorMesh's own features
name people by badge at once (`name_of`, for the roll call, which checks its own
permissions). Writes go to the database first, one at a time.

A person is **tracked** when a live entity of kind `person` has their badge as its
`badge` attribute: `entity` says which, when they are read.
"""

import asyncio
import csv
import io
import uuid
from collections.abc import Awaitable, Callable, Iterable

from floormesh.auth.access import Principal, can_manage_people
from floormesh.core.containment import PERSON_KINDS
from floormesh.core.state import EntityStore
from floormesh.people.imports import plan_import, read_csv
from floormesh.people.models import (
    MAX_PROBLEMS,
    PeopleImport,
    PeoplePage,
    Person,
    PersonWrite,
)
from floormesh.people.store import PeopleStore
from floormesh.views.errors import (
    ConflictError,
    ForbiddenError,
    InvalidError,
    NotFoundError,
    StaleRevisionError,
)


class PeopleService:
    def __init__(
        self,
        store: PeopleStore,
        entities: EntityStore,
        *,
        on_remove: Callable[[], None] = lambda: None,
    ) -> None:
        self.store = store
        self._entities = entities
        self.on_remove = on_remove
        """Told when someone is removed, with their assignments (ADR-0041)."""

        self.removing: Callable[[Person, Callable[[], Awaitable[None]]], Awaitable[None]] | None = (
            None
        )
        """Removes someone around the removal itself: their assignments end with them."""
        self._people: dict[uuid.UUID, Person] = {}
        self._by_badge: dict[str, uuid.UUID] = {}
        self._by_external: dict[str, uuid.UUID] = {}
        self._writing = asyncio.Lock()

    async def load(self) -> None:
        self._people, self._by_badge, self._by_external = {}, {}, {}
        for person in await self.store.all():
            self._keep(person)

    # --- for FloorMesh's own features --------------------------------------------------------

    def name_of(self, badge: str) -> str | None:
        """Who has a badge, for features that checked their own permissions."""
        person_id = self._by_badge.get(badge)
        return self._people[person_id].display_name if person_id is not None else None

    def known(self, person_id: uuid.UUID) -> Person | None:
        """A person, for features that checked their own permissions (assignments)."""
        return self._people.get(person_id)

    def with_external_id(self, external_id: str) -> Person | None:
        person_id = self._by_external.get(external_id)
        return self._people[person_id] if person_id is not None else None

    @property
    def empty(self) -> bool:
        return not self._people

    # --- reading ---------------------------------------------------------------------------

    def find(
        self,
        principal: Principal,
        *,
        query: str = "",
        active: bool | None = None,
        department: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> PeoplePage:
        """People by name, the first `limit` from `offset`: those whose name, external id,
        badge or department hold `query`, of `department`, active or not."""
        self._may_manage(principal)
        matching = self.matching(query, active=active, department=department)
        tracked = self._tracked()
        shown = matching[offset : offset + limit]
        return PeoplePage(people=tuple(_with(p, tracked) for p in shown), total=len(matching))

    def matching(
        self, query: str = "", *, active: bool | None = None, department: str | None = None
    ) -> list[Person]:
        """`find`'s people, all of them, for features that checked their own permissions
        (planning, ADR-0041)."""
        needle = query.strip().casefold()
        found = [
            person
            for person in self._people.values()
            if (active is None or person.active == active)
            and (department is None or person.department == department)
            and (not needle or needle in _text(person))
        ]
        return sorted(found, key=lambda p: (p.display_name.casefold(), str(p.id)))

    def get(self, principal: Principal, person_id: uuid.UUID) -> Person:
        self._may_manage(principal)
        return _with(self._person(person_id), self._tracked())

    def export_csv(self, principal: Principal) -> str:
        """The registry as a file an import reads back."""
        self._may_manage(principal)
        people = sorted(self._people.values(), key=lambda p: (p.display_name.casefold(), str(p.id)))
        attributes = sorted({name for person in people for name in person.attributes})
        out = io.StringIO()
        sheet = csv.writer(out, lineterminator="\n")
        sheet.writerow(
            ["external_id", "display_name", "badge", "department", "active"]
            + [f"attributes.{name}" for name in attributes]
        )
        for p in people:
            sheet.writerow(
                [p.external_id or "", p.display_name, p.badge or "", p.department or ""]
                + ["true" if p.active else "false"]
                + [_cell(p.attributes.get(name)) for name in attributes]
            )
        return out.getvalue()

    # --- writing ---------------------------------------------------------------------------

    async def create(self, principal: Principal, write: PersonWrite) -> Person:
        self._may_manage(principal)
        async with self._writing:
            self._free(write, None)
            person = await self.store.create(write, principal.user_id)
            self._keep(person)
        return _with(person, self._tracked())

    async def update(
        self,
        principal: Principal,
        person_id: uuid.UUID,
        write: PersonWrite,
        *,
        revision: int | None,
    ) -> Person:
        self._may_manage(principal)
        async with self._writing:
            self._person(person_id)
            self._free(write, person_id)
            person = await self.store.update(person_id, write, principal.user_id, revision=revision)
            self._keep(person)
        return _with(person, self._tracked())

    async def upsert(
        self,
        principal: Principal,
        external_id: str,
        write: PersonWrite,
        *,
        revision: int | None,
    ) -> tuple[Person, bool]:
        """The person with this external id, as written: changed, or created (`True`)."""
        self._may_manage(principal)
        if write.external_id not in (None, external_id):
            raise InvalidError(f"the person's external_id is not {external_id!r}")
        write = write.model_copy(update={"external_id": external_id})
        async with self._writing:
            person_id = self._by_external.get(external_id)
            if person_id is None and revision is not None:
                raise StaleRevisionError(f"no one has the external_id {external_id!r} now")
            self._free(write, person_id)
            if person_id is None:
                person = await self.store.create(write, principal.user_id)
            else:
                person = await self.store.update(
                    person_id, write, principal.user_id, revision=revision
                )
            self._keep(person)
        return _with(person, self._tracked()), person_id is None

    async def delete(
        self, principal: Principal, person_id: uuid.UUID, *, revision: int | None
    ) -> None:
        self._may_manage(principal)
        async with self._writing:
            person = self._person(person_id)

            async def remove() -> None:
                await self.store.delete(person_id, principal.user_id, revision=revision)

            if self.removing is not None:
                await self.removing(person, remove)
            else:
                await remove()
            self._drop(person)
        self.on_remove()

    async def import_csv(
        self,
        principal: Principal,
        data: bytes,
        *,
        dry_run: bool = False,
        deactivate_missing: bool = False,
    ) -> PeopleImport:
        """A CSV file's people upserted by external id (`imports`), or what that would do."""
        self._may_manage(principal)
        return await self.import_file(
            data,
            actor=principal.user_id,
            dry_run=dry_run,
            deactivate_missing=deactivate_missing,
        )

    async def import_file(
        self,
        data: bytes,
        *,
        actor: uuid.UUID | None,
        dry_run: bool = False,
        deactivate_missing: bool = False,
    ) -> PeopleImport:
        """`import_csv`, for FloorMesh itself (the demo's registry)."""
        read = await asyncio.to_thread(read_csv, data)
        async with self._writing:
            people = list(self._people.values())
            plan = await asyncio.to_thread(
                plan_import, read, people, deactivate_missing=deactivate_missing
            )
            if not dry_run and plan.changes:
                for person in await self.store.apply(plan, actor):
                    self._keep(person)
        return PeopleImport(
            dry_run=dry_run,
            created=len(plan.creates),
            updated=len(plan.updates),
            unchanged=plan.unchanged,
            deactivated=len(plan.deactivations),
            rejected=0 if read.unreadable is not None else len(plan.problems),
            problems=tuple(plan.problems[:MAX_PROBLEMS]),
            ignored_columns=read.ignored,
        )

    # --- the registry in memory ------------------------------------------------------------

    def _keep(self, person: Person) -> None:
        if (old := self._people.get(person.id)) is not None:
            self._drop(old)
        self._people[person.id] = person
        if person.badge is not None:
            self._by_badge[person.badge] = person.id
        if person.external_id is not None:
            self._by_external[person.external_id] = person.id

    def _drop(self, person: Person) -> None:
        self._people.pop(person.id, None)
        if person.badge is not None and self._by_badge.get(person.badge) == person.id:
            del self._by_badge[person.badge]
        if (
            person.external_id is not None
            and self._by_external.get(person.external_id) == person.id
        ):
            del self._by_external[person.external_id]

    def _person(self, person_id: uuid.UUID) -> Person:
        person = self._people.get(person_id)
        if person is None:
            raise NotFoundError(f"unknown person {person_id}")
        return person

    def _free(self, write: PersonWrite, person_id: uuid.UUID | None) -> None:
        """A write's badge and external id are no one else's."""
        if write.badge is not None:
            holder = self._by_badge.get(write.badge)
            if holder is not None and holder != person_id:
                other = self._people[holder]
                raise ConflictError(f"the badge {write.badge!r} is {other.display_name}'s")
        if write.external_id is not None:
            holder = self._by_external.get(write.external_id)
            if holder is not None and holder != person_id:
                raise ConflictError(f"the external_id {write.external_id!r} is someone else's")

    def _tracked(self) -> dict[str, str]:
        """badge → the live entity of kind `person` with it (the first by id, when the
        connectors tell of several)."""
        tracked: dict[str, str] = {}
        for entity in self._entities.snapshot():
            badge = entity.attributes.get("badge")
            if (
                entity.kind in PERSON_KINDS
                and isinstance(badge, str)
                and (badge not in tracked or entity.id < tracked[badge])
            ):
                tracked[badge] = entity.id
        return tracked

    @staticmethod
    def _may_manage(principal: Principal) -> None:
        if not can_manage_people(principal):
            raise ForbiddenError("the registry of people needs the permission people:manage")


def _with(person: Person, tracked: dict[str, str]) -> Person:
    entity = tracked.get(person.badge) if person.badge is not None else None
    return person.model_copy(update={"entity": entity}) if entity != person.entity else person


def _text(person: Person) -> str:
    parts: Iterable[str | None] = (
        person.display_name,
        person.external_id,
        person.badge,
        person.department,
    )
    return "\n".join(part for part in parts if part).casefold()


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
