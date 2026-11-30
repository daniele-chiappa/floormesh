"""Assignments (ADR-0041): a person of the registry assigned to what a view shows, an
entity (a bench, a line) or a place, for a shift on a date or from one time to another.

Each is written by a **source**: `manual` from FloorMesh's own pages, else the name of
the system that wrote it (a connector's id, an API client's), with that system's own
`external_id` when it has one. A source writing the same assignment again (same source
and external id) changes it, or nothing when it says the same. Each change is a
**revision**, kept after the assignment ends: its history.
"""

import uuid
from datetime import date
from typing import Final, Literal, Self

from pydantic import model_validator

from floormesh.core.model import ContractModel
from floormesh.core.types import Identifier, UtcDatetime
from floormesh.people.models import ExternalId

MANUAL: Final = "manual"
"""The source of what people write in FloorMesh's pages."""

MAX_LISTED: Final = 2000

Day = date
type TargetKind = Literal["entity", "place"]
type Change = Literal["created", "changed", "ended"]


class AssignmentTarget(ContractModel):
    """What someone is assigned to: an entity the view shows (not a person), or one of its
    places."""

    kind: TargetKind = "entity"
    id: Identifier


class AssignmentWrite(ContractModel):
    """An assignment as written: who, to what, when. When is a shift on a date (the
    calendar of the target's place says when it runs), or `start` and, unless open,
    `end`."""

    person: uuid.UUID | None = None
    """The person's id in the registry; or their `person_external_id`."""

    person_external_id: ExternalId | None = None
    """The personnel system's id of the person, for systems that do not know FloorMesh's."""

    target: AssignmentTarget
    shift: Identifier | None = None
    date: Day | None = None
    """The day the shift starts (a night shift runs into the next)."""

    start: UtcDatetime | None = None
    end: UtcDatetime | None = None
    """`None`: until further notice."""

    source: Identifier = MANUAL
    external_id: ExternalId | None = None
    """The source's own id for it: writing it again changes it."""

    @model_validator(mode="after")
    def _who_and_when(self) -> Self:
        if (self.person is None) == (self.person_external_id is None):
            raise ValueError("give the person, or their person_external_id")
        by_shift = self.shift is not None or self.date is not None
        if by_shift and (self.shift is None or self.date is None):
            raise ValueError("a shift needs its date, and a date its shift")
        if by_shift == (self.start is not None):
            raise ValueError("give a shift and its date, or a start")
        if self.end is not None and (self.start is None or self.end <= self.start):
            raise ValueError("the end must come after the start")
        return self


class Assignment(ContractModel):
    """An assignment as planners read it."""

    id: uuid.UUID
    person: uuid.UUID
    person_name: str
    target: AssignmentTarget
    shift: str | None
    date: Day | None
    start: UtcDatetime
    """When it starts: the shift's start, for one by shift."""

    end: UtcDatetime | None
    source: str
    external_id: str | None
    revision: int
    updated_at: UtcDatetime
    updated_by: str | None
    """Who changed it last: a user, or an API token's account."""


class AssignmentList(ContractModel):
    assignments: tuple[Assignment, ...]
    """Those of the view's targets in the range, by start."""

    can_edit: bool
    """You may write them here (`assignments:edit` on the view)."""


class AssignablePerson(ContractModel):
    """Someone planners may assign: active in the registry."""

    id: uuid.UUID
    display_name: str
    department: str | None
    external_id: str | None


class AssignablePeople(ContractModel):
    people: tuple[AssignablePerson, ...]
    total: int
    """How many match, these and the others."""


class StopOnDay(ContractModel):
    """A stop planned in a shift (a break), as it runs that day."""

    id: str
    start: UtcDatetime
    end: UtcDatetime


class ShiftOnDay(ContractModel):
    """A shift as it runs on a day, in one of the calendars of a view's places."""

    id: str
    calendar: str
    start: UtcDatetime
    end: UtcDatetime
    stops: tuple[StopOnDay, ...] = ()
    """The stops planned in it, by start: no work is measured in them (ADR-0026)."""


class ViewShifts(ContractModel):
    date: Day
    shifts: tuple[ShiftOnDay, ...]
    """By start; none without a calendar."""


class AssignmentRevision(ContractModel):
    """One change of an assignment: what it was after it (before it, when it ended)."""

    revision: int
    change: Change
    at: UtcDatetime
    by: str | None
    person: uuid.UUID
    target: AssignmentTarget
    shift: str | None
    date: Day | None
    start: UtcDatetime
    end: UtcDatetime | None
    source: str
    external_id: str | None
