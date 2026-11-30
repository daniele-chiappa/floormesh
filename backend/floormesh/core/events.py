"""Events published on the internal bus.

Event names follow the spec (`entity.updated`, `zone.entered`, ...) and are the
`type` discriminator of each model. Widget event triggers and outbound
connectors match on them, and widget conditions read them as `event.*`.
"""

import json
import uuid
from datetime import date
from typing import Annotated, Final, Literal

from pydantic import Field, JsonValue, StringConstraints, field_validator

from floormesh.core.entity import Entity
from floormesh.core.links import LinkSegment, LinkSpec
from floormesh.core.locations import MAX_BATCH, LocationChange
from floormesh.core.model import ContractModel
from floormesh.core.types import EntityId, Identifier, Kind, SourceId, UtcDatetime


class BaseEvent(ContractModel):
    type: str
    """Event name, e.g. `zone.entered`; each event class fixes it to a literal."""

    ts: UtcDatetime
    """When the event happened."""

    def origin(self) -> str | None:
        """Who the change came from, when it came from another system: an outbound
        connector whose `source` this is does not send it back there (ADR-0042)."""
        return None


class ZoneRef(ContractModel):
    """The zone an event refers to, without its geometry."""

    id: Identifier
    type: Kind
    """Zone type captured from the map, e.g. `danger` or `picking`."""

    name: str | None = None


class EntityUpdated(BaseEvent):
    """An entity was created or changed. `ts` is the ingestion time."""

    type: Literal["entity.updated"] = "entity.updated"
    entity: Entity
    previous: Entity | None
    """State before the update; `null` when the entity was just created."""

    changed: tuple[str, ...]
    """Names of the top-level entity fields that changed, sorted."""

    def origin(self) -> str | None:
        return self.entity.source


class EntityRemoved(BaseEvent):
    """An entity was removed. `ts` is the removal time."""

    type: Literal["entity.removed"] = "entity.removed"
    entity: Entity
    """Last known state."""

    def origin(self) -> str | None:
        return self.entity.source


class ZoneEntered(BaseEvent):
    """An entity moved into a zone. `ts` is the source time of that position."""

    type: Literal["zone.entered"] = "zone.entered"
    entity_id: EntityId
    zone: ZoneRef


class ZoneExited(BaseEvent):
    """An entity left a zone: it moved out, lost its position or was removed."""

    type: Literal["zone.exited"] = "zone.exited"
    entity_id: EntityId
    zone: ZoneRef
    since: UtcDatetime | None = None
    """When the stay began (its `zone.entered`'s time): it lasted `ts - since`. `null` when
    not known (the server restarted meanwhile)."""


class LinkUpdated(BaseEvent):
    """A cable was created or changed, or its route computed again (ADR-0021)."""

    type: Literal["link.updated"] = "link.updated"
    link: LinkSpec
    previous: LinkSpec | None
    """The cable before; `null` when it was just created."""

    segments: tuple[LinkSegment, ...]
    """Its route now, floor by floor."""

    length: float
    """Metres along the route."""


class LinkRemoved(BaseEvent):
    """A cable was removed."""

    type: Literal["link.removed"] = "link.removed"
    link: LinkSpec


class DoorEvent(BaseEvent):
    """A door, gate or window of a map changed state (ADR-0022): `entity_id` is its entity."""

    entity_id: EntityId
    kind: Kind
    """`door`, `gate`, `sectional_door` or `window`."""

    status: str
    previous: str | None


class DoorOpened(DoorEvent):
    type: Literal["door.opened"] = "door.opened"


class DoorClosed(DoorEvent):
    type: Literal["door.closed"] = "door.closed"


class DoorForced(DoorEvent):
    """Opened without a command to (or while its actuator is closed)."""

    type: Literal["door.forced"] = "door.forced"


class DoorFault(DoorEvent):
    """A command not carried out in time, or its devices disagreeing."""

    type: Literal["door.fault"] = "door.fault"


class AttendanceEvent(BaseEvent):
    """A badge at a time clock (ADR-0025): `entity_id` is the clock's entity, `person` who.

    `person` names someone: views show it as they show people, and the history keeps
    these events as long as people's own (7 days by default).
    """

    entity_id: EntityId
    person: str
    direction: Literal["in", "out"] = "in"
    read_at: str | None = None
    """When the clock read the badge, as it says."""


class AttendanceClockIn(AttendanceEvent):
    type: Literal["attendance.clock_in"] = "attendance.clock_in"


class AttendanceClockOut(AttendanceEvent):
    type: Literal["attendance.clock_out"] = "attendance.clock_out"


class AttendanceRejected(AttendanceEvent):
    """A badge the clock did not take (unknown, expired, twice in a row)."""

    type: Literal["attendance.rejected"] = "attendance.rejected"
    reason: str | None = None


class AttendanceCleared(AttendanceEvent):
    """Someone no longer counted in, with no clock-out: in for longer than
    `attendance_max_presence` (a clock-out forgotten, a badge changed), or checked out by
    hand by whoever runs an evacuation. `entity_id` is the clock they clocked in at."""

    type: Literal["attendance.cleared"] = "attendance.cleared"
    direction: Literal["in", "out"] = "out"
    reason: Literal["expired", "by_hand"]
    since: UtcDatetime | None = None
    """When they clocked in."""

    by: str | None = None
    """Who checked them out, by hand."""


class AlarmEvent(BaseEvent):
    """Something happened to an alarm (ADR-0027): it was raised, acknowledged, returned..."""

    occurrence: uuid.UUID
    rule: str
    title: str | None = None
    """The rule's title when the alarm was raised."""

    priority: str
    subject: str
    """The entity or place it is about."""

    subject_type: Literal["entity", "place"]
    floor: str | None = None
    """Where it was (an entity's floor when raised, a place's), for views of the past."""

    active: bool
    acknowledged: bool
    shelved: bool = False
    silenced: bool = False
    """Its sirens were silenced by hand."""

    message: str | None = None
    actor: str | None = None
    """Who did it, for what people do (their name); `None` for what rules and time do."""

    note: str | None = None

    @property
    def entity_id(self) -> str | None:
        return self.subject if self.subject_type == "entity" else None


class AlarmRaised(AlarmEvent):
    type: Literal["alarm.raised"] = "alarm.raised"


class AlarmReactivated(AlarmEvent):
    """Active again before it closed."""

    type: Literal["alarm.reactivated"] = "alarm.reactivated"


class AlarmReturned(AlarmEvent):
    """Its condition no longer holds: back to normal, though maybe not acknowledged."""

    type: Literal["alarm.returned"] = "alarm.returned"


class AlarmAcknowledged(AlarmEvent):
    type: Literal["alarm.acknowledged"] = "alarm.acknowledged"


class AlarmShelved(AlarmEvent):
    type: Literal["alarm.shelved"] = "alarm.shelved"


class AlarmUnshelved(AlarmEvent):
    type: Literal["alarm.unshelved"] = "alarm.unshelved"


class AlarmSilenced(AlarmEvent):
    """Its sirens silenced by hand, the alarm still waiting to be taken in charge."""

    type: Literal["alarm.silenced"] = "alarm.silenced"


class AlarmAssigned(AlarmEvent):
    """Given to someone to take care of (`assignee`, their name), or to nobody."""

    type: Literal["alarm.assigned"] = "alarm.assigned"
    assignee: str | None = None


class AlarmEscalated(AlarmEvent):
    type: Literal["alarm.escalated"] = "alarm.escalated"
    level: int = 1


class AlarmClosed(AlarmEvent):
    type: Literal["alarm.closed"] = "alarm.closed"


ALARM_EVENTS: Final[tuple[type[AlarmEvent], ...]] = (
    AlarmRaised,
    AlarmReactivated,
    AlarmReturned,
    AlarmAcknowledged,
    AlarmShelved,
    AlarmUnshelved,
    AlarmSilenced,
    AlarmAssigned,
    AlarmEscalated,
    AlarmClosed,
)


type MessageSeverity = Literal["info", "warning", "error", "critical"]
MESSAGE_SEVERITIES: Final[tuple[MessageSeverity, ...]] = ("info", "warning", "error", "critical")

MAX_MESSAGE_DATA: Final = 4096
"""Characters of a message's `data`, as JSON, at most."""


class EntityMessage(BaseEvent):
    """Something said about an entity (iteration 11, DN4): its device's error, a note
    posted through the API, an integration's answer. Kept in the history, the entity's
    journal of messages; alarm rules may watch them (`on: entity.message`)."""

    type: Literal["entity.message"] = "entity.message"
    entity_id: EntityId
    severity: MessageSeverity = "info"
    code: Annotated[str, StringConstraints(max_length=64)] | None = None
    """The device's own code for it (`E12`), when it has one."""

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    source: Annotated[str, StringConstraints(min_length=1, max_length=160)]
    """Who said it: a connector's id, `api:<username>`, `action:<id>` or `probe:<id>`."""

    data: dict[str, JsonValue] = Field(default_factory=dict)
    """Details, as the source gave them (4 KB of JSON at most)."""

    @field_validator("data")
    @classmethod
    def _small(cls, data: dict[str, JsonValue]) -> dict[str, JsonValue]:
        if len(json.dumps(data, default=str)) > MAX_MESSAGE_DATA:
            raise ValueError(f"data is at most {MAX_MESSAGE_DATA} characters of JSON")
        return data


class LocationStates(BaseEvent):
    """Storage locations whose state changed (ADR-0040), one map's, as one write changed
    them: the warehouse system's batch is one event, not thousands. Writes that say the
    same again change nothing and make no event."""

    type: Literal["location.state"] = "location.state"
    map: Identifier
    changes: tuple[LocationChange, ...] = Field(min_length=1, max_length=MAX_BATCH)
    source: str | None = None
    """Who wrote them: a connector's id, `api:` and an account's name."""

    def origin(self) -> str | None:
        return self.source


Day = date


class AssignmentEvent(BaseEvent):
    """An assignment was made, changed or ended (ADR-0041), for outbound connectors to
    tell other systems; never kept in the history (its revisions are), never sent to
    views. It names the person by their ids, not their name."""

    assignment: uuid.UUID
    revision: int
    person: uuid.UUID
    """The person's id in the registry."""

    person_external_id: str | None = None
    """The personnel system's id of the person."""

    target_kind: Literal["entity", "place"]
    target: Identifier
    shift: str | None = None
    date: Day | None = None
    start: UtcDatetime
    end: UtcDatetime | None = None
    source: str
    """Who wrote it: `manual` from FloorMesh's pages, else the writing system's name."""

    external_id: str | None = None
    """The writing system's own id for it."""

    by: str | None = None
    """Who changed it: a user, an API token's account."""

    def origin(self) -> str | None:
        return self.source


class AssignmentCreated(AssignmentEvent):
    type: Literal["assignment.created"] = "assignment.created"


class AssignmentChanged(AssignmentEvent):
    type: Literal["assignment.changed"] = "assignment.changed"


class AssignmentEnded(AssignmentEvent):
    """Ended by hand or by its source, or with its person removed from the registry: as it
    was."""

    type: Literal["assignment.ended"] = "assignment.ended"


class SirenFault(BaseEvent):
    """A siren did not do what it was told (ADR-0027): it refused, did not answer, or did
    not report the sound in time."""

    type: Literal["siren.fault"] = "siren.fault"
    entity_id: EntityId
    command: str
    reason: str


class EvacuationStarted(BaseEvent):
    """Everyone out (ADR-0028): all sirens sound the evacuation tone, the roll call starts."""

    type: Literal["evacuation.started"] = "evacuation.started"
    actor: str | None = None
    note: str | None = None
    present: int = 0
    """How many people were clocked in."""


class EvacuationEnded(BaseEvent):
    type: Literal["evacuation.ended"] = "evacuation.ended"
    actor: str | None = None
    arrived: int = 0
    missing: int = 0
    """How many of those present had not reached a muster point."""


PERSON_FIELDS: Final[dict[str, tuple[str, ...]]] = {
    "attendance.clock_in": ("person",),
    "attendance.clock_out": ("person",),
    "attendance.rejected": ("person",),
    "attendance.cleared": ("person",),
}
"""Fields of events that name people, by event type."""


class ConnectorLost(BaseEvent):
    """A connector instance stopped delivering data."""

    type: Literal["connector.lost"] = "connector.lost"
    source: SourceId
    reason: str | None = None


class ConnectorRestored(BaseEvent):
    """A connector instance that was lost delivers data again."""

    type: Literal["connector.restored"] = "connector.restored"
    source: SourceId


type Event = Annotated[
    EntityUpdated
    | EntityRemoved
    | ZoneEntered
    | ZoneExited
    | LinkUpdated
    | LinkRemoved
    | DoorOpened
    | DoorClosed
    | DoorForced
    | DoorFault
    | AttendanceClockIn
    | AttendanceClockOut
    | AttendanceRejected
    | AttendanceCleared
    | AlarmRaised
    | AlarmReactivated
    | AlarmReturned
    | AlarmAcknowledged
    | AlarmShelved
    | AlarmUnshelved
    | AlarmSilenced
    | AlarmAssigned
    | AlarmEscalated
    | AlarmClosed
    | SirenFault
    | EvacuationStarted
    | EvacuationEnded
    | ConnectorLost
    | ConnectorRestored,
    Field(discriminator="type"),
]


_EVENT_CLASSES: Final[tuple[type[BaseEvent], ...]] = (
    EntityUpdated,
    EntityRemoved,
    ZoneEntered,
    ZoneExited,
    LinkUpdated,
    LinkRemoved,
    DoorOpened,
    DoorClosed,
    DoorForced,
    DoorFault,
    AttendanceClockIn,
    AttendanceClockOut,
    AttendanceRejected,
    AttendanceCleared,
    *ALARM_EVENTS,
    SirenFault,
    EvacuationStarted,
    EvacuationEnded,
    ConnectorLost,
    ConnectorRestored,
    EntityMessage,
    LocationStates,
    AssignmentCreated,
    AssignmentChanged,
    AssignmentEnded,
)

EVENT_TYPES: dict[str, type[BaseEvent]] = {
    cls.model_fields["type"].default: cls for cls in _EVENT_CLASSES
}
"""Event classes by name, e.g. `EVENT_TYPES["zone.entered"] is ZoneEntered`."""
