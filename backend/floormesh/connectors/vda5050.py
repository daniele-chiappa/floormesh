"""`vda5050`: AGV fleets speaking VDA 5050 2.x or 3.0 over MQTT (ADR-0047).

VDA 5050 vehicles publish on `<interface>/<major version>/<manufacturer>/<serial number>/<topic>`,
e.g. `uagv/v2/KIT/0001/state` or `vda5050/v3/KIT/0001/state`. The instance listens to one
major version (`major_version`, `v2` unless it says) or to both (`any`), and reads each
message as its topic's version says (else as its `version` field does): 3.0 renamed what
2.x called `agvPosition`, `batteryState`, `eStop` and the factsheet's speeds and kinds, and
added error levels, operating modes and a connection state, read here as their 2.x
counterparts where they have one. This connector reads:

- `state`: position (`agvPosition`, in the vehicle's map frame), battery,
  loads, errors, safety state, operating mode, and the order's nodes: those
  released (`route`) and those on the horizon (`route_horizon`), as points of
  the site with their floors (`[x, y, floor]`: an order may go through an
  elevator to another map);
- `visualization`: the position alone, as often as the vehicle sends it;
- `factsheet`: its size (`size`, length, width and height, metres), series,
  kinematics and top speed;
- `connection`: `OFFLINE` and `CONNECTIONBROKEN` mark the vehicle `offline`.

Positions are placed on a floor through `maps`: each VDA 5050 `mapId` gets a
floor and, when the vehicle's map frame differs from the site frame, an offset
and a rotation.

With `commands: true` it also tells vehicles what to do (ADR-0047): `stop` and
`resume` (instant actions `startPause` and `stopPause`), `cancel_order`
(`cancelOrder`), and `order` (an order, validated, as the fleet manager would send
it). Off by default: whether a fleet takes orders from FloorMesh is the site's choice.
Each vehicle is told in its own version (ADR-0067): an order is written once, its edges
with the ids of the nodes they join or without, and goes to a 2.x vehicle with them and to
a 3.0 one without. A 3.0 vehicle in an operating mode where fleet control is not in
control is sent only what 3.0 lets it have, the rest refused, saying its mode.

With `profile`, each vehicle has that profile (ADR-0066) as its attribute `profile`, and
`fits_profile` says whether its factsheet's length and width fit the profile of that name
on the map of its floor; one that does not is in the instance's log.
"""

import itertools
import json
import math
import re
import uuid
from datetime import UTC, datetime
from typing import Any, Final, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from floormesh.connectors.base import (
    CommandOutcome,
    ConnectorConfig,
    ConnectorContext,
    InboundConnector,
)
from floormesh.connectors.mapping import MappingError
from floormesh.connectors.mqtt import BrokerConfig, client, payload_bytes, topic_pattern
from floormesh.connectors.templates import MISSING, render
from floormesh.core.entity import Entity, EntityPatch
from floormesh.core.geometry import Vec2
from floormesh.core.ingest import IngestResult
from floormesh.core.types import FloorId, Identifier, Kind, Tag
from floormesh.mapping.profiles import TOLERANCE

_NOT_IDENTIFIER = re.compile(r"[^A-Za-z0-9._:-]")

# --- VDA 5050 messages (the fields FloorMesh reads; others are ignored) -----------------


class _Message(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    headerId: int = 0  # noqa: N815 - VDA 5050 field names
    timestamp: datetime
    version: str = ""
    manufacturer: str
    serialNumber: str  # noqa: N815

    @field_validator("timestamp")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class AgvPosition(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    x: float
    y: float
    theta: float
    mapId: str  # noqa: N815
    positionInitialized: bool  # noqa: N815
    localizationScore: float | None = None  # noqa: N815


class BatteryState(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    batteryCharge: float  # noqa: N815
    charging: bool
    batteryVoltage: float | None = None  # noqa: N815


class VdaError(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    errorType: str  # noqa: N815
    errorLevel: Literal["WARNING", "URGENT", "CRITICAL", "FATAL"]  # noqa: N815
    """2.x has the first and the last; 3.0 all four."""

    errorDescription: str | None = None  # noqa: N815


class SafetyState(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    eStop: Literal["AUTOACK", "MANUAL", "REMOTE", "NONE"]  # noqa: N815
    fieldViolation: bool  # noqa: N815


class NodePosition(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    x: float
    y: float
    mapId: str  # noqa: N815


class NodeState(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    nodeId: str  # noqa: N815
    sequenceId: int  # noqa: N815
    released: bool
    nodePosition: NodePosition | None = None  # noqa: N815


class Load(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    loadId: str | None = None  # noqa: N815
    loadType: str | None = None  # noqa: N815


class State(_Message):
    orderId: str = ""  # noqa: N815
    lastNodeId: str = ""  # noqa: N815
    driving: bool
    paused: bool | None = None
    operatingMode: str  # noqa: N815
    agvPosition: AgvPosition | None = None  # noqa: N815
    loads: tuple[Load, ...] = ()
    batteryState: BatteryState  # noqa: N815
    errors: tuple[VdaError, ...] = ()
    safetyState: SafetyState  # noqa: N815
    nodeStates: tuple[NodeState, ...] = ()  # noqa: N815


class Visualization(_Message):
    agvPosition: AgvPosition | None = None  # noqa: N815


class PhysicalParameters(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    length: float = Field(gt=0)
    width: float = Field(gt=0)
    heightMax: float | None = Field(default=None, gt=0)  # noqa: N815
    speedMax: float | None = None  # noqa: N815


class TypeSpecification(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    seriesName: str | None = None  # noqa: N815
    agvKinematic: str | None = None  # noqa: N815
    agvClass: str | None = None  # noqa: N815


class Factsheet(_Message):
    physicalParameters: PhysicalParameters  # noqa: N815
    typeSpecification: TypeSpecification = TypeSpecification()  # noqa: N815


class Connection(_Message):
    connectionState: Literal[  # noqa: N815
        "ONLINE", "OFFLINE", "CONNECTIONBROKEN", "CONNECTION_BROKEN", "HIBERNATING"
    ]
    """2.x's `CONNECTIONBROKEN` is 3.0's `CONNECTION_BROKEN`; `HIBERNATING` is 3.0's."""


# --- VDA 5050 3.0 messages, read as 2.x's where they say the same ------------------------

type Major = Literal["v2", "v3"]

LEVELS: Final = ("WARNING", "URGENT", "CRITICAL", "FATAL")
"""Errors' levels, least severe first."""


class MobileRobotPosition(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    x: float
    y: float
    theta: float
    mapId: str  # noqa: N815
    localized: bool
    localizationScore: float | None = None  # noqa: N815
    deviationRange: float | None = None  # noqa: N815

    def common(self) -> AgvPosition:
        return AgvPosition(
            x=self.x,
            y=self.y,
            theta=self.theta,
            mapId=self.mapId,
            positionInitialized=self.localized,
            localizationScore=self.localizationScore,
        )


class PowerSupply(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    stateOfCharge: float  # noqa: N815
    charging: bool
    batteryVoltage: float | None = None  # noqa: N815
    batteryHealth: float | None = None  # noqa: N815
    range: float | None = None


class SafetyState3(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    activeEmergencyStop: Literal["MANUAL", "REMOTE", "NONE"]  # noqa: N815
    fieldViolation: bool  # noqa: N815


class State3(_Message):
    orderId: str = ""  # noqa: N815
    lastNodeId: str = ""  # noqa: N815
    driving: bool
    paused: bool | None = None
    operatingMode: str  # noqa: N815
    mobileRobotPosition: MobileRobotPosition | None = None  # noqa: N815
    loads: tuple[Load, ...] = ()
    powerSupply: PowerSupply  # noqa: N815
    errors: tuple[VdaError, ...] = ()
    safetyState: SafetyState3  # noqa: N815
    nodeStates: tuple[NodeState, ...] = ()  # noqa: N815

    def common(self) -> State:
        position = self.mobileRobotPosition
        power = self.powerSupply
        return State(
            headerId=self.headerId,
            timestamp=self.timestamp,
            version=self.version,
            manufacturer=self.manufacturer,
            serialNumber=self.serialNumber,
            orderId=self.orderId,
            lastNodeId=self.lastNodeId,
            driving=self.driving,
            paused=self.paused,
            operatingMode=self.operatingMode,
            agvPosition=position.common() if position is not None else None,
            loads=self.loads,
            batteryState=BatteryState(
                batteryCharge=power.stateOfCharge,
                charging=power.charging,
                batteryVoltage=power.batteryVoltage,
            ),
            errors=self.errors,
            safetyState=SafetyState(
                eStop=self.safetyState.activeEmergencyStop,
                fieldViolation=self.safetyState.fieldViolation,
            ),
            nodeStates=self.nodeStates,
        )

    def said(self) -> dict[str, Any]:
        """What 3.0 says that 2.x does not: the vehicle's version, its errors' worst level,
        its battery's health and range, how far off its position may be."""
        found: dict[str, Any] = {
            "protocol_version": self.version or "3",
            "error_level": max(
                (error.errorLevel for error in self.errors), key=LEVELS.index, default=None
            ),
        }
        power, position = self.powerSupply, self.mobileRobotPosition
        if power.batteryHealth is not None:
            found["battery_health"] = power.batteryHealth
        if power.range is not None:
            found["range"] = power.range
        if position is not None and position.deviationRange is not None:
            found["deviation_range"] = position.deviationRange
        return found


class Visualization3(_Message):
    mobileRobotPosition: MobileRobotPosition | None = None  # noqa: N815

    def common(self) -> Visualization:
        position = self.mobileRobotPosition
        return Visualization(
            headerId=self.headerId,
            timestamp=self.timestamp,
            version=self.version,
            manufacturer=self.manufacturer,
            serialNumber=self.serialNumber,
            agvPosition=position.common() if position is not None else None,
        )


class PhysicalParameters3(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    length: float = Field(gt=0)
    width: float = Field(gt=0)
    maximumHeight: float | None = Field(default=None, gt=0)  # noqa: N815
    maximumSpeed: float | None = None  # noqa: N815


class TypeSpecification3(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    seriesName: str | None = None  # noqa: N815
    mobileRobotKinematics: str | None = None  # noqa: N815
    mobileRobotClass: str | None = None  # noqa: N815


class Factsheet3(_Message):
    physicalParameters: PhysicalParameters3  # noqa: N815
    typeSpecification: TypeSpecification3 = TypeSpecification3()  # noqa: N815

    def common(self) -> Factsheet:
        physical, kind_of = self.physicalParameters, self.typeSpecification
        return Factsheet(
            headerId=self.headerId,
            timestamp=self.timestamp,
            version=self.version,
            manufacturer=self.manufacturer,
            serialNumber=self.serialNumber,
            physicalParameters=PhysicalParameters(
                length=physical.length,
                width=physical.width,
                heightMax=physical.maximumHeight,
                speedMax=physical.maximumSpeed,
            ),
            typeSpecification=TypeSpecification(
                seriesName=kind_of.seriesName,
                agvKinematic=kind_of.mobileRobotKinematics,
                agvClass=kind_of.mobileRobotClass,
            ),
        )


def major_of(topic_major: str | None, version: object) -> Major:
    """Which VDA 5050 a message is: its topic's major version (`v2`, `v3`), else its
    `version` field's (`3.0.0`), else 2."""
    if topic_major in ("v2", "v3"):
        return topic_major  # type: ignore[return-value]
    if isinstance(version, str) and version.split(".")[0].strip() == "3":
        return "v3"
    return "v2"


# --- configuration -------------------------------------------------------------------------


class MapFrame(ConnectorConfig):
    """Where a VDA 5050 map lies in the site: its floor, and its frame's offset and rotation."""

    floor: FloorId
    offset: Vec2 = (0.0, 0.0)
    """Site coordinates of the map's origin, in metres."""

    rotation: float = 0.0
    """Degrees counter-clockwise from the site's +x to the map's +x."""

    def to_site(self, x: float, y: float, theta: float) -> tuple[float, float, float]:
        angle = math.radians(self.rotation)
        cos, sin = math.cos(angle), math.sin(angle)
        return (
            self.offset[0] + cos * x - sin * y,
            self.offset[1] + sin * x + cos * y,
            theta + angle,
        )


class Vda5050Config(ConnectorConfig):
    broker: BrokerConfig = BrokerConfig()
    interface: str = Field(default="uagv", pattern=r"^[^/+#]+$")
    major_version: str = Field(default="v2", pattern=r"^[^/+#]+$")
    """The topics' major version: `v2`, `v3`, or `any` for both (and any other: messages
    are read as their topic's version says)."""

    kind: Kind = "agv"
    id: str = "{manufacturer}-{serial_number}"
    """Entity id template; characters outside `A-Z a-z 0-9 . _ : -` become `_`."""

    maps: dict[str, MapFrame] = Field(default_factory=dict)
    """VDA 5050 `mapId` → frame. Positions on other maps are dropped, unless
    `default_floor` is set."""

    default_floor: FloorId | None = None
    tags: tuple[Tag, ...] = ()
    qos: Literal[0, 1] = 0
    commands: bool = False
    """Tell vehicles what to do: instant actions and orders (ADR-0047). Off: every command
    is refused, saying so."""

    profile: Identifier | None = None
    """The profile of the instance's vehicles (ADR-0066), as the maps of their floors say
    it: each has it as its attribute `profile`, and `fits_profile` says whether its
    factsheet's length and width fit it there."""

    def frame(self, map_id: str) -> MapFrame | None:
        if map_id in self.maps:
            return self.maps[map_id]
        return MapFrame(floor=self.default_floor) if self.default_floor else None

    def entity_id(self, manufacturer: str, serial_number: str) -> str:
        values = {"manufacturer": manufacturer, "serial_number": serial_number}
        rendered = render(self.id, lambda name: values.get(name, MISSING))
        if rendered is MISSING:
            raise MappingError(f"id template {self.id!r} uses unknown placeholders")
        return _NOT_IDENTIFIER.sub("_", str(rendered))[:128]


# --- translation ---------------------------------------------------------------------------


def status_of(state: State) -> str:
    """One word for the vehicle's condition, most severe first: an error that stops it
    (`FATAL`, or 3.0's `CRITICAL`; not `URGENT` nor `WARNING`) first."""
    if any(error.errorLevel in ("FATAL", "CRITICAL") for error in state.errors):
        return "error"
    if state.safetyState.eStop != "NONE":
        return "emergency_stop"
    if state.safetyState.fieldViolation:
        return "field_violation"
    if state.paused:
        return "paused"
    if state.batteryState.charging:
        return "charging"
    if state.operatingMode == "STARTUP":
        return "starting"  # 3.0: not ready for orders, what it says may be incomplete
    if state.driving:
        return "moving"
    if state.operatingMode in MANUAL_MODES:
        return "manual"
    return "idle"


MANUAL_MODES: Final = frozenset({"MANUAL", "SERVICE", "TEACHIN", "TEACH_IN", "INTERVENED"})
"""When fleet control is not in control (2.x's `TEACHIN` is 3.0's `TEACH_IN`)."""


def state_to_patch(
    state: State, config: Vda5050Config, source: str, said: dict[str, Any] | None = None
) -> EntityPatch:
    """The vehicle as its state says, with what a 3.0 state says besides (`said`)."""
    fields: dict[str, Any] = {
        "id": config.entity_id(state.manufacturer, state.serialNumber),
        "source": source,
        "kind": config.kind,
        "status": status_of(state),
        "attributes": {
            "battery": state.batteryState.batteryCharge,
            "charging": state.batteryState.charging,
            "driving": state.driving,
            "operating_mode": state.operatingMode,
            "load": bool(state.loads),
            "loads": [load.loadId for load in state.loads if load.loadId],
            "order_id": state.orderId or None,
            "last_node_id": state.lastNodeId or None,
            "errors": [error.errorType for error in state.errors],
            "e_stop": state.safetyState.eStop,
            "manufacturer": state.manufacturer,
            "serial_number": state.serialNumber,
            **(said or {}),
        },
    }
    if config.tags:
        fields["tags"] = config.tags
    position = state.agvPosition
    frame = config.frame(position.mapId) if position is not None else None
    if position is not None and position.positionInitialized and frame is not None:
        x, y, theta = frame.to_site(position.x, position.y, position.theta)
        fields["position"] = {
            "x": x,
            "y": y,
            "theta": theta,
            "floor": frame.floor,
            "ts_source": state.timestamp,
        }
        if position.localizationScore is not None:
            fields["attributes"]["localization_score"] = position.localizationScore
    released, horizon = route_of(state, config)
    fields["attributes"]["route"] = released
    fields["attributes"]["route_horizon"] = horizon
    return EntityPatch.model_validate(fields)


type RoutePoint = list[float | str]
"""`[x, y, floor]`: a point of the site, on its floor."""


def route_of(state: State, config: Vda5050Config) -> tuple[list[RoutePoint], list[RoutePoint]]:
    """The order's nodes still ahead, as site points with their floors (an order may go
    from one map to another): released, then on the horizon. Nodes without a position, or
    on maps the instance does not place, are left out."""
    released: list[RoutePoint] = []
    horizon: list[RoutePoint] = []
    for node in sorted(state.nodeStates, key=lambda n: n.sequenceId):
        where = node.nodePosition
        frame = config.frame(where.mapId) if where is not None else None
        if where is None or frame is None:
            continue
        x, y, _ = frame.to_site(where.x, where.y, 0.0)
        (released if node.released else horizon).append([round(x, 3), round(y, 3), frame.floor])
    return released, horizon


def visualization_to_patch(
    message: Visualization, config: Vda5050Config, source: str
) -> EntityPatch | None:
    """The position alone (`visualization`, sent more often than `state`)."""
    position = message.agvPosition
    frame = config.frame(position.mapId) if position is not None else None
    if position is None or not position.positionInitialized or frame is None:
        return None
    x, y, theta = frame.to_site(position.x, position.y, position.theta)
    return EntityPatch.model_validate(
        {
            "id": config.entity_id(message.manufacturer, message.serialNumber),
            "source": source,
            "kind": config.kind,
            "position": {
                "x": x,
                "y": y,
                "theta": theta,
                "floor": frame.floor,
                "ts_source": message.timestamp,
            },
        }
    )


def factsheet_to_patch(
    message: Factsheet, config: Vda5050Config, source: str, said: dict[str, Any] | None = None
) -> EntityPatch:
    """What the vehicle is: its size for its widget (`size_from`, `params_from`), and more."""
    physical = message.physicalParameters
    kind_of = message.typeSpecification
    height = physical.heightMax or 0.0
    return EntityPatch.model_validate(
        {
            "id": config.entity_id(message.manufacturer, message.serialNumber),
            "source": source,
            "kind": config.kind,
            "attributes": {
                "size": [physical.length, physical.width, height]
                if height
                else [physical.length, physical.width],
                "speed_max": physical.speedMax,
                "series": kind_of.seriesName,
                "kinematic": kind_of.agvKinematic,
                "agv_class": kind_of.agvClass,
                **(said or {}),
            },
        }
    )


def connection_to_patch(
    message: Connection, config: Vda5050Config, source: str
) -> EntityPatch | None:
    """`OFFLINE` or a broken connection → status `offline`; 3.0's `HIBERNATING` (asleep,
    still connected, sending no state, not moving) → `hibernating`; `ONLINE` waits for the
    next state."""
    if message.connectionState == "ONLINE":
        return None
    return EntityPatch(
        id=config.entity_id(message.manufacturer, message.serialNumber),
        source=source,
        kind=config.kind,
        status="hibernating" if message.connectionState == "HIBERNATING" else "offline",
    )


# --- connector -----------------------------------------------------------------------------


INSTANT_ACTIONS: Final = {
    "stop": "startPause",
    "resume": "stopPause",
    "cancel_order": "cancelOrder",
}
"""FloorMesh's commands (as the sample widget's actions name them) → VDA 5050 instant
actions."""


class OrderNode(BaseModel):
    model_config = ConfigDict(extra="allow", frozen=True)

    nodeId: str = Field(min_length=1)  # noqa: N815
    sequenceId: int = Field(ge=0)  # noqa: N815
    released: bool
    actions: tuple[dict[str, Any], ...] = ()


class OrderEdge(BaseModel):
    model_config = ConfigDict(extra="allow", frozen=True)

    edgeId: str = Field(min_length=1)  # noqa: N815
    sequenceId: int = Field(ge=0)  # noqa: N815
    released: bool
    startNodeId: str | None = None  # noqa: N815
    endNodeId: str | None = None  # noqa: N815
    """2.x's: the nodes the edge joins, those around it by `sequenceId`. 3.0 leaves them out;
    said or not, each vehicle is sent what its version has."""

    actions: tuple[dict[str, Any], ...] = ()


class VdaOrder(BaseModel):
    """A VDA 5050 order, as checked before it is sent: its nodes and edges alternate, by
    `sequenceId` (nodes even, edges odd), and each edge joins the nodes around it (the ids
    it says, if it says them). Fields FloorMesh does not check go as they are; the header
    is the connector's, in the vehicle's version (`written`)."""

    model_config = ConfigDict(extra="allow", frozen=True)

    orderId: str = Field(min_length=1)  # noqa: N815
    orderUpdateId: int = Field(ge=0)  # noqa: N815
    nodes: tuple[OrderNode, ...] = Field(min_length=1)
    edges: tuple[OrderEdge, ...] = ()

    @field_validator("nodes")
    @classmethod
    def _even(cls, nodes: tuple[OrderNode, ...]) -> tuple[OrderNode, ...]:
        if any(n.sequenceId % 2 for n in nodes):
            raise ValueError("nodes have even sequenceIds")
        return nodes

    @model_validator(mode="after")
    def _joined(self) -> "VdaOrder":
        by_sequence = {n.sequenceId: n.nodeId for n in self.nodes}
        for edge in self.edges:
            if edge.sequenceId % 2 == 0:
                raise ValueError(f"edge {edge.edgeId!r}: edges have odd sequenceIds")
            before = by_sequence.get(edge.sequenceId - 1)
            after = by_sequence.get(edge.sequenceId + 1)
            if before is None or after is None:
                raise ValueError(f"edge {edge.edgeId!r} has no node on each side")
            if (edge.startNodeId or before, edge.endNodeId or after) != (before, after):
                raise ValueError(f"edge {edge.edgeId!r} does not join the nodes around it")
        return self

    def written(self, major: Major) -> dict[str, Any]:
        """The order as a vehicle of this version takes it: 2.x's edges say the nodes they
        join, 3.0's do not; nodes and edges without actions have none (`[]`)."""
        order = self.model_dump(mode="json")
        node_ids = {node["sequenceId"]: node["nodeId"] for node in order["nodes"]}
        for edge in order["edges"]:
            if major == "v3":
                del edge["startNodeId"], edge["endNodeId"]
            else:
                edge["startNodeId"] = node_ids[edge["sequenceId"] - 1]
                edge["endNodeId"] = node_ids[edge["sequenceId"] + 1]
        return order


VERSIONS: Final[dict[Major, str]] = {"v2": "2.0.0", "v3": "3.0.0"}
"""The `version` of what FloorMesh sends a vehicle, by the vehicle's major version."""

BLOCKING: Final[dict[Major, str]] = {"v2": "HARD", "v3": "NONE"}
"""Instant actions' `blockingType`: 3.0 has them all `NONE`."""

OTHER_CONTROL: Final[dict[str, frozenset[str]]] = {
    "INTERVENED": frozenset({"cancel_order"}),
    "MANUAL": frozenset(),
    "SERVICE": frozenset(),
    "TEACH_IN": frozenset(),
}
"""3.0's operating modes where fleet control is not in control, and the commands it may
still send then: in `INTERVENED`, cancelling the order; in the others, none."""


def other_control(entity: Entity, name: str) -> str | None:
    """Why a 3.0 vehicle may not be sent this command in its operating mode, if it may not."""
    mode = entity.attributes.get("operating_mode")
    allowed = OTHER_CONTROL.get(mode) if isinstance(mode, str) else None
    if allowed is None or name in allowed:
        return None
    what = "only cancelOrder" if allowed else "no orders and no instant actions"
    return f"{entity.id!r} is in {mode} mode, where VDA 5050 3.0 takes {what} from fleet control"


class Vda5050Connector(InboundConnector[Vda5050Config]):
    config_model = Vda5050Config

    _mqtt: Any = None
    """The broker's client while connected: commands are published through it."""

    _headers: Any = None

    def __init__(
        self, instance_id: str, config: Vda5050Config, context: ConnectorContext, *, type_name: str
    ) -> None:
        super().__init__(instance_id, config, context, type_name=type_name)
        self._warned: dict[str, str] = {}
        """What the log last said of each vehicle and its profile."""

    @property
    def topics(self) -> dict[str, str]:
        major = "{major}" if self.config.major_version == "any" else self.config.major_version
        base = f"{self.config.interface}/{major}/{{manufacturer}}/{{serial}}"
        return {
            "state": f"{base}/state",
            "visualization": f"{base}/visualization",
            "factsheet": f"{base}/factsheet",
            "connection": f"{base}/connection",
        }

    async def run(self) -> None:
        broker = self.config.broker
        async with client(
            broker, self.id, discarded=self.discarded, coalesced=self.coalesced
        ) as mqtt:
            for pattern in self.topics.values():
                await mqtt.subscribe(topic_pattern(pattern).filter, qos=self.config.qos)
            self.health.connected()
            self._mqtt = mqtt
            try:
                async for message in mqtt.messages:
                    self.receive(str(message.topic), payload_bytes(message.payload))
            finally:
                self._mqtt = None

    async def command(
        self, entity: Entity, name: str, args: dict[str, Any]
    ) -> tuple[CommandOutcome, str | None]:
        """An instant action or an order to one of its vehicles (ADR-0047)."""
        if not self.config.commands:
            return "refused", f"{self.id!r} sends vehicles no commands (`commands: true`)"
        manufacturer = entity.attributes.get("manufacturer")
        serial = entity.attributes.get("serial_number")
        if not isinstance(manufacturer, str) or not isinstance(serial, str):
            return "refused", f"{entity.id!r} has not told who it is (a state first)"
        major = major_of(None, entity.attributes.get("protocol_version"))
        if name == "order":
            try:
                order = VdaOrder.model_validate(args.get("order"))
            except ValidationError as error:
                return "refused", f"not an order: {error.errors()[0]['msg']}"
            topic, body = "order", order.written(major)
            said = f"order {order.orderId} ({order.orderUpdateId}) sent"
        elif name in INSTANT_ACTIONS:
            action_id = str(uuid.uuid4())
            body = {
                "actions": [
                    {
                        "actionType": INSTANT_ACTIONS[name],
                        "actionId": action_id,
                        "blockingType": BLOCKING[major],
                        "actionParameters": [],
                    }
                ]
            }
            topic = "instantActions"
            said = f"{INSTANT_ACTIONS[name]} sent ({action_id})"
        else:
            return "refused", f"no VDA 5050 command {name!r}"
        if major == "v3" and (why := other_control(entity, name)) is not None:
            return "refused", why
        mqtt = self._mqtt
        if mqtt is None:
            return "refused", "not connected to the broker"
        if self._headers is None:
            self._headers = itertools.count(1)
        message = {
            "headerId": next(self._headers),
            "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "version": VERSIONS[major],
            "manufacturer": manufacturer,
            "serialNumber": serial,
            **body,
        }
        topic_major = major if self.config.major_version == "any" else self.config.major_version
        base = f"{self.config.interface}/{topic_major}/{manufacturer}/{serial}"
        await mqtt.publish(f"{base}/{topic}", json.dumps(message).encode(), qos=1)
        return "accepted", said

    def receive(self, topic: str, payload: bytes) -> IngestResult | None:
        found = next(
            (
                (k, captures)
                for k, p in self.topics.items()
                if (captures := topic_pattern(p).match(topic)) is not None
            ),
            None,
        )
        if found is None or not payload:
            return None
        kind, captures = found
        topic_major = captures.get("major", self.config.major_version)
        try:
            message = json.loads(payload)
            major = major_of(
                topic_major, message.get("version") if isinstance(message, dict) else None
            )
            patch = self._patch(kind, major, message)
        except (ValidationError, MappingError, ValueError) as error:
            if isinstance(error, json.JSONDecodeError):
                reason = f"Invalid JSON: {error}"
            elif isinstance(error, ValidationError):
                reason = "; ".join(
                    f"{'.'.join(map(str, e['loc']))}: {e['msg']}"
                    for e in error.errors(include_url=False, include_input=False)
                )
            else:
                reason = str(error)
            self.health.message(rejected=True, reason=f"{topic}: {reason[:300]}")
            return None
        if patch is None:
            return None
        return self.emit(self._profiled(patch) if kind in ("state", "factsheet") else patch)

    def _profiled(self, patch: EntityPatch) -> EntityPatch:
        """The vehicle with the instance's profile, and whether its factsheet's length and
        width fit the profile of that name on the map of its floor (ADR-0066): not said
        until its size and its floor are known and the map has a vehicle of that name."""
        name = self.config.profile
        if name is None:
            return patch
        known = self.context.ingestor.store.get(patch.id)
        attributes = dict(patch.attributes or {})
        position = patch.position or (known.position if known is not None else None)
        size = _length_and_width(
            attributes.get("size", known.attributes.get("size") if known is not None else None)
        )
        fits: bool | None = None  # `null` takes the attribute away
        problem = ""
        navigation = self.context.navigation
        if navigation is not None and position is not None and size is not None:
            try:
                profile = navigation.profile(position.floor, name)
            except LookupError as error:
                problem = str(error)
            else:
                if profile.width is None or profile.length is None:
                    problem = f"profile {name!r} is for people"
                else:
                    length, width = size
                    fits = (
                        length <= profile.length + TOLERANCE and width <= profile.width + TOLERANCE
                    )
                    if not fits:
                        problem = (
                            f"{length:g} m by {width:g} m, larger than its profile {name!r}"
                            f" on floor {position.floor!r} ({profile.length:g} m by"
                            f" {profile.width:g} m)"
                        )
        if problem != self._warned.get(patch.id, ""):
            self._warned[patch.id] = problem
            if problem:
                self.log.warning("a vehicle and its profile", vehicle=patch.id, problem=problem)
        attributes.update(profile=name, fits_profile=fits)
        return patch.model_copy(update={"attributes": attributes})

    def _patch(self, kind: str, major: Major, message: object) -> EntityPatch | None:
        """A message of this topic and version, as the vehicle's patch."""
        config, source = self.config, self.id
        if kind == "state":
            if major == "v3":
                state = State3.model_validate(message)
                return state_to_patch(state.common(), config, source, state.said())
            return state_to_patch(State.model_validate(message), config, source)
        if kind == "visualization":
            seen = (
                Visualization3.model_validate(message).common()
                if major == "v3"
                else Visualization.model_validate(message)
            )
            return visualization_to_patch(seen, config, source)
        if kind == "factsheet":
            if major == "v3":
                sheet = Factsheet3.model_validate(message)
                said = {"protocol_version": sheet.version or "3"}
                return factsheet_to_patch(sheet.common(), config, source, said)
            return factsheet_to_patch(Factsheet.model_validate(message), config, source)
        return connection_to_patch(Connection.model_validate(message), config, source)


def _length_and_width(size: object) -> tuple[float, float] | None:
    """A factsheet's `size` (length, width and maybe height, metres): its length and width."""
    if not isinstance(size, list) or len(size) < 2:
        return None
    length, width = size[0], size[1]
    if not isinstance(length, int | float) or not isinstance(width, int | float):
        return None
    return float(length), float(width)
