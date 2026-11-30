"""Widget definitions (`widget.yaml`, spec §9) and the resolved state sent to clients.

A widget has a complete **base**, and **states** and **events** that are partial
overrides of it. States are persistent conditions of the entity (`status ==
'error'`); events are transient effects started by bus events (`zone.entered`)
that last a `duration` or until a clearing event. Overrides merge onto the base
in this order: base, then active states by increasing priority, then active
events from oldest to newest. The later ones win, key by key.

Widgets of `type: link` draw links (ADR-0021): a `line` instead of an icon and
a model, with states evaluated in a link's context (`LINK_ROOTS`). Entity
widgets may declare `relations`, links derived from the entity's attributes.
"""

import re
from datetime import timedelta
from typing import Annotated, Any, Final, Literal, Self

from pydantic import (
    Field,
    JsonValue,
    NonNegativeFloat,
    PositiveFloat,
    PositiveInt,
    StringConstraints,
    field_validator,
    model_validator,
)

from floormesh.core.events import EVENT_TYPES
from floormesh.core.expressions import ENTITY_ROOTS, Expression, allowed_roots
from floormesh.core.geometry import Vec2, Vec3
from floormesh.core.model import ContractModel
from floormesh.core.types import Color, Duration, FloorId, Identifier, Kind, Tag, WidgetId

MAX_PARTS: Final = 16
"""Parts per widget; the frontend palette has one slot per part."""

type Effect = Literal["none", "blink", "pulse"]
type AttributeType = Literal["number", "string", "boolean", "object", "array", "person", "location"]
"""`person`: who someone is (a badge, a person's id): views show it as they show people.
`location`: the code of a storage location (ADR-0040), such as a vehicle's `target`: its
window links to it on the map."""
type WidgetType = Literal["entity", "link"]
type Severity = Literal["info", "warning", "critical"]

SEVERITIES: Final[tuple[Severity, ...]] = ("info", "warning", "critical")
"""From the mildest: a container shows the worst of its children's."""

MAX_RELATIONS: Final = 8

PartName = Annotated[
    str, StringConstraints(min_length=1, max_length=32, pattern=r"^[a-z][a-z0-9_-]*$")
]
AssetName = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
]
"""A file of the widget package, e.g. `icon.svg` or `popup-error.html`."""

EventName = Annotated[str, StringConstraints(min_length=1, max_length=64)]

LINK_ROOTS: Final = frozenset(
    {"id", "kind", "origin", "status", "length", "a", "b", "attributes", "tags", "relation"}
)
"""Names a link widget's conditions can read: the link, its two ends (`a.id`, `a.kind`,
`a.status`, `a.port`, `a.port_state`), and for relations the target's details."""

EntityCondition = Annotated[Expression, allowed_roots(*ENTITY_ROOTS)]
EventCondition = Annotated[Expression, allowed_roots(*ENTITY_ROOTS, "event")]
AnyCondition = Annotated[Expression, allowed_roots(*ENTITY_ROOTS, *LINK_ROOTS)]
"""An entity's or a link's, as the widget's `type` says (checked by `WidgetSpec`)."""

_BINDING_TARGET = re.compile(r"^nodes\.[A-Za-z0-9_-]+\.(position|rotation|scale)\.[xyz]$")


class PartStyle(ContractModel):
    color: Color | None = None
    effect: Effect | None = None


class Fallback(ContractModel):
    """A procedural model (ADR-0022): used when the widget has no `model`, or while it loads."""

    generator: Identifier
    """A mesh generator installed (`box`, `agv_box`, or a plugin's)."""

    params: dict[str, JsonValue] = Field(default_factory=dict)
    params_from: dict[Identifier, EntityCondition] | None = None
    """Parameters taken from the entity, e.g. `units: attributes.units`: each combination is
    a model of its own. A value that is missing keeps the parameter of `params`."""

    parts: dict[Identifier, Identifier] | None = None
    """The generator's parts as the widget's, e.g. `{ring: signal}`. A generator's part the
    widget does not have (by name or here) goes to its `body`."""


class View2D(ContractModel):
    icon: AssetName | None = None
    size: Vec2 | None = None
    """Icon footprint in metres: length along the heading, width across it."""

    rotate: bool | None = None
    """Turn the icon with the entity's heading."""

    trail: Duration | None = None
    """How long a trail of past positions to draw; `0s` for none."""

    opacity: float | None = Field(default=None, ge=0.0, le=1.0)
    badge: AssetName | None = None
    """A small SVG drawn next to the icon, e.g. an offline marker."""

    size_from: EntityCondition | None = None
    """The footprint from the entity, e.g. `attributes.size` (a vehicle's factsheet): its
    first two numbers, length and width in metres. While it has none, `size`."""

    route_from: EntityCondition | None = None
    """Where the entity is to go, from the entity, e.g. `attributes.route` (a vehicle's
    order): points `[x, y]` in site metres, drawn dashed from it (ADR-0047)."""


class View3D(ContractModel):
    model: AssetName | None = None
    rotation_offset: float | None = None
    """Degrees to turn the model so that its front faces the entity's heading."""

    fallback: Fallback | None = None
    bindings: dict[str, EntityCondition] | None = None
    """Node properties driven by the entity,
    e.g. `nodes.fork.position.y: attributes.lift_height`."""

    @field_validator("bindings")
    @classmethod
    def _targets(cls, value: dict[str, Expression] | None) -> dict[str, Expression] | None:
        for target in value or {}:
            if not _BINDING_TARGET.match(target):
                raise ValueError(
                    f"binding target {target!r} must look like nodes.<name>.position.y"
                )
        return value


class LineStyle(ContractModel):
    """How a link is drawn (link widgets)."""

    color: Color | None = None
    width: PositiveFloat | None = None
    unit: Literal["px", "m"] | None = None
    """What `width` and `dash` are measured in: screen pixels, or metres on the floor."""

    dash: tuple[PositiveFloat, ...] | None = Field(default=None, max_length=8)
    """Dash and gap lengths, repeated (`[4, 3]` dashed, `[1, 3]` dotted); `[]` solid."""

    casing: Color | None = None
    """An outline drawn under the line, to set it off from the map."""

    opacity: float | None = Field(default=None, ge=0.0, le=1.0)
    arrows: Literal["none", "a", "b", "both"] | None = None
    """Arrowheads at an end (cables have no direction: `b` points at the second end)."""

    flow: float | None = Field(default=None, ge=-100.0, le=100.0)
    """Dashes moving along the line, in `unit` per second (negative: from `b` to `a`)."""

    effect: Effect | None = None


class Variant(ContractModel):
    """A partial override of a widget's look."""

    view2d: View2D | None = None
    view3d: View3D | None = None
    line: LineStyle | None = None
    """Link widgets only."""

    templates: dict[str, AssetName] | None = None
    """Template name → file, e.g. `popup: popup-error.html`."""

    parts: dict[PartName, PartStyle] | None = None


class Base(Variant):
    """The complete look: an entity widget's needs `view2d.icon` and `view2d.size`."""


class State(Variant):
    id: PartName
    priority: int = 0
    """Higher priorities win over lower ones when they override the same key."""

    when: AnyCondition
    severity: Severity | None = None
    """How bad the state is, for summaries: a cabinet shows the worst of its switches'."""


class EventRule(Variant):
    id: PartName | None = None
    """Defaults to the event name with its position, e.g. `zone.entered#0`."""

    on: EventName
    when: EventCondition | None = None
    """Checked when the event happens; can read `event.*` and the entity."""

    duration: Duration | Literal["until_cleared"] = timedelta(seconds=10)
    until: EventName | None = None
    """For `until_cleared`: the event that ends it. Defaults: `connector.lost` ends on
    `connector.restored` of the same source, `zone.entered` on `zone.exited` of the same zone."""

    auto_open: Literal["popup", "tooltip"] | None = None

    @field_validator("on", "until")
    @classmethod
    def _known_event(cls, value: str | None) -> str | None:
        if value is not None and value not in EVENT_TYPES:
            raise ValueError(
                f"unknown event {value!r}; available: {', '.join(sorted(EVENT_TYPES))}"
            )
        return value

    @model_validator(mode="after")
    def _clearable(self) -> Self:
        if self.duration == "until_cleared" and self.clearing_event is None:
            raise ValueError(f"{self.on} events need `until` to be cleared")
        return self

    @property
    def clearing_event(self) -> str | None:
        if self.duration != "until_cleared":
            return None
        return self.until or {
            "connector.lost": "connector.restored",
            "zone.entered": "zone.exited",
        }.get(self.on)


class Match(ContractModel):
    """Which entities (or links) the widget draws. The most specific matching widget wins."""

    kind: Kind | None = None
    """An entity's kind; for link widgets a cable's kind or a relation's id."""

    tags_any: tuple[Tag, ...] = ()
    where: AnyCondition | None = None

    @property
    def specificity(self) -> int:
        return (self.kind is not None) + bool(self.tags_any) + (self.where is not None)


class Interaction(ContractModel):
    """What authorized users may do with entities of this widget in a view (ADR-0017).

    Moving an entity also needs the team permission `entities:move` on the view,
    and a source that accepts positions from people (`manual`, or a connector
    with `manual_positions`). Entity tags override the widget: `draggable`
    allows it, `locked` forbids it.
    """

    draggable: bool = False
    rotatable: bool = False
    """The heading can be changed too (when draggable)."""

    snap: NonNegativeFloat = 0.0
    """Grid the server rounds positions to, metres; 0 for none."""

    within: tuple[Kind, ...] = ()
    """Zone types it may be put in (e.g. `picking`, `storage`); empty: anywhere on the floor."""

    floors: tuple[FloorId, ...] = ()
    """Floors it may be put on; empty: any floor of the view."""

    create: bool = False
    """Users with `entities:move` may add new ones from the view's palette."""


class Relation(ContractModel):
    """Links an entity has with others, from its attributes (ADR-0021): not stored,
    derived by the server and drawn by a link widget."""

    id: Kind
    """The relation, and the kind of its links (`ap`, `ap_candidates`)."""

    to: EntityCondition
    """The other entities: an id, a list of ids, or objects with an `id` (their other
    fields are the link's `relation.*`), e.g. `attributes.ap_candidates`."""

    max: PositiveInt = Field(default=8, le=64)
    """At most this many links (the first ones)."""

    widget: WidgetId | None = None
    """The link widget that draws them; `null`: the one matching the relation's id."""


class WidgetHistory(ContractModel):
    """What the history keeps of the entities drawn with a widget (ADR-0023): their
    status, tags, parent and declared attributes, but these."""

    exclude: tuple[str, ...] = ()
    """Declared attributes left out: they change too often to be worth it, or say too much."""

    numbers_every: Duration | None = None
    """How often numbers (a battery, a signal) are kept at most: 10 s unless said. A survey
    robot's signal, for heatmaps, every second."""


type FieldType = Literal["string", "integer", "number", "boolean", "choice"]

MAX_ACTIONS: Final = 16
MAX_FIELDS: Final = 8


class ActionField(ContractModel):
    """An input of an action, filled in the entity's window."""

    id: PartName
    label: str | None = Field(default=None, max_length=64)
    type: FieldType = "string"
    required: bool = False
    options: tuple[str, ...] = Field(default=(), max_length=32)
    """The values of a `choice`."""

    min: float | None = None
    max: float | None = None
    initial: JsonValue = None
    """What the field starts with, and the value when left empty."""

    @model_validator(mode="after")
    def _options(self) -> Self:
        if self.type == "choice" and not self.options:
            raise ValueError(f"field {self.id!r}: a choice needs options")
        if self.type != "choice" and self.options:
            raise ValueError(f"field {self.id!r}: only a choice has options")
        return self


class ActionCommand(ContractModel):
    """A command for the entity's device, sent through its connector (ADR-0025)."""

    name: Identifier
    args: dict[str, JsonValue] = Field(default_factory=dict)
    """`"{field}"` is the value of that field (typed); in a longer text, its text."""

    role: PartName | None = None
    """For a station (`station`): the device it goes to, by its role; the first by default."""


type ActionEffect = Literal["set", "command", "call"]


class MessageTemplate(ContractModel):
    """A message about the entity (its journal), from an integration's results: `{name}`
    stands for a result."""

    text: str = Field(min_length=1, max_length=500)
    severity: str = Field(default="info", max_length=64)
    """`info`, `warning`, `error` or `critical`, or a result that is one (`{level}`):
    `info` when it is none of them."""

    code: str | None = Field(default=None, max_length=64)


class ActionCall(ContractModel):
    """A call to an HTTP integration (ADR-0036), about the entity (`{entity.…}` in its
    templates)."""

    integration: Identifier
    args: dict[str, JsonValue] = Field(default_factory=dict)
    """The integration's parameters: `"{field}"` is that field's value (typed); in a longer
    text, its text."""

    message: str | None = Field(default=None, max_length=500)
    """Shown in the entity's window once it answered: a text over its results
    (`Bench {state}`)."""

    attributes: dict[str, JsonValue] | None = None
    """Attributes set from its results once it answered: `{bench_state: "{state}"}`."""

    post: MessageTemplate | None = None
    """A message for the entity's journal once it answered, over its results."""


class PresenceSpec(ContractModel):
    """Presence (ADR-0037): an entity its source has not spoken of for `offline_after` gets
    the status `offline`, and the one it had back with the next message."""

    offline_after: Duration
    """Silence after which it is offline (`120s`): longer than the source's reporting
    period, at least 5 seconds."""

    expected: Literal["always", "in_shift"] | None = None
    """When it should be heard from: `presence.expected` for its states, views and alarm
    rules (an offline device expected now is a problem; one off between shifts is not)."""

    @field_validator("offline_after")
    @classmethod
    def _long_enough(cls, value: timedelta) -> timedelta:
        if value < timedelta(seconds=5):
            raise ValueError("offline_after is at least 5 seconds")
        return value


MAX_PROBES: Final = 8


class ProbeSpec(ContractModel):
    """An automatic probe (iteration 11, DN5): when its condition becomes true on an entity,
    the server calls an integration about it, and keeps what it answered as a message of
    the entity's journal and attributes. Never while the entity is offline."""

    id: PartName
    when: EntityCondition
    """What starts it, as it becomes true: `status == 'error'`."""

    integration: Identifier
    args: dict[str, JsonValue] = Field(default_factory=dict)
    """The integration's parameters, templates over the entity: `"{attributes.lot}"`."""

    cooldown: Duration = timedelta(minutes=5)
    """At least this long between two of its calls for one entity (10 s at least)."""

    post: MessageTemplate | None = None
    """A message for the entity's journal once it answered, over its results."""

    attributes: dict[str, JsonValue] | None = None
    """Attributes set from its results once it answered: `{diagnosis: "{cause}"}`."""

    failures: bool = False
    """Also a warning in the journal when the call fails (always in the integration's log)."""

    @field_validator("cooldown")
    @classmethod
    def _not_too_often(cls, value: timedelta) -> timedelta:
        if value < timedelta(seconds=10):
            raise ValueError("cooldown is at least 10 seconds")
        return value


class WidgetAction(ContractModel):
    """What people with `entities:operate` may do with an entity (ADR-0025): set some of its
    attributes, send its device a command, or call an integration (ADR-0036)."""

    id: PartName
    label: str = Field(min_length=1, max_length=64)
    when: EntityCondition | None = None
    """Offered only while the entity matches."""

    fields: tuple[ActionField, ...] = Field(default=(), max_length=MAX_FIELDS)
    set: dict[str, JsonValue] | None = None
    """Attributes set, `"{field}"` standing for a field's value."""

    command: ActionCommand | None = None
    call: ActionCall | None = None
    confirm: str | None = Field(default=None, max_length=200)
    """Asked before it runs."""

    style: Literal["default", "primary", "danger"] = "default"

    @model_validator(mode="after")
    def _one_effect(self) -> Self:
        if sum(effect is not None for effect in (self.set, self.command, self.call)) != 1:
            raise ValueError(f"action {self.id!r}: it does `set`, `command` or `call`, one of them")
        ids = [field.id for field in self.fields]
        if len(set(ids)) != len(ids):
            raise ValueError(f"action {self.id!r}: field ids must be unique")
        return self


type MetricKind = Literal["rate", "mean", "sum", "count", "time_in", "ratio"]

MAX_METRICS: Final = 16


class MetricSpec(ContractModel):
    """A number the server derives from an entity's data over time (ADR-0026)."""

    id: PartName
    kind: MetricKind
    """`rate`: how much a counter (`of`) grows `per` time; `sum`: how much it grew;
    `mean`: the mean of a number (`of`) over time; `count`: how many times `when` became
    true; `time_in`: the share of the time `when` held; `ratio`: one metric declared
    before it over another (`ratio: [rate, shift_rate]`)."""

    of: EntityCondition | None = None
    when: EntityCondition | None = None
    ratio: tuple[PartName, PartName] | None = None
    window: Duration | Literal["shift"] = timedelta(minutes=15)
    """How far back it looks; `shift`: since the current shift began (none out of shifts)."""

    per: Duration = timedelta(hours=1)
    """The unit of a `rate`: per hour by default."""

    productive: bool = False
    """Only the time in shifts and out of planned stops counts (the place's calendar)."""

    @property
    def span(self) -> timedelta:
        """How much of the past it may read: a shift's is at most a day."""
        return self.window if isinstance(self.window, timedelta) else timedelta(days=1)

    @model_validator(mode="after")
    def _inputs(self) -> Self:
        needs = {"count": "when", "time_in": "when", "ratio": "ratio"}.get(self.kind, "of")
        if getattr(self, needs) is None:
            raise ValueError(f"metric {self.id!r}: a {self.kind} needs `{needs}`")
        for name in ("of", "when", "ratio"):
            if name != needs and getattr(self, name) is not None:
                raise ValueError(f"metric {self.id!r}: a {self.kind} takes no `{name}`")
        if (isinstance(self.window, timedelta) and self.window <= timedelta(0)) or (
            self.per <= timedelta(0)
        ):
            raise ValueError(f"metric {self.id!r}: `window` and `per` are positive")
        return self


MAX_TOTALS: Final = 8

Unit = Annotated[str, StringConstraints(min_length=1, max_length=16, strip_whitespace=True)]


class TotalSpec(ContractModel):
    """A counter whose growth the server keeps by the hour, for years (ADR-0048):
    energy from a meter, pieces from a workbench."""

    id: PartName
    of: EntityCondition
    """The counter: a number that grows (a counter going back was reset)."""

    unit: Unit | None = None
    """What it counts in (`kWh`, `m3`, `pieces`), for people and reports."""


OEE_METRICS: Final = ("availability", "performance", "quality", "oee", "oee_hour", "unexplained")
"""The metrics an entity with `oee` gets: its shift's OEE and ratios, its last hour's, and
how long the stop it is in has gone without a reason."""


type LossCategory = Literal["breakdown", "material", "tooling", "quality", "organisation", "other"]
"""What a stop is lost to, for the losses' cascade and Pareto."""

ReasonId = Annotated[
    str, StringConstraints(min_length=1, max_length=22, pattern=r"^[a-z0-9][a-z0-9_-]*$")
]


class ReasonSpec(ContractModel):
    """A reason a widget's entities stop for (ADR-0055)."""

    id: ReasonId
    """As the entity says it: `attributes.reason == 'material'`."""

    label: str = Field(min_length=1, max_length=64)
    category: LossCategory = "other"


class OeeSpec(ContractModel):
    """How a widget's entities produce, for their OEE (ADR-0055): when they run, are set up
    or are stopped, the totals counting their pieces, and their ideal cycle."""

    running: EntityCondition
    """When it produces: `attributes.phase == 'running'`."""

    setup: EntityCondition | None = None
    stopped: EntityCondition | None = None
    """When a problem stops it (planned stops are the calendar's)."""

    reason: EntityCondition | None = None
    """Why it stopped, as text: `attributes.reason`."""

    pieces: PartName
    """The total (of the widget's `totals`) that counts the pieces made, good or not."""

    scrap: PartName | None = None
    """The total that counts those scrapped."""

    cycle: Duration | None = None
    """The ideal cycle: how long a piece should take."""

    cycle_of: EntityCondition | None = None
    """The ideal cycle the entity says, in seconds (an order's); `cycle` when it says none."""

    micro_stop: Duration = timedelta(0)
    """A stop shorter than this counts as run time, lost to performance."""

    reasons: tuple[ReasonSpec, ...] = Field(default=(), max_length=40)
    """The reasons its entities stop for, to give afterwards; any, without a list."""

    @model_validator(mode="after")
    def _cycle(self) -> Self:
        if self.cycle is None and self.cycle_of is None:
            raise ValueError("oee: `cycle` or `cycle_of`, the ideal cycle")
        if self.cycle is not None and self.cycle <= timedelta(0):
            raise ValueError("oee: `cycle` is positive")
        if self.reason is not None and self.stopped is None:
            raise ValueError("oee: a `reason` is a stop's: `stopped` too")
        ids = [reason.id for reason in self.reasons]
        if len(set(ids)) != len(ids):
            raise ValueError("oee: reason ids must be unique")
        return self


type Carrier = Literal["electricity", "gas", "water", "compressed_air", "heat"]


class MeterSpec(ContractModel):
    """Its entities are meters (ADR-0048): what they measure, which of the widget's totals
    is their reading, and which metric their rate (a power, a flow)."""

    carrier: Carrier
    total: PartName
    """The total that is the meter's reading: a counter that only grows, with a unit."""

    rate: PartName | None = None
    """A `rate` metric of the reading (kW for kWh): what places add up live."""


class AasSpec(ContractModel):
    """Its entities as Asset Administration Shells (ADR-0049)."""

    export: bool = False
    """Served by each view that shows them, at `/api/views/{view}/aas/v3` (never people)."""


class DeviceRole(ContractModel):
    """A device a station takes its state from (ADR-0025): a counter, a terminal, a badge."""

    role: PartName
    attributes: dict[str, EntityCondition] = Field(default_factory=dict)
    """The station's attributes, read from the device: `pieces: attributes.count`."""

    status: EntityCondition | None = None
    """The station's status, read from the device (the first role that says)."""


class StationSpec(ContractModel):
    """The widget's fixtures on a map are live entities, whose state comes from their
    devices (`sources: "counter:CNT-1, badge:BDG-1"`) by role (ADR-0025)."""

    kind: Kind
    devices: tuple[DeviceRole, ...] = Field(min_length=1, max_length=8)
    offline: str = "offline"
    """The status while none of its devices that give one reports."""

    @model_validator(mode="after")
    def _roles(self) -> Self:
        roles = [device.role for device in self.devices]
        if len(set(roles)) != len(roles):
            raise ValueError("station roles must be unique")
        return self


class WidgetSpec(ContractModel):
    id: WidgetId
    type: WidgetType = "entity"
    """`entity` draws entities (icon, model); `link` draws links between them (a line)."""

    version: str = "0.1.0"
    name: str | None = None
    match: Match = Match()
    attributes_schema: dict[str, AttributeType] = Field(default_factory=dict)
    parts: tuple[PartName, ...] = Field(default=(), max_length=MAX_PARTS)
    base: Base
    states: tuple[State, ...] = ()
    events: tuple[EventRule, ...] = ()
    interaction: Interaction | None = None
    """Placing and moving entities in views; `None`: they only move with their data."""

    relations: tuple[Relation, ...] = Field(default=(), max_length=MAX_RELATIONS)
    """Entity widgets: links derived from the entity's attributes."""

    endpoints: tuple[Kind, ...] = ()
    """Link widgets: kinds of entity its cables may join; empty: any."""

    history: WidgetHistory | None = None
    actions: tuple[WidgetAction, ...] = Field(default=(), max_length=MAX_ACTIONS)
    """What people with `entities:operate` may do with its entities (ADR-0025)."""

    metrics: tuple[MetricSpec, ...] = Field(default=(), max_length=MAX_METRICS)
    """Numbers the server derives from its entities' data over time (ADR-0026)."""

    totals: tuple[TotalSpec, ...] = Field(default=(), max_length=MAX_TOTALS)
    """Counters whose growth the server keeps by the hour, for years (ADR-0048)."""

    meter: MeterSpec | None = None
    """Its entities are meters of a carrier, read from one of its totals (ADR-0048)."""

    station: StationSpec | None = None
    """Its fixtures on maps are live entities fed by their devices (ADR-0025)."""

    aas: AasSpec | None = None
    """Its entities as Asset Administration Shells, served by views (ADR-0049)."""

    presence: PresenceSpec | None = None
    """When its entities count as offline, and when they should be heard from (ADR-0037)."""

    probes: tuple[ProbeSpec, ...] = Field(default=(), max_length=MAX_PROBES)
    """Integrations the server calls about its entities when something happens to them."""

    oee: OeeSpec | None = None
    """How its entities produce: their time in each state kept, and their OEE (ADR-0055)."""

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if len(set(self.parts)) != len(self.parts):
            raise ValueError("parts must be unique")
        self._check_type()
        declared = set(self.parts)
        for label, variant in (
            ("base", self.base),
            *((f"state {s.id!r}", s) for s in self.states),
            *((f"event {e.on!r}", e) for e in self.events),
        ):
            if unknown := set(variant.parts or {}) - declared:
                raise ValueError(f"{label} styles undeclared part(s) {', '.join(sorted(unknown))}")
        ids = [state.id for state in self.states]
        if len(set(ids)) != len(ids):
            raise ValueError("state ids must be unique")
        relations = [relation.id for relation in self.relations]
        if len(set(relations)) != len(relations):
            raise ValueError("relation ids must be unique")
        actions = [action.id for action in self.actions]
        if len(set(actions)) != len(actions):
            raise ValueError("action ids must be unique")
        probes = [probe.id for probe in self.probes]
        if len(set(probes)) != len(probes):
            raise ValueError("probe ids must be unique")
        for probe in self.probes:
            if (
                self.attributes_schema
                and probe.attributes
                and (unknown := set(probe.attributes) - set(self.attributes_schema))
            ):
                raise ValueError(
                    f"probe {probe.id!r} sets undeclared attribute(s) {', '.join(sorted(unknown))}"
                )
        if self.station is not None:
            if self.match.kind != self.station.kind:
                raise ValueError(
                    f"a station widget matches its kind: match.kind {self.station.kind!r}"
                )
            roles = {device.role for device in self.station.devices}
            for action in self.actions:
                if action.command is not None and action.command.role not in (None, *roles):
                    raise ValueError(
                        f"action {action.id!r}: no device of role {action.command.role!r}"
                    )
        metrics: list[str] = []
        for metric in self.metrics:
            if metric.id in metrics:
                raise ValueError("metric ids must be unique")
            if metric.ratio is not None and (unknown := set(metric.ratio) - set(metrics)):
                raise ValueError(
                    f"metric {metric.id!r} divides metric(s) not declared before it: "
                    f"{', '.join(sorted(unknown))}"
                )
            metrics.append(metric.id)
        totals = [total.id for total in self.totals]
        if len(set(totals)) != len(totals):
            raise ValueError("total ids must be unique")
        if self.oee is not None:
            if taken := sorted(set(metrics) & set(OEE_METRICS)):
                raise ValueError(f"metric(s) {', '.join(taken)}: the OEE's (`oee`) already")
            counted = [self.oee.pieces, *([self.oee.scrap] if self.oee.scrap else [])]
            if missing := [total for total in counted if total not in totals]:
                raise ValueError(f"oee counts total(s) not in `totals`: {', '.join(missing)}")
        if self.meter is not None:
            self._check_meter(self.meter)
        for action in self.actions:
            sets = action.set
            if sets is None and action.call is not None:
                sets = action.call.attributes
            if (
                self.attributes_schema
                and sets
                and (unknown := set(sets) - set(self.attributes_schema))
            ):
                raise ValueError(
                    f"action {action.id!r} sets undeclared attribute(s) "
                    f"{', '.join(sorted(unknown))}"
                )
        if self.history is not None and (
            unknown := set(self.history.exclude) - set(self.attributes_schema)
        ):
            raise ValueError(
                f"history excludes undeclared attribute(s) {', '.join(sorted(unknown))}"
            )
        return self

    def _check_meter(self, meter: MeterSpec) -> None:
        reading = next((total for total in self.totals if total.id == meter.total), None)
        if reading is None:
            raise ValueError(f"a meter reads one of the widget's totals, not {meter.total!r}")
        if reading.unit is None:
            raise ValueError(f"a meter's total needs a unit: {meter.total!r}")
        if meter.rate is not None and not any(
            metric.id == meter.rate and metric.kind == "rate" for metric in self.metrics
        ):
            raise ValueError(f"a meter's rate is one of the widget's rate metrics: {meter.rate!r}")

    def numbers_every(self) -> timedelta | None:
        return self.history.numbers_every if self.history is not None else None

    def recorded_attributes(self) -> frozenset[str] | None:
        """The attributes the history keeps: those declared, but those excluded and those
        naming people (which would outlive people's own history, ADR-0025); all of them
        (`None`) for a widget that declares none, such as the generic one."""
        if not self.attributes_schema:
            return None
        excluded = set(self.history.exclude) if self.history is not None else set()
        return frozenset(self.attributes_schema) - excluded - self.person_attributes()

    def person_attributes(self) -> frozenset[str]:
        """The attributes naming people (`person`), shown as the view shows people."""
        return frozenset(k for k, t in self.attributes_schema.items() if t == "person")

    def _check_type(self) -> None:
        variants: list[tuple[str, Variant]] = [
            ("base", self.base),
            *((f"state {s.id!r}", s) for s in self.states),
            *((f"event {e.on!r}", e) for e in self.events),
        ]
        conditions = [
            ("match.where", self.match.where),
            *((f"state {s.id!r}", s.when) for s in self.states),
        ]
        if self.type == "entity":
            view2d = self.base.view2d
            if view2d is None or view2d.icon is None or view2d.size is None:
                raise ValueError("the base needs view2d.icon and view2d.size")
            if lined := [label for label, variant in variants if variant.line is not None]:
                raise ValueError(f"{', '.join(lined)}: `line` is for link widgets")
            if self.endpoints:
                raise ValueError("`endpoints` is for link widgets")
            roots = ENTITY_ROOTS
        else:
            for label, variant in variants:
                if variant.view2d or variant.view3d or variant.parts:
                    raise ValueError(f"{label}: link widgets draw a `line`, not icons or models")
            for name in ("parts", "events", "relations", "actions", "metrics", "station"):
                if getattr(self, name):
                    raise ValueError(f"link widgets have no `{name}`")
            if self.interaction is not None:
                raise ValueError("link widgets have no `interaction`: cables are edited apart")
            roots = LINK_ROOTS
        for label, condition in conditions:
            if condition is not None and (unknown := condition.roots - roots):
                names = ", ".join(sorted(unknown))
                raise ValueError(f"{label}: unknown name(s) {names} for a {self.type} widget")

    def event_id(self, index: int) -> str:
        rule = self.events[index]
        return rule.id or f"{rule.on}#{index}"

    def attribute_problems(self, attributes: dict[str, Any]) -> list[str]:
        """Attributes whose type does not match `attributes_schema` (missing ones are fine)."""
        checks: dict[str, tuple[type, ...]] = {
            "number": (int, float),
            "string": (str,),
            "person": (str,),
            "location": (str,),
            "boolean": (bool,),
            "object": (dict,),
            "array": (list, tuple),
        }
        problems = []
        for name, expected in self.attributes_schema.items():
            if name not in attributes or attributes[name] is None:
                continue
            value = attributes[name]
            wrong_bool = expected == "number" and isinstance(value, bool)
            if wrong_bool or not isinstance(value, checks[expected]):
                problems.append(f"{name} should be a {expected}")
        return problems


# --- resolved state (sent to clients with every entity) -----------------------------------


class ResolvedView2D(ContractModel):
    icon: str
    size: Vec2
    rotate: bool
    trail: NonNegativeFloat
    """Seconds."""

    opacity: float
    badge: str | None
    route: tuple[Vec2, ...] = ()
    """Where it is to go next, in site metres (`route_from`), at most 500 points."""

    route_floors: tuple[FloorId | None, ...] = ()
    """The floor of each point of `route`, when some say theirs (`[x, y, floor]`, a
    vehicle's order through an elevator): `null` for one that does not, on the entity's
    floor. Empty when none says (ADR-0067)."""


class Slots(ContractModel):
    """Where a model holds other things (the units of a cabinet), in its own frame: metres,
    z up, its front towards `+x`. The things inside are drawn with their front on
    `origin.x`, from `origin.z` up, `pitch` apart."""

    origin: Vec3
    """The front of the first slot: its bottom, centred across the model."""

    pitch: float
    count: int


class ResolvedView3D(ContractModel):
    model: str | None
    rotation_offset: float
    fallback: Fallback | None
    bindings: dict[str, JsonValue]
    """Binding targets with their current values."""

    slots: Slots | None = None
    """Where the entities inside this one are drawn (ADR-0022): a cabinet's units."""


class AutoOpen(ContractModel):
    template: Literal["popup", "tooltip"]
    event: str
    """Id of the event occurrence; open it once per occurrence."""


class ResolvedInteraction(ContractModel):
    """What the widget and the entity's tags allow; the view says who may do it."""

    draggable: bool
    rotatable: bool
    snap: NonNegativeFloat
    within: tuple[str, ...]
    floors: tuple[str, ...]


class ResolvedLine(ContractModel):
    color: Color
    width: PositiveFloat
    unit: Literal["px", "m"]
    dash: tuple[PositiveFloat, ...]
    """Empty: solid."""

    casing: Color | None
    opacity: float
    arrows: Literal["none", "a", "b", "both"]
    flow: float
    effect: Effect


class ResolvedLinkWidget(ContractModel):
    """Everything a client needs to draw a link, already decided by the server."""

    widget: WidgetId
    states: tuple[str, ...]
    """Active state ids, highest priority first."""

    line: ResolvedLine
    templates: dict[str, str]
    severity: Severity | None = None
    """The worst severity of the active states."""


class ResolvedAction(ContractModel):
    """An action offered now: to a subscriber with `entities:operate`, while its `when` holds."""

    id: str
    label: str
    fields: tuple[ActionField, ...] = ()
    effect: ActionEffect
    confirm: str | None = None
    style: Literal["default", "primary", "danger"] = "default"


class ResolvedWidget(ContractModel):
    """Everything a client needs to draw an entity, already decided by the server."""

    widget: WidgetId
    states: tuple[str, ...]
    """Active state ids, highest priority first."""

    events: tuple[str, ...]
    """Active event ids, newest first."""

    parts: dict[str, PartStyle]
    """Overridden parts only, with their colour and effect."""

    view2d: ResolvedView2D
    view3d: ResolvedView3D
    templates: dict[str, str]
    auto_open: AutoOpen | None
    interaction: ResolvedInteraction | None = None
    """`null` unless the entity can be moved by hand (widget capability, tags)."""

    severity: Severity | None = None
    """The worst severity of the active states."""

    actions: tuple[ResolvedAction, ...] = ()
    """What the subscriber may do with it now (ADR-0025)."""


class WidgetInfo(ContractModel):
    """A widget as listed by `GET /api/widgets`, with its asset URLs."""

    id: WidgetId
    version: str
    name: str | None
    match: Match
    parts: tuple[str, ...]
    spec: WidgetSpec
    meshes: dict[str, str]
    """Asset name (icon or model) → URL of its mesh (`.glb`, vertex colours + `_PART`)."""

    assets: dict[str, str]
    """Other files (templates, badges) → URL."""
