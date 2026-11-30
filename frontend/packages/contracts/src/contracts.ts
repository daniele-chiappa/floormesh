/* eslint-disable */
/**
 * Generated from contracts/floormesh.schema.json by frontend/scripts/generate-contracts.ts.
 * Do not edit by hand: run scripts/generate-contracts.sh from the repository root.
 */

/**
 * Shared FloorMesh contracts. Generated from the backend models by `python -m floormesh.contracts`; do not edit by hand.
 */
export type FloorMeshContracts =
  | ReplayChunk
  | ReplayEvents
  | Heatmap
  | Analysis
  | ViewPlaces
  | EnergyReport
  | BaselineInfo
  | BaselineReport
  | ShellSummary
  | EntityShell
  | SearchResults
  | ViewAlarms
  | NavigationInfo
  | Route
  | RouteTestResult
  | Journey
  | Evacuation
  | AlarmOccurrence
  | AlarmDetail
  | AlarmRuleInfo
  | AlarmRuleCheck
  | Entity
  | FloorScene
  | RackStructure
  | Location
  | LocationList
  | SketchDocument
  | HealthResponse
  | ReadyResponse
  | HelpGuide
  | HelpGuides
  | HelpPage
  | ConnectorHealth
  | ConnectorTypeInfo
  | ConnectorInstance
  | ConnectorInstanceInfo
  | ConnectorCheck
  | ConnectorProbe
  | CertificateInfo
  | OpcUaBrowseRequest
  | OpcUaBrowse
  | ConnectorLogEntry
  | ConnectorDeliveries
  | PushResult
  | MappingTrialRequest
  | MappingTrial
  | Integration
  | IntegrationInfo
  | IntegrationCallRequest
  | IntegrationTrial
  | IntegrationResult
  | IntegrationCall
  | PersonWrite
  | Person
  | PeoplePage
  | PeopleImport
  | AssignmentWrite
  | Assignment
  | AssignmentList
  | AssignmentRevision
  | AssignablePeople
  | ViewShifts
  | SystemInfo
  | AuthConfig
  | CurrentUser
  | SessionInfo
  | TokenSessionInfo
  | IdentitySourceInfo
  | UserInfo
  | TeamInfo
  | ApiTokenInfo
  | ApiTokenCreate
  | ApiTokenCreated
  | MapInfo
  | DraftInfo
  | FloorEdited
  | FloorsChanged
  | MapViews
  | TakenIds
  | BuildReport
  | FloorPreview
  | DrawingAnalysis
  | DrawingEstimate
  | FillRequest
  | FillResult
  | RoomsRequest
  | RoomsResult
  | UnionRequest
  | UnionResult
  | DraftCheck
  | EntityMove
  | EntityRack
  | MessageJournal
  | StopJournal
  | OeeReport
  | StopInfo
  | ReasonGiven
  | ActionRun
  | ActionOutcome
  | EntityCreate
  | EntityChange
  | PlacedEntity
  | GeneratorInfo
  | RuleTest
  | RuleTestResult
  | ViewInfo
  | ViewCheck
  | ViewTeams
  | ShareLinkInfo
  | ShareCreated
  | SharedView
  | WidgetInfo
  | ResolvedWidget
  | MeshGeneratorInfo
  | WidgetCatalog
  | WidgetEntry
  | WidgetDraft
  | WidgetVersionInfo
  | WidgetUsage
  | WidgetPreview
  | CableList
  | CableInfo
  | CableReport
  | LinkRoute
  | WaypointList
  | WsMessage
  | EmbedFromHost
  | EmbedFromView
  | AgentToEditor
  | AgentToView
  | AgentFromBackend
  | AgentStatus
  | CardContent
  | MessagePost
  | LoginRequest
  | PasswordChange
  | PasswordReset
  | UserCreate
  | UserUpdate
  | TeamCreate
  | TeamUpdate
  | MapCreate
  | MapUpdate
  | FloorEdit
  | FloorsEdit
  | Rollback
  | ShareCreate
  | ShareOpen
  | WidgetCreate
  | WidgetRollback
  | WidgetPreviewRequest
  | LinkChange
  | RoutePreview
  | FollowWalls
  | WsSubscribe
  | AgentFromEditor
  | AgentFromView
  | AgentFromService
  | Acknowledge
  | Shelve
  | Unshelve
  | Assign
  | Comment
  | EvacuationCall
export type JsonValue = unknown
export type Effect = 'none' | 'blink' | 'pulse'
/**
 * @minItems 2
 * @maxItems 2
 */
export type Vec2 = [number, number]
/**
 * The front of the first slot: its bottom, centred across the model.
 *
 * @minItems 3
 * @maxItems 3
 */
export type Vec3 = [number, number, number]
export type Severity = 'info' | 'warning' | 'critical'
export type FieldType = 'string' | 'integer' | 'number' | 'boolean' | 'choice'
export type ActionEffect = 'set' | 'command' | 'call'
export type LinkStatus = 'planned' | 'installed' | 'faulty' | 'retired'
/**
 * Where the link starts, in site metres (`z` above the floor): the entity's
 * position, or its parent's (a switch in its cabinet).
 *
 * @minItems 3
 * @maxItems 3
 */
export type Vec31 = [number, number, number]
/**
 * @minItems 3
 * @maxItems 3
 */
export type Vec32 = [number, number, number]
export type HeatmapMetric =
  'occupancy' | 'rssi' | 'dead_zones' | 'roaming' | 'energy' | 'power' | 'oee'
export type Carrier = 'electricity' | 'gas' | 'water' | 'compressed_air' | 'heat'
export type Grouping = 'hour' | 'day' | 'week' | 'month' | 'shift'
export type BaselineModel = 'ratio' | 'regression'
export type SearchProvider = 'locations' | 'entities' | 'articles'
export type Priority = 'urgent' | 'high' | 'medium' | 'low'
export type Subject = 'entity' | 'place'
/**
 * Where people go in it.
 *
 * @minItems 2
 * @maxItems 2
 */
export type Vec21 = [number, number]
export type VerticalKind = 'stairs' | 'ramp' | 'elevator'
export type ElevatorUse = 'people' | 'goods' | 'both'
export type Refusal = 'stairs' | 'steep' | 'narrow' | 'people' | 'goods' | 'car' | 'door'
export type Leg = WalkLeg | VerticalLeg
export type JournalAction =
  | 'raised'
  | 'acknowledged'
  | 'returned'
  | 'reactivated'
  | 'shelved'
  | 'unshelved'
  | 'silenced'
  | 'assigned'
  | 'commented'
  | 'escalated'
  | 'notified'
  | 'closed'
export type Scope = 'entity' | 'place' | 'event'
export type Primitive =
  | PolygonPrimitive
  | ExtrusionPrimitive
  | PolylinePrimitive
  | InstancesPrimitive
  | ModelPrimitive
  | OpeningPrimitive
/**
 * @minItems 3
 */
export type Ring = [Vec2, Vec2, Vec2, ...Vec2[]]
export type OpeningMotion = 'swing' | 'slide' | 'roll' | 'tilt' | 'fold' | 'pocket'
export type OpeningRole = 'contact' | 'actuator' | 'command'
/**
 * Its outline on the floor, in site metres.
 *
 * @minItems 3
 */
export type Ring1 = [Vec2, Vec2, Vec2, ...Vec2[]]
export type SketchGeometry = PointGeometry | LineStringGeometry | PolygonGeometry
/**
 * @minItems 2
 * @maxItems 3
 */
export type SketchPosition = [number, number] | [number, number, number]
export type Direction = 'inbound' | 'outbound'
export type ConnectorState = 'starting' | 'connected' | 'stale' | 'error' | 'stopped'
export type NodeClass =
  | 'Object'
  | 'Variable'
  | 'Method'
  | 'ObjectType'
  | 'VariableType'
  | 'ReferenceType'
  | 'DataType'
  | 'View'
export type LogLevel = 'info' | 'warning' | 'error'
export type DeliveryState = 'pending' | 'delivered' | 'failed'
export type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
export type CallOutcome = 'ok' | 'failed' | 'timed_out' | 'refused' | 'cached'
export type TargetKind = 'entity' | 'place'
export type Change = 'created' | 'changed' | 'ended'
export type Floormesh_Auth_Models__AccessLevel = 'read' | 'write' | 'admin'
export type ApiTokenAccess = 'read' | 'write'
export type Permission =
  | 'persons:full'
  | 'entities:move'
  | 'entities:operate'
  | 'links:edit'
  | 'widgets:manage'
  | 'alarms:ack'
  | 'alarms:shelve'
  | 'alarms:manage'
  | 'evacuation:call'
  | 'connectors:manage'
  | 'integrations:manage'
  | 'locations:write'
  | 'people:manage'
  | 'assignments:edit'
  | 'connectors:push'
  | 'maps:create'
  | 'views:create'
export type Visibility = 'private' | 'workspace' | 'public'
export type PhraseValue = string | number | Phrase | Phrase[]
export type LengthUnit = 'm' | 'cm' | 'mm' | 'in' | 'ft'
export type LayerState = 'shown' | 'off' | 'frozen'
/**
 * Site metres.
 *
 * @minItems 2
 * @maxItems 2
 */
export type Vec22 = [number, number]
export type IssueCode =
  | 'build-error'
  | 'build-warning'
  | 'floor-taken'
  | 'zone-taken'
  | 'zones-overlap'
  | 'outside-floor'
  | 'fixture-inside'
  | 'solids-overlap'
  | 'low-headroom'
  | 'opening-no-wall'
  | 'opening-too-wide'
  | 'openings-overlap'
  | 'walkways-apart'
  | 'amenity-unreachable'
  | 'code-taken'
  | 'room-no-door'
  | 'room-tiny'
  | 'wall-overlap'
  | 'opening-at-corner'
  | 'building-open'
  | 'view-zone-gone'
  | 'view-floor-gone'
  | 'stairs-steep'
  | 'stairs-long'
  | 'ramp-steep'
  | 'vertical-floor-missing'
  | 'landing-blocked'
  | 'elevator-no-door'
  | 'opening-id-taken'
  | 'floor-unreachable'
  | 'floor-no-way-out'
  | 'elevator-too-small'
  | 'floor-unreachable-by'
  | 'lane-too-narrow'
export type MessageSeverity = 'info' | 'warning' | 'error' | 'critical'
export type LossCategory =
  'breakdown' | 'material' | 'tooling' | 'quality' | 'organisation' | 'other'
export type Category = LossCategory | 'unspecified'
export type Floormesh_Views_Models__AccessLevel = 'none' | 'read' | 'write' | 'admin'
export type DockArea = 'left' | 'right' | 'bottom'
export type AttributeType =
  'number' | 'string' | 'boolean' | 'object' | 'array' | 'person' | 'location'
/**
 * Any message the server sends, told apart by `type`.
 */
export type WsMessage =
  | WsSnapshot
  | WsDelta
  | WsRemoved
  | WsEvent
  | WsAlarms
  | WsLocations
  | WsWidgets
  | WsDraft
  | WsError
export type WsErrorCode =
  | 'bad_request'
  | 'unsupported_protocol'
  | 'unauthenticated'
  | 'password_required'
  | 'forbidden_origin'
  | 'not_found'
  | 'timeout'
  | 'view_changed'
  | 'access_ended'
  | 'too_many_connections'
  | 'rate_limited'
  | 'unavailable'
  | 'server_busy'
  | 'shutdown'
/**
 * Any message a host page sends to the framed view, told apart by `type`.
 */
export type EmbedFromHost =
  | EmbedToken
  | EmbedSession
  | EmbedSelect
  | EmbedFollow
  | EmbedHighlight
  | EmbedFit
  | EmbedOpenWindow
  | EmbedSearch
  | EmbedWalls
export type Version = 1
export type EmbedTool = 'alarms' | 'places' | 'rollcall' | 'search'
/**
 * Any message the framed view sends to its host, told apart by `type`.
 */
export type EmbedFromView =
  | EmbedAuthRequired
  | EmbedTokenExpiring
  | EmbedReady
  | EmbedPick
  | EmbedSelection
  | EmbedAlarm
  | EmbedSearchResults
  | EmbedError
/**
 * Any message the backend sends to an editor on `/api/maps/{slug}/agent`.
 */
export type AgentToEditor =
  | AgentConversation
  | AgentTurnStarted
  | AgentText
  | AgentTool
  | AgentToolResult
  | AgentTurnEnded
  | AgentUndone
  | AgentError
export type ConversationStatus = 'idle' | 'working' | 'ended'
export type TurnStatus = 'done' | 'stopped' | 'max_turns' | 'max_budget' | 'error'
export type ProposedAction =
  AlarmProposal | EntityActionProposal | StopReasonProposal | AssignmentProposal
export type ProposalStatus = 'waiting' | 'done' | 'refused' | 'declined' | 'stopped' | 'expired'
export type AgentErrorCode =
  | 'bad_request'
  | 'unsupported_protocol'
  | 'unauthenticated'
  | 'forbidden_origin'
  | 'forbidden'
  | 'not_found'
  | 'busy'
  | 'too_many_conversations'
  | 'limit'
  | 'not_undoable'
  | 'agent_unavailable'
  | 'shutdown'
/**
 * Any message the backend sends to a live view on `/api/views/{slug}/agent`.
 */
export type AgentToView =
  | AgentConversation
  | AgentTurnStarted
  | AgentText
  | AgentTool
  | AgentToolResult
  | AgentTurnEnded
  | AgentShow
  | AgentProposed
  | AgentError
/**
 * Any message the backend sends to the agent service, told apart by `type`.
 */
export type AgentFromBackend = ServiceStart | ServiceSay | ServiceStop | ServiceEnd
export type Effort = 'low' | 'medium' | 'high' | 'xhigh' | 'max'
/**
 * This interface was referenced by `undefined`'s JSON-Schema definition
 * via the `patternProperty` "^[a-z][a-z0-9_]*$".
 */
export type CardSource = EntitySource | IntegrationSource | FixedSource
export type AccessLevelInput = 'read' | 'write' | 'admin'
/**
 * Any message an editor sends on `/api/maps/{slug}/agent`, told apart by `type`.
 */
export type AgentFromEditor = AgentOpen | AgentSay | AgentStop | AgentUndo
/**
 * Any message a live view sends on `/api/views/{slug}/agent`: no Undo, nothing to undo.
 */
export type AgentFromView = AgentOpen | AgentViewSay | AgentStop | AgentDecide
/**
 * Any message the agent service sends to the backend, told apart by `type`.
 */
export type AgentFromService =
  ServiceReady | AgentText1 | AgentTool1 | AgentToolResult1 | AgentTurnEnded1 | AgentError1

export interface ReplayChunk {
  since: string
  until: string
  start: ReplayFrame
  changes: ReplayChange[]
  /**
   * Where each entity shown went (by the id shown), while shown.
   */
  tracks: {
    [k: string]: Track | undefined
  }
  events: ReplayEvent[]
  /**
   * Too many positions: ask for a shorter range.
   */
  truncated: boolean
}
/**
 * What a view showed at an instant.
 */
export interface ReplayFrame {
  at: string
  entities: LiveEntity[]
  persons: PersonCount[] | null
  links: LiveLink[]
}
/**
 * An entity as a subscriber sees it: filtered, privacy applied, look resolved.
 */
export interface LiveEntity {
  /**
   * The entity's id, or its pseudonym in this view for anonymized people.
   */
  id: string
  kind: string
  position: Position
  status: string | null
  attributes: {
    [k: string]: JsonValue | undefined
  }
  tags: string[]
  widget: ResolvedWidget
  /**
   * Placed by people (ADR-0017): those with `entities:move` may also lock, edit and
   * delete it.
   */
  manual: boolean
  /**
   * The entity it is inside (a switch in its cabinet, ADR-0021). Without a position of
   * its own, it has its container's: clients list it with its container.
   */
  parent: string | null
  /**
   * Derived by the server over time, as the widget says (ADR-0026).
   */
  metrics: {
    [k: string]: number | null | undefined
  }
  /**
   * Its open alarms (ADR-0027), as its widget reads them.
   */
  alarm: EntityAlarm | null
  /**
   * Whether it is heard from as its widget expects (ADR-0037): offline since when, and
   * whether it should be heard from now.
   */
  presence: EntityPresence | null
  /**
   * A card's values, worked out by the server from its sources (ADR-0038).
   */
  values: {
    [k: string]: JsonValue | undefined
  }
}
/**
 * Where an entity is, in the site frame of ADR-0002.
 */
export interface Position {
  /**
   * Meters along the site `x` axis.
   */
  x: number
  /**
   * Meters along the site `y` axis.
   */
  y: number
  /**
   * Meters above the elevation of `floor` (`0` means on the floor).
   */
  z: number
  /**
   * Yaw in radians, counter-clockwise from `+x`, in `(-pi, pi]`.
   *
   * Derived from `orientation` when that is present.
   */
  theta: number | null
  /**
   * Optional full 3D attitude; authoritative over `theta` when present.
   */
  orientation: Quaternion | null
  /**
   * Floor id from the site manifest.
   */
  floor: string
  /**
   * When the source measured the position.
   */
  ts_source: string
  /**
   * When FloorMesh ingested the position; stamped by the ingestion pipeline.
   */
  ts_received: string
}
/**
 * Unit quaternion `(x, y, z, w)` giving a full 3D attitude in the site frame.
 *
 * Inputs are normalized to unit length; a zero quaternion is rejected.
 */
export interface Quaternion {
  x: number
  y: number
  z: number
  w: number
}
/**
 * Everything a client needs to draw an entity, already decided by the server.
 */
export interface ResolvedWidget {
  widget: string
  /**
   * Active state ids, highest priority first.
   */
  states: string[]
  /**
   * Active event ids, newest first.
   */
  events: string[]
  /**
   * Overridden parts only, with their colour and effect.
   */
  parts: {
    [k: string]: PartStyle | undefined
  }
  view2d: ResolvedView2D
  view3d: ResolvedView3D
  templates: {
    [k: string]: string | undefined
  }
  auto_open: AutoOpen | null
  /**
   * `null` unless the entity can be moved by hand (widget capability, tags).
   */
  interaction: ResolvedInteraction | null
  /**
   * The worst severity of the active states.
   */
  severity: Severity | null
  /**
   * What the subscriber may do with it now (ADR-0025).
   */
  actions: ResolvedAction[]
}
/**
 * This interface was referenced by `undefined`'s JSON-Schema definition
 * via the `patternProperty` "^[a-z][a-z0-9_-]*$".
 *
 * This interface was referenced by `undefined`'s JSON-Schema definition
 * via the `patternProperty` "^[a-z][a-z0-9_-]*$".
 *
 * This interface was referenced by `undefined`'s JSON-Schema definition
 * via the `patternProperty` "^[a-z][a-z0-9_-]*$".
 *
 * This interface was referenced by `undefined`'s JSON-Schema definition
 * via the `patternProperty` "^[a-z][a-z0-9_-]*$".
 */
export interface PartStyle {
  color: string | null
  effect: Effect | null
}
export interface ResolvedView2D {
  icon: string
  size: Vec2
  rotate: boolean
  /**
   * Seconds.
   */
  trail: number
  opacity: number
  badge: string | null
  /**
   * Where it is to go next, in site metres (`route_from`), at most 500 points.
   */
  route: Vec2[]
  /**
   * The floor of each point of `route`, when some say theirs (`[x, y, floor]`, a
   * vehicle's order through an elevator): `null` for one that does not, on the entity's
   * floor. Empty when none says (ADR-0067).
   */
  route_floors: (string | null)[]
}
export interface ResolvedView3D {
  model: string | null
  rotation_offset: number
  fallback: Fallback | null
  /**
   * Binding targets with their current values.
   */
  bindings: {
    [k: string]: JsonValue | undefined
  }
  /**
   * Where the entities inside this one are drawn (ADR-0022): a cabinet's units.
   */
  slots: Slots | null
}
/**
 * A procedural model (ADR-0022): used when the widget has no `model`, or while it loads.
 */
export interface Fallback {
  /**
   * A mesh generator installed (`box`, `agv_box`, or a plugin's).
   */
  generator: string
  params: {
    [k: string]: JsonValue | undefined
  }
  /**
   * Parameters taken from the entity, e.g. `units: attributes.units`: each combination is
   * a model of its own. A value that is missing keeps the parameter of `params`.
   */
  params_from: {
    /**
     * Condition in the FloorMesh expression language (docs/expressions.md).
     *
     * This interface was referenced by `undefined`'s JSON-Schema definition
     * via the `patternProperty` "^[A-Za-z0-9][A-Za-z0-9._:-]*$".
     */
    [k: string]: string | undefined
  } | null
  /**
   * The generator's parts as the widget's, e.g. `{ring: signal}`. A generator's part the
   * widget does not have (by name or here) goes to its `body`.
   */
  parts: {
    /**
     * This interface was referenced by `undefined`'s JSON-Schema definition
     * via the `patternProperty` "^[A-Za-z0-9][A-Za-z0-9._:-]*$".
     */
    [k: string]: string | undefined
  } | null
}
/**
 * Where a model holds other things (the units of a cabinet), in its own frame: metres,
 * z up, its front towards `+x`. The things inside are drawn with their front on
 * `origin.x`, from `origin.z` up, `pitch` apart.
 */
export interface Slots {
  origin: Vec3
  pitch: number
  count: number
}
export interface AutoOpen {
  template: 'popup' | 'tooltip'
  /**
   * Id of the event occurrence; open it once per occurrence.
   */
  event: string
}
/**
 * What the widget and the entity's tags allow; the view says who may do it.
 */
export interface ResolvedInteraction {
  draggable: boolean
  rotatable: boolean
  snap: number
  within: string[]
  floors: string[]
}
/**
 * An action offered now: to a subscriber with `entities:operate`, while its `when` holds.
 */
export interface ResolvedAction {
  id: string
  label: string
  fields: ActionField[]
  effect: ActionEffect
  confirm: string | null
  style: 'default' | 'primary' | 'danger'
}
/**
 * An input of an action, filled in the entity's window.
 */
export interface ActionField {
  id: string
  label: string | null
  type: FieldType
  required: boolean
  /**
   * The values of a `choice`.
   *
   * @maxItems 32
   */
  options: string[]
  min: number | null
  max: number | null
  /**
   * What the field starts with, and the value when left empty.
   */
  initial: {
    [k: string]: unknown | undefined
  }
}
/**
 * The open alarms about an entity (ADR-0027), as its widget reads them (`alarm.*`).
 */
export interface EntityAlarm {
  /**
   * The most pressing one's.
   */
  priority: 'urgent' | 'high' | 'medium' | 'low'
  /**
   * One of them is active (its condition holds).
   */
  active: boolean
  /**
   * All of them were taken in charge.
   */
  acknowledged: boolean
  count: number
}
/**
 * Whether an entity is heard from as its widget's `presence` expects (ADR-0037).
 */
export interface EntityPresence {
  /**
   * When it was found silent past its widget's `offline_after`: its status is `offline`
   * from then until its source speaks again.
   */
  offline_since: string | null
  /**
   * It should be heard from now: always, or during its place's shifts.
   */
  expected: boolean
  /**
   * Its status before it went offline, given back when its source speaks again without
   * saying another.
   */
  status_before: string | null
}
/**
 * People on a floor or in a zone, for views that aggregate them.
 */
export interface PersonCount {
  floor: string
  /**
   * `null`: the whole floor.
   */
  zone: string | null
  count: number
}
/**
 * A line between two entities the subscriber can both see (ADR-0021).
 */
export interface LiveLink {
  /**
   * A cable's id, or `<relation>:<entity>:<other>` for a derived relation.
   */
  id: string
  /**
   * `link`: a physical cable, stored; `relation`: derived from live attributes.
   */
  origin: 'link' | 'relation'
  /**
   * The cable's kind, or the relation's id (`ap`, `ap_candidates`).
   */
  kind: string
  status: LinkStatus | null
  a: LiveLinkEnd
  b: LiveLinkEnd
  /**
   * The route, floor by floor; clients move its first and last points with the
   * ends, between messages.
   */
  segments: LinkSegment[]
  /**
   * Metres along the route, in 3D.
   */
  length: number
  widget: ResolvedLinkWidget
  /**
   * A cable's name, as it was given (its label on the patch panel, say).
   */
  name: string | null
  /**
   * A cable's attributes; none for a relation.
   */
  attributes: {
    [k: string]: JsonValue | undefined
  }
}
/**
 * One end of a link as a subscriber sees it: the entity under the id this
 * session knows, and where the link attaches to it.
 */
export interface LiveLinkEnd {
  id: string
  port: string | null
  anchor: Vec31
  floor: string
}
/**
 * A part of a link's route on one floor.
 */
export interface LinkSegment {
  floor: string
  /**
   * Site metres, `z` above the floor.
   *
   * @minItems 2
   */
  points: [Vec32, Vec32, ...Vec32[]]
  /**
   * The cable tray this part runs in: clients show it only while the link, or one of
   * its ends, is selected; otherwise the tray hides it.
   */
  tray: string | null
}
/**
 * How to draw it, decided by the server (link widgets, ADR-0021).
 */
export interface ResolvedLinkWidget {
  widget: string
  /**
   * Active state ids, highest priority first.
   */
  states: string[]
  line: ResolvedLine
  templates: {
    [k: string]: string | undefined
  }
  /**
   * The worst severity of the active states.
   */
  severity: Severity | null
}
export interface ResolvedLine {
  color: string
  width: number
  unit: 'px' | 'm'
  /**
   * Empty: solid.
   */
  dash: number[]
  casing: string | null
  opacity: number
  arrows: 'none' | 'a' | 'b' | 'both'
  flow: number
  effect: Effect
}
/**
 * One change after a frame: an entity shown (appearing, or changed), gone from the view,
 * head counts, links.
 */
export interface ReplayChange {
  ts: string
  entity: LiveEntity | null
  /**
   * An entity the view no longer shows (by the id it showed).
   */
  removed: string | null
  persons: PersonCount[] | null
  links: LiveLink[]
  removed_links: string[]
}
/**
 * Where one entity went while the view showed it, as columns: `t` in seconds after the
 * chunk's `since`, metres to the centimetre.
 *
 * This interface was referenced by `undefined`'s JSON-Schema definition
 * via the `patternProperty` "^[A-Za-z0-9][A-Za-z0-9._:-]*$".
 */
export interface Track {
  t: number[]
  x: number[]
  y: number[]
  z: number[]
  theta: (number | null)[]
  floor: string[]
}
/**
 * An event of an entity the view showed then, for the timeline.
 */
export interface ReplayEvent {
  ts: string
  type: string
  /**
   * As the view showed it.
   */
  entity_id: string | null
  /**
   * The zone, the widget event's rule, the source.
   */
  subject: string | null
  data: {
    [k: string]: unknown | undefined
  }
}
/**
 * The events of a range, for a timeline: those of entities the view showed then.
 */
export interface ReplayEvents {
  since: string
  until: string
  events: ReplayEvent[]
  /**
   * More events than one answer holds: ask for a shorter range.
   */
  truncated: boolean
}
export interface Heatmap {
  floor: string
  metric: HeatmapMetric
  since: string
  until: string
  /**
   * The corner of the first cell: the lowest x and y, in metres.
   *
   * @minItems 2
   * @maxItems 2
   */
  origin: [number, number]
  cell: number
  columns: number
  rows: number
  /**
   * Row by row from the origin (x first, then y up); `null`: nothing there.
   */
  values: (number | null)[]
  low: number | null
  high: number | null
  unit: string
  /**
   * `dead_zones`: the signal below which a place is dead, in dBm.
   */
  threshold: number | null
  /**
   * How many positions went in.
   */
  positions: number
}
export interface Analysis {
  since: string
  until: string
  /**
   * Busiest first.
   */
  zones: ZoneStays[]
  /**
   * By the time they ended (those still going last).
   */
  stays: Stay[]
  /**
   * Most ping-pongs first.
   */
  roaming: RoamingPair[]
  /**
   * The window of a ping-pong, in seconds.
   */
  ping_pong: number
  openings: OpeningStats[]
  /**
   * By rule, most raised first.
   */
  alarms: AlarmStats[]
  /**
   * Times a siren did not do what it was told.
   */
  siren_faults: number
  /**
   * More events than one answer takes: the numbers are partial, ask for a shorter range.
   */
  truncated: boolean
}
export interface ZoneStays {
  zone: string
  name: string | null
  type: string | null
  stays: number
  entities: number
  /**
   * Seconds, all stays of known length together.
   */
  total: number
  mean: number | null
  median: number | null
  longest: number | null
}
/**
 * An entity's stay in a zone.
 */
export interface Stay {
  zone: string
  /**
   * As the view showed it (people: their pseudonym).
   */
  entity_id: string
  /**
   * `null`: unknown (the server restarted meanwhile).
   */
  entered: string | null
  /**
   * `null`: still inside at the end of the range.
   */
  left: string | null
  seconds: number | null
}
/**
 * Two access points an entity went between, in either direction.
 */
export interface RoamingPair {
  a: string
  b: string
  roams: number
  /**
   * Back to the one just left within `ping_pong` seconds.
   */
  ping_pongs: number
  entities: number
}
export interface OpeningStats {
  opening: string
  kind: string | null
  /**
   * Every opening, forced ones included.
   */
  opened: number
  forced: number
  faults: number
  open_seconds: number
  longest_open: number | null
  mean_open: number | null
}
export interface AlarmStats {
  rule: string
  title: string | null
  priority: string
  /**
   * Raised in the range.
   */
  raised: number
  /**
   * Of those, taken in charge in the range.
   */
  acknowledged: number
  /**
   * Seconds from raised to taken in charge.
   */
  mean_to_acknowledge: number | null
  longest_to_acknowledge: number | null
  /**
   * Seconds they were active, in all (until they returned, or the end of the range).
   */
  active: number
  escalated: number
  shelved: number
  /**
   * How many entities or places they were about.
   */
  subjects: number
}
export interface ViewPlaces {
  /**
   * Root first, each followed by the places under it.
   */
  places: PlaceSummary[]
}
export interface PlaceSummary {
  id: string
  name: string | null
  level: string | null
  type: string
  floor: string
  /**
   * Its parent among the places listed.
   */
  parent: string | null
  depth: number
  /**
   * What the view shows in it and in the places under it, by kind (people apart).
   */
  entities: {
    /**
     * This interface was referenced by `undefined`'s JSON-Schema definition
     * via the `patternProperty` "^[a-z][a-z0-9_-]*$".
     */
    [k: string]: number | undefined
  }
  /**
   * Its head count, as the view may tell it.
   */
  people: number | null
  /**
   * Its entities' metrics (ADR-0026), in it and under it: rates, sums and counts added
   * up, a ratio of two of them the ratio of their sums (ADR-0048), means, shares and other
   * ratios averaged.
   */
  metrics: {
    [k: string]: number | null | undefined
  }
  /**
   * The shift it works now, by its calendar (none out of shifts, or without one).
   */
  shift: string | null
  /**
   * The stop planned now in that shift (a break), if any.
   */
  stop: string | null
  /**
   * How many people clocked in at its time clocks and those under it, and not out
   * (ADR-0025), as the view may tell it; `None` without time clocks.
   */
  present: number | null
  /**
   * Who is assigned to it now (ADR-0041), as the view shows people: names, or
   * pseudonyms; `None` when it shows none.
   */
  assigned: string[] | null
  /**
   * What it uses now, by carrier: the rates of the meters counting for it, branches of
   * one another counted once (ADR-0048). Meters' metrics are not in `metrics`.
   */
  energy: PlaceEnergy[]
  /**
   * The energy indicators declared for it (`energy.yaml`), live.
   */
  indicators: IndicatorValue[]
}
/**
 * What a place uses now, by carrier: its meters' rates added up (ADR-0048).
 */
export interface PlaceEnergy {
  carrier: Carrier
  /**
   * The meters' unit; their rate is that unit an hour.
   */
  unit: string
  /**
   * The meters' rates added up (their widget's `meter.rate`): kW for electricity.
   */
  rate: number | null
  meters: number
}
export interface IndicatorValue {
  id: string
  name: string | null
  unit: string | null
  value: number | null
  energy: number | null
  per: number | null
}
export interface EnergyReport {
  timezone: string
  by: Grouping
  periods: Period[]
  meters: MeterSeries[]
  places: PlaceEnergySeries[]
  indicators: IndicatorSeries[]
  /**
   * The site's conversion factors, with their source.
   */
  factors: FactorInfo[]
}
export interface Period {
  start: string
  end: string
  /**
   * In the site's time: `2026-10-06`, `2026-W41`, `2026-10`, `2026-10-06 morning`.
   */
  label: string
}
export interface MeterSeries {
  id: string
  carrier: Carrier
  unit: string
  parent: string | null
  measures: string | null
  /**
   * What it used in each period; `null` without a measured hour.
   */
  values: (number | null)[]
  /**
   * The share of each period, as far as it has passed, its hours measured (0 to 1).
   */
  measured: (number | null)[]
  /**
   * With branches: its value less theirs, each period.
   */
  unmetered: (number | null)[] | null
}
export interface PlaceEnergySeries {
  place: string
  carrier: Carrier
  unit: string
  /**
   * The meters added up: those counting for it, a branch of another one there left out.
   */
  meters: string[]
  values: (number | null)[]
  /**
   * The least measured of its meters, each period.
   */
  measured: (number | null)[]
  /**
   * kg of CO2e each period, by the site's factor for the carrier (none without one).
   */
  co2e: (number | null)[] | null
  /**
   * Tonnes of oil equivalent each period, likewise.
   */
  toe: (number | null)[] | null
}
export interface IndicatorSeries {
  id: string
  name: string | null
  place: string
  unit: string | null
  values: (number | null)[]
  energy: (number | null)[]
  per: (number | null)[]
  /**
   * The least measured of its meters, each period.
   */
  measured: (number | null)[]
}
export interface FactorInfo {
  carrier: Carrier
  co2e: number | null
  toe: number | null
  source: string
}
export interface BaselineInfo {
  id: string
  name: string | null
  indicator: string
  place: string
  /**
   * The energy's (kWh): the indicator's meters'.
   */
  unit: string | null
  /**
   * What it is per: the indicator's total (`pieces`).
   */
  production: string
  since: string
  until: string
  /**
   * Whether the reference period covers a year: without, seasons are not in it.
   */
  full_year: boolean
  fit: FitInfo | null
  /**
   * Why there is no fit.
   */
  problem: string | null
}
export interface FitInfo {
  model: BaselineModel
  intercept: number
  slope: number
  /**
   * Days in the fit: measured whole, with production.
   */
  days: number
  r2: number | null
  cv_rmse: number | null
}
export interface BaselineReport {
  baseline: BaselineInfo
  timezone: string
  by: Grouping
  periods: Period[]
  /**
   * What the model expects for what was made.
   */
  expected: (number | null)[]
  measured: (number | null)[]
  production: (number | null)[]
  /**
   * Expected less measured: more than zero, energy was saved.
   */
  saving: (number | null)[]
  /**
   * The savings' running sum.
   */
  cusum: (number | null)[]
  /**
   * Energy measured on the days nothing was made, which no model expects: not in the
   * savings, told apart.
   */
  idle: (number | null)[]
  expected_total: number | null
  measured_total: number | null
  saving_total: number | null
  /**
   * The saving over what was expected.
   */
  saving_share: number | null
  idle_total: number | null
}
export interface ShellSummary {
  id: string
  id_short: string | null
  global_asset_id: string | null
  /**
   * `upload`, or `connector:<id>`.
   */
  source: string
  submodels: SubmodelSummary[]
  files: ShellFileInfo[]
  /**
   * The entities whose `asset_id` is its asset's, now.
   */
  entities: string[]
  updated_at: string
}
export interface SubmodelSummary {
  id: string
  id_short: string | null
  /**
   * The first key of its semantic id: which template it follows.
   */
  semantic_id: string | null
}
export interface ShellFileInfo {
  path: string
  content_type: string
  size: number
}
/**
 * An entity's shell, for its window: the shell and its submodels as AAS JSON.
 */
export interface EntityShell {
  id: string
  id_short: string | null
  global_asset_id: string | null
  source: string
  environment: {
    [k: string]: unknown | undefined
  }
  files: ShellFileInfo[]
  updated_at: string
}
export interface SearchResults {
  query: string
  /**
   * By provider (locations, articles, entities), each at most `limit`.
   */
  hits: SearchHit[]
  /**
   * Providers that found more than they list.
   */
  more: SearchProvider[]
  /**
   * What could not be looked for, and why (an integration that did not answer).
   */
  problems: string[]
}
/**
 * Something found, and where to show it.
 */
export interface SearchHit {
  provider: SearchProvider
  /**
   * What was found: a location's code, an entity's id, an article.
   */
  label: string
  /**
   * What tells it apart: where a location is, an entity's name and kind, how much of an
   * article a location holds.
   */
  detail: string | null
  map: string | null
  floor: string | null
  /**
   * The location to show (`locations`, `articles`).
   */
  code: string | null
  /**
   * The entity to show (`entities`), by its id in the view.
   */
  entity: string | null
}
export interface ViewAlarms {
  /**
   * The open alarms the view shows, most pressing first, then oldest first.
   */
  alarms: AlarmOccurrence[]
  /**
   * You may acknowledge, comment on and assign them (`alarms:ack`).
   */
  can_acknowledge: boolean
  /**
   * You may shelve them (`alarms:shelve`).
   */
  can_shelve: boolean
}
/**
 * One rule's alarm about one subject, from when it was raised until it closed.
 */
export interface AlarmOccurrence {
  id: string
  rule: string
  title: string
  priority: Priority
  /**
   * The entity or place it is about.
   */
  subject: string
  subject_type: Subject
  /**
   * Its condition holds (or its event is recent); returned otherwise.
   */
  active: boolean
  acknowledged: boolean
  raised_at: string
  acknowledged_at: string | null
  /**
   * Who took it in charge (their display name).
   */
  acknowledged_by: string | null
  note: string | null
  returned_at: string | null
  closed_at: string | null
  shelved_until: string | null
  /**
   * Its sirens silenced by hand (until it is active again).
   */
  silenced_at: string | null
  assigned_to: string | null
  /**
   * The level of escalation reached (0: none yet).
   */
  escalation: number
  /**
   * When it last escalated, or was told again.
   */
  escalated_at: string | null
  message: string | null
  data: {
    [k: string]: JsonValue | undefined
  }
}
/**
 * A floor's walkable area, in short (ADR-0028).
 */
export interface NavigationInfo {
  floor: string
  /**
   * Its walkways (none: walkable wherever it has floor).
   */
  walkways: string[]
  /**
   * Walkable parts nothing connects (1: all of it is connected).
   */
  islands: number
  amenities: AmenityInfo[]
  cell: number
  /**
   * Its stairs, ramps and elevators, and who takes them (a map's floor).
   */
  verticals: VerticalInfo[]
}
export interface AmenityInfo {
  id: string
  kind: string
  name: string | null
  centre: Vec21
}
/**
 * A stairs, a ramp or an elevator drawn on the floor (ADR-0064), and who takes it, by
 * each profile of the map (ADR-0066).
 */
export interface VerticalInfo {
  id: string
  kind: VerticalKind
  /**
   * A ramp's, a fraction.
   */
  slope: number | null
  /**
   * A stairs' or a ramp's.
   */
  width: number | null
  use: ElevatorUse | null
  /**
   * An elevator's: who it is for, how many people its car carries.
   */
  capacity: number | null
  takes: ProfileTakes[]
}
/**
 * Whether someone or something of a profile takes a stairs, a ramp or an elevator.
 */
export interface ProfileTakes {
  profile: string
  /**
   * Why not (`None`: it takes it): it takes no `stairs`; a ramp too `steep` or too
   * `narrow`; an elevator for `people` or for `goods`; its `car` too small, or a landing
   * `door` too narrow.
   */
  refused: Refusal | null
}
export interface Route {
  floor: string
  /**
   * From the start to the end, a point at each turn.
   */
  points: Vec2[]
  /**
   * Metres.
   */
  length: number
}
export interface RouteTestResult {
  /**
   * `null`: no way between the two points.
   */
  route: Route | null
  navigation: NavigationInfo
}
/**
 * The quickest way from a point of a floor to a point of another, or of the same.
 */
export interface Journey {
  start: FloorPoint
  goal: FloorPoint
  /**
   * Walks on floors and the verticals between them, in order.
   */
  legs: Leg[]
  /**
   * Metres walked: on floors, stairs and ramps.
   */
  length: number
  /**
   * How long it takes.
   */
  seconds: number
  /**
   * Whose journey it is (ADR-0066).
   */
  profile: string
}
export interface FloorPoint {
  floor: string
  x: number
  y: number
}
/**
 * A walk on a floor.
 */
export interface WalkLeg {
  kind: 'walk'
  floor: string
  /**
   * A point at each turn.
   */
  points: Vec2[]
  /**
   * Metres.
   */
  length: number
  seconds: number
}
/**
 * A stairs, a ramp or an elevator taken from a floor to another.
 */
export interface VerticalLeg {
  kind: VerticalKind
  vertical: string
  /**
   * Where one gets on.
   */
  floor: string
  /**
   * Where one gets off.
   */
  to: string
  /**
   * A stairs' or a ramp's line, the way one takes it, with where its flights or runs
   * start and end; an elevator's: where one waits, its car on both floors, where one gets
   * out.
   */
  points: Vec2[]
  /**
   * How high each point is above the floor one gets on at (below it, going down): the
   * floor changes once off, on the floor one gets off at.
   */
  z: number[]
  /**
   * Metres along a stairs' or a ramp's line; up or down an elevator's shaft.
   */
  length: number
  seconds: number
  /**
   * An elevator's: how many people its car carries, as the map says (ADR-0066).
   */
  capacity: number | null
}
export interface Evacuation {
  active: boolean
  started_at: string | null
  started_by: string | null
  ended_at: string | null
  note: string | null
  /**
   * All of it first, then by place, as the view shows its places.
   */
  roll_call: RollCallPlace[]
  /**
   * Where those missing were seen last: the view's floors by id, then elsewhere; only
   * where some are.
   */
  missing_on: RollCallFloor[]
  /**
   * Who, only to those who see people as they are (`persons:full`).
   */
  people: RollCallPerson[] | null
  /**
   * You may call an evacuation, or end it, here (`evacuation:call`).
   */
  can_call: boolean
}
export interface RollCallPlace {
  /**
   * A place, or `all`.
   */
  place: string
  name: string | null
  level: string | null
  present: number
  arrived: number
  missing: number
}
export interface RollCallFloor {
  /**
   * A floor of the view; `null`: not seen, or on a floor the view does not show (in a
   * privacy zone, say).
   */
  floor: string | null
  /**
   * Those missing seen last there.
   */
  missing: number
}
export interface RollCallPerson {
  badge: string
  name: string | null
  /**
   * Where they clocked in.
   */
  places: string[]
  /**
   * Where they are seen last, of the view's floors.
   */
  floor: string | null
  /**
   * When: a clock-in of yesterday is a clock-out forgotten, more likely than someone
   * still inside.
   */
  clocked_in_at: string | null
  arrived: boolean
}
export interface AlarmDetail {
  alarm: AlarmOccurrence
  /**
   * Everything that happened to it, oldest first.
   */
  journal: JournalEntry[]
  /**
   * Where it was told, and how that went (ADR-0027).
   */
  notifications: AlarmNotification[]
}
export interface JournalEntry {
  ts: string
  action: JournalAction
  actor: string | null
  note: string | null
  data: {
    [k: string]: unknown | undefined
  }
}
/**
 * A notification of an alarm, to one channel (ADR-0027).
 */
export interface AlarmNotification {
  channel: string
  level: number | null
  attempts: number
  delivered_at: string | null
  /**
   * Given up.
   */
  failed_at: string | null
  last_error: string | null
}
export interface AlarmRuleInfo {
  id: string
  title: string
  priority: Priority
  scope: Scope
  enabled: boolean
  /**
   * Send it back as `If-Match` when saving.
   */
  revision: number
  spec: AlarmRuleSpec
  created_at: string
  updated_at: string
}
/**
 * An alarm rule, as written.
 */
export interface AlarmRuleSpec {
  id: string
  title: string
  priority: Priority
  scope: Scope
  /**
   * `entity` and `event`: the kinds of entity it watches; empty: any (but people).
   */
  kinds: string[]
  tags_any: string[]
  /**
   * Entities (or places) in these places, and those under them; empty: anywhere.
   */
  places: string[]
  /**
   * `place`: the levels of place it watches (`work_centre`); empty: any.
   */
  levels: string[]
  /**
   * `entity` and `event`: which of them it watches.
   */
  where: string | null
  /**
   * `entity`: active while it holds on the entity; `place`: on the place's summary;
   * `event`: which events raise it (with `event.*`).
   */
  when: string | null
  /**
   * `event`: the event type that raises it (`door.forced`).
   */
  on: string | null
  /**
   * `entity` and `place`: how long the condition holds before the alarm is raised.
   */
  delay: string
  /**
   * `entity` and `place`: how long it no longer holds before the alarm returns.
   */
  clear_delay: string
  /**
   * `event`: how long after the event the alarm returns.
   */
  clear_after: string
  /**
   * It stays until acknowledged, even returned.
   */
  latched: boolean
  /**
   * Only while its places work: not between shifts nor in planned stops.
   */
  in_shift: boolean
  /**
   * What happened, with `{id}`, `{attributes.x}`, `{metrics.x}`, `{event.x}` placeholders; a
   * number's format after a colon (`{metrics.vs_shift:.0%}`).
   */
  message: string | null
  /**
   * Out of service when false: nothing raised, open occurrences closed.
   */
  enabled: boolean
}
export interface AlarmRuleCheck {
  valid: boolean
  problems: string[]
}
/**
 * Anything shown on the map: a vehicle, a person, a sensor, a machine...
 */
export interface Entity {
  /**
   * Globally unique id, e.g. `agv-07`.
   */
  id: string
  /**
   * Entity category, e.g. `agv`, `forklift`, `person`, `sensor`.
   */
  kind: string
  /**
   * Id of the connector instance that owns the entity.
   */
  source: string
  /**
   * Last known position, or `null` when unknown.
   */
  position: Position | null
  /**
   * Free-form status reported by the source, e.g. `idle` or `error`.
   */
  status: string | null
  /**
   * Free-form values, validated by the widget's attribute schema when there is one.
   */
  attributes: {
    [k: string]: JsonValue | undefined
  }
  /**
   * Labels used by view filters; duplicates are removed, order is preserved.
   */
  tags: string[]
  /**
   * The entity containing this one (a switch in its cabinet, ADR-0021): without a
   * position of its own, it is where its parent is (`core.containment`).
   */
  parent: string | null
  /**
   * Derived by the server from its data over time, as its widget says (ADR-0026):
   * pieces an hour over 15 minutes, the share of an hour it ran. Never from a source.
   */
  metrics: {
    [k: string]: number | null | undefined
  }
  /**
   * Its open alarms, not shelved (ADR-0027): the server's, never from a source.
   */
  alarm: EntityAlarm | null
  /**
   * Whether it is heard from as its widget expects (ADR-0037): the server's, never from
   * a source; `null` when its widget does not watch it.
   */
  presence: EntityPresence | null
  /**
   * What a card shows, worked out by the server from its sources (ADR-0038): the
   * server's, never from a source.
   */
  values: {
    [k: string]: JsonValue | undefined
  }
}
/**
 * Everything a client needs to draw the static map of one floor.
 */
export interface FloorScene {
  schema_version: 1
  /**
   * Id of the map (site) the floor belongs to.
   */
  site: string
  floor: FloorInfo
  bounds: Bounds
  /**
   * Where geographic north is on the plan, in radians counter-clockwise from `+y`, in
   * `(-π, π]`; `null` when the site's manifest does not say (ADR-0059).
   */
  north: number | null
  primitives: Primitive[]
}
export interface FloorInfo {
  id: string
  name: string | null
  /**
   * Height of the floor level in meters; entity and primitive heights are relative to it.
   */
  elevation: number
  /**
   * How high its storey is, metres: the manifest's `height`, else the gap to the floor
   * above; `null` for a top floor that does not say (iteration 19).
   */
  height: number | null
  /**
   * Metres of the slab under its level, its buildings' floors' (iteration 19).
   */
  slab: number
  /**
   * Metres above it of its buildings' ceilings: under the slab of the floor above, or as
   * high as its storey; `null` when its storey's height is not known (iteration 19).
   */
  ceiling: number | null
}
/**
 * Axis-aligned bounding box on the floor plane, in meters.
 */
export interface Bounds {
  min: Vec2
  max: Vec2
}
/**
 * Flat filled area, e.g. a floor or a zone.
 */
export interface PolygonPrimitive {
  /**
   * Unique within the floor scene.
   */
  id: string
  floor: string
  /**
   * Source layer the primitive comes from.
   */
  layer: string
  /**
   * Semantic kind assigned by the generator, e.g. `wall`, `rack`, `zone`.
   */
  kind: string
  tags: string[]
  /**
   * Semantic data, e.g. the zone type captured by a layer rule or rack levels.
   */
  properties: {
    [k: string]: JsonValue | undefined
  }
  style: Style
  /**
   * Stacking order in 2D: higher values are drawn on top.
   */
  draw_order: number
  type: 'polygon'
  shape: Ring
  holes: Ring[]
}
/**
 * Visual hints for 2D rendering. Clients may map them to their own look.
 */
export interface Style {
  fill: string | null
  stroke: string | null
  /**
   * Stroke width in meters.
   */
  stroke_width: number | null
  opacity: number
  /**
   * A texture over the fill, in its colour: `grass` for a lawn.
   */
  pattern: 'grass' | null
}
/**
 * Outline extruded upwards, e.g. a wall or a rack. Drawn as a filled footprint in 2D.
 */
export interface ExtrusionPrimitive {
  /**
   * Unique within the floor scene.
   */
  id: string
  floor: string
  /**
   * Source layer the primitive comes from.
   */
  layer: string
  /**
   * Semantic kind assigned by the generator, e.g. `wall`, `rack`, `zone`.
   */
  kind: string
  tags: string[]
  /**
   * Semantic data, e.g. the zone type captured by a layer rule or rack levels.
   */
  properties: {
    [k: string]: JsonValue | undefined
  }
  style: Style
  /**
   * Stacking order in 2D: higher values are drawn on top.
   */
  draw_order: number
  type: 'extrusion'
  shape: Ring
  holes: Ring[]
  /**
   * Bottom of the extrusion, meters above the floor elevation.
   */
  base_z: number
  /**
   * Meters.
   */
  height: number
}
/**
 * Line strip, e.g. an unclassified CAD line or a path.
 */
export interface PolylinePrimitive {
  /**
   * Unique within the floor scene.
   */
  id: string
  floor: string
  /**
   * Source layer the primitive comes from.
   */
  layer: string
  /**
   * Semantic kind assigned by the generator, e.g. `wall`, `rack`, `zone`.
   */
  kind: string
  tags: string[]
  /**
   * Semantic data, e.g. the zone type captured by a layer rule or rack levels.
   */
  properties: {
    [k: string]: JsonValue | undefined
  }
  style: Style
  /**
   * Stacking order in 2D: higher values are drawn on top.
   */
  draw_order: number
  type: 'polyline'
  /**
   * @minItems 2
   */
  points: [Vec2, Vec2, ...Vec2[]]
  /**
   * Line width in meters; `0` means a hairline.
   */
  width: number
  closed: boolean
}
/**
 * The same referenced model placed many times, e.g. rack uprights.
 */
export interface InstancesPrimitive {
  /**
   * Unique within the floor scene.
   */
  id: string
  floor: string
  /**
   * Source layer the primitive comes from.
   */
  layer: string
  /**
   * Semantic kind assigned by the generator, e.g. `wall`, `rack`, `zone`.
   */
  kind: string
  tags: string[]
  /**
   * Semantic data, e.g. the zone type captured by a layer rule or rack levels.
   */
  properties: {
    [k: string]: JsonValue | undefined
  }
  style: Style
  /**
   * Stacking order in 2D: higher values are drawn on top.
   */
  draw_order: number
  type: 'instances'
  ref: string
  /**
   * @minItems 1
   */
  transforms: [Transform, ...Transform[]]
}
/**
 * Placement of a referenced model: translate, then rotate about `+z`, then scale.
 */
export interface Transform {
  translation: Vec32
  /**
   * Yaw in radians, counter-clockwise from `+x`, in `(-pi, pi]`.
   */
  theta: number
  scale: Vec32
}
/**
 * A single referenced model.
 */
export interface ModelPrimitive {
  /**
   * Unique within the floor scene.
   */
  id: string
  floor: string
  /**
   * Source layer the primitive comes from.
   */
  layer: string
  /**
   * Semantic kind assigned by the generator, e.g. `wall`, `rack`, `zone`.
   */
  kind: string
  tags: string[]
  /**
   * Semantic data, e.g. the zone type captured by a layer rule or rack levels.
   */
  properties: {
    [k: string]: JsonValue | undefined
  }
  style: Style
  /**
   * Stacking order in 2D: higher values are drawn on top.
   */
  draw_order: number
  type: 'model'
  ref: string
  transform: Transform
}
/**
 * A door, a gate, a sectional door or a window (ADR-0022): the hole it makes in the
 * walls it stands in (the builder cuts them), and the leaves that close it. `kind` says
 * which (`door`, `gate`, `sectional_door`, `window`); its live state comes from the entity
 * of the same id (source `map`).
 *
 * Seen from its front, the opening runs `width` along `theta` from its left jamb to its
 * right one: its front is on the right of that direction (the normal `theta - 90°`), and
 * swinging leaves open towards it.
 */
export interface OpeningPrimitive {
  /**
   * Unique within the floor scene.
   */
  id: string
  floor: string
  /**
   * Source layer the primitive comes from.
   */
  layer: string
  /**
   * Semantic kind assigned by the generator, e.g. `wall`, `rack`, `zone`.
   */
  kind: string
  tags: string[]
  /**
   * Semantic data, e.g. the zone type captured by a layer rule or rack levels.
   */
  properties: {
    [k: string]: JsonValue | undefined
  }
  style: Style
  /**
   * Stacking order in 2D: higher values are drawn on top.
   */
  draw_order: number
  type: 'opening'
  center: Vec2
  /**
   * Radians, counter-clockwise from `+x`: the direction along its width.
   */
  theta: number
  width: number
  /**
   * How deep it cuts across the walls it stands in, in metres (more than they are thick).
   */
  depth: number
  /**
   * Height of its bottom above the floor (a window's sill; 0 for doors and gates).
   */
  sill: number
  /**
   * Height of its top above the floor; the wall above it stays, as a lintel.
   */
  head: number
  motion: OpeningMotion
  leaves: number
  /**
   * Where a single leaf's hinges are, seen from the front.
   */
  hinge: 'left' | 'right'
  /**
   * Thickness of its leaves, in metres.
   */
  leaf: number
  /**
   * A leaf's panels: a folding door's (that fold), a sectional door's sections.
   */
  panels: number
  columns: number
  /**
   * A window's panes: columns across it, rows up it.
   */
  rows: number
  /**
   * The devices its live state comes from, by role: an opening contact, an actuator,
   * what commands it (ADR-0022).
   */
  sources: OpeningSource[]
  /**
   * Seconds a command has to be carried out before the opening is at fault.
   */
  timeout: number
}
/**
 * A device linked to an opening, by its role.
 */
export interface OpeningSource {
  entity: string
  role: OpeningRole
}
/**
 * How a structured rack is built (ADR-0040), carried by its scene primitive.
 *
 * Its run is a rectangle from `origin`, where its first bay starts on its front side,
 * `length` metres along `theta` and `depth` metres to the left.
 */
export interface RackStructure {
  /**
   * `pallet`: beams at each level; `shelving`: shelves.
   */
  type: 'pallet' | 'shelving'
  origin: Vec2
  /**
   * The run's direction, radians counter-clockwise from +x.
   */
  theta: number
  /**
   * Metres along `theta`.
   */
  length: number
  /**
   * Both sides together, for a double-sided rack.
   */
  depth: number
  /**
   * Equal bays along the run.
   */
  bays: number
  /**
   * Slots per bay, on each level and side.
   */
  slots: number
  /**
   * Two: back to back, each half the depth; the first on the right of `theta`.
   */
  sides: 1 | 2
  /**
   * Each level's bottom, from the rack's base: the first one is 0.
   *
   * @minItems 1
   * @maxItems 30
   */
  levels: [number, ...number[]]
  /**
   * Each slot's location code, by side, bay, level and slot from the run's start (see
   * `slot_index`); an empty string for a slot without a location. None without a pattern.
   */
  codes: string[]
}
/**
 * A storage location: where, and what holds it.
 */
export interface Location {
  code: string
  map: string
  floor: string
  /**
   * The scene primitive it comes from: a rack, or a location drawn by hand.
   */
  source: string
  /**
   * A rack's slot: its bay, level, slot and side, counted from 1 from the rack's start.
   */
  bay: number | null
  level: number | null
  slot: number | null
  side: number | null
  footprint: Ring1
  /**
   * Its bottom, metres above the floor.
   */
  base: number
  /**
   * 0 for a location on the floor, drawn flat.
   */
  height: number
}
export interface LocationList {
  locations: Location[]
  /**
   * Locations that match, of which the first `limit` are listed.
   */
  total: number
}
/**
 * A floor's sketch: GeoJSON `FeatureCollection` in site metres.
 */
export interface SketchDocument {
  type?: 'FeatureCollection'
  /**
   * @maxItems 20000
   */
  features?: SketchFeature[]
}
export interface SketchFeature {
  type?: 'Feature'
  geometry: SketchGeometry
  properties: SketchProperties
}
export interface PointGeometry {
  type: 'Point'
  coordinates: SketchPosition
}
export interface LineStringGeometry {
  type: 'LineString'
  /**
   * @minItems 2
   */
  coordinates: [SketchPosition, SketchPosition, ...SketchPosition[]]
}
export interface PolygonGeometry {
  type: 'Polygon'
  /**
   * @minItems 1
   */
  coordinates: [
    [SketchPosition, SketchPosition, SketchPosition, SketchPosition, ...SketchPosition[]],
    ...[SketchPosition, SketchPosition, SketchPosition, SketchPosition, ...SketchPosition[]][]
  ]
}
/**
 * What a feature is. Other keys are generator parameters (`height`, `levels`, ...).
 */
export interface SketchProperties {
  layer: string
  generator?: string | null
  id?: string | null
  name?: string | null
  widget?: string | null
  rotation?: number
  scale?: number
  [k: string]: unknown | undefined
}
export interface HealthResponse {
  status: 'ok'
  /**
   * Backend package version.
   */
  version: string
}
export interface ReadyResponse {
  status: 'ready' | 'not_ready'
  version: string
  checks: ReadyCheck[]
}
export interface ReadyCheck {
  name: 'runtime' | 'database' | 'schema' | 'assets'
  ok: boolean
  /**
   * What is wrong, or what it found.
   */
  detail: string | null
}
export interface HelpGuide {
  /**
   * What the client's address says: `views`, `adr/0074-the-interface-in-more-languages`.
   */
  name: string
  /**
   * The guide's first heading.
   */
  title: string
  kind: 'guide' | 'decision'
}
export interface HelpGuides {
  /**
   * The guides, then the decisions, each by name; none where the instance has no
   * guides (`FLOORMESH_DOCS_DIR` unset).
   */
  guides: HelpGuide[]
}
export interface HelpPage {
  /**
   * What the client's address says: `views`, `adr/0074-the-interface-in-more-languages`.
   */
  name: string
  /**
   * The guide's first heading.
   */
  title: string
  kind: 'guide' | 'decision'
  markdown: string
}
/**
 * Health of one connector instance, as exposed by `GET /api/connectors`.
 */
export interface ConnectorHealth {
  id: string
  /**
   * Connector type, e.g. `simulator` or `mqtt-generic`.
   */
  type: string
  direction: Direction
  state: ConnectorState
  last_error: string | null
  last_message_at: string | null
  messages_total: number
  /**
   * Inbound: patches refused by ingestion. Outbound: events that could not be delivered.
   */
  rejected_total: number
  /**
   * Lost because the connector could not keep up: outbound, events; inbound, messages
   * its client discarded.
   */
  dropped_total: number
  /**
   * Inbound: messages replaced, unread, by a newer one on their topic while the backend
   * was falling behind (ADR-0033).
   */
  coalesced_total: number
  /**
   * Recent message rate, averaged over about ten seconds.
   */
  messages_per_second: number
}
/**
 * A connector type and the JSON Schema of its config (for generated forms).
 */
export interface ConnectorTypeInfo {
  type: string
  direction: string
  config_schema: {
    [k: string]: unknown | undefined
  }
}
/**
 * A connector instance as written: secrets are references (ADR 0032).
 */
export interface ConnectorInstance {
  id: string
  type: string
  enabled: boolean
  lost_after: string | null
  /**
   * People may place this connector's entities in views (assets it knows but cannot
   * locate, ADR-0017). The connector stays their owner.
   */
  manual_positions: boolean
  config: {
    [k: string]: unknown | undefined
  }
}
/**
 * A connector instance as written, and who manages it.
 */
export interface ConnectorInstanceInfo {
  definition: ConnectorInstance
  /**
   * `file`: `FLOORMESH_CONNECTORS_FILE`'s, read-only until it is taken over.
   */
  managed_by: 'file' | 'database'
  revision: number
  created_at: string
  updated_at: string
}
/**
 * Whether a definition could be saved, and what stops it: in English (`problems`), and
 * each where it is (`issues`), for a form to say it beside its field.
 */
export interface ConnectorCheck {
  valid: boolean
  problems: string[]
  issues: ConfigProblem[]
}
/**
 * What stops a definition, and where, for a form to say it beside its field in the
 * person's language. `path` leads into the definition (`config`, `subscriptions`, `0`);
 * `type` is pydantic's kind of error (`missing`, `too_short`, `value_error`...) or one of
 * the definitions' own (`type_unknown`, `variables_missing`, `secret_literal`,
 * `environment_missing`, `file_unreadable`, `id_reserved`); `params` are its values
 * (pydantic's context: never the input, which may be a secret); `message` is its English,
 * for a client that does not know the type.
 */
export interface ConfigProblem {
  path: (string | number)[]
  type: string
  params: {
    [k: string]: string | number | undefined
  }
  message: string
}
/**
 * What trying the connection said.
 */
export interface ConnectorProbe {
  ok: boolean
  message: string
  /**
   * The server's certificate, when the connection stopped because it is not trusted.
   */
  certificate: ServerCertificate | null
}
/**
 * A server's certificate a connection stopped at, not trusted yet: what an
 * administrator needs to accept it (an OPC UA server's, ADR-0054).
 */
export interface ServerCertificate {
  sha256: string
  sha1: string
  subject: string
  not_after: string
}
/**
 * FloorMesh's certificate as OPC UA servers see it: for their administrators.
 */
export interface CertificateInfo {
  application_uri: string
  subject: string
  sha256: string
  /**
   * The thumbprint most servers show.
   */
  sha1: string
  not_before: string
  not_after: string
  pem: string
  /**
   * Kept by the server (in the database); otherwise made for this start only.
   */
  kept: boolean
}
/**
 * A node of the server an `opcua` definition names, to list the children of.
 */
export interface OpcUaBrowseRequest {
  definition: ConnectorInstance
  /**
   * Its NodeId as an instance writes it; the Objects folder without one.
   */
  node: string | null
}
/**
 * The children of a node of an OPC UA server.
 */
export interface OpcUaBrowse {
  node: string
  children: BrowsedNode[]
  /**
   * More children than were listed.
   */
  truncated: boolean
}
/**
 * A node found browsing: what an administrator needs to choose it. A variable's
 * `value` is its value now, as an attribute would hold it (`null` for other nodes: a
 * description beside a reference would make the generated type an object).
 */
export interface BrowsedNode {
  /**
   * Its NodeId as an instance writes it: `nsu=<namespace URI>;s=…`.
   */
  node: string
  browse_name: string
  display_name: string
  node_class: NodeClass
  /**
   * A variable's: `Double`, `Int32`, `LocalizedText`…
   */
  data_type: string | null
  value: JsonValue
  /**
   * A variable FloorMesh's user may write.
   */
  writable: boolean
}
/**
 * A line of an instance's log: what happened to it, as its health saw it.
 */
export interface ConnectorLogEntry {
  at: string
  level: LogLevel
  message: string
  /**
   * The same line, this many times in a row (the last at `at`).
   */
  count: number
}
export interface ConnectorDeliveries {
  /**
   * The latest first.
   */
  deliveries: ConnectorDelivery[]
  pending: number
  /**
   * Given up, in the last 7 days.
   */
  failed: number
}
/**
 * A message of an instance's outbox, as its log shows it.
 */
export interface ConnectorDelivery {
  /**
   * The delivery's id, which the receiver gets.
   */
  id: string
  event: string
  /**
   * Where it goes: a method and a URL, a topic.
   */
  summary: string
  state: DeliveryState
  created_at: string
  attempts: number
  /**
   * When it is tried again, while pending.
   */
  next_attempt_at: string | null
  delivered_at: string | null
  failed_at: string | null
  last_error: string | null
}
/**
 * What a push became (`POST /api/connectors/{instance}/push/{path}`).
 */
export interface PushResult {
  /**
   * The route that took it (from 0); `None`: none matches the path.
   */
  route: number | null
  /**
   * Entities created or changed.
   */
  entities: number
  messages: number
  /**
   * States of storage locations handed over (written a moment later).
   */
  locations: number
  /**
   * Assignments written or ended.
   */
  assignments: number
  /**
   * What could not be mapped or written.
   */
  problems: string[]
}
/**
 * A message to map as an MQTT connector would, without saving or sending anything.
 */
export interface MappingTrialRequest {
  definition: ConnectorInstance
  topic: string
  /**
   * The message as text (usually JSON); empty: a cleared retained message.
   */
  payload: string
}
/**
 * What the message would become (DC3).
 */
export interface MappingTrial {
  /**
   * The index of the subscription whose topic pattern matched first; `None`: none.
   */
  subscription: number | null
  /**
   * What the pattern's `{name}`s captured in the topic.
   */
  captures: {
    [k: string]: string | undefined
  }
  /**
   * Each patch as it is set: the fields it does not list are left as they are.
   */
  patches: {
    [k: string]: JsonValue | undefined
  }[]
  /**
   * The entity the message would remove (`remove_on_empty`).
   */
  removes: string | null
  /**
   * The states of storage locations it would write (ADR-0040), each with its `map`.
   */
  locations: {
    [k: string]: JsonValue | undefined
  }[]
  /**
   * The location whose state it would forget (`remove_on_empty`): `map` and `code`.
   */
  clears: {
    [k: string]: string | undefined
  } | null
  /**
   * The assignments it would write (ADR-0041): each `external_id`, and its fields or
   * `ended`.
   */
  assignments: {
    [k: string]: JsonValue | undefined
  }[]
  problems: string[]
  /**
   * What ingestion would make of the patches, from the entities there are now; whether
   * the published maps have the locations.
   */
  notes: string[]
}
/**
 * An HTTP endpoint FloorMesh may call, as written (ADR-0036).
 */
export interface Integration {
  id: string
  title: string | null
  method: Method
  /**
   * A template: `https://bench-api.example.com/benches/{entity.attributes.bench}`.
   * Values in it are percent-encoded.
   */
  url: string
  /**
   * Templates too, such as `Authorization: Bearer {secrets.token}`.
   */
  headers: {
    [k: string]: string | undefined
  }
  /**
   * For `POST`, `PUT` and `PATCH`: JSON whose strings are templates; a string that is
   * one placeholder keeps its value's type (`"{count}"` stays a number).
   */
  body: {
    [k: string]: unknown | undefined
  }
  /**
   * `{secrets.name}` in the templates: where to read each, `env:NAME` or
   * `file:/run/secrets/name`; never the value.
   */
  secrets: {
    /**
     * This interface was referenced by `undefined`'s JSON-Schema definition
     * via the `patternProperty` "^[a-z][a-z0-9_]*$".
     */
    [k: string]: string | undefined
  }
  /**
   * @maxItems 16
   */
  params:
    | []
    | [IntegrationParam]
    | [IntegrationParam, IntegrationParam]
    | [IntegrationParam, IntegrationParam, IntegrationParam]
    | [IntegrationParam, IntegrationParam, IntegrationParam, IntegrationParam]
    | [IntegrationParam, IntegrationParam, IntegrationParam, IntegrationParam, IntegrationParam]
    | [
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam
      ]
    | [
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam
      ]
    | [
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam
      ]
    | [
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam
      ]
    | [
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam
      ]
    | [
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam
      ]
    | [
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam
      ]
    | [
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam
      ]
    | [
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam
      ]
    | [
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam
      ]
    | [
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam,
        IntegrationParam
      ]
  /**
   * The only hosts it may reach, redirects included.
   *
   * @minItems 1
   * @maxItems 16
   */
  allowed_hosts:
    | [string]
    | [string, string]
    | [string, string, string]
    | [string, string, string, string]
    | [string, string, string, string, string]
    | [string, string, string, string, string, string]
    | [string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string, string, string, string]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
  /**
   * Seconds for the whole call.
   */
  timeout: number
  /**
   * Bytes of the answer at most; a longer one fails.
   */
  max_response: number
  /**
   * Seconds an answer is kept for the same request (0: never).
   */
  cache_ttl: number
  /**
   * Calls per minute at most, for everyone together.
   */
  rate_limit: number
  /**
   * Values taken from a JSON answer with JSONPath (`$.state`, the first match).
   */
  results: {
    /**
     * This interface was referenced by `undefined`'s JSON-Schema definition
     * via the `patternProperty` "^[a-z][a-z0-9_]*$".
     */
    [k: string]: string | undefined
  }
}
/**
 * A value a call passes, `{id}` in the templates.
 */
export interface IntegrationParam {
  id: string
  label: string | null
  required: boolean
  /**
   * For trying the integration, and the documentation.
   */
  example: {
    [k: string]: unknown | undefined
  }
}
/**
 * An integration as written, with its revision.
 */
export interface IntegrationInfo {
  definition: Integration
  revision: number
  created_at: string
  updated_at: string
}
/**
 * A call to try: the parameters' values, and the entity it is about.
 */
export interface IntegrationCallRequest {
  values: {
    [k: string]: JsonValue | undefined
  }
  /**
   * An entity of the store, for `{entity.…}` in the templates.
   */
  entity: string | null
}
/**
 * An integration not saved yet, and a call to it.
 */
export interface IntegrationTrial {
  values: {
    [k: string]: JsonValue | undefined
  }
  /**
   * An entity of the store, for `{entity.…}` in the templates.
   */
  entity: string | null
  definition: Integration
}
/**
 * What a call gave: the answer's values (`results`), or why it failed.
 */
export interface IntegrationResult {
  integration: string
  /**
   * `ok`: answered with a 2xx; `failed`: another status, an answer too long, no
   * connection; `timed_out`: no answer within its `timeout`; `refused`: not sent (a host it
   * may not reach, a parameter missing, the rate limit); `cached`: the answer to the same
   * request a moment ago.
   */
  outcome: 'ok' | 'failed' | 'timed_out' | 'refused' | 'cached'
  /**
   * The HTTP status, when there was an answer.
   */
  status: number | null
  values: {
    [k: string]: JsonValue | undefined
  }
  error: string | null
  duration_ms: number
  /**
   * When trying it: the answer (JSON, or its text), cut to 16 KB.
   */
  answer: {
    [k: string]: unknown | undefined
  }
}
/**
 * A line of an integration's log: who called it, when, and how it went.
 */
export interface IntegrationCall {
  at: string
  /**
   * Who or what called it: the operator's username (a widget's action or a try),
   * `probe:<id>`, `card:<card id>` or `search:<view id>`.
   */
  by: string
  method: Method
  /**
   * Scheme, host and path, without the query, the secrets taken out.
   */
  target: string
  outcome: CallOutcome
  status: number | null
  duration_ms: number
  error: string | null
}
/**
 * A person as written: created, changed, or upserted by `external_id`.
 */
export interface PersonWrite {
  display_name: string
  /**
   * The personnel system's id, unique in the registry: imports and upserts find people
   * by it.
   */
  external_id: string | null
  /**
   * What the site's badge readers read, unique in the registry. It links the person to
   * the tracked entity of kind `person` with the same `badge` attribute.
   */
  badge: string | null
  department: string | null
  /**
   * Works here now. Inactive people stay for the plans that named them.
   */
  active: boolean
  /**
   * A few free values (a role, a skill): nothing the registry has no use for.
   */
  attributes: {
    /**
     * This interface was referenced by `undefined`'s JSON-Schema definition
     * via the `patternProperty` "^[A-Za-z_][A-Za-z0-9_-]{0,63}$".
     */
    [k: string]: string | boolean | number | undefined
  }
}
/**
 * A person of the registry, as those with `people:manage` read it.
 */
export interface Person {
  display_name: string
  /**
   * The personnel system's id, unique in the registry: imports and upserts find people
   * by it.
   */
  external_id: string | null
  /**
   * What the site's badge readers read, unique in the registry. It links the person to
   * the tracked entity of kind `person` with the same `badge` attribute.
   */
  badge: string | null
  department: string | null
  /**
   * Works here now. Inactive people stay for the plans that named them.
   */
  active: boolean
  /**
   * A few free values (a role, a skill): nothing the registry has no use for.
   */
  attributes: {
    /**
     * This interface was referenced by `undefined`'s JSON-Schema definition
     * via the `patternProperty` "^[A-Za-z_][A-Za-z0-9_-]{0,63}$".
     */
    [k: string]: string | boolean | number | undefined
  }
  id: string
  revision: number
  created_at: string
  updated_at: string
  /**
   * The live entity of kind `person` with this badge, when one is tracked now.
   */
  entity: string | null
}
export interface PeoplePage {
  people: Person[]
  /**
   * How many people match, these and the others.
   */
  total: number
}
/**
 * What an import of a CSV file did, or would do (`dry_run`).
 */
export interface PeopleImport {
  dry_run: boolean
  created: number
  updated: number
  unchanged: number
  /**
   * People of the personnel system the file no longer lists, when asked to.
   */
  deactivated: number
  /**
   * Lines not applied: `problems` tells why, for the first ones.
   */
  rejected: number
  problems: ImportProblem[]
  /**
   * Columns the registry does not keep, left out.
   */
  ignored_columns: string[]
}
export interface ImportProblem {
  /**
   * The file's line, from 1 (the header's).
   */
  line: number
  external_id: string | null
  message: string
}
/**
 * An assignment as written: who, to what, when. When is a shift on a date (the
 * calendar of the target's place says when it runs), or `start` and, unless open,
 * `end`.
 */
export interface AssignmentWrite {
  /**
   * The person's id in the registry; or their `person_external_id`.
   */
  person: string | null
  /**
   * The personnel system's id of the person, for systems that do not know FloorMesh's.
   */
  person_external_id: string | null
  target: AssignmentTarget
  shift: string | null
  /**
   * The day the shift starts (a night shift runs into the next).
   */
  date: string | null
  start: string | null
  /**
   * `None`: until further notice.
   */
  end: string | null
  source: string
  /**
   * The source's own id for it: writing it again changes it.
   */
  external_id: string | null
}
/**
 * What someone is assigned to: an entity the view shows (not a person), or one of its
 * places.
 */
export interface AssignmentTarget {
  kind: TargetKind
  id: string
}
/**
 * An assignment as planners read it.
 */
export interface Assignment {
  id: string
  person: string
  person_name: string
  target: AssignmentTarget
  shift: string | null
  date: string | null
  /**
   * When it starts: the shift's start, for one by shift.
   */
  start: string
  end: string | null
  source: string
  external_id: string | null
  revision: number
  updated_at: string
  /**
   * Who changed it last: a user, or an API token's account.
   */
  updated_by: string | null
}
export interface AssignmentList {
  /**
   * Those of the view's targets in the range, by start.
   */
  assignments: Assignment[]
  /**
   * You may write them here (`assignments:edit` on the view).
   */
  can_edit: boolean
}
/**
 * One change of an assignment: what it was after it (before it, when it ended).
 */
export interface AssignmentRevision {
  revision: number
  change: Change
  at: string
  by: string | null
  person: string
  target: AssignmentTarget
  shift: string | null
  date: string | null
  start: string
  end: string | null
  source: string
  external_id: string | null
}
export interface AssignablePeople {
  people: AssignablePerson[]
  /**
   * How many match, these and the others.
   */
  total: number
}
/**
 * Someone planners may assign: active in the registry.
 */
export interface AssignablePerson {
  id: string
  display_name: string
  department: string | null
  external_id: string | null
}
export interface ViewShifts {
  date: string
  /**
   * By start; none without a calendar.
   */
  shifts: ShiftOnDay[]
}
/**
 * A shift as it runs on a day, in one of the calendars of a view's places.
 */
export interface ShiftOnDay {
  id: string
  calendar: string
  start: string
  end: string
  /**
   * The stops planned in it, by start: no work is measured in them (ADR-0026).
   */
  stops: StopOnDay[]
}
/**
 * A stop planned in a shift (a break), as it runs that day.
 */
export interface StopOnDay {
  id: string
  start: string
  end: string
}
export interface SystemInfo {
  version: string
  env: string
  started_at: string | null
  uptime_seconds: number | null
  python: string
  checks: ReadyCheck[]
  /**
   * Enabled connector instances, by state.
   */
  connectors: {
    [k: string]: number | undefined
  }
  entities: number
  live_sessions: number
  /**
   * The last warnings and errors of the log, newest first.
   */
  recent: LogEntry[]
  /**
   * What the server can carry on this machine, measured at start (ADR-0033); none when
   * the measure is off or failed.
   */
  capacity: CapacityReport | null
  load: LoadReport
}
/**
 * A warning or an error of the server's log.
 */
export interface LogEntry {
  at: string
  level: 'warning' | 'error' | 'critical'
  event: string
  logger: string | null
  request_id: string | null
  /**
   * The line's other fields, as `key=value`.
   */
  details: string
}
/**
 * What the server can carry on this machine, as measured when it started.
 */
export interface CapacityReport {
  measured_at: string
  /**
   * How long the measure took.
   */
  seconds: number
  /**
   * The share of a core the server got while measuring (the best of three moments):
   * less than 1 when other work on the machine takes the CPU from it.
   */
  cpu_available: number
  /**
   * CPU time of one message ingested, in microseconds: mapping, the entity, its zones,
   * the bus, and what follows it (`INGEST_FACTOR`).
   */
  ingest_us: number
  /**
   * CPU time of one entity's look worked out (its widget resolved): once an update for
   * the live views that draw it the same way, more for those with overrides.
   */
  look_us: number
  /**
   * CPU time of one entity's update put into one live view's message (a feed, shared by
   * the sessions that see the same): its JSON.
   */
  update_us: number
  /**
   * CPU time of one entity's update received by one live session: its frame compressed
   * (unless `ws_compression` is off) and written.
   */
  send_us: number
  /**
   * The share of a core the estimates let the server use.
   */
  target: number
  /**
   * Messages it can ingest a second, with no live session.
   */
  messages_per_second: number
  /**
   * Entity updates its live views can work out a second, each different view counting
   * once, with nothing else to do.
   */
  view_updates_per_second: number
  /**
   * Entity updates it can send to live sessions a second, with nothing else to do (100
   * sessions each seeing 20 updates a second are 2,000).
   */
  session_updates_per_second: number
}
/**
 * How much of it it carries now.
 */
export interface LoadReport {
  /**
   * Messages the inbound connectors handled a second, over the last 30 s.
   */
  messages_per_second: number
  /**
   * Entity updates the live views worked out a second, over the last 30 s.
   */
  view_updates_per_second: number
  /**
   * Entity updates handed to live sessions a second, over the last 30 s.
   */
  session_updates_per_second: number
  sessions: number
  /**
   * The share of a core the server used, over the last 30 s.
   */
  cpu: number
  /**
   * How late the event loop ran what was due, at the 95th percentile, over the last
   * minute: the first sign of more work than time.
   */
  loop_lag_p95_ms: number
  loop_lag_max_ms: number
  /**
   * Whether MQTT messages coalesced over the last 10 s: ingestion does not keep up.
   */
  coalescing: boolean
  /**
   * What the rates above cost at the costs measured at start, over what the server may
   * use: 1 is its capacity. None when the capacity was not measured.
   */
  load: number | null
  /**
   * Messages a second it could take on besides, with the live views and sessions they
   * would feed as now, before its capacity.
   */
  more_messages_per_second: number | null
  /**
   * Live sessions it could take on besides, seeing what the open ones see on average,
   * before its capacity. None without a session open.
   */
  more_sessions: number | null
  /**
   * `over` while ingestion does not keep up (messages coalesce) or the loop is 250 ms
   * late, `near` past 80% of the capacity or with the loop 100 ms late, `ok` otherwise.
   */
  state: 'ok' | 'near' | 'over'
}
/**
 * What the login form needs to know. Public.
 */
export interface AuthConfig {
  /**
   * Whether users sign in with their username or their e-mail address.
   */
  login_field: 'username' | 'email'
  /**
   * Enabled password sign-in methods, e.g. `["local"]`, and issuers' (`intranet`).
   */
  providers: string[]
  /**
   * Issuers whose accounts sign in on the password form too (ADR 0034): what the form
   * calls them.
   */
  password_delegates: IdentityProvider[]
  identity_providers: IdentityProvider[]
  /**
   * Who may use the password form: `administrators` when everyone else signs in
   * through an identity provider.
   */
  local_sign_in: 'everyone' | 'administrators'
  /**
   * Origins whose pages may embed FloorMesh (ADR-0035): an embedded client talks with
   * its host page only when the host's origin is one of these.
   */
  trusted_origins: string[]
}
/**
 * An identity provider people may sign in with (OpenID Connect, ADR 0030).
 */
export interface IdentityProvider {
  /**
   * In its URLs: the sign-in starts at `/api/auth/oidc/{name}/start?next=...`.
   */
  name: string
  /**
   * What its button says: *Sign in with {label}*.
   */
  label: string
}
/**
 * The signed-in user, as returned by `GET /api/auth/me`.
 *
 * The UI uses it to show or hide actions; the server checks every request anyway.
 */
export interface CurrentUser {
  id: string
  username: string
  email: string | null
  display_name: string
  is_admin: boolean
  /**
   * May create maps (`maps:create`).
   */
  can_create_maps: boolean
  /**
   * May create views (`views:create`).
   */
  can_create_views: boolean
  /**
   * May write the alarm rules (`alarms:manage`, ADR-0027).
   */
  can_manage_alarms: boolean
  /**
   * May write the connector instances (`connectors:manage`, ADR-0032).
   */
  can_manage_connectors: boolean
  /**
   * May write and try the HTTP integrations (`integrations:manage`, ADR-0036).
   */
  can_manage_integrations: boolean
  /**
   * May read and write the registry of people (`people:manage`, ADR-0041).
   */
  can_manage_people: boolean
  /**
   * Must choose a new password before anything else: the server refuses the rest.
   */
  password_change_required: boolean
  /**
   * False for users who sign in through an identity provider only.
   */
  has_password: boolean
  /**
   * The language the user chose for the interface (ADR-0074); `None`: the browser's,
   * which the interface then speaks without keeping it for them.
   */
  locale: string | null
  /**
   * Whether this instance runs the agent (ADR-0071): whoever may edit a map may ask it,
   * starting with a map that has no floor yet.
   */
  agent: boolean
  teams: TeamRef[]
}
export interface TeamRef {
  id: string
  name: string
}
/**
 * Who the session is, if anyone: for a client to know whether to sign in, without an
 * error when no one is (`GET /api/auth/session`).
 */
export interface SessionInfo {
  user: CurrentUser | null
}
/**
 * A session made from an external issuer's token (`POST /api/auth/token-exchange`,
 * ADR 0034), or renewed by a newer one.
 */
export interface TokenSessionInfo {
  user: CurrentUser
  /**
   * When it ends unless a newer token renews it: exchange one before then.
   */
  expires_at: string
  /**
   * The browser's session was kept, ending later (the same cookie, lasting longer).
   */
  renewed: boolean
}
/**
 * Where people sign in from besides FloorMesh's passwords, and the teams its groups
 * make: from the configuration, so read-only (ADR 0030, ADR 0034). Administrators only.
 */
export interface IdentitySourceInfo {
  /**
   * As in the users' identities (`UserInfo.identity_providers`).
   */
  name: string
  /**
   * An OpenID Connect provider, or an issuer of access tokens.
   */
  kind: 'oidc' | 'jwt'
  /**
   * Its sign-in button's (`oidc`) or its accounts' on the form (`jwt` with a login).
   */
  label: string | null
  groups_claim: string
  /**
   * Groups → teams: at every sign-in (or first use of a token), members join the teams
   * of their groups and leave the others named here.
   */
  group_teams: {
    [k: string]: string[] | undefined
  }
  admin_groups: string[]
  /**
   * Teams `group_teams` names that do not exist: create them, or fix the name.
   */
  missing_teams: string[]
}
/**
 * A user as seen by instance administrators.
 */
export interface UserInfo {
  id: string
  username: string
  email: string | null
  display_name: string
  is_admin: boolean
  is_active: boolean
  has_password: boolean
  password_change_required: boolean
  /**
   * The identity providers the user signs in through (ADR 0030).
   */
  identity_providers: string[]
  /**
   * A service account: what an API token acts as (ADR 0031).
   */
  is_service: boolean
  created_at: string
  last_login_at: string | null
  teams: TeamRef[]
}
export interface TeamInfo {
  id: string
  name: string
  description: string | null
  access: Floormesh_Auth_Models__AccessLevel
  includes_all: boolean
  permissions: string[]
  members: UserRef[]
  resources: ResourceRef[]
}
export interface UserRef {
  id: string
  username: string
  display_name: string
}
export interface ResourceRef {
  type: 'map' | 'view'
  id: string
}
/**
 * An API token as administrators see it (ADR 0031); never its secret.
 */
export interface ApiTokenInfo {
  id: string
  name: string
  /**
   * The secret's first characters, to tell tokens apart.
   */
  prefix: string
  access: ApiTokenAccess
  includes_all: boolean
  resources: ResourceRef[]
  permissions: Permission[]
  account: UserRef1
  created_by: UserRef | null
  created_at: string
  expires_at: string | null
  last_used_at: string | null
  revoked_at: string | null
}
/**
 * The service account the token acts as (in the audit log, for instance).
 */
export interface UserRef1 {
  id: string
  username: string
  display_name: string
}
export interface ApiTokenCreate {
  name: string
  access: ApiTokenAccess
  /**
   * Every map and view; else only `resources`.
   */
  includes_all: boolean
  resources: ResourceRef[]
  permissions: Permission[]
  /**
   * None: until it is revoked.
   */
  expires_at: string | null
}
export interface ApiTokenCreated {
  token: ApiTokenInfo
  /**
   * `Authorization: Bearer <secret>`. Shown this once: only its hash is kept.
   */
  secret: string
}
export interface MapInfo {
  id: string
  slug: string
  title: string
  visibility: Visibility
  /**
   * What the caller may do: `read` sees it, `write` edits and publishes, `admin` manages it.
   */
  access: 'none' | 'read' | 'write' | 'admin'
  published: MapVersionInfo | null
  /**
   * Only shown to callers with `write` access.
   */
  draft: MapVersionInfo | null
  created_at: string
  updated_at: string
}
export interface MapVersionInfo {
  number: number
  status: 'draft' | 'published' | 'archived'
  /**
   * Floors declared by the version's manifest.
   */
  floors: string[]
  /**
   * Hash of the last build; `null` if the version was never built.
   */
  source_hash: string | null
  build_warnings: string[]
  /**
   * Edits made while the version was the draft.
   */
  revision: number
  created_at: string
  published_at: string | null
}
export interface DraftInfo {
  version: MapVersionInfo
  /**
   * The draft's site manifest, or `null` until one is saved.
   */
  manifest: {
    [k: string]: JsonValue | undefined
  } | null
  files: MapFileInfo[]
  /**
   * Send it back as `If-Match` when changing the draft, to avoid overwriting someone
   * else's change (also in the `ETag` header).
   */
  etag: string
}
export interface MapFileInfo {
  path: string
  size: number
  sha256: string
  content_type: string
}
export interface FloorEdited {
  draft: DraftInfo
  /**
   * Ids of the features the sketch did not have.
   */
  added: string[]
  changed: string[]
  removed: string[]
  /**
   * Elements of the drawings hidden now, that were not.
   */
  hidden: string[]
  shown: string[]
}
export interface FloorsChanged {
  draft: DraftInfo
  added: string[]
  changed: string[]
  removed: string[]
  /**
   * What the floors taken away had: their drawings' sources and their sketches.
   */
  lost: string[]
}
/**
 * `GET /api/maps/{slug}/views`: the views showing the map.
 */
export interface MapViews {
  /**
   * Those the caller may read.
   */
  views: MapViewInfo[]
  /**
   * Those the caller may not read: counted, never named.
   */
  others: number
}
export interface MapViewInfo {
  view: string
  title: string
  /**
   * The floors it lists; none: all the map's.
   */
  floors: string[]
}
/**
 * Ids other published maps use, which a map's new zones must not take: zone ids are
 * unique across published maps (iteration 17).
 */
export interface TakenIds {
  zones: string[]
}
export interface BuildReport {
  source_hash: string
  floors: FloorBuildInfo[]
}
export interface FloorBuildInfo {
  floor: string
  /**
   * Primitive count by semantic kind.
   */
  primitives: {
    [k: string]: number | undefined
  }
  zones: string[]
  warnings: string[]
  /**
   * Each of `warnings` as a phrase, when its generator gave one, for clients to write it
   * in the person's language (ADR-0074); shorter than `warnings` for a build stored before.
   */
  warning_phrases: (Phrase | null)[]
  /**
   * Shapes imported per layer, before the layer rules.
   */
  layers: {
    [k: string]: number | undefined
  }
  /**
   * What the sources asked to leave out, by reason: `layer_off`, `layer_frozen`,
   * `invisible`, `layer_excluded`, `block_dropped`, `outside_crop`, `under_min_size`
   * (ADR-0057). A block reference left out whole counts once.
   */
  skipped: {
    [k: string]: number | undefined
  }
}
/**
 * A sentence as a key and its values, for a client to write in the person's language
 * (ADR-0074): the English beside it stays for agents and the API. Values are what the
 * sentence names, as they are: titles, ids, names, notes, numbers; times as ISO 8601 in UTC
 * (`…_at`), durations in minutes; a sentence inside it, or a list of them (joined by `; `
 * in English).
 */
export interface Phrase {
  key: string
  params: {
    [k: string]: PhraseValue | undefined
  }
}
/**
 * One floor of the draft, built for a quick preview; nothing is stored.
 */
export interface FloorPreview {
  report: FloorBuildInfo
  scene: FloorScene
  /**
   * The floor's drawings, in the manifest's order.
   */
  sources: DrawingPrimitives[]
}
/**
 * What one drawing of a floor made, for the editor to show or hide it (iteration 15).
 */
export interface DrawingPrimitives {
  file: string
  primitives: number
  /**
   * Their ids; `None` when it is the floor's only drawing: every primitive of the scene
   * that is not the sketch's is then its own.
   */
  ids: string[] | null
}
/**
 * What a DXF or DWG file of a draft holds, before any rule (ADR-0057).
 */
export interface DrawingAnalysis {
  file: string
  /**
   * The DXF version, as `AC1032` (AutoCAD 2018); that of the converted DXF for a DWG.
   */
  version: string
  /**
   * From `$INSUNITS`; `null` when the drawing does not say.
   */
  units: LengthUnit | null
  extents: DrawingBox | null
  layers: LayerFacts[]
  /**
   * The blocks placed in the model space, the most placed first.
   */
  blocks: BlockFacts[]
  warnings: string[]
}
/**
 * An axis-aligned box in the drawing's own coordinates and units.
 */
export interface DrawingBox {
  min: Vec2
  max: Vec2
}
export interface LayerFacts {
  name: string
  /**
   * AutoCAD colour index, 1 to 255 (7 is white on a dark background, black on a light
   * one).
   */
  color: number
  state: LayerState
  /**
   * What is drawn on it, by DXF type; what blocks draw counts where they are placed.
   */
  entities: {
    [k: string]: number | undefined
  }
  /**
   * Block references placed on it, inside blocks too.
   */
  references: number
  extents: DrawingBox | null
}
export interface BlockFacts {
  /**
   * The name block rules match: a dynamic block's own, its variants together.
   */
  name: string
  /**
   * How many times it is placed, inside other blocks too.
   */
  references: number
  /**
   * What one of its references draws, nested blocks included (its largest variant).
   */
  entities: number
  /**
   * Width and height of what it draws, in the drawing's units (its largest variant).
   */
  size: Vec2 | null
}
/**
 * What a source's rules make of its drawing, as a build makes it (ADR-0057).
 */
export interface DrawingEstimate {
  /**
   * Shapes imported, before layer rules.
   */
  shapes: number
  /**
   * What the rules left out, by reason, as in a build report.
   */
  skipped: {
    [k: string]: number | undefined
  }
  /**
   * The primitives of the drawing on its own, drawn as it is (`passthrough`).
   */
  primitives: number
  vertices: number
  /**
   * The size of their `scene.json`.
   */
  scene_bytes: number
  warnings: string[]
}
/**
 * A click inside an area of a floor of the draft.
 */
export interface FillRequest {
  point: Vec22
  /**
   * The widest gap closed, in metres: a line stopping that short of another one, or of
   * a corner, meets it (and two lines in a row, twice that far apart).
   */
  tolerance: number
}
/**
 * The area a click lands in, or why there is none.
 */
export interface FillResult {
  closed: boolean
  /**
   * Its outline, counter-clockwise, its last point not repeating the first.
   */
  polygon: Vec2[] | null
  /**
   * Square metres.
   */
  area: number | null
  /**
   * Why there is no area: the click is on a line, or the space around it is open.
   */
  message: string | null
}
/**
 * A building of a floor and what bounds its rooms, as the editor has them now: the
 * floor's walls (those of other buildings too, which may part this one's rooms), its room
 * separations, its rooms and the building itself.
 */
export interface RoomsRequest {
  building: string
  /**
   * @maxItems 20000
   */
  features: SketchFeature[]
}
export interface RoomsResult {
  /**
   * Whether the building's walls close a ring: else it has neither rooms nor a floor.
   */
  closed: boolean
  /**
   * Its rooms as they are now: those kept with their ids, and new ones.
   */
  rooms: SketchFeature[]
  /**
   * Its rooms that are gone.
   */
  removed: string[]
  /**
   * The building, its floor along the walls' outer faces.
   */
  building: SketchFeature | null
}
/**
 * Areas to unite, as the editor has them now: closed outlines (rooms, floors,
 * buildings, zones).
 */
export interface UnionRequest {
  /**
   * @minItems 1
   * @maxItems 5000
   */
  features: [SketchFeature, ...SketchFeature[]]
  /**
   * What the zones are for: `agv`, `walkway` (people), `robot`, any type of zone;
   * lower-cased.
   */
  use: string
  name: string | null
  /**
   * Metres: the thickest wall bridged between the areas.
   */
  gap: number
}
export interface UnionResult {
  /**
   * The zones, the largest first, without ids: the editor and agents give them theirs.
   */
  zones: SketchFeature[]
}
export interface DraftCheck {
  issues: Issue[]
  /**
   * No error: the draft can be published (warnings are for the editor to judge).
   */
  ok: boolean
}
export interface Issue {
  code: IssueCode
  severity: 'error' | 'warning'
  floor: string | null
  /**
   * Primitives (and sketch features, which share their ids) involved.
   */
  ids: string[]
  layer: string | null
  message: string
  /**
   * `message` as a key and its values, for a client to write it in the person's language
   * (ADR-0074); none for a build's own words (a third party's generator).
   */
  phrase: Phrase | null
}
export interface EntityMove {
  x: number
  y: number
  /**
   * Another floor of the view; the entity's own by default.
   */
  floor: string | null
  /**
   * Heading in radians (widgets that are `rotatable`); the current one otherwise.
   */
  theta: number | null
}
/**
 * Put a device in a unit of a container with slots: a switch in a cabinet (ADR-0022).
 */
export interface EntityRack {
  /**
   * Its cabinet: the same one (another unit) or another one the view shows.
   */
  container: string
  /**
   * Its lowest unit; it takes `units` from there (its attribute, 1 by default).
   */
  slot: number
}
/**
 * An entity's messages, the newest first.
 */
export interface MessageJournal {
  messages: EntityMessage[]
  /**
   * Older ones are left: ask again `before` the oldest of these.
   */
  more: boolean
}
/**
 * Something said about an entity (iteration 11, DN4): its device's error, a note
 * posted through the API, an integration's answer. Kept in the history, the entity's
 * journal of messages; alarm rules may watch them (`on: entity.message`).
 */
export interface EntityMessage {
  type: 'entity.message'
  /**
   * When the event happened.
   */
  ts: string
  entity_id: string
  severity: MessageSeverity
  /**
   * The device's own code for it (`E12`), when it has one.
   */
  code: string | null
  text: string
  /**
   * Who said it: a connector's id, `api:<username>`, `action:<id>` or `probe:<id>`.
   */
  source: string
  /**
   * Details, as the source gave them (4 KB of JSON at most).
   */
  data: {
    [k: string]: JsonValue | undefined
  }
}
/**
 * An entity's stops, the latest first, and the reasons its widget lists.
 */
export interface StopJournal {
  stops: StopInfo[]
  reasons: ReasonSpec[]
  /**
   * The reader may give a stop its reason (`entities:operate`).
   */
  can_give: boolean
}
/**
 * A stop, as its entity's window shows it.
 */
export interface StopInfo {
  id: string
  started_at: string
  /**
   * `null` while it lasts.
   */
  ended_at: string | null
  /**
   * How long it lasted, or has lasted until now.
   */
  seconds: number
  reason: string | null
  label: string | null
  category: LossCategory | null
  /**
   * `source` (its device said it), or the username of who gave it afterwards.
   */
  given_by: string | null
  /**
   * Shorter than the widget's `micro_stop`: run time, lost to performance.
   */
  short: boolean
}
/**
 * A reason a widget's entities stop for (ADR-0055).
 */
export interface ReasonSpec {
  /**
   * As the entity says it: `attributes.reason == 'material'`.
   */
  id: string
  label: string
  category: LossCategory
}
export interface OeeReport {
  timezone: string
  by: Grouping
  periods: Period[]
  entities: OeeSeries[]
  places: OeeSeries[]
  /**
   * What `overall`, the cascade and the Pareto are of: an entity, a place, or the whole
   * view.
   */
  subject: string | null
  overall: OeePeriods
  losses: Loss[]
  pareto: ReasonTotal[]
}
/**
 * An entity's or a place's OEE, period by period.
 */
export interface OeeSeries {
  /**
   * Hours planned each period; `null` with none.
   */
  planned: (number | null)[]
  availability: (number | null)[]
  performance: (number | null)[]
  quality: (number | null)[]
  oee: (number | null)[]
  whole: OeeWhole
  id: string
  /**
   * The entity's kind; `null` for a place.
   */
  kind: string | null
}
/**
 * An OEE over the whole span.
 */
export interface OeeWhole {
  /**
   * Hours planned.
   */
  planned: number
  availability: number | null
  performance: number | null
  quality: number | null
  oee: number | null
}
/**
 * An OEE period by period, and over the whole span.
 */
export interface OeePeriods {
  /**
   * Hours planned each period; `null` with none.
   */
  planned: (number | null)[]
  availability: (number | null)[]
  performance: (number | null)[]
  quality: (number | null)[]
  oee: (number | null)[]
  whole: OeeWhole
}
/**
 * A step of the cascade, in hours.
 */
export interface Loss {
  /**
   * `planned`, then what is lost to stops (by category), setups and no state, down to
   * `run`; to short stops and speed, down to `ideal`; to scrap, down to `good`.
   */
  kind:
    | 'planned'
    | 'stop'
    | 'setup'
    | 'unaccounted'
    | 'run'
    | 'short_stops'
    | 'speed'
    | 'ideal'
    | 'scrap'
    | 'good'
  /**
   * For a stop: what it was lost to (`unspecified`: no reason said).
   */
  category: Category | null
  hours: number
}
export interface ReasonTotal {
  /**
   * `null`: no reason said.
   */
  reason: string | null
  label: string
  category: Category
  hours: number
  /**
   * How many stops began in the span with this reason.
   */
  stops: number
}
export interface ReasonGiven {
  reason: string
}
export interface ActionRun {
  /**
   * The action's fields, by id.
   */
  fields: {
    [k: string]: JsonValue | undefined
  }
}
export interface ActionOutcome {
  action: string
  effect: ActionEffect
  /**
   * `done`: set, carried out by the device, or answered by the integration;
   * `accepted`: the device has it, not yet done; `refused` and `timed_out`: not carried
   * out.
   */
  outcome: 'done' | 'accepted' | 'refused' | 'timed_out'
  /**
   * What was set.
   */
  attributes: {
    [k: string]: JsonValue | undefined
  } | null
  /**
   * What the integration gave (`call`): its results.
   */
  values: {
    [k: string]: JsonValue | undefined
  } | null
  message: string | null
}
export interface EntityCreate {
  /**
   * A widget whose `interaction` allows `create`; it gives the entity's kind.
   */
  widget: string
  x: number
  y: number
  floor: string
  theta: number | null
  /**
   * Chosen by the server (`<kind>-<n>`) when missing.
   */
  id: string | null
  status: string | null
  attributes: {
    [k: string]: JsonValue | undefined
  }
}
/**
 * Only the fields sent change (`status: null` clears the status).
 */
export interface EntityChange {
  status: string | null
  /**
   * Merged; `null` removes a key. Only attributes the widget declares.
   */
  attributes: {
    [k: string]: JsonValue | undefined
  } | null
  /**
   * Adds or removes the `locked` tag: nobody moves a locked entity.
   */
  locked: boolean | null
}
export interface PlacedEntity {
  entity: LiveEntity1
  /**
   * Send it back as `If-Match` (also in the `ETag` header).
   */
  revision: number
}
/**
 * An entity as a subscriber sees it: filtered, privacy applied, look resolved.
 */
export interface LiveEntity1 {
  /**
   * The entity's id, or its pseudonym in this view for anonymized people.
   */
  id: string
  kind: string
  position: Position
  status: string | null
  attributes: {
    [k: string]: JsonValue | undefined
  }
  tags: string[]
  widget: ResolvedWidget
  /**
   * Placed by people (ADR-0017): those with `entities:move` may also lock, edit and
   * delete it.
   */
  manual: boolean
  /**
   * The entity it is inside (a switch in its cabinet, ADR-0021). Without a position of
   * its own, it has its container's: clients list it with its container.
   */
  parent: string | null
  /**
   * Derived by the server over time, as the widget says (ADR-0026).
   */
  metrics: {
    [k: string]: number | null | undefined
  }
  /**
   * Its open alarms (ADR-0027), as its widget reads them.
   */
  alarm: EntityAlarm | null
  /**
   * Whether it is heard from as its widget expects (ADR-0037): offline since when, and
   * whether it should be heard from now.
   */
  presence: EntityPresence | null
  /**
   * A card's values, worked out by the server from its sources (ADR-0038).
   */
  values: {
    [k: string]: JsonValue | undefined
  }
}
export interface GeneratorInfo {
  name: string
  description: string | null
  /**
   * JSON Schema of the generator's parameters (a layer rule's `params`).
   */
  params_schema: {
    [k: string]: JsonValue | undefined
  }
}
export interface RuleTest {
  /**
   * Layer rules as written (`match`, `generator`, `params`), maybe invalid.
   */
  rules: {
    [k: string]: JsonValue | undefined
  }[]
  layers: string[]
}
export interface RuleTestResult {
  problems: RuleProblem[]
  layers: LayerMatch[]
}
export interface RuleProblem {
  /**
   * 1-based, as the editor numbers rules.
   */
  rule: number
  problem: string
}
export interface LayerMatch {
  layer: string
  /**
   * 1-based index of the first matching rule, or `null`: the layer is skipped.
   */
  rule: number | null
  generator: string | null
  params: {
    [k: string]: JsonValue | undefined
  }
  /**
   * Why its shapes would not build (invalid parameters for the generator).
   */
  problem: string | null
}
export interface ViewInfo {
  id: string
  slug: string
  title: string
  visibility: Visibility
  access: Floormesh_Views_Models__AccessLevel
  /**
   * Send it back as `If-Match` when saving, to avoid overwriting someone else's change.
   */
  revision: number
  spec: ViewSpec
  created_at: string
  updated_at: string
}
/**
 * A saved view, as written in YAML (spec §10.2).
 */
export interface ViewSpec {
  id: string
  title: string
  /**
   * @minItems 1
   */
  maps: [string, ...string[]]
  /**
   * Empty: every floor of the maps.
   */
  floors: string[]
  mode: '2d' | '3d'
  camera: Camera | null
  walls: ViewWalls
  layers: LayerSelection
  filters: ViewFilters
  /**
   * Per-view tweaks by widget id, e.g. `agv-generic: {base: {view2d: {trail: 60s}}}`.
   */
  widget_overrides: {
    [k: string]: WidgetOverride | undefined
  }
  links: ViewLinks
  privacy: Privacy
  /**
   * Show the storage locations of the view's floors and their state (ADR-0040).
   */
  locations: boolean
  search: ViewSearch
  /**
   * Visitors of its share links may replay its past too (ADR-0023); signed-in users who
   * can read the view always can.
   */
  replay: boolean
  /**
   * Signed-in people may ask the agent about what it shows (ADR-0072), where the
   * instance has the agent; `false` keeps the view's data from it.
   */
  agent: boolean
  /**
   * The agent may propose actions here, carried out once the person says yes
   * (ADR-0073); `false`: it only reads.
   */
  agent_actions: boolean
  /**
   * The windows it opens with (ADR-0024), unless a viewer laid it out otherwise.
   */
  layout: ViewLayout | null
  visibility: Visibility
}
/**
 * Where a view opens. In 2D, `center` and `zoom` (relative to fitting the floor);
 * in 3D, also `position`, `target` and `fov` (ADR-0019).
 */
export interface Camera {
  center: Vec2
  zoom: number
  /**
   * 3D: the camera, in site metres (z up).
   */
  position: Vec32 | null
  /**
   * 3D: the point it looks at.
   */
  target: Vec32 | null
  /**
   * 3D: vertical field of view, degrees.
   */
  fov: number | null
}
/**
 * How walls are drawn in 3D: cut down where the camera looks in, unless it says.
 */
export interface ViewWalls {
  mode: 'high' | 'cut' | 'low'
  /**
   * Viewers keep the view's mode, and a page embedding it cannot change it: an
   * operators' monitor always cut down.
   */
  locked: boolean
  /**
   * Metres above the floor that walls cut down keep.
   */
  plinth: number
}
/**
 * Which scene layers to draw. Patterns match layer names or semantic kinds, `*` as wildcard.
 */
export interface LayerSelection {
  /**
   * Empty: every layer.
   */
  show: string[]
  hide: string[]
}
/**
 * Which entities the view shows. Applied by the server, never by the client.
 */
export interface ViewFilters {
  /**
   * Empty: every kind.
   */
  kinds: string[]
  tags_any: string[]
  where: string | null
  /**
   * Only entities currently inside one of these zones.
   */
  zones: string[]
}
/**
 * This interface was referenced by `undefined`'s JSON-Schema definition
 * via the `patternProperty` "^[a-z0-9][a-z0-9._-]*$".
 */
export interface WidgetOverride {
  base: Variant
}
/**
 * Merged onto the widget's base, before its states and events.
 */
export interface Variant {
  view2d: View2D | null
  view3d: View3D | null
  /**
   * Link widgets only.
   */
  line: LineStyle | null
  /**
   * Template name → file, e.g. `popup: popup-error.html`.
   */
  templates: {
    [k: string]: string | undefined
  } | null
  parts: {
    [k: string]: PartStyle | undefined
  } | null
}
export interface View2D {
  icon: string | null
  /**
   * Icon footprint in metres: length along the heading, width across it.
   */
  size: Vec2 | null
  /**
   * Turn the icon with the entity's heading.
   */
  rotate: boolean | null
  /**
   * How long a trail of past positions to draw; `0s` for none.
   */
  trail: string | null
  opacity: number | null
  /**
   * A small SVG drawn next to the icon, e.g. an offline marker.
   */
  badge: string | null
  /**
   * The footprint from the entity, e.g. `attributes.size` (a vehicle's factsheet): its
   * first two numbers, length and width in metres. While it has none, `size`.
   */
  size_from: string | null
  /**
   * Where the entity is to go, from the entity, e.g. `attributes.route` (a vehicle's
   * order): points `[x, y]` in site metres, drawn dashed from it (ADR-0047).
   */
  route_from: string | null
}
export interface View3D {
  model: string | null
  /**
   * Degrees to turn the model so that its front faces the entity's heading.
   */
  rotation_offset: number | null
  fallback: Fallback | null
  /**
   * Node properties driven by the entity,
   * e.g. `nodes.fork.position.y: attributes.lift_height`.
   */
  bindings: {
    /**
     * Condition in the FloorMesh expression language (docs/expressions.md).
     */
    [k: string]: string | undefined
  } | null
}
/**
 * How a link is drawn (link widgets).
 */
export interface LineStyle {
  color: string | null
  width: number | null
  /**
   * What `width` and `dash` are measured in: screen pixels, or metres on the floor.
   */
  unit: ('px' | 'm') | null
  /**
   * Dash and gap lengths, repeated (`[4, 3]` dashed, `[1, 3]` dotted); `[]` solid.
   */
  dash:
    | []
    | [number]
    | [number, number]
    | [number, number, number]
    | [number, number, number, number]
    | [number, number, number, number, number]
    | [number, number, number, number, number, number]
    | [number, number, number, number, number, number, number]
    | [number, number, number, number, number, number, number, number]
    | null
  /**
   * An outline drawn under the line, to set it off from the map.
   */
  casing: string | null
  opacity: number | null
  /**
   * Arrowheads at an end (cables have no direction: `b` points at the second end).
   */
  arrows: ('none' | 'a' | 'b' | 'both') | null
  /**
   * Dashes moving along the line, in `unit` per second (negative: from `b` to `a`).
   */
  flow: number | null
  effect: Effect | null
}
/**
 * Which links a view draws (ADR-0021). The server applies it: others are never sent.
 */
export interface ViewLinks {
  /**
   * Cable kinds and relation ids drawn (`ethernet`, `ap`); empty: every one.
   */
  show: string[]
  /**
   * Cable kinds and relation ids never drawn (`ap_candidates`).
   */
  hide: string[]
}
/**
 * Defaults to `anonymized`, or to `hidden` for public views.
 */
export interface Privacy {
  /**
   * How people are shown: not at all, under pseudonyms, as counts per zone, or as they are
   * (the last one only to users holding `persons:full`).
   */
  persons: 'hidden' | 'anonymized' | 'aggregated' | 'full'
  /**
   * Fewer people than this are never told apart: a zone's head count below it is
   * left out (the floor's stays), and heatmaps show nothing of them in such a cell.
   */
  min_count: number
}
/**
 * What the view's viewers may look for (ADR-0040).
 */
export interface ViewSearch {
  /**
   * The ids and names of the entities it shows, as it shows them.
   */
  entities: boolean
  /**
   * The codes of its floors' storage locations.
   */
  locations: boolean
  /**
   * The articles its floors' locations hold.
   */
  articles: ArticleSearch | null
}
/**
 * Where a view looks for articles (ADR-0040): in the items of its locations' state, or,
 * with `integration`, by asking the warehouse system.
 */
export interface ArticleSearch {
  /**
   * An HTTP integration (ADR-0036) answering with the locations that hold an article.
   */
  integration: string | null
  /**
   * Its parameter that gets what was typed.
   */
  param: string
  /**
   * Its result: a list of location codes, or of objects with a `code` (and maybe `map`,
   * `article`, `description`, `qty`, `unit`, `lot`).
   */
  result: string
}
/**
 * The windows a view opens with, for viewers who have not laid it out their own way
 * (ADR-0024): wall screens, control rooms, share links and embeds. Never people.
 */
export interface ViewLayout {
  areas: {
    [k: string]: LayoutArea | undefined
  }
  /**
   * At most 12, each entity (and template) or tool once.
   */
  windows: LayoutWindow[]
}
export interface LayoutArea {
  /**
   * Windows one above the other (side by side at the bottom), or one at a time.
   */
  mode: 'column' | 'tabs'
  /**
   * Width of a side area, height of the bottom one, in pixels; `None`: the default.
   */
  size: number | null
}
/**
 * A window a view opens with: an entity's popup, or a tool panel.
 */
export interface LayoutWindow {
  entity: string | null
  /**
   * The entity's template shown.
   */
  template: string
  /**
   * A tool panel instead (`places`, `alarms`, `rollcall`); unknown ones are left out.
   */
  tool: string | null
  /**
   * The dock area holding it, in the order of the list; `None`: floating at `rect`.
   */
  dock: DockArea | null
  rect: LayoutRect | null
  collapsed: boolean
  /**
   * The tab shown, in an area of tabs.
   */
  active: boolean
}
/**
 * Where a floating window lies, in pixels from the map's top left corner.
 */
export interface LayoutRect {
  x: number
  y: number
  width: number
  height: number
}
/**
 * Whether a view definition would be accepted, and why not.
 */
export interface ViewCheck {
  valid: boolean
  problems: string[]
}
/**
 * The teams that see a view, for whoever may change it to know who that is.
 */
export interface ViewTeams {
  teams: TeamGrant[]
}
/**
 * A team that sees a view, and how: `every` when it has every view rather than this
 * one by name (iteration 27).
 */
export interface TeamGrant {
  name: string
  access: 'read' | 'write' | 'admin'
  every: boolean
  members: number
}
export interface ShareLinkInfo {
  id: string
  label: string | null
  embed: boolean
  has_password: boolean
  status: 'active' | 'expired' | 'revoked'
  expires_at: string | null
  created_at: string
  last_access_at: string | null
  access_count: number
}
export interface ShareCreated {
  link: ShareLinkInfo
  /**
   * Shown once: only its hash is stored.
   */
  token: string
  /**
   * Relative URL of the public page, `/s/<token>` (with `?embed=1` for embed links).
   */
  path: string
}
/**
 * What an anonymous visitor of a share link learns about the view.
 */
export interface SharedView {
  title: string
  maps: string[]
  floors: string[]
  mode: '2d' | '3d'
  camera: Camera | null
  walls: ViewWalls1
  layers: LayerSelection
  embed: boolean
  /**
   * Whether the visitor may replay the view's past.
   */
  replay: boolean
  /**
   * The windows the view opens with.
   */
  layout: ViewLayout | null
  /**
   * Whether the view shows its storage locations and their state.
   */
  locations: boolean
  search: ViewSearch
}
/**
 * How the view draws walls in 3D.
 */
export interface ViewWalls1 {
  mode: 'high' | 'cut' | 'low'
  /**
   * Viewers keep the view's mode, and a page embedding it cannot change it: an
   * operators' monitor always cut down.
   */
  locked: boolean
  /**
   * Metres above the floor that walls cut down keep.
   */
  plinth: number
}
/**
 * A widget as listed by `GET /api/widgets`, with its asset URLs.
 */
export interface WidgetInfo {
  id: string
  version: string
  name: string | null
  match: Match
  parts: string[]
  spec: WidgetSpec
  /**
   * Asset name (icon or model) → URL of its mesh (`.glb`, vertex colours + `_PART`).
   */
  meshes: {
    [k: string]: string | undefined
  }
  /**
   * Other files (templates, badges) → URL.
   */
  assets: {
    [k: string]: string | undefined
  }
}
/**
 * Which entities (or links) the widget draws. The most specific matching widget wins.
 */
export interface Match {
  /**
   * An entity's kind; for link widgets a cable's kind or a relation's id.
   */
  kind: string | null
  tags_any: string[]
  where: string | null
}
export interface WidgetSpec {
  id: string
  /**
   * `entity` draws entities (icon, model); `link` draws links between them (a line).
   */
  type: 'entity' | 'link'
  version: string
  name: string | null
  match: Match
  attributes_schema: {
    [k: string]: AttributeType | undefined
  }
  /**
   * @maxItems 16
   */
  parts:
    | []
    | [string]
    | [string, string]
    | [string, string, string]
    | [string, string, string, string]
    | [string, string, string, string, string]
    | [string, string, string, string, string, string]
    | [string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string, string, string, string]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
  base: Base
  states: State[]
  events: EventRule[]
  /**
   * Placing and moving entities in views; `None`: they only move with their data.
   */
  interaction: Interaction | null
  /**
   * Entity widgets: links derived from the entity's attributes.
   *
   * @maxItems 8
   */
  relations:
    | []
    | [Relation]
    | [Relation, Relation]
    | [Relation, Relation, Relation]
    | [Relation, Relation, Relation, Relation]
    | [Relation, Relation, Relation, Relation, Relation]
    | [Relation, Relation, Relation, Relation, Relation, Relation]
    | [Relation, Relation, Relation, Relation, Relation, Relation, Relation]
    | [Relation, Relation, Relation, Relation, Relation, Relation, Relation, Relation]
  /**
   * Link widgets: kinds of entity its cables may join; empty: any.
   */
  endpoints: string[]
  history: WidgetHistory | null
  /**
   * What people with `entities:operate` may do with its entities (ADR-0025).
   *
   * @maxItems 16
   */
  actions:
    | []
    | [WidgetAction]
    | [WidgetAction, WidgetAction]
    | [WidgetAction, WidgetAction, WidgetAction]
    | [WidgetAction, WidgetAction, WidgetAction, WidgetAction]
    | [WidgetAction, WidgetAction, WidgetAction, WidgetAction, WidgetAction]
    | [WidgetAction, WidgetAction, WidgetAction, WidgetAction, WidgetAction, WidgetAction]
    | [
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction
      ]
    | [
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction
      ]
    | [
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction
      ]
    | [
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction
      ]
    | [
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction
      ]
    | [
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction
      ]
    | [
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction
      ]
    | [
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction
      ]
    | [
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction
      ]
    | [
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction,
        WidgetAction
      ]
  /**
   * Numbers the server derives from its entities' data over time (ADR-0026).
   *
   * @maxItems 16
   */
  metrics:
    | []
    | [MetricSpec]
    | [MetricSpec, MetricSpec]
    | [MetricSpec, MetricSpec, MetricSpec]
    | [MetricSpec, MetricSpec, MetricSpec, MetricSpec]
    | [MetricSpec, MetricSpec, MetricSpec, MetricSpec, MetricSpec]
    | [MetricSpec, MetricSpec, MetricSpec, MetricSpec, MetricSpec, MetricSpec]
    | [MetricSpec, MetricSpec, MetricSpec, MetricSpec, MetricSpec, MetricSpec, MetricSpec]
    | [
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec
      ]
    | [
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec
      ]
    | [
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec
      ]
    | [
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec
      ]
    | [
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec
      ]
    | [
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec
      ]
    | [
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec
      ]
    | [
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec
      ]
    | [
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec,
        MetricSpec
      ]
  /**
   * Counters whose growth the server keeps by the hour, for years (ADR-0048).
   *
   * @maxItems 8
   */
  totals:
    | []
    | [TotalSpec]
    | [TotalSpec, TotalSpec]
    | [TotalSpec, TotalSpec, TotalSpec]
    | [TotalSpec, TotalSpec, TotalSpec, TotalSpec]
    | [TotalSpec, TotalSpec, TotalSpec, TotalSpec, TotalSpec]
    | [TotalSpec, TotalSpec, TotalSpec, TotalSpec, TotalSpec, TotalSpec]
    | [TotalSpec, TotalSpec, TotalSpec, TotalSpec, TotalSpec, TotalSpec, TotalSpec]
    | [TotalSpec, TotalSpec, TotalSpec, TotalSpec, TotalSpec, TotalSpec, TotalSpec, TotalSpec]
  /**
   * Its entities are meters of a carrier, read from one of its totals (ADR-0048).
   */
  meter: MeterSpec | null
  /**
   * Its fixtures on maps are live entities fed by their devices (ADR-0025).
   */
  station: StationSpec | null
  /**
   * Its entities as Asset Administration Shells, served by views (ADR-0049).
   */
  aas: AasSpec | null
  /**
   * When its entities count as offline, and when they should be heard from (ADR-0037).
   */
  presence: PresenceSpec | null
  /**
   * Integrations the server calls about its entities when something happens to them.
   *
   * @maxItems 8
   */
  probes:
    | []
    | [ProbeSpec]
    | [ProbeSpec, ProbeSpec]
    | [ProbeSpec, ProbeSpec, ProbeSpec]
    | [ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec]
    | [ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec]
    | [ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec]
    | [ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec]
    | [ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec, ProbeSpec]
  /**
   * How its entities produce: their time in each state kept, and their OEE (ADR-0055).
   */
  oee: OeeSpec | null
}
/**
 * The complete look: an entity widget's needs `view2d.icon` and `view2d.size`.
 */
export interface Base {
  view2d: View2D | null
  view3d: View3D | null
  /**
   * Link widgets only.
   */
  line: LineStyle | null
  /**
   * Template name → file, e.g. `popup: popup-error.html`.
   */
  templates: {
    [k: string]: string | undefined
  } | null
  parts: {
    [k: string]: PartStyle | undefined
  } | null
}
export interface State {
  view2d: View2D | null
  view3d: View3D | null
  /**
   * Link widgets only.
   */
  line: LineStyle | null
  /**
   * Template name → file, e.g. `popup: popup-error.html`.
   */
  templates: {
    [k: string]: string | undefined
  } | null
  parts: {
    [k: string]: PartStyle | undefined
  } | null
  id: string
  /**
   * Higher priorities win over lower ones when they override the same key.
   */
  priority: number
  /**
   * Condition in the FloorMesh expression language (docs/expressions.md).
   */
  when: string
  /**
   * How bad the state is, for summaries: a cabinet shows the worst of its switches'.
   */
  severity: Severity | null
}
export interface EventRule {
  view2d: View2D | null
  view3d: View3D | null
  /**
   * Link widgets only.
   */
  line: LineStyle | null
  /**
   * Template name → file, e.g. `popup: popup-error.html`.
   */
  templates: {
    [k: string]: string | undefined
  } | null
  parts: {
    [k: string]: PartStyle | undefined
  } | null
  /**
   * Defaults to the event name with its position, e.g. `zone.entered#0`.
   */
  id: string | null
  on: string
  /**
   * Checked when the event happens; can read `event.*` and the entity.
   */
  when: string | null
  duration: string | 'until_cleared'
  /**
   * For `until_cleared`: the event that ends it. Defaults: `connector.lost` ends on
   * `connector.restored` of the same source, `zone.entered` on `zone.exited` of the same zone.
   */
  until: string | null
  auto_open: ('popup' | 'tooltip') | null
}
/**
 * What authorized users may do with entities of this widget in a view (ADR-0017).
 *
 * Moving an entity also needs the team permission `entities:move` on the view,
 * and a source that accepts positions from people (`manual`, or a connector
 * with `manual_positions`). Entity tags override the widget: `draggable`
 * allows it, `locked` forbids it.
 */
export interface Interaction {
  draggable: boolean
  /**
   * The heading can be changed too (when draggable).
   */
  rotatable: boolean
  /**
   * Grid the server rounds positions to, metres; 0 for none.
   */
  snap: number
  /**
   * Zone types it may be put in (e.g. `picking`, `storage`); empty: anywhere on the floor.
   */
  within: string[]
  /**
   * Floors it may be put on; empty: any floor of the view.
   */
  floors: string[]
  /**
   * Users with `entities:move` may add new ones from the view's palette.
   */
  create: boolean
}
/**
 * Links an entity has with others, from its attributes (ADR-0021): not stored,
 * derived by the server and drawn by a link widget.
 */
export interface Relation {
  /**
   * The relation, and the kind of its links (`ap`, `ap_candidates`).
   */
  id: string
  /**
   * The other entities: an id, a list of ids, or objects with an `id` (their other
   * fields are the link's `relation.*`), e.g. `attributes.ap_candidates`.
   */
  to: string
  /**
   * At most this many links (the first ones).
   */
  max: number
  /**
   * The link widget that draws them; `null`: the one matching the relation's id.
   */
  widget: string | null
}
/**
 * What the history keeps of the entities drawn with a widget (ADR-0023): their
 * status, tags, parent and declared attributes, but these.
 */
export interface WidgetHistory {
  /**
   * Declared attributes left out: they change too often to be worth it, or say too much.
   */
  exclude: string[]
  /**
   * How often numbers (a battery, a signal) are kept at most: 10 s unless said. A survey
   * robot's signal, for heatmaps, every second.
   */
  numbers_every: string | null
}
/**
 * What people with `entities:operate` may do with an entity (ADR-0025): set some of its
 * attributes, send its device a command, or call an integration (ADR-0036).
 */
export interface WidgetAction {
  id: string
  label: string
  /**
   * Offered only while the entity matches.
   */
  when: string | null
  /**
   * @maxItems 8
   */
  fields:
    | []
    | [ActionField]
    | [ActionField, ActionField]
    | [ActionField, ActionField, ActionField]
    | [ActionField, ActionField, ActionField, ActionField]
    | [ActionField, ActionField, ActionField, ActionField, ActionField]
    | [ActionField, ActionField, ActionField, ActionField, ActionField, ActionField]
    | [ActionField, ActionField, ActionField, ActionField, ActionField, ActionField, ActionField]
    | [
        ActionField,
        ActionField,
        ActionField,
        ActionField,
        ActionField,
        ActionField,
        ActionField,
        ActionField
      ]
  /**
   * Attributes set, `"{field}"` standing for a field's value.
   */
  set: {
    [k: string]: JsonValue | undefined
  } | null
  command: ActionCommand | null
  call: ActionCall | null
  /**
   * Asked before it runs.
   */
  confirm: string | null
  style: 'default' | 'primary' | 'danger'
}
/**
 * A command for the entity's device, sent through its connector (ADR-0025).
 */
export interface ActionCommand {
  name: string
  /**
   * `"{field}"` is the value of that field (typed); in a longer text, its text.
   */
  args: {
    [k: string]: JsonValue | undefined
  }
  /**
   * For a station (`station`): the device it goes to, by its role; the first by default.
   */
  role: string | null
}
/**
 * A call to an HTTP integration (ADR-0036), about the entity (`{entity.…}` in its
 * templates).
 */
export interface ActionCall {
  integration: string
  /**
   * The integration's parameters: `"{field}"` is that field's value (typed); in a longer
   * text, its text.
   */
  args: {
    [k: string]: JsonValue | undefined
  }
  /**
   * Shown in the entity's window once it answered: a text over its results
   * (`Bench {state}`).
   */
  message: string | null
  /**
   * Attributes set from its results once it answered: `{bench_state: "{state}"}`.
   */
  attributes: {
    [k: string]: JsonValue | undefined
  } | null
  /**
   * A message for the entity's journal once it answered, over its results.
   */
  post: MessageTemplate | null
}
/**
 * A message about the entity (its journal), from an integration's results: `{name}`
 * stands for a result.
 */
export interface MessageTemplate {
  text: string
  /**
   * `info`, `warning`, `error` or `critical`, or a result that is one (`{level}`):
   * `info` when it is none of them.
   */
  severity: string
  code: string | null
}
/**
 * A number the server derives from an entity's data over time (ADR-0026).
 */
export interface MetricSpec {
  id: string
  /**
   * `rate`: how much a counter (`of`) grows `per` time; `sum`: how much it grew;
   * `mean`: the mean of a number (`of`) over time; `count`: how many times `when` became
   * true; `time_in`: the share of the time `when` held; `ratio`: one metric declared
   * before it over another (`ratio: [rate, shift_rate]`).
   */
  kind: 'rate' | 'mean' | 'sum' | 'count' | 'time_in' | 'ratio'
  of: string | null
  when: string | null
  ratio: [string, string] | null
  /**
   * How far back it looks; `shift`: since the current shift began (none out of shifts).
   */
  window: string | 'shift'
  /**
   * The unit of a `rate`: per hour by default.
   */
  per: string
  /**
   * Only the time in shifts and out of planned stops counts (the place's calendar).
   */
  productive: boolean
}
/**
 * A counter whose growth the server keeps by the hour, for years (ADR-0048):
 * energy from a meter, pieces from a workbench.
 */
export interface TotalSpec {
  id: string
  /**
   * The counter: a number that grows (a counter going back was reset).
   */
  of: string
  /**
   * What it counts in (`kWh`, `m3`, `pieces`), for people and reports.
   */
  unit: string | null
}
/**
 * Its entities are meters (ADR-0048): what they measure, which of the widget's totals
 * is their reading, and which metric their rate (a power, a flow).
 */
export interface MeterSpec {
  carrier: Carrier
  /**
   * The total that is the meter's reading: a counter that only grows, with a unit.
   */
  total: string
  /**
   * A `rate` metric of the reading (kW for kWh): what places add up live.
   */
  rate: string | null
}
/**
 * The widget's fixtures on a map are live entities, whose state comes from their
 * devices (`sources: "counter:CNT-1, badge:BDG-1"`) by role (ADR-0025).
 */
export interface StationSpec {
  kind: string
  /**
   * @minItems 1
   * @maxItems 8
   */
  devices:
    | [DeviceRole]
    | [DeviceRole, DeviceRole]
    | [DeviceRole, DeviceRole, DeviceRole]
    | [DeviceRole, DeviceRole, DeviceRole, DeviceRole]
    | [DeviceRole, DeviceRole, DeviceRole, DeviceRole, DeviceRole]
    | [DeviceRole, DeviceRole, DeviceRole, DeviceRole, DeviceRole, DeviceRole]
    | [DeviceRole, DeviceRole, DeviceRole, DeviceRole, DeviceRole, DeviceRole, DeviceRole]
    | [
        DeviceRole,
        DeviceRole,
        DeviceRole,
        DeviceRole,
        DeviceRole,
        DeviceRole,
        DeviceRole,
        DeviceRole
      ]
  /**
   * The status while none of its devices that give one reports.
   */
  offline: string
}
/**
 * A device a station takes its state from (ADR-0025): a counter, a terminal, a badge.
 */
export interface DeviceRole {
  role: string
  /**
   * The station's attributes, read from the device: `pieces: attributes.count`.
   */
  attributes: {
    /**
     * Condition in the FloorMesh expression language (docs/expressions.md).
     */
    [k: string]: string | undefined
  }
  /**
   * The station's status, read from the device (the first role that says).
   */
  status: string | null
}
/**
 * Its entities as Asset Administration Shells (ADR-0049).
 */
export interface AasSpec {
  /**
   * Served by each view that shows them, at `/api/views/{view}/aas/v3` (never people).
   */
  export: boolean
}
/**
 * Presence (ADR-0037): an entity its source has not spoken of for `offline_after` gets
 * the status `offline`, and the one it had back with the next message.
 */
export interface PresenceSpec {
  /**
   * Silence after which it is offline (`120s`): longer than the source's reporting
   * period, at least 5 seconds.
   */
  offline_after: string
  /**
   * When it should be heard from: `presence.expected` for its states, views and alarm
   * rules (an offline device expected now is a problem; one off between shifts is not).
   */
  expected: ('always' | 'in_shift') | null
}
/**
 * An automatic probe (iteration 11, DN5): when its condition becomes true on an entity,
 * the server calls an integration about it, and keeps what it answered as a message of
 * the entity's journal and attributes. Never while the entity is offline.
 */
export interface ProbeSpec {
  id: string
  /**
   * What starts it, as it becomes true: `status == 'error'`.
   */
  when: string
  integration: string
  /**
   * The integration's parameters, templates over the entity: `"{attributes.lot}"`.
   */
  args: {
    [k: string]: JsonValue | undefined
  }
  /**
   * At least this long between two of its calls for one entity (10 s at least).
   */
  cooldown: string
  /**
   * A message for the entity's journal once it answered, over its results.
   */
  post: MessageTemplate | null
  /**
   * Attributes set from its results once it answered: `{diagnosis: "{cause}"}`.
   */
  attributes: {
    [k: string]: JsonValue | undefined
  } | null
  /**
   * Also a warning in the journal when the call fails (always in the integration's log).
   */
  failures: boolean
}
/**
 * How a widget's entities produce, for their OEE (ADR-0055): when they run, are set up
 * or are stopped, the totals counting their pieces, and their ideal cycle.
 */
export interface OeeSpec {
  /**
   * When it produces: `attributes.phase == 'running'`.
   */
  running: string
  setup: string | null
  /**
   * When a problem stops it (planned stops are the calendar's).
   */
  stopped: string | null
  /**
   * Why it stopped, as text: `attributes.reason`.
   */
  reason: string | null
  /**
   * The total (of the widget's `totals`) that counts the pieces made, good or not.
   */
  pieces: string
  /**
   * The total that counts those scrapped.
   */
  scrap: string | null
  /**
   * The ideal cycle: how long a piece should take.
   */
  cycle: string | null
  /**
   * The ideal cycle the entity says, in seconds (an order's); `cycle` when it says none.
   */
  cycle_of: string | null
  /**
   * A stop shorter than this counts as run time, lost to performance.
   */
  micro_stop: string
  /**
   * The reasons its entities stop for, to give afterwards; any, without a list.
   *
   * @maxItems 40
   */
  reasons: ReasonSpec[]
}
/**
 * A procedural generator, for the widget studio.
 */
export interface MeshGeneratorInfo {
  name: string
  title: string
  description: string
  parts: string[]
  /**
   * Its parameters, as a JSON Schema.
   */
  params: {
    [k: string]: JsonValue | undefined
  }
}
export interface WidgetCatalog {
  /**
   * Whether you may create, change and publish widgets (`widgets:manage`).
   */
  can_manage: boolean
  widgets: WidgetEntry[]
}
/**
 * A widget of the catalog: system, defined in the web client, or both.
 */
export interface WidgetEntry {
  id: string
  name: string | null
  /**
   * What it draws (`match.kind`), from the definition in use.
   */
  kind: string | null
  /**
   * `link` for widgets that draw links (ADR-0021).
   */
  type: 'entity' | 'link'
  /**
   * A package on disk has this id.
   */
  system: boolean
  /**
   * Defined in the web client; when published, it replaces the system one.
   */
  custom: boolean
  /**
   * The number of the published version of the custom widget.
   */
  published: number | null
  /**
   * The number of its draft, if it has one.
   */
  draft: number | null
  updated_at: string | null
}
export interface WidgetDraft {
  widget: string
  version: WidgetVersionInfo
  /**
   * The definition as saved (`widget.yaml` as JSON).
   */
  spec: {
    [k: string]: JsonValue | undefined
  }
  files: WidgetFileInfo[]
  /**
   * Why it cannot be published yet; empty when it builds.
   */
  problems: string[]
  /**
   * Send it back as `If-Match` to refuse a change if someone else changed the draft.
   */
  etag: string
}
export interface WidgetVersionInfo {
  number: number
  status: string
  revision: number
  created_at: string
  published_at: string | null
}
export interface WidgetFileInfo {
  name: string
  size: number
  sha256: string
  content_type: string
}
/**
 * Where a widget is used, among what you can see.
 */
export interface WidgetUsage {
  maps: MapUsage[]
  /**
   * Views that tweak it (`widget_overrides`) or show only some kinds, its among them.
   */
  views: string[]
  /**
   * Live entities it draws now.
   */
  entities: number
  /**
   * Maps and views that use it but that you cannot see.
   */
  hidden: number
}
export interface MapUsage {
  map: string
  floors: string[]
  /**
   * Fixtures of the widget on its published floors.
   */
  fixtures: number
}
/**
 * How the draft draws the entity, and where its draft meshes and files are.
 */
export interface WidgetPreview {
  info: WidgetInfo1
  resolved: ResolvedWidget
  /**
   * Events of the request already over at their age.
   */
  ended: string[]
}
/**
 * A widget as listed by `GET /api/widgets`, with its asset URLs.
 */
export interface WidgetInfo1 {
  id: string
  version: string
  name: string | null
  match: Match
  parts: string[]
  spec: WidgetSpec
  /**
   * Asset name (icon or model) → URL of its mesh (`.glb`, vertex colours + `_PART`).
   */
  meshes: {
    [k: string]: string | undefined
  }
  /**
   * Other files (templates, badges) → URL.
   */
  assets: {
    [k: string]: string | undefined
  }
}
export interface CableList {
  /**
   * Whether you may create, route and remove cables here (`links:edit`).
   */
  can_edit: boolean
  links: CableInfo[]
}
export interface CableInfo {
  spec: LinkSpec
  /**
   * Send it back as `If-Match` (also in the `ETag` header).
   */
  revision: number
  route: LinkRoute
  /**
   * As the view draws it; `null` while its route has nothing on the view's floors.
   */
  link: LiveLink | null
}
/**
 * A physical link between two entities, as people describe it.
 */
export interface LinkSpec {
  id: string
  a: LinkEndpoint
  b: LinkEndpoint1
  /**
   * What it is (`ethernet`, `fiber`...): view filters and widgets match on it.
   */
  kind: string
  status: LinkStatus
  route: RoutePolicy
  /**
   * The link widget that draws it; `null`: the first whose match fits.
   */
  widget: string | null
  name: string | null
  attributes: {
    [k: string]: JsonValue | undefined
  }
  tags: string[]
}
/**
 * One end of a link: an entity (and a port of it).
 */
export interface LinkEndpoint {
  entity: string | null
  /**
   * Reserved: a fixture of the map, by its id.
   */
  fixture: string | null
  port: string | null
}
/**
 * One end of a link: an entity (and a port of it).
 */
export interface LinkEndpoint1 {
  entity: string | null
  /**
   * Reserved: a fixture of the map, by its id.
   */
  fixture: string | null
  port: string | null
}
export interface RoutePolicy {
  /**
   * `straight`: through the waypoints; `auto`: along trays and walls between them.
   */
  mode: 'straight' | 'auto'
  /**
   * What automatic routes run along first.
   */
  prefer: 'trays' | 'walls' | 'any'
  /**
   * Automatic routes turn only at right angles.
   */
  orthogonal: boolean
  /**
   * Metres automatic routes keep from walls, racks and columns.
   */
  clearance: number
  /**
   * @maxItems 200
   */
  waypoints: Waypoint[]
  /**
   * The route was frozen into waypoints (as built): nothing is routed any more.
   */
  pinned: boolean
}
/**
 * A point the route goes through, in site metres (`z` above the floor).
 */
export interface Waypoint {
  at: Vec32
  /**
   * `null`: the floor of the previous point.
   */
  floor: string | null
  /**
   * How the route reaches this point: as the policy says, in a straight line, or
   * routed along trays and walls.
   */
  leg: 'inherit' | 'straight' | 'auto'
  /**
   * A straight leg to this point runs in this tray (a route frozen as built).
   */
  tray: string | null
}
export interface LinkRoute {
  segments: LinkSegment[]
  length: number
  /**
   * `dangling`: an end is gone.
   */
  problem: 'dangling' | null
}
/**
 * The cables a view shows, and how much of each kind they take (bill of materials).
 */
export interface CableReport {
  cables: CableRow[]
  materials: MaterialLine[]
  /**
   * The ratio added to every route in `with_slack`.
   */
  slack: number
}
/**
 * A cable in the report, with its lengths.
 */
export interface CableRow {
  id: string
  name: string | null
  kind: string
  status: LinkStatus
  a: string
  a_port: string | null
  b: string
  b_port: string | null
  /**
   * Metres along the route.
   */
  length: number
  /**
   * With the slack of the bill of materials (`SLACK`).
   */
  with_slack: number
  /**
   * A copper cable longer than 90 m.
   */
  too_long: boolean
  problem: 'dangling' | null
}
export interface MaterialLine {
  kind: string
  cables: number
  length: number
  with_slack: number
}
export interface WaypointList {
  /**
   * Straight legs along the walls' faces: put them in the cable's route.
   */
  waypoints: Waypoint[]
}
/**
 * Everything visible now. It replaces what the client knows, and may come again.
 */
export interface WsSnapshot {
  type: 'snapshot'
  protocol: number
  seq: number
  view: WsView
  entities: LiveEntity[]
  /**
   * Head counts, only when the view aggregates people.
   */
  persons: PersonCount[] | null
  /**
   * Links whose two ends this snapshot shows (added in v1: older clients ignore it).
   */
  links: LiveLink[]
  /**
   * The open alarms the view shows (ADR-0027; never to share links).
   */
  alarms: AlarmOccurrence[]
  /**
   * The state of the storage locations on the view's floors, when its spec shows
   * locations (ADR-0040).
   */
  locations: LiveLocationState[]
}
/**
 * What the subscription covers, as the server enforces it.
 */
export interface WsView {
  view: string
  title: string
  maps: string[]
  /**
   * Floors whose entities are sent: the view's, among those its maps publish.
   */
  floors: string[]
  /**
   * Each of those floors' elevation, metres, as its map says: which is above which, for
   * a route that goes from one to another (ADR-0067).
   */
  elevations: {
    /**
     * This interface was referenced by `undefined`'s JSON-Schema definition
     * via the `patternProperty` "^[A-Za-z0-9][A-Za-z0-9._:-]*$".
     */
    [k: string]: number | undefined
  }
  /**
   * How people are shown to this subscriber (`full` falls back to `anonymized`
   * without the right to see people).
   */
  persons: 'hidden' | 'anonymized' | 'aggregated' | 'full'
  /**
   * This subscriber may place and move entities by hand in the view (`entities:move`).
   */
  can_move: boolean
  /**
   * This subscriber may create, route and remove the view's cables (`links:edit`).
   */
  can_edit_links: boolean
  /**
   * This subscriber may run the actions widgets offer (`entities:operate`, ADR-0025).
   */
  can_operate: boolean
  /**
   * This subscriber may acknowledge, comment on, assign and silence the view's alarms
   * (`alarms:ack`, ADR-0027).
   */
  can_acknowledge_alarms: boolean
  /**
   * This subscriber may shelve the view's alarms (`alarms:shelve`).
   */
  can_shelve_alarms: boolean
  /**
   * This subscriber may assign people to what the view shows (`assignments:edit`,
   * ADR-0041).
   */
  can_assign: boolean
}
/**
 * A storage location's state as views get it: with its map, since a code is unique
 * within a map only (ADR-0040).
 */
export interface LiveLocationState {
  /**
   * `None` when the warehouse system does not say it.
   */
  occupancy: ('empty' | 'partial' | 'full' | 'blocked') | null
  /**
   * @maxItems 100
   */
  items: LocationItem[]
  /**
   * Anything else the warehouse system says (a type, a weight, a blocking reason).
   */
  attributes: {
    [k: string]: JsonValue | undefined
  }
  code: string
  /**
   * When it was so: the source's time, or when it was written.
   */
  updated_at: string
  /**
   * Who said it: a connector, an API token's account, a person.
   */
  source: string
  map: string
}
/**
 * What a location holds of one article, as the warehouse system says it.
 */
export interface LocationItem {
  article: string
  description: string | null
  qty: number | null
  unit: string | null
  lot: string | null
}
/**
 * Entities that appeared or changed since the previous message, complete.
 */
export interface WsDelta {
  type: 'delta'
  seq: number
  entities: LiveEntity[]
  /**
   * All head counts again, when they changed.
   */
  persons: PersonCount[] | null
  /**
   * Links that appeared or changed, complete.
   */
  links: LiveLink[]
}
/**
 * Entities that are no longer visible: removed, or out of the view's filters.
 */
export interface WsRemoved {
  type: 'removed'
  seq: number
  ids: string[]
  /**
   * Links no longer shown: removed, or one of their ends is no longer visible.
   */
  links: string[]
}
export interface WsEvent {
  type: 'event'
  seq: number
  event: LiveEvent
}
/**
 * A zone transition of an entity the subscriber can see (or just saw).
 */
export interface LiveEvent {
  name: 'zone.entered' | 'zone.exited'
  ts: string
  entity_id: string
  zone: ZoneRef
}
/**
 * The zone an event refers to, without its geometry.
 */
export interface ZoneRef {
  id: string
  /**
   * Zone type captured from the map, e.g. `danger` or `picking`.
   */
  type: string
  name: string | null
}
/**
 * Alarms that appeared or changed, complete, and those no longer shown: closed, or
 * their subject is no longer in the view (ADR-0027).
 */
export interface WsAlarms {
  type: 'alarms'
  seq: number
  alarms: AlarmOccurrence[]
  gone: string[]
}
/**
 * Storage locations whose state changed, complete, and those whose state was
 * cleared (ADR-0040): only to views that show locations.
 */
export interface WsLocations {
  type: 'locations'
  seq: number
  states: LiveLocationState[]
  cleared: LocationRef[]
}
export interface LocationRef {
  map: string
  code: string
}
/**
 * The widgets changed (one was published, rolled back or deleted): reload them
 * (`GET /api/widgets`). A `snapshot` with every entity's new look follows.
 */
export interface WsWidgets {
  type: 'widgets'
  seq: number
  /**
   * Identifies the new set of widgets.
   */
  checksum: string
}
/**
 * The followed map's draft changed: an editor with nothing to save loads it again, one
 * with changes keeps them and is told.
 */
export interface WsDraft {
  type: 'draft'
  map: string
  /**
   * `current`: the first message, the draft as it is when following starts; `agent`: an
   * agent's turn began or ended on it (`agent`), and the draft is unchanged.
   */
  change: 'current' | 'edited' | 'discarded' | 'published' | 'agent'
  /**
   * The draft's now; `null` once published (a new draft starts on the next edit).
   */
  etag: string | null
  /**
   * Who changed it: a person's name, or an API token's.
   */
  by: string | null
  /**
   * `mcp`: an agent, through the MCP server; `agent`: the editor's agent, for `by`
   * (ADR-0071).
   */
  via: string | null
  at: string
  /**
   * What an edit of a floor touched (`edited`).
   */
  elements: WsDraftElements | null
  /**
   * Whose agent is at work on the draft now, if any's.
   */
  agent: WsDraftAgent | null
}
/**
 * What a revision of a floor touched, for its editors to show (ADR-0071).
 */
export interface WsDraftElements {
  floor: string
  added: string[]
  changed: string[]
  /**
   * The sketch's features: new, changed, taken away.
   */
  removed: string[]
  shown: string[]
  /**
   * The drawings' elements shown again, or hidden, by their ids in the floor's scene.
   */
  hidden: string[]
  /**
   * Ids left out, beyond `MAX_ELEMENTS` in all.
   */
  more: number
}
/**
 * Someone's agent at work on the draft: editors leave it alone meanwhile (ADR-0071).
 */
export interface WsDraftAgent {
  user: string
  /**
   * The person the agent works for.
   */
  by: string
}
/**
 * Why the server is closing the connection; the close code says the same.
 */
export interface WsError {
  type: 'error'
  code: WsErrorCode
  message: string
}
/**
 * Sign in, or renew the session, with the person's access token (ADR-0034).
 */
export interface EmbedToken {
  type: 'floormesh:token'
  v: Version
  token: string
}
/**
 * The host page signed in to FloorMesh in this browser, with the person's token, and
 * keeps that session renewed (the components' one exchange, ADR-0070): the view uses it,
 * the session's cookie on the same site, instead of exchanging the token again.
 */
export interface EmbedSession {
  type: 'floormesh:session'
  v: Version
}
/**
 * Select an entity and centre the map on it (`null`: none).
 */
export interface EmbedSelect {
  type: 'floormesh:select'
  v: Version
  entity: string | null
  /**
   * Also open its popup, when its widget has one.
   */
  open: boolean
}
/**
 * Keep the map centred on an entity as it moves (`null`: stop).
 */
export interface EmbedFollow {
  type: 'floormesh:follow'
  v: Version
  entity: string | null
}
/**
 * Draw the eye to an entity (a ring around it for a while, in a colour if given), to a
 * place (the map frames it), or to storage locations (their cells ringed, those of the
 * first one's floor, until the next click or highlight): one of the three.
 */
export interface EmbedHighlight {
  type: 'floormesh:highlight'
  v: Version
  entity: string | null
  place: EmbedPlace | null
  locations: EmbedLocation[] | null
  /**
   * How long the ring stays around the entity.
   */
  duration_ms: number
  /**
   * The ring's colour (`#rrggbb`); by default the selection's.
   */
  color: string | null
}
export interface EmbedPlace {
  /**
   * A place's (a zone's) id.
   */
  id: string
  floor: string
}
/**
 * A storage location (ADR-0040), by its code; its map and floor when known.
 */
export interface EmbedLocation {
  code: string
  map: string | null
  /**
   * Without it, the map finds the floor that has the code.
   */
  floor: string | null
}
/**
 * Show the whole floor.
 */
export interface EmbedFit {
  type: 'floormesh:fit'
  v: Version
}
/**
 * Open a tool panel, or an entity's window with one of its templates: one of the two.
 */
export interface EmbedOpenWindow {
  type: 'floormesh:open-window'
  v: Version
  tool: EmbedTool | null
  entity: string | null
  template: string
}
/**
 * Search the view as its Search panel does (ADR-0040): the answer comes back as
 * `floormesh:search-results`. With `show`, the map shows what it found: the location
 * whose code is the query, else the locations found, else those of the first article,
 * else the first entity.
 */
export interface EmbedSearch {
  type: 'floormesh:search'
  v: Version
  query: string
  show: boolean
}
/**
 * Draw the walls in 3D whole, cut down where the camera looks into a building, or all
 * down (iteration 19); refused (`locked`) when the view keeps its own.
 */
export interface EmbedWalls {
  type: 'floormesh:walls'
  v: Version
  mode: 'high' | 'cut' | 'low'
}
/**
 * There is no session: send a token.
 */
export interface EmbedAuthRequired {
  type: 'floormesh:auth-required'
  v: Version
}
/**
 * The session from the last token ends soon: send a newer one.
 */
export interface EmbedTokenExpiring {
  type: 'floormesh:token-expiring'
  v: Version
  expires_at: string
}
/**
 * The view is open.
 */
export interface EmbedReady {
  type: 'floormesh:ready'
  v: Version
  view: string
}
/**
 * The person clicked the map: an entity, a link, or nothing.
 */
export interface EmbedPick {
  type: 'floormesh:pick'
  v: Version
  entity: string | null
  link: string | null
}
/**
 * The entity selected now (its window open), or none.
 */
export interface EmbedSelection {
  type: 'floormesh:selection'
  v: Version
  entity: string | null
}
/**
 * An alarm of the view was raised, or raised again.
 */
export interface EmbedAlarm {
  type: 'floormesh:alarm'
  v: Version
  alarm: AlarmOccurrence
}
/**
 * What a `floormesh:search` found.
 */
export interface EmbedSearchResults {
  type: 'floormesh:search-results'
  v: Version
  results: SearchResults
}
/**
 * Something failed: `token_refused`, `not_signed_in` (no session reached the view after
 * `floormesh:session`: FloorMesh is on another site), `bad_message`, `not_found`,
 * `search_failed`, `locked` (the view keeps its walls as they are).
 */
export interface EmbedError {
  type: 'floormesh:error'
  v: Version
  code: string
  message: string
}
/**
 * The conversation opened, with what it said so far.
 */
export interface AgentConversation {
  type: 'conversation'
  v: Version
  id: string
  /**
   * The map, in its editor.
   */
  map: string | null
  /**
   * The view, in a live view (ADR-0072): one of the two.
   */
  view: string | null
  status: ConversationStatus
  turns: AgentTurnRecord[]
  cost_usd: number
  limits: AgentLimits
  /**
   * The turn Undo would take back, if any; never in a view.
   */
  undoable: number | null
}
/**
 * A turn of the conversation, as the chat shows it again.
 */
export interface AgentTurnRecord {
  turn: number
  said: string
  /**
   * The agent's text, its parts joined.
   */
  reply: string
  tools: AgentToolRecord[]
  /**
   * `null` while it runs.
   */
  status: TurnStatus | null
  /**
   * What the turn cost, as the agent estimates it: not a bill.
   */
  cost_usd: number | null
  /**
   * Undo took it back.
   */
  undone: boolean
  /**
   * What the turn last showed on the map, in a live view: «Show again» shows it.
   */
  shown: ShownOnMap | null
  /**
   * What the agent proposed in the turn, in a live view, each with its end.
   */
  proposals: AgentProposal[]
  at: string
}
/**
 * A tool call of a turn, as the chat shows it.
 */
export interface AgentToolRecord {
  call: string
  name: string
  /**
   * What it was asked, in a line (`floor O0, 42 lines to walls`).
   */
  summary: string
  /**
   * `null` while it runs.
   */
  ok: boolean | null
  /**
   * What came of it, in a line, or why it failed.
   */
  result: string | null
}
/**
 * What the agent shows on the map of the person it talks with (`show_on_view`, ADR-0072):
 * entities and places highlighted, storage locations ringed, all framed once.
 */
export interface ShownOnMap {
  /**
   * The floor they are on; the map goes to it.
   */
  floor: string | null
  /**
   * @maxItems 50
   */
  entities: string[]
  /**
   * Zones, as places.
   *
   * @maxItems 50
   */
  places: EmbedPlace[]
  /**
   * @maxItems 500
   */
  locations: EmbedLocation[]
  /**
   * A line the map shows by them.
   */
  note: string | null
}
/**
 * An action the agent proposes in a live view, waiting for the person's yes (ADR-0073).
 * `text` says what it does, written by FloorMesh from `action`; `why` is the agent's.
 * `phrase` and `outcome_phrase` say `text` and a done `outcome` as keys and values, for the
 * page to write them in the person's language (ADR-0074).
 */
export interface AgentProposal {
  id: string
  action: ProposedAction
  text: string
  phrase: Phrase | null
  why: string | null
  /**
   * What it acts on, as the map shows it.
   */
  shown: ShownOnMap | null
  status: ProposalStatus
  /**
   * When it stops waiting.
   */
  until: string
  /**
   * What came of it, or why it was refused.
   */
  outcome: string | null
  outcome_phrase: Phrase | null
  at: string
}
/**
 * Take an alarm in charge (with a note), silence its sirens, shelve it for a while or
 * take it back from the shelf: what the Alarms panel does.
 */
export interface AlarmProposal {
  kind: 'alarm'
  alarm: string
  do: 'acknowledge' | 'silence' | 'shelve' | 'unshelve'
  note: string | null
  /**
   * How long it stays shelved: `shelve` only, a day at most.
   */
  duration: string | null
}
/**
 * One of the actions an entity's widget declares (a bench's start, a vehicle's stop, a
 * siren's test), with its fields.
 */
export interface EntityActionProposal {
  kind: 'entity_action'
  entity: string
  action: string
  fields: {
    [k: string]: JsonValue | undefined
  }
}
/**
 * A stop's reason, for a stop that has none (OEE).
 */
export interface StopReasonProposal {
  kind: 'stop_reason'
  entity: string
  stop: string
  reason: string
}
/**
 * Someone assigned to an entity or a place of the view, for a shift on a day or from
 * `start` (until `end`, or further notice); or an assignment ended.
 */
export interface AssignmentProposal {
  kind: 'assignment'
  do: 'assign' | 'end'
  /**
   * Who, as the agent knows them: a reference, never a name (ADR-0072).
   */
  person: string | null
  target: AssignmentTarget | null
  shift: string | null
  date: string | null
  start: string | null
  end: string | null
  /**
   * The one to end.
   */
  assignment: string | null
}
/**
 * What a conversation may spend, from the instance's settings.
 */
export interface AgentLimits {
  model: string
  /**
   * Tool calls and answers a message may take.
   */
  max_turns: number
  /**
   * What the whole conversation may cost, as the agent estimates it.
   */
  max_budget_usd: number
}
/**
 * A turn started: the editor stays read-only until it ends.
 */
export interface AgentTurnStarted {
  type: 'turn_started'
  v: Version
  turn: number
  at: string
  /**
   * What the person said: every editor showing the conversation shows it.
   */
  said: string
}
/**
 * A piece of the agent's text, as it writes it.
 */
export interface AgentText {
  type: 'text'
  v: Version
  turn: number
  delta: string
}
/**
 * The agent calls a tool.
 */
export interface AgentTool {
  type: 'tool'
  v: Version
  turn: number
  call: string
  name: string
  summary: string
}
/**
 * A tool call's result.
 */
export interface AgentToolResult {
  type: 'tool_result'
  v: Version
  turn: number
  call: string
  ok: boolean
  summary: string
}
/**
 * A turn ended.
 */
export interface AgentTurnEnded {
  type: 'turn_ended'
  v: Version
  turn: number
  status: TurnStatus
  /**
   * What the turn cost, as the agent estimates it.
   */
  cost_usd: number | null
  /**
   * Why it ended so, when not `done`.
   */
  message: string | null
  /**
   * Undo takes it back (set by the backend).
   */
  undoable: boolean
}
/**
 * The draft is back as it was before the turn.
 */
export interface AgentUndone {
  type: 'undone'
  v: Version
  turn: number
  /**
   * The draft's now.
   */
  etag: string
}
/**
 * Something could not be done. `busy`, `limit` and `not_undoable` leave the connection
 * open; the others close it.
 */
export interface AgentError {
  type: 'error'
  v: Version
  code: AgentErrorCode
  message: string
}
/**
 * The agent shows something on the person's map, in a live view: until the next
 * message, the note's close button, or the page closing.
 */
export interface AgentShow {
  type: 'show'
  v: Version
  turn: number
  shown: ShownOnMap
}
/**
 * What the agent proposes, in a live view, and at each change its status: the page
 * shows it by its id, with yes and no while it waits.
 */
export interface AgentProposed {
  type: 'proposal'
  v: Version
  turn: number
  proposal: AgentProposal
}
/**
 * Start a conversation, or resume one after the service restarted (`resume`).
 */
export interface ServiceStart {
  type: 'start'
  v: Version
  conversation: string
  /**
   * The SDK's session to resume, as `ready` gave it.
   */
  resume: string | null
  system_prompt: string
  /**
   * FloorMesh's MCP server, as the service reaches it.
   */
  mcp_url: string
  /**
   * The conversation's delegated token: the person's access on this map only, or read
   * on this view and its maps. In a view it never acts: what the agent proposes, the backend
   * carries out as the person, once they say yes (ADR-0073).
   */
  mcp_token: string
  model: string
  effort: Effort
  max_turns: number
  max_budget_usd: number
}
/**
 * What the person said, with the editor's context and attachments written out.
 */
export interface ServiceSay {
  type: 'say'
  v: Version
  turn: number
  text: string
}
/**
 * Stop the turn under way: it ends `stopped`.
 */
export interface ServiceStop {
  type: 'stop'
  v: Version
}
/**
 * The conversation is over: the service lets its session go.
 */
export interface ServiceEnd {
  type: 'end'
  v: Version
}
/**
 * `GET /api/maps/{slug}/agent`: whether the agent is on, its limits, and the person's
 * conversations on the map, the latest first (for people who may edit it).
 */
export interface AgentStatus {
  enabled: boolean
  limits: AgentLimits | null
  conversations: AgentConversationSummary[]
  /**
   * In a live view: whether the agent proposes actions there (ADR-0073).
   */
  actions: boolean
}
/**
 * One of a person's conversations on a map, as their list shows it.
 */
export interface AgentConversationSummary {
  id: string
  status: ConversationStatus
  /**
   * What it began with, cut short (empty before its first message).
   */
  title: string
  turns: number
  cost_usd: number
  created_at: string
  /**
   * Its last message.
   */
  updated_at: string
}
/**
 * What a card shows: its attributes `title`, `template`, `sources` and `buttons`.
 */
export interface CardContent {
  title?: string
  /**
   * Mustache over `{title, values}`; sanitized when it is drawn.
   */
  template?: string
  sources?: {
    [k: string]: CardSource | undefined
  }
  /**
   * @maxItems 8
   */
  buttons?:
    | []
    | [CardButton]
    | [CardButton, CardButton]
    | [CardButton, CardButton, CardButton]
    | [CardButton, CardButton, CardButton, CardButton]
    | [CardButton, CardButton, CardButton, CardButton, CardButton]
    | [CardButton, CardButton, CardButton, CardButton, CardButton, CardButton]
    | [CardButton, CardButton, CardButton, CardButton, CardButton, CardButton, CardButton]
    | [
        CardButton,
        CardButton,
        CardButton,
        CardButton,
        CardButton,
        CardButton,
        CardButton,
        CardButton
      ]
}
/**
 * A field of another entity, as expressions read it.
 */
export interface EntitySource {
  entity: string
  /**
   * `status`, `attributes.queue`, `metrics.rate`, `presence.expected`.
   */
  path: string
}
/**
 * One of an integration's results, about the card (`{entity.…}` is the card).
 */
export interface IntegrationSource {
  integration: string
  /**
   * Its parameters: fixed, or templates over the card (`"{attributes.line}"`).
   */
  args?: {
    [k: string]: JsonValue | undefined
  }
  result: string
  every?: string
}
export interface FixedSource {
  value: JsonValue
}
/**
 * An action of an entity the card's view shows, as its widget offers it now.
 */
export interface CardButton {
  entity: string
  action: string
  /**
   * The action's own label when missing.
   */
  label?: string | null
}
/**
 * A message about an entity, posted through the API.
 */
export interface MessagePost {
  severity?: MessageSeverity
  code?: string | null
  text: string
  data?: {
    [k: string]: JsonValue | undefined
  }
}
export interface LoginRequest {
  /**
   * Username or e-mail address, depending on `AuthConfig.login_field`.
   */
  identifier: string
  password: string
}
export interface PasswordChange {
  current_password: string
  new_password: string
}
export interface PasswordReset {
  password: string
}
export interface UserCreate {
  username: string
  /**
   * Omit for users who only sign in through an identity provider.
   */
  password?: string | null
  display_name?: string | null
  email?: string | null
  is_admin?: boolean
}
export interface UserUpdate {
  display_name?: string | null
  /**
   * `null` removes the address.
   */
  email?: string | null
  is_admin?: boolean | null
  /**
   * Deactivating a user also ends their sessions.
   */
  is_active?: boolean | null
}
export interface TeamCreate {
  name: string
  access: AccessLevelInput
  includes_all?: boolean
  permissions?: string[]
  description?: string | null
}
export interface TeamUpdate {
  name?: string | null
  access?: AccessLevelInput | null
  includes_all?: boolean | null
  permissions?: string[] | null
  description?: string | null
}
export interface MapCreate {
  slug: string
  title: string
  visibility?: Visibility
}
export interface MapUpdate {
  title?: string | null
  visibility?: Visibility | null
}
/**
 * Changes to a floor of the draft, made at once (ADR-0060): the editor saves its whole
 * sketch with the drawings' elements it hides or shows, an agent sends features. One
 * revision of the draft, one entry in the audit log.
 */
export interface FloorEdit {
  /**
   * The floor's whole sketch, in place of the one saved.
   */
  sketch?: SketchDocument | null
  /**
   * Features with an id: in place of the sketch's of that id, else added at its end.
   */
  upsert?: SketchFeature[]
  /**
   * Features of the sketch, by id.
   */
  remove?: string[]
  /**
   * Elements of the floor's drawings to hide (its `suppress`), converted or left out.
   */
  hide?: string[]
  /**
   * Elements of the floor's drawings to show again.
   */
  show?: string[]
  /**
   * The map's own kinds of walls (ADR-0062), in place of those it had.
   */
  wall_types?: WallType[] | null
}
/**
 * A kind of wall (ADR-0062): what walls of this `type` are, unless a wall says otherwise.
 * Changing it changes them. Built in (`floormesh.mapping.wall_types`), or a map's own.
 */
export interface WallType {
  id: string
  name: string
  thickness: number
  height?: number | null
  to_storey?: boolean
  side?: 'inside' | 'centre' | 'outside'
  color?: string | null
  keep_whole?: boolean
  always_low?: boolean
  finish?: 'brick' | null
  opacity?: number | null
}
/**
 * `POST /api/maps/{slug}/draft/floors`: floors added, changed or taken away, in one
 * revision of the draft (agents: the MCP tool `edit_floors`).
 */
export interface FloorsEdit {
  /**
   * New floors, by ids the draft has not.
   */
  add?: FloorFields[]
  /**
   * Floors whose name, levels or sources change.
   */
  change?: FloorFields[]
  /**
   * Floors to take away, by their ids: a map keeps one at least.
   */
  remove?: string[]
  /**
   * Take away floors that have drawings or a sketch all the same: their sketches go with
   * them, their drawings stay in the draft's files.
   */
  force?: boolean
}
/**
 * A floor of the draft, as editing the floors adds or changes it: only what it gives.
 */
export interface FloorFields {
  id: string
  name?: string | null
  /**
   * Metres above the site's level. A new floor without it goes above the top one.
   */
  elevation?: number | null
  /**
   * Metres to the floor above: walls drawn to the storey reach it.
   */
  height?: number | null
  /**
   * Metres of the slab under its level.
   */
  slab?: number | null
  /**
   * Drawings it no longer draws, by their paths (its sketch stays).
   */
  drop_sources?: string[]
}
export interface Rollback {
  /**
   * Number of an earlier published (now archived) version to publish again.
   */
  version: number
}
export interface ShareCreate {
  label?: string | null
  expires_at?: string | null
  password?: string | null
  /**
   * Embed mode: the viewer opens without navigation, for iframes and wall screens.
   */
  embed?: boolean
}
export interface ShareOpen {
  password?: string | null
}
export interface WidgetCreate {
  id: string
  name?: string | null
  /**
   * The kind of entity it draws (`match.kind`), for a widget made from scratch.
   */
  kind?: string | null
  /**
   * Start from this widget (system or not) instead of from scratch. Needed to
   * replace a system widget: create a widget with its id, cloning it.
   */
  clone?: string | null
  /**
   * `link` for a widget that draws links (ADR-0021): it starts with a line, no icon.
   */
  type?: 'entity' | 'link'
}
export interface WidgetRollback {
  version: number
}
export interface WidgetPreviewRequest {
  entity?: PreviewEntity
  /**
   * Events as if they had happened (their `when` is not checked).
   */
  events?: PreviewEvent[]
}
/**
 * The entity to preview a draft on; every field is optional.
 */
export interface PreviewEntity {
  id?: string
  /**
   * Defaults to the kind the widget draws (`match.kind`), or `thing`.
   */
  kind?: string | null
  status?: string | null
  attributes?: {
    [k: string]: JsonValue | undefined
  }
  tags?: string[]
}
export interface PreviewEvent {
  /**
   * An event rule of the draft, by its id (`id`, or `<on>#<index>` without one).
   */
  rule: string
  /**
   * Seconds since the event happened: a rule with a `duration` ends after it.
   */
  age?: number
}
/**
 * Only the fields sent change.
 */
export interface LinkChange {
  a?: LinkEndpoint2 | null
  b?: LinkEndpoint2 | null
  kind?: string | null
  status?: LinkStatus | null
  route?: RoutePolicy1 | null
  widget?: string | null
  name?: string | null
  attributes?: {
    [k: string]: JsonValue | undefined
  } | null
  tags?: string[] | null
}
/**
 * One end of a link: an entity (and a port of it).
 */
export interface LinkEndpoint2 {
  entity?: string | null
  /**
   * Reserved: a fixture of the map, by its id.
   */
  fixture?: string | null
  port?: string | null
}
export interface RoutePolicy1 {
  /**
   * `straight`: through the waypoints; `auto`: along trays and walls between them.
   */
  mode?: 'straight' | 'auto'
  /**
   * What automatic routes run along first.
   */
  prefer?: 'trays' | 'walls' | 'any'
  /**
   * Automatic routes turn only at right angles.
   */
  orthogonal?: boolean
  /**
   * Metres automatic routes keep from walls, racks and columns.
   */
  clearance?: number
  /**
   * @maxItems 200
   */
  waypoints?: Waypoint1[]
  /**
   * The route was frozen into waypoints (as built): nothing is routed any more.
   */
  pinned?: boolean
}
/**
 * A point the route goes through, in site metres (`z` above the floor).
 */
export interface Waypoint1 {
  at: Vec32
  /**
   * `null`: the floor of the previous point.
   */
  floor?: string | null
  /**
   * How the route reaches this point: as the policy says, in a straight line, or
   * routed along trays and walls.
   */
  leg?: 'inherit' | 'straight' | 'auto'
  /**
   * A straight leg to this point runs in this tray (a route frozen as built).
   */
  tray?: string | null
}
/**
 * A route to try before saving it.
 */
export interface RoutePreview {
  a: LinkEndpoint2
  b: LinkEndpoint2
  route?: RoutePolicy1
}
/**
 * "Follow these walls": between two ends, along walls (racks, columns) in this order.
 */
export interface FollowWalls {
  a: LinkEndpoint2
  b: LinkEndpoint2
  /**
   * Ids of volumes of the published floor (walls, racks, columns), in order.
   *
   * @minItems 1
   * @maxItems 50
   */
  walls: [string, ...string[]]
  clearance?: number
}
/**
 * Start watching a view: by slug with the session cookie, or through a share link; or
 * follow a map's draft, for its editors.
 */
export interface WsSubscribe {
  type?: 'subscribe'
  protocol?: number
  /**
   * Slug of the view, for signed-in users (the session cookie authenticates).
   */
  view?: string | null
  /**
   * Token of a share link, for anonymous visitors.
   */
  share?: string | null
  /**
   * Password of a protected share link.
   */
  password?: string | null
  /**
   * Slug of a map whose draft to follow (write access): a `draft` message each time it
   * changes, whoever changes it (iteration 16).
   */
  map?: string | null
  /**
   * Only these of the view's entities, for a client that shows a few: their ids as the
   * view shows them (anonymized people by their pseudonym). `[]`: none, only what the view
   * is and its alarms. Such a subscription gets no head counts.
   */
  entities?: string[] | null
}
/**
 * Open a conversation on this map: one of the person's, or a new one (`null`).
 */
export interface AgentOpen {
  type?: 'open'
  v?: Version
  conversation?: string | null
}
/**
 * Say something to the agent: a turn starts, once the editor has saved its changes.
 */
export interface AgentSay {
  type?: 'say'
  v?: Version
  text: string
  context?: EditorContext | null
  /**
   * @maxItems 10
   */
  attachments?:
    | []
    | [Attachment]
    | [Attachment, Attachment]
    | [Attachment, Attachment, Attachment]
    | [Attachment, Attachment, Attachment, Attachment]
    | [Attachment, Attachment, Attachment, Attachment, Attachment]
    | [Attachment, Attachment, Attachment, Attachment, Attachment, Attachment]
    | [Attachment, Attachment, Attachment, Attachment, Attachment, Attachment, Attachment]
    | [
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment
      ]
    | [
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment
      ]
    | [
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment,
        Attachment
      ]
}
/**
 * What the person has in front of them when they say something: "these racks", "here".
 */
export interface EditorContext {
  /**
   * The floor shown.
   */
  floor?: string | null
  /**
   * @maxItems 200
   */
  selection?: SelectedElement[]
  /**
   * How many elements are selected, those beyond `selection` included.
   */
  selected?: number
  view_box?: ViewBox | null
}
/**
 * An element selected in the editor.
 */
export interface SelectedElement {
  id: string
  /**
   * What it is, as the editor names it (`wall`, `rack`, `zone`), if it knows.
   */
  kind?: string | null
}
/**
 * The part of the floor the editor shows, in the site's metres.
 */
export interface ViewBox {
  min_x: number
  min_y: number
  max_x: number
  max_y: number
}
/**
 * A drawing the editor uploaded to the draft with the message, for the agent to use.
 */
export interface Attachment {
  path: string
  /**
   * The floor it was dropped on, if any.
   */
  floor?: string | null
}
/**
 * Stop the turn under way.
 */
export interface AgentStop {
  type?: 'stop'
  v?: Version
}
/**
 * Put the draft back as it was before the last turn.
 */
export interface AgentUndo {
  type?: 'undo'
  v?: Version
}
/**
 * Say something to the agent in a live view (ADR-0072): a turn starts.
 */
export interface AgentViewSay {
  type?: 'say'
  v?: Version
  text: string
  context?: ViewContext | null
}
/**
 * What the person watches in a live view when they say something: "this AGV", "here".
 */
export interface ViewContext {
  /**
   * The floor shown.
   */
  floor?: string | null
  /**
   * The entity whose popup is open, if any.
   */
  selected?: string | null
  /**
   * Entities in the windows kept open.
   *
   * @maxItems 20
   */
  windows?:
    | []
    | [string]
    | [string, string]
    | [string, string, string]
    | [string, string, string, string]
    | [string, string, string, string, string]
    | [string, string, string, string, string, string]
    | [string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string, string, string]
    | [string, string, string, string, string, string, string, string, string, string, string]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
    | [
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string,
        string
      ]
  /**
   * The part of the floor in view, in the site's metres; `null` in 3D.
   */
  view_box?: ViewBox | null
  /**
   * The instant a replay shows; `null` live. The agent's tools read now.
   */
  replay_at?: string | null
  /**
   * The browser's time zone (`Europe/Rome`): the agent tells times as the view shows
   * them.
   */
  time_zone?: string | null
}
/**
 * The person's answer to what the agent proposed (ADR-0073): yes carries it out, as
 * proposed; no leaves everything as it is. Too late (decided already, expired), the
 * backend sends the proposal back as it is.
 */
export interface AgentDecide {
  type?: 'decide'
  v?: Version
  proposal: string
  yes: boolean
}
/**
 * The conversation's session is open, with the tools the agent has.
 */
export interface ServiceReady {
  type?: 'ready'
  v?: Version
  session_id: string
  /**
   * Every tool the agent may call: FloorMesh's MCP server's, and nothing else.
   */
  tools: string[]
  model: string
}
/**
 * A piece of the agent's text, as it writes it.
 */
export interface AgentText1 {
  type?: 'text'
  v?: Version
  turn: number
  delta: string
}
/**
 * The agent calls a tool.
 */
export interface AgentTool1 {
  type?: 'tool'
  v?: Version
  turn: number
  call: string
  name: string
  summary: string
}
/**
 * A tool call's result.
 */
export interface AgentToolResult1 {
  type?: 'tool_result'
  v?: Version
  turn: number
  call: string
  ok: boolean
  summary: string
}
/**
 * A turn ended.
 */
export interface AgentTurnEnded1 {
  type?: 'turn_ended'
  v?: Version
  turn: number
  status: TurnStatus
  /**
   * What the turn cost, as the agent estimates it.
   */
  cost_usd?: number | null
  /**
   * Why it ended so, when not `done`.
   */
  message?: string | null
  /**
   * Undo takes it back (set by the backend).
   */
  undoable?: boolean
}
/**
 * Something could not be done. `busy`, `limit` and `not_undoable` leave the connection
 * open; the others close it.
 */
export interface AgentError1 {
  type?: 'error'
  v?: Version
  code: AgentErrorCode
  message: string
}
export interface Acknowledge {
  /**
   * What is being done about it.
   */
  note?: string | null
}
export interface Shelve {
  /**
   * How long it stays silent (at most a day).
   */
  duration: string
  /**
   * Why.
   */
  note?: string | null
}
export interface Unshelve {
  note?: string | null
}
export interface Assign {
  /**
   * The username of who takes care of it; `null`: nobody.
   */
  to: string | null
  note?: string | null
}
export interface Comment {
  note: string
}
export interface EvacuationCall {
  /**
   * Why (a fire in the paint shop, a drill).
   */
  note?: string | null
}
