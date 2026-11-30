"""Alarms (ADR-0027): the rules people write, and the occurrences they raise.

A rule watches entities, places or events. It is written like a view (YAML or
JSON), checked when saved, and kept with a revision:

    id: slow-bench
    title: A workbench slower than its shift
    priority: high
    scope: entity
    kinds: [workbench]
    places: [assembly]                 # and the places under them
    when: "attributes.phase == 'running' and metrics.vs_shift < 0.7"
    delay: 5m                          # holding that long before it raises
    clear_delay: 1m
    in_shift: true                     # only while the place works
    message: "{id} runs at {metrics.vs_shift:.0%} of its shift"
"""

import uuid
from datetime import datetime, timedelta
from typing import Annotated, Any, Final, Literal, Self

from pydantic import Field, JsonValue, StringConstraints, model_validator

from floormesh.core.events import EVENT_TYPES
from floormesh.core.expressions import ENTITY_ROOTS, Expression, allowed_roots
from floormesh.core.model import ContractModel
from floormesh.core.types import Duration, Identifier, Kind, Tag

STATE_EVENTS: Final = frozenset({"entity.updated", "entity.removed"})
"""Entities' states, which `entity` rules watch: no event for rules."""

type Priority = Literal["urgent", "high", "medium", "low"]
PRIORITIES: Final[tuple[Priority, ...]] = ("urgent", "high", "medium", "low")
"""Most pressing first."""

type Scope = Literal["entity", "place", "event"]

PLACE_ROOTS: Final = frozenset(
    {
        "id",
        "name",
        "level",
        "type",
        "floor",
        "entities",
        "people",
        "present",
        "metrics",
        "energy",
        "shift",
        "working",
    }
)
"""Names a place rule's `when` reads: the place's summary (`live.places`), what it uses
by carrier now (`energy.electricity`, kW; ADR-0048) and whether it works (`working`: in a
shift and in no planned stop; `shift`, the shift's id)."""

PERSON_KINDS: Final = frozenset({"person"})

RuleId = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9._-]*$")
]
RULE_ROOTS: Final = ENTITY_ROOTS - {"alarm"}
"""What entity and event rules read of an entity: all but its alarms (a rule on alarms
would feed itself)."""

EntityCondition = Annotated[Expression, allowed_roots(*RULE_ROOTS)]
EventCondition = Annotated[Expression, allowed_roots(*RULE_ROOTS, "event")]
PlaceCondition = Annotated[Expression, allowed_roots(*PLACE_ROOTS)]


class AlarmRuleSpec(ContractModel):
    """An alarm rule, as written."""

    id: RuleId
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    priority: Priority = "medium"
    scope: Scope = "entity"

    kinds: tuple[Kind, ...] = ()
    """`entity` and `event`: the kinds of entity it watches; empty: any (but people)."""

    tags_any: tuple[Tag, ...] = ()
    places: tuple[Identifier, ...] = ()
    """Entities (or places) in these places, and those under them; empty: anywhere."""

    levels: tuple[Kind, ...] = ()
    """`place`: the levels of place it watches (`work_centre`); empty: any."""

    where: EntityCondition | None = None
    """`entity` and `event`: which of them it watches."""

    when: Expression | None = None
    """`entity`: active while it holds on the entity; `place`: on the place's summary;
    `event`: which events raise it (with `event.*`)."""

    on: Annotated[str, StringConstraints(min_length=1, max_length=64)] | None = None
    """`event`: the event type that raises it (`door.forced`)."""

    delay: Duration = timedelta(0)
    """`entity` and `place`: how long the condition holds before the alarm is raised."""

    clear_delay: Duration = timedelta(0)
    """`entity` and `place`: how long it no longer holds before the alarm returns."""

    clear_after: Duration = timedelta(minutes=1)
    """`event`: how long after the event the alarm returns."""

    latched: bool = False
    """It stays until acknowledged, even returned."""

    in_shift: bool = False
    """Only while its places work: not between shifts nor in planned stops."""

    message: Annotated[str, StringConstraints(max_length=500)] | None = None
    """What happened, with `{id}`, `{attributes.x}`, `{metrics.x}`, `{event.x}` placeholders; a
    number's format after a colon (`{metrics.vs_shift:.0%}`)."""

    enabled: bool = True
    """Out of service when false: nothing raised, open occurrences closed."""

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.scope == "event":
            if self.on is None:
                raise ValueError("an event rule says the event it watches (`on`)")
            alarms = self.on.startswith("alarm.")
            if self.on not in EVENT_TYPES or self.on in STATE_EVENTS or alarms:
                raise ValueError(f"unknown event {self.on!r} for an alarm rule")
            if self.when is not None:
                self.when.require_roots(RULE_ROOTS | {"event"})
            if self.delay or self.clear_delay:
                raise ValueError(
                    "an event rule raises on its event and returns `clear_after` from the "
                    "last one: no `delay` nor `clear_delay`"
                )
        else:
            if self.on is not None:
                raise ValueError("only event rules have `on`")
            if self.when is None:
                raise ValueError(f"a {self.scope} rule says when it is active (`when`)")
            self.when.require_roots(PLACE_ROOTS if self.scope == "place" else RULE_ROOTS)
        if self.scope == "place":
            if self.kinds or self.tags_any or self.where is not None:
                raise ValueError("a place rule watches places: `places` and `levels` only")
        elif self.levels:
            raise ValueError("only place rules have `levels`")
        if people := PERSON_KINDS & set(self.kinds):
            raise ValueError(
                f"alarm rules never watch people ({', '.join(sorted(people))}): "
                "watch their places or their devices"
            )
        return self


class AlarmRuleInfo(ContractModel):
    id: RuleId
    title: str
    priority: Priority
    scope: Scope
    enabled: bool
    revision: int
    """Send it back as `If-Match` when saving."""

    spec: AlarmRuleSpec
    created_at: datetime
    updated_at: datetime


type Subject = Literal["entity", "place"]
type JournalAction = Literal[
    "raised",
    "acknowledged",
    "returned",
    "reactivated",
    "shelved",
    "unshelved",
    "silenced",
    "assigned",
    "commented",
    "escalated",
    "notified",
    "closed",
]


class AlarmOccurrence(ContractModel):
    """One rule's alarm about one subject, from when it was raised until it closed."""

    id: uuid.UUID
    rule: RuleId
    title: str
    priority: Priority
    subject: Identifier
    """The entity or place it is about."""

    subject_type: Subject
    active: bool
    """Its condition holds (or its event is recent); returned otherwise."""

    acknowledged: bool
    raised_at: datetime
    acknowledged_at: datetime | None = None
    acknowledged_by: str | None = None
    """Who took it in charge (their display name)."""

    note: str | None = None
    returned_at: datetime | None = None
    closed_at: datetime | None = None
    shelved_until: datetime | None = None
    silenced_at: datetime | None = None
    """Its sirens silenced by hand (until it is active again)."""

    assigned_to: str | None = None
    escalation: int = 0
    """The level of escalation reached (0: none yet)."""

    escalated_at: datetime | None = None
    """When it last escalated, or was told again."""

    message: str | None = None
    data: dict[str, JsonValue] = Field(default_factory=dict)


class AlarmNotification(ContractModel):
    """A notification of an alarm, to one channel (ADR-0027)."""

    channel: str
    level: int | None = None
    attempts: int
    delivered_at: datetime | None = None
    failed_at: datetime | None = None
    """Given up."""

    last_error: str | None = None


class JournalEntry(ContractModel):
    ts: datetime
    action: JournalAction
    actor: str | None = None
    note: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
