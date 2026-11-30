"""Assignments as views see them (ADR-0041).

A view is where they are planned: `assignments:edit` on it writes the assignments of
what it shows (an entity, not a person; or one of its places); planners read them there,
with the names of the registry, whatever the view's privacy (`assignments:edit`, or
`people:manage`); their history needs `persons:full` on the view.

An assignment by shift takes its times from the calendar of the target's place
(ADR-0026) when it is written: a calendar changed later does not move it.

Each change is an event on the bus (`assignment.created`, `.changed`, `.ended`), for
outbound connectors to tell other systems (ADR-0042); a write that changes nothing is
none.
"""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from pydantic import ValidationError

from floormesh.auth.access import Principal, can_manage_people
from floormesh.connectors.base import AssignmentEntry
from floormesh.core.bus import EventBus
from floormesh.core.containment import anchor
from floormesh.core.events import AssignmentChanged, AssignmentCreated, AssignmentEnded
from floormesh.core.places import PlaceTree
from floormesh.core.shifts import Schedule
from floormesh.core.state import EntityStore
from floormesh.live.privacy import is_person
from floormesh.live.view import LiveView
from floormesh.people.assignment_store import AssignmentStore, Audited, Planned, Stored
from floormesh.people.assignments import (
    MAX_LISTED,
    AssignablePeople,
    AssignablePerson,
    Assignment,
    AssignmentList,
    AssignmentRevision,
    AssignmentTarget,
    AssignmentWrite,
    ShiftOnDay,
    StopOnDay,
    ViewShifts,
)
from floormesh.people.models import Person
from floormesh.people.service import PeopleService
from floormesh.views.errors import (
    ConflictError,
    DomainError,
    ForbiddenError,
    InvalidError,
    NotFoundError,
    StaleRevisionError,
)
from floormesh.widgets.engine import WidgetEngine

type AssignmentKind = type[AssignmentCreated] | type[AssignmentChanged] | type[AssignmentEnded]

SCANNED = 50_000
"""Assignments of a range read at most, before keeping those of the view."""


@dataclass(frozen=True, slots=True)
class Site:
    """What assignments need of the live site: their targets as views show them, and the
    calendars of the targets' places."""

    entities: EntityStore
    membership: Callable[[str], frozenset[str]]
    widgets: WidgetEngine
    places: Callable[[], PlaceTree]
    schedule_of: Callable[[str], Schedule | None]
    """The calendar of the place an entity is in."""

    place_schedule: Callable[[str], Schedule | None]
    default_schedule: Callable[[], Schedule | None] = lambda: None
    """The calendar of a place without one of its own (the site's default)."""

    def shown(self, view: LiveView, target: AssignmentTarget) -> bool:
        if target.kind == "place":
            tree = self.places()
            return target.id in tree.places and (
                tree.zone(target.id).floor in view.floors
                and (not view.spec.filters.zones or target.id in view.zone_filter)
            )
        entity = self.entities.get(target.id)
        if entity is None or is_person(entity):
            return False
        container = anchor(self.entities, entity) if entity.position is None else None
        inherited = container.position if container is not None else None
        zones = self.membership((container or entity).id)
        return view.shows(entity, zones, self.widgets, inherited) is not None

    def exists(self, target: AssignmentTarget) -> bool:
        """Whether a target is on the maps: a place, or an entity that is not a person."""
        if target.kind == "place":
            return target.id in self.places().places
        entity = self.entities.get(target.id)
        return entity is not None and not is_person(entity)

    def schedule(self, target: AssignmentTarget) -> Schedule | None:
        if target.kind == "place":
            return self.place_schedule(target.id)
        return self.schedule_of(target.id)


class AssignmentService:
    def __init__(
        self,
        store: AssignmentStore,
        people: PeopleService,
        site: Site,
        *,
        bus: EventBus | None = None,
        clock: Callable[[], datetime] | None = None,
        on_change: Callable[[], None] = lambda: None,
    ) -> None:
        self.store = store
        self._people = people
        self._site = site
        self._bus = bus
        self._clock = clock
        self._on_change = on_change
        """Told after each change: who is assigned now is worked out again."""

    # --- reading ---------------------------------------------------------------------------

    async def between(
        self,
        principal: Principal,
        view: LiveView,
        since: datetime,
        until: datetime,
        *,
        target: AssignmentTarget | None = None,
        person: uuid.UUID | None = None,
    ) -> AssignmentList:
        """The view's assignments running at some time in `[since, until)`, by start."""
        self._may_read(principal, view)
        stored = await self.store.between(since, until, target=target, person=person, limit=SCANNED)
        shown = [s for s in stored if self._site.shown(view, s.planned.target)]
        return AssignmentList(
            assignments=tuple(self._read(s) for s in shown[:MAX_LISTED]),
            can_edit=view.can_assign,
        )

    def people(
        self, principal: Principal, view: LiveView, query: str = "", *, limit: int = 100
    ) -> AssignablePeople:
        """The people planners may assign, by name: the registry's active ones."""
        self._may_read(principal, view)
        found = self._people.matching(query, active=True)
        return AssignablePeople(
            people=tuple(
                AssignablePerson(
                    id=p.id,
                    display_name=p.display_name,
                    department=p.department,
                    external_id=p.external_id,
                )
                for p in found[:limit]
            ),
            total=len(found),
        )

    def shifts(self, principal: Principal, view: LiveView, day: date) -> ViewShifts:
        """The shifts of the calendars the view's places take (and the site's default),
        as they run on `day`."""
        self._may_read(principal, view)
        tree = self._site.places()
        candidates = [
            self._site.default_schedule(),
            *(
                self._site.place_schedule(place)
                for place in tree.places
                if self._site.shown(view, AssignmentTarget(kind="place", id=place))
            ),
        ]
        schedules = {id(s): s for s in candidates if s is not None}
        shifts = [
            ShiftOnDay(
                id=period.id,
                calendar=s.calendar.id,
                start=period.start,
                end=period.end,
                stops=tuple(
                    StopOnDay(id=stop.id, start=stop.start, end=stop.end)
                    for stop in s.stops(period)
                ),
            )
            for s in schedules.values()
            for shift in s.calendar.shifts
            if (period := s.shift(shift.id, day)) is not None
        ]
        return ViewShifts(date=day, shifts=tuple(sorted(shifts, key=lambda s: (s.start, s.id))))

    async def get(
        self, principal: Principal, view: LiveView, assignment_id: uuid.UUID
    ) -> Assignment:
        self._may_read(principal, view)
        return self._read(await self._in(view, assignment_id))

    async def revisions(self, view: LiveView, assignment_id: uuid.UUID) -> list[AssignmentRevision]:
        """Its history, oldest first, also once it ended: with `persons:full` on the view."""
        if not view.holds_persons_full:
            raise ForbiddenError("the history of assignments needs the permission persons:full")
        found = await self.store.revisions(assignment_id)
        if not found or not self._site.shown(view, found[-1].target):
            raise NotFoundError(f"unknown assignment {assignment_id}")
        return found

    # --- writing ---------------------------------------------------------------------------

    async def create(
        self, principal: Principal, view: LiveView, write: AssignmentWrite
    ) -> Assignment:
        self._may_edit(view)
        if write.external_id is not None and await self.store.find(write.source, write.external_id):
            raise ConflictError("the source has an assignment with that external_id already")
        planned = self._planned(view, write)
        stored = await self.store.create(planned, _by(principal), audited=_audited(principal, view))
        self._changed(AssignmentCreated, stored)
        return self._read(stored)

    def check_create(self, view: LiveView, write: AssignmentWrite) -> Assignment:
        """The assignment `create` would write now, as it checks, without writing it; the
        reason why not otherwise (an agent's proposal, ADR-0073)."""
        self._may_edit(view)
        planned = self._planned(view, write)
        person = self._people.known(planned.person_id)
        return Assignment(
            id=uuid.UUID(int=0),
            person=planned.person_id,
            person_name=person.display_name if person is not None else "",
            target=planned.target,
            shift=planned.shift,
            date=planned.day,
            start=planned.starts_at,
            end=planned.ends_at,
            source=planned.source,
            external_id=planned.external_id,
            revision=0,
            updated_at=planned.starts_at,
            updated_by=None,
        )

    async def check_end(self, view: LiveView, assignment_id: uuid.UUID) -> Assignment:
        """The assignment `end` would end now, as it checks; the reason why not otherwise."""
        self._may_edit(view)
        return self._read(await self._in(view, assignment_id))

    async def update(
        self,
        principal: Principal,
        view: LiveView,
        assignment_id: uuid.UUID,
        write: AssignmentWrite,
        *,
        revision: int | None,
    ) -> Assignment:
        self._may_edit(view)
        before = await self._in(view, assignment_id)
        planned = self._planned(view, write)
        stored = await self.store.update(
            assignment_id,
            planned,
            _by(principal),
            revision=revision,
            audited=_audited(principal, view),
        )
        if stored.revision != before.revision:
            self._changed(AssignmentChanged, stored)
        return self._read(stored)

    async def upsert(
        self,
        principal: Principal,
        view: LiveView,
        source: str,
        external_id: str,
        write: AssignmentWrite,
        *,
        revision: int | None,
    ) -> tuple[Assignment, bool]:
        """The source's assignment with this external id, as written: changed, or created
        (`True`). Writing what it already is changes nothing."""
        self._may_edit(view)
        named = "source" in write.model_fields_set and write.source != source
        if named or write.external_id not in (None, external_id):
            raise InvalidError(f"the assignment is not {source}'s {external_id!r}")
        write = write.model_copy(update={"source": source, "external_id": external_id})
        planned = self._planned(view, write)
        existing = await self.store.find(source, external_id)
        if existing is None:
            if revision is not None:
                raise StaleRevisionError(f"{source} has no assignment {external_id!r} now")
            stored = await self.store.create(
                planned, _by(principal), audited=_audited(principal, view)
            )
            self._changed(AssignmentCreated, stored)
            return self._read(stored), True
        if not self._site.shown(view, existing.planned.target):
            raise ConflictError(f"{source}'s assignment {external_id!r} is not this view's")
        stored = await self.store.update(
            existing.id,
            planned,
            _by(principal),
            revision=revision,
            audited=_audited(principal, view),
        )
        if stored.revision != existing.revision:
            self._changed(AssignmentChanged, stored)
        return self._read(stored), False

    async def end(
        self,
        principal: Principal,
        view: LiveView,
        assignment_id: uuid.UUID,
        *,
        revision: int | None,
    ) -> None:
        self._may_edit(view)
        await self._in(view, assignment_id)
        ended = await self.store.end(
            assignment_id, _by(principal), revision=revision, audited=_audited(principal, view)
        )
        self._changed(AssignmentEnded, ended)

    async def push(self, source: str, entries: Sequence[AssignmentEntry]) -> list[str]:
        """Assignments a connector writes as `source` (ADR-0042): each upserted by its
        external id, or ended; what could not be, one line each. There is no view: the
        target must be on the maps (an entity that is not a person, or a place)."""
        problems: list[str] = []
        for entry in entries:
            try:
                await self._push_one(source, entry)
            except ValidationError as error:
                problems.append(f"{entry.external_id}: {_described(error)}")
            except DomainError as error:
                problems.append(f"{entry.external_id}: {error}")
        return problems

    async def _push_one(self, source: str, entry: AssignmentEntry) -> None:
        existing = await self.store.find(source, entry.external_id)
        if entry.ended:
            if existing is not None:
                ended = await self.store.end(existing.id, source, revision=None)
                self._changed(AssignmentEnded, ended)
            return
        write = AssignmentWrite.model_validate(
            {**entry.fields, "source": source, "external_id": entry.external_id}
        )
        planned = self._planned(None, write)
        if existing is None:
            self._changed(AssignmentCreated, await self.store.create(planned, source))
            return
        stored = await self.store.update(existing.id, planned, source, revision=None)
        if stored.revision != existing.revision:
            self._changed(AssignmentChanged, stored)

    async def person_removed(self, person: Person, remove: Callable[[], Awaitable[None]]) -> None:
        """Remove a person from the registry (`remove`), and with them their assignments:
        each is told as ended."""
        theirs = await self.store.of_person(person.id)
        await remove()
        for stored in theirs:
            ended = Stored(stored.id, stored.planned, stored.revision + 1, stored.updated_at, None)
            self._changed(AssignmentEnded, ended, person=person)

    # --- helpers ---------------------------------------------------------------------------

    def _planned(self, view: LiveView | None, write: AssignmentWrite) -> Planned:
        """Who, to what and when, checked against the registry, the view (or, without one,
        the maps) and the calendar."""
        person = self._person(write)
        target = write.target
        if view is None:
            if not self._site.exists(target):
                raise InvalidError(f"no {target.kind} {target.id!r} to assign to")
        elif not self._site.shown(view, target):
            entity = self._site.entities.get(target.id) if target.kind == "entity" else None
            if entity is not None and is_person(entity):
                raise InvalidError("people are assigned to things and places, not to people")
            raise InvalidError(f"the view shows no {target.kind} {target.id!r}")
        start, end = write.start, write.end
        if write.shift is not None and write.date is not None:
            schedule = self._site.schedule(target)
            if schedule is None:
                raise InvalidError(
                    f"{target.id!r} works without shifts: give a start and an end instead"
                )
            period = schedule.shift(write.shift, write.date)
            if period is None:
                shifts = ", ".join(s.id for s in schedule.calendar.shifts)
                raise InvalidError(
                    f"no shift {write.shift!r} on {write.date.isoformat()} in the calendar "
                    f"{schedule.calendar.id!r} (its shifts: {shifts})"
                )
            start, end = period.start, period.end
        if start is None:  # the write's own check makes it a shift or a start
            raise InvalidError("give a shift and its date, or a start")
        return Planned(
            person_id=person.id,
            target_kind=target.kind,
            target_id=target.id,
            shift=write.shift,
            day=write.date,
            starts_at=start,
            ends_at=end,
            source=write.source,
            external_id=write.external_id,
        )

    def _person(self, write: AssignmentWrite) -> Person:
        if write.person is not None:
            person = self._people.known(write.person)
            missing = f"no one in the registry has the id {write.person}"
        else:
            external_id = write.person_external_id or ""
            person = self._people.with_external_id(external_id)
            missing = f"no one in the registry has the external_id {external_id!r}"
        if person is None:
            raise InvalidError(missing)
        if not person.active:
            raise InvalidError(f"{person.display_name} is not active in the registry")
        return person

    async def _in(self, view: LiveView, assignment_id: uuid.UUID) -> Stored:
        """An assignment of what the view shows; not found otherwise."""
        stored = await self.store.get(assignment_id)
        if not self._site.shown(view, stored.planned.target):
            raise NotFoundError(f"unknown assignment {assignment_id}")
        return stored

    def _changed(
        self, kind: AssignmentKind, stored: Stored, *, person: Person | None = None
    ) -> None:
        """Who is assigned is worked out again, and the change told on the bus."""
        self._on_change()
        if self._bus is None:
            return
        planned = stored.planned
        person = person or self._people.known(planned.person_id)
        now = self._clock() if self._clock is not None else stored.updated_at
        self._bus.publish(
            kind(
                ts=now,
                assignment=stored.id,
                revision=stored.revision,
                person=planned.person_id,
                person_external_id=person.external_id if person is not None else None,
                target_kind=planned.target_kind,  # type: ignore[arg-type]
                target=planned.target_id,
                shift=planned.shift,
                date=planned.day,
                start=planned.starts_at,
                end=planned.ends_at,
                source=planned.source,
                external_id=planned.external_id,
                by=stored.updated_by,
            )
        )

    def _read(self, stored: Stored) -> Assignment:
        planned = stored.planned
        person = self._people.known(planned.person_id)
        return Assignment(
            id=stored.id,
            person=planned.person_id,
            person_name=person.display_name if person is not None else "",
            target=planned.target,
            shift=planned.shift,
            date=planned.day,
            start=planned.starts_at,
            end=planned.ends_at,
            source=planned.source,
            external_id=planned.external_id,
            revision=stored.revision,
            updated_at=stored.updated_at,
            updated_by=stored.updated_by,
        )

    @staticmethod
    def _may_read(principal: Principal, view: LiveView) -> None:
        if not (view.can_assign or can_manage_people(principal)):
            raise ForbiddenError(
                "assignments need the permission assignments:edit on the view, or people:manage"
            )

    @staticmethod
    def _may_edit(view: LiveView) -> None:
        if not view.can_assign:
            raise ForbiddenError("assigning people needs the permission assignments:edit")


def _by(principal: Principal) -> str:
    return principal.display_name or principal.username


def _audited(principal: Principal, view: LiveView) -> Audited:
    return Audited(actor=principal.user_id, view=view.spec.id)


def _described(error: ValidationError) -> str:
    """Validation problems without the input they were about."""
    return "; ".join(
        f"{'.'.join(str(part) for part in e['loc']) or 'assignment'}: {e['msg']}"
        for e in error.errors(include_input=False, include_url=False, include_context=False)
    )
