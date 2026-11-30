/**
 * The scene engine: a floor scene, its live entities, and a camera over them.
 *
 * Framework-free. The host creates it on a container element, gives it a floor
 * scene and the WebSocket messages, and listens to its events:
 *
 *     const engine = await Engine.create(element, { widgets })
 *     engine.loadScene(scene)
 *     live.onMessage = (message) => engine.apply(message)
 *     engine.on('pick', ({ entityId, screen }) => showPopup(entityId, screen))
 *
 * Rendering uses `WebGPURenderer`, which falls back to WebGL2 by itself when
 * the browser has no WebGPU. Labels are DOM elements (`CSS2DRenderer`).
 *
 * Two modes (ADR-0019): 2D, an orthographic camera looking down at a flat,
 * unlit scene drawn in `draw_order`; 3D, a perspective camera orbiting lit
 * volumes. `setMode` switches between them without rebuilding the engine.
 */

import * as THREE from 'three/webgpu'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { CSS2DObject, CSS2DRenderer } from 'three/addons/renderers/CSS2DRenderer.js'

import type {
  FloorScene,
  Heatmap,
  LayerSelection,
  LiveEntity,
  LiveLink,
  WsDelta,
  WsMessage,
  WsRemoved,
  WsSnapshot,
} from '@floormesh/contracts'
import { ViewState, type Viewport } from '../core/camera'
import {
  type Camera3D,
  type SiteVec3,
  DEFAULT_FOV,
  ease,
  heading,
  lerpCamera,
  oblique,
  scaleOf,
  straightDown,
  topDown,
  visibleHeightAt,
} from '../core/camera3d'
import { siteToWorld, type SitePoint } from '../core/coords'
import type { Pt } from '../core/editor/geometry'
import type { DragZone, Point } from './drag'
import { EntityModel, type EntityChanges } from './entities'
import { type FloorDisplay, floorBases, floorShown } from '../core/floors'
import { Emitter } from '../core/events'
import { bindingOffsets } from '../core/bindings'
import { openingOf, setLeafColor, setOpenness } from './openings'
import { HeatmapLayer, heatmapValue } from './heatmap'
import {
  LocationLayer,
  cellOutline,
  cellsHolding,
  type LocationCell,
  type LocationMark,
  type OccupancyOf,
} from './location-layer'
import { InstanceGroup, type Placement } from './instances'
import { LinkLayer, LinkModel, midpoint, traceFrom } from './links'
import {
  containerBadges,
  severityColor,
  slotOf,
  slotPlacement,
  type Badge,
  type SlotUse,
} from './containers'
import { DEFAULT_DELAY, type Pose } from '../core/motion'
import { hitSolid, pick, type Footprint, type Ray, type Solid } from '../core/picking'
import { AdaptiveResolution, iconsFromAfar } from '../core/quality'
import {
  createPrimitiveRenderer,
  ENTITY_ORDER,
  type LabelEye,
  type PrimitiveLayer,
  type RenderMode,
  primitiveAt,
  ribbon,
} from './primitives'
import { drawRoute, routeParts } from '../core/routes'
import { PIECE_FLOATS, writeSegment, writeStrip, writeVertical } from '../core/strips'
import { Trail } from '../core/trails'
import {
  cutHit,
  cutLike,
  DEFAULT_WALLS,
  faceTriangles,
  isWallBatch,
  runFaceOf,
  type Eye,
  type FaceKind,
  type WallView,
} from './walls3d'
import type { WidgetLibrary, WidgetMesh } from './widgets'
import { texts } from './texts'

export type Backend = 'webgpu' | 'webgl'

export interface EngineOptions {
  widgets: WidgetLibrary
  mode?: RenderMode
  /** How far in the past entities are drawn, to interpolate between updates (ms). */
  interpolationDelay?: number
  /** Text of an entity's label; `null` for none. Default: its id. `false` disables labels. */
  labels?: false | ((entity: LiveEntity) => string | null)
  /** Pixels per metre below which labels are hidden, to avoid clutter. */
  labelMinScale?: number
  /** Use WebGL2 even when WebGPU is available. */
  forceWebGL?: boolean
  /** Lower the pixel ratio when frames run over budget (default true). */
  adaptiveResolution?: boolean
  background?: string
  /** Text of the label a link shows under the pointer. Default: its kind and length. */
  linkLabel?: (link: LiveLink) => string
}

/** See `Engine.raycastScene`. */
export interface SceneHit {
  id: string
  point: [number, number, number]
  normal: [number, number, number]
  /** On a wall: the wall it is a run of, the face, and the segment of the run's line it
   * lies along (site metres; iteration 19). */
  wall?: { wall: string; face: FaceKind; along: readonly [Pt, Pt] }
}

/** A face of a wall lit up in 3D (the 3D editor's, iteration 19). */
export interface WallFaceShown {
  wall: string
  face: FaceKind
  /** The wall's segment, as drawn: its chords, site metres. */
  lines: readonly (readonly [Pt, Pt])[]
}

/** The face lit up: a veil of the selection's blue, and its outline. */
const FACE_COLOR = '#1f6feb'

/**
 * The primitive an intersection belongs to: the child of the layer's group it
 * is in (named by the primitive's id), for instanced fixtures the instance's id, and in a
 * merged buffer of the plan the primitive whose vertices were hit.
 */
function primitiveIdOf(root: THREE.Object3D, hit: THREE.Intersection): string | null {
  // A floor's openings in 3D: the opening each instance is part of (iteration 21).
  const own = (hit.object.userData as { ids?: readonly string[] }).ids
  if (own && hit.instanceId !== undefined && !('starts' in hit.object.userData))
    return own[hit.instanceId] ?? null
  if ('starts' in hit.object.userData) {
    const face = hit.faceIndex
    return primitiveAt(
      hit.object,
      hit.index ?? (face === undefined || face === null ? -1 : face * 3),
    )
  }
  let object: THREE.Object3D | null = hit.object
  while (object && object.parent !== root) object = object.parent
  if (!object) return null
  const ids = (object.userData as { ids?: readonly string[] }).ids
  if (ids && hit.instanceId !== undefined) return ids[hit.instanceId] ?? null
  return object.name || null
}

/** The names of the parts a mesh's vertices belong to (`_part`, an index into `names`). */
function partsOf(geometry: THREE.BufferGeometry, names: readonly string[]): string[] {
  const attribute = geometry.getAttribute('_part') as THREE.BufferAttribute | undefined
  if (!attribute) return []
  const found = new Set<number>()
  for (let i = 0; i < attribute.count; i++) found.add(Math.round(attribute.getX(i)))
  return names.filter((_, index) => found.has(index))
}

/** See `Engine.inspect`. */
export interface EngineInspection {
  backend: Backend
  mode: RenderMode
  floor: string | null
  floorsShown: FloorDisplay
  loadedFloors: string[]
  /** Objects of the floors drawn, by primitive kind. */
  primitives: Record<string, number>
  racksWithShelves: number
  shadows: boolean
  /** Entities drawn now. */
  entities: Record<
    string,
    {
      mesh: string | null
      floor: string | null
      base: number
      /** World height it stands at: its floor's, and its own height (a slot's, in a cabinet). */
      z: number
      /** Its model's lowest and highest points above `z` (0 for a flat icon). */
      bottom: number
      height: number
      /** Drawn as its icon, flat, rather than a model. */
      flat: boolean
      /** The widget's parts its mesh has. */
      parts: string[]
    }
  >
  /** Doors, gates and windows of the floors drawn (ADR-0022): how open, and their leaves' colour. */
  openings: Record<string, { kind: string; openness: number; color: string | null }>
  /** The walls of the floors shown in 3D (iteration 19): how they are drawn, their runs, the
   * runs set lower than their top (cut down or low), their meshes, the milliseconds the last
   * cut took, and how many cuts there were. */
  walls: {
    mode: WallView['mode']
    plinth: number
    runs: number
    down: string[]
    meshes: number
    cutMs: number
    cuts: number
  }
  /** The ceilings and rooms' labels of the floors shown in 3D: how many are shown, of how
   * many. */
  rooms: Record<'ceilings' | 'labels', { shown: number; of: number }>
  /** The stairs and ramps of the floors shown in 3D, drawn with their steps or slopes, and
   * their meshes (ADR-0064). */
  flights: { drawn: number; meshes: number }
  /** In 3D, the floors drawn: the current one first, then the others shown. */
  floorsDrawn: string[]
  /** Meshes, lines, points and sprites drawn now: about the draw calls of a frame. */
  objects: number
  /** Entities drawn with a trail now: how many points it has. */
  trails: Record<string, number>
  /** Entities with a route ahead now (ADR-0047), on whatever floor: how many points. */
  routes: Record<string, number>
  /** What the ends of routes say where they leave a floor shown or come onto one (ADR-0067),
   * by entity. */
  routeLabels: Record<string, string[]>
  /** The storage locations drawn (ADR-0040): their cells, and how many of each colour. */
  locations: { cells: number; coloured: Record<string, number> } | null
  /** The locations ringed on request (`map:code`), and the current floor's cells ringed. */
  highlightedLocations: { marks: string[]; ringed: number }
  /** The heatmap on the floor (ADR-0023), if any: its cells with a value, and if it is drawn. */
  heatmap: {
    floor: string
    metric: string
    columns: number
    rows: number
    cells: number
    visible: boolean
    height: number
  } | null
  /** The entity selected, and the one highlighted instead for now (a window hovered). */
  selected: string | null
  highlighted: string | null
  /** Links drawn now: their ends, route, widget and line. */
  links: Record<
    string,
    {
      a: string
      b: string
      origin: string
      kind: string
      floors: string[]
      points: [number, number, number][]
      /** The parts drawn, one by one (in trays when revealed, risers in 3D). */
      routes: { floor: string; points: [number, number, number][]; tray: string | null }[]
      widget: string
      states: string[]
      width: number
      dash: number[]
      color: string
    }
  >
}

export interface EngineEvents extends Record<string, unknown> {
  /** A click: the entity (or else the link) under the pointer, `null` for empty space. */
  pick: {
    entityId: string | null
    linkId?: string | null
    /** A storage location, where there is no entity nor link (ADR-0040). */
    location?: LocationCell | null
    screen: { x: number; y: number }
    site: SitePoint
  }
  /** The entity (or else the link) under the pointer changed. */
  hover: { entityId: string | null; linkId?: string | null }
  /** After every drawn frame: a good moment to move popups (see `project`). */
  frame: { time: number }
  /** Entities were added, updated or removed. */
  entities: EntityChanges
  /** The mode changed: the scene was drawn again (hosts put their overlay scenes back). */
  mode: { mode: RenderMode }
}

/** A pointer event in site metres, for input handlers such as the map editor. */
export interface EngineInput {
  site: SitePoint
  /** Container pixels. */
  screen: { x: number; y: number }
  button: number
  shift: boolean
  alt: boolean
  /** Ctrl or Cmd. */
  mod: boolean
  /** Space is held: handlers leave the gesture to panning. */
  space: boolean
  time: number
}

/**
 * Takes pointer gestures before the engine: `down` returns `true` to own the
 * gesture (its moves and its release), `false` to let the engine pan and pick.
 * `move` also receives hovering moves.
 */
export interface InputHandler {
  down(input: EngineInput): boolean
  move(input: EngineInput): void
  up(input: EngineInput): void
  /** The pointer left the map (what it lit up goes out). */
  leave?(): void
}

interface Drawn extends Footprint {
  floor: string
  groupKey: string | null
  /** World height of the entity's floor level (3D). */
  base: number
  /** World height it is drawn at (its floor's level and its own height). */
  z: number
  /** Its box in 3D, for picking, popups and labels. */
  solid: Solid | null
}

/** Where an entity is to go (its widget's `view2d.route`, ADR-0047), from where it is. */
interface Routed {
  x: number
  y: number
  floor: string
  points: readonly (readonly [number, number])[]
  /** Each point's floor, or `null`: the entity's (empty when none says, ADR-0067). */
  floors: readonly (string | null)[]
}

const DRAG_THRESHOLD = 4
/** Milliseconds of the 2D ⇄ 3D camera move. */
const TRANSITION_MS = 600
/** How often labels are checked against the scene's volumes in 3D (ms). */
const OCCLUSION_MS = 200
/** Metres a floor is taken to be high, to frame a stack of floors. */
const STOREY = 4
/** How often, at most, walls are cut again where the moving camera looks, ms. */
const RECUT_MS = 100
/** How far, in plan, the camera or its target moves before walls are cut again, metres. */
const RECUT_MOVE = 0.05
/** Where the sun shines from: high in the south-west of the plan. */
const SUN = new THREE.Vector3(-40, 80, 30)
const TRAIL_COLOR = '#5b8def'
const ROUTE_COLOR = '#2f6fdb'
const SELECTION_COLOR = '#1f6feb'
/** What the agent in a live view shows (ADR-0072): apart from the selection and alarms. */
const AGENT_COLOR = '#8250df'
/** Width of trails and routes on the screen, pixels, at any zoom. */
const TRAIL_PX = 3
const ROUTE_PX = 3
/** Trail points closer than this on the screen (pixels) are not drawn. */
const TRAIL_STEP_PX = 2

export class Engine {
  readonly model = new EntityModel()
  /** Links between entities, as the server sends them (ADR-0021). */
  readonly links = new LinkModel()
  readonly view = new ViewState()
  private readonly events = new Emitter<EngineEvents>()
  private readonly scene = new THREE.Scene()
  private readonly camera = new THREE.OrthographicCamera()
  private readonly perspective = new THREE.PerspectiveCamera(DEFAULT_FOV, 1, 0.1, 5000)
  private mode: RenderMode
  private orbit: OrbitControls | null = null
  private lights: THREE.Group | null = null
  private shadows = false
  private transition: {
    from: Camera3D
    to: Camera3D
    start: number
    done?: () => void
  } | null = null
  private readonly raycaster = new THREE.Raycaster()
  /** Bounds of each mesh drawn (models and icons), computed once. */
  private readonly meshBounds = new WeakMap<THREE.BufferGeometry, THREE.Box3>()
  /** Opaque volumes of the floors shown, which hide labels behind them in 3D. */
  private occluders: THREE.Object3D[] = []
  private lastOcclusion = 0
  private readonly occluded = new Set<string>()
  /** In 3D, far away: entities drawn with their icons rather than their models. */
  private farIcons = false
  private adaptive: AdaptiveResolution | null = null
  private lastFrame = 0
  private readonly groups = new Map<string, InstanceGroup>()
  private readonly membership = new Map<string, string>()
  private readonly drawn = new Map<string, Drawn>()
  private readonly trails = new Map<string, Trail>()
  /** Where entities are to go, on whatever floor: drawn on the floors shown. */
  private readonly routes = new Map<string, Routed>()
  private readonly routeLabels = new Map<string, CSS2DObject>()
  /** The view's floors' elevations (`setFloorElevations`): which is above which. */
  private elevations: Record<string, number> = {}
  private readonly labels = new Map<string, CSS2DObject>()
  /** The pixels a metre areas' labels were last fitted to (2D). */
  private labelScale = NaN
  /** Trails and routes as strips on the floor (`strips.ts`), rebuilt every 100 ms. */
  private readonly trailStrips: THREE.Mesh
  private readonly routeStrips: THREE.Mesh
  private readonly selection: THREE.Line
  private primitives: PrimitiveLayer | null = null
  private inputHandler: InputHandler | null = null
  private readonly poseOverrides = new Map<string, Pose>()
  private sceneZones: DragZone[] = []
  private readonly overlayScenes = new Map<string, PrimitiveLayer>()
  private sceneBounds: FloorScene['bounds'] | null = null
  private currentScene: FloorScene | null = null
  /** Every floor scene given so far, the current one included, by floor id. */
  private readonly floorScenes = new Map<string, FloorScene>()
  /** Other floors drawn in 3D, when more than the current one is shown. */
  private readonly otherFloors = new Map<string, PrimitiveLayer>()
  private floorDisplay: FloorDisplay = 'current'
  /** Other floors drawn as translucent ghosts (the 3D editor). */
  private ghosts = false
  /** How walls are drawn in 3D: whole, cut down or low (iteration 19). */
  private walls: WallView = DEFAULT_WALLS
  /** Where the camera looked, and when, as walls were last cut down. */
  private cutFrom: { eye: Eye | null; at: number } = { eye: null, at: -Infinity }
  /** Milliseconds the walls took to be cut down again last time, and how many times they
   * were (`inspect`). */
  private cutMs = 0
  private cuts = 0
  private ghostMaterials: { surface: THREE.NodeMaterial; line: THREE.Material } | null = null
  private faceShown: WallFaceShown | null = null
  private faceKey: string | null = null
  private faceObject: THREE.Group | null = null
  private faceMaterials: { veil: THREE.Material; line: THREE.Material } | null = null
  private bases = new Map<string, number>()
  private layerSelection: LayerSelection | null = null
  private sceneOpacity = 1
  private floor: string | null = null
  private selected: string | null = null
  /**
   * Ringed instead of the selection for now: the entity of a window under the pointer, or
   * one a host page points at (in a colour of its own).
   */
  private highlighted: string | null = null
  private highlightColor = SELECTION_COLOR
  private hovered: string | null = null
  private hoveredLink: string | null = null
  private selectedLink: string | null = null
  private readonly linkLayer: LinkLayer
  private linkLabel: CSS2DObject | null = null
  /** Containers' badges: how many entities they hold, coloured by the worst severity. */
  private readonly badges = new Map<string, { object: CSS2DObject; badge: Badge }>()
  private fitted = false
  private viewport: Viewport = { width: 1, height: 1 }
  private readonly cleanups: (() => void)[] = []
  private unwatchWidgets: (() => void) | null = null
  private lastTrailUpdate = 0
  /** Data time per clock time (a replay's speed). */
  private timeScale = 1
  private heatmapLayer: HeatmapLayer | null = null
  private locationLayer: LocationLayer | null = null
  /** The locations ringed on request (`highlightLocations`), and their rings when drawn. */
  private locationMarks: LocationMark[] = []
  private locationRing: THREE.Group | null = null
  /** What the agent shows: a ring following each entity, the outline of each zone. */
  private readonly shownRings = new Map<string, THREE.Line>()
  private shownZoneIds: string[] = []
  private shownOutlines: THREE.Group | null = null
  private locationOccupancy: OccupancyOf | null = null
  private trailBuffer = new Float32Array(256 * PIECE_FLOATS)
  /** Each trail point's world height, by its index in its trail (`updateTrails`). */
  private trailHeights = new Float64Array(256)
  /** A floor's elevation, from its scene or, not loaded, from the view's floors
   * (`setFloorElevations`): entities between floors move on the absolute height (ADR-0065),
   * never jumping from one floor's map to another's (ADR-0068). */
  private readonly elevationOf = (floor: string): number | undefined =>
    this.floorScenes.get(floor)?.floor.elevation ?? this.elevations[floor]
  private routeBuffer = new Float32Array(64 * PIECE_FLOATS)

  private constructor(
    private readonly container: HTMLElement,
    private readonly renderer: THREE.WebGPURenderer,
    private readonly labelRenderer: CSS2DRenderer,
    private readonly options: EngineOptions,
    readonly backend: Backend,
  ) {
    this.scene.background = new THREE.Color(options.background ?? '#f4f5f7')
    this.linkLayer = new LinkLayer()
    this.watchWidgets()
    this.mode = options.mode ?? '2d'
    this.camera.up.set(0, 0, -1) // site +y is up on the screen
    this.trailStrips = new THREE.Mesh(
      stripsGeometry(this.trailBuffer),
      stripMaterial(TRAIL_COLOR, 0.6),
    )
    this.trailStrips.renderOrder = ENTITY_ORDER - 1
    this.trailStrips.frustumCulled = false
    this.routeStrips = new THREE.Mesh(
      stripsGeometry(this.routeBuffer),
      stripMaterial(ROUTE_COLOR, 0.9),
    )
    this.routeStrips.renderOrder = ENTITY_ORDER - 1
    this.routeStrips.frustumCulled = false
    // WebGPURenderer has no LineLoop: closed shapes repeat their first point.
    this.selection = new THREE.Line(
      circle(1, 48),
      new THREE.LineBasicNodeMaterial({
        color: new THREE.Color(SELECTION_COLOR),
        depthTest: false,
        depthWrite: false,
        transparent: true,
      }),
    )
    this.selection.renderOrder = ENTITY_ORDER + 1
    this.selection.visible = false
    this.scene.add(this.trailStrips, this.routeStrips, this.selection, this.linkLayer.group)
  }

  static async create(container: HTMLElement, options: EngineOptions): Promise<Engine> {
    const renderer = new THREE.WebGPURenderer({
      antialias: true,
      forceWebGL: options.forceWebGL ?? false,
    })
    await renderer.init()
    renderer.setPixelRatio(globalThis.devicePixelRatio ?? 1)
    renderer.domElement.style.display = 'block'
    renderer.domElement.style.touchAction = 'none'
    const labelRenderer = new CSS2DRenderer()
    Object.assign(labelRenderer.domElement.style, {
      position: 'absolute',
      inset: '0',
      pointerEvents: 'none',
    })
    if (getComputedStyle(container).position === 'static') container.style.position = 'relative'
    container.append(renderer.domElement, labelRenderer.domElement)
    const backend: Backend = (renderer.backend as { isWebGPUBackend?: boolean }).isWebGPUBackend
      ? 'webgpu'
      : 'webgl'
    const engine = new Engine(container, renderer, labelRenderer, options, backend)
    if (options.adaptiveResolution ?? true) {
      engine.adaptive = new AdaptiveResolution({ max: globalThis.devicePixelRatio ?? 1, min: 1 })
    }
    engine.listen()
    engine.resize()
    if (engine.mode === '3d') {
      engine.mode = '2d'
      engine.setMode('3d', false)
    }
    renderer.setAnimationLoop((time) => engine.frame(time))
    return engine
  }

  on<K extends keyof EngineEvents>(
    event: K,
    listener: (payload: EngineEvents[K]) => void,
  ): () => void {
    return this.events.on(event, listener)
  }

  // --- the floor scene ---------------------------------------------------------------

  /** Draw a floor; entities on other floors are not shown. The first scene is fitted to the screen. */
  loadScene(scene: FloorScene): void {
    if (this.primitives) {
      this.scene.remove(this.primitives.group)
      this.primitives.dispose()
    }
    this.primitives = createPrimitiveRenderer(this.mode, this.options.widgets).build(scene)
    this.primitives.setLayers(this.layerSelection)
    this.primitives.setScale?.(this.view.scale)
    this.primitives.setWalls?.(this.walls, this.eye())
    if (this.sceneOpacity < 1) fade(this.primitives.group, this.sceneOpacity)
    this.scene.add(this.primitives.group)
    this.currentScene = scene
    this.floorScenes.set(scene.floor.id, scene)
    this.sceneBounds = scene.bounds
    this.sceneZones = scene.primitives.flatMap((p) =>
      p.type === 'polygon' && p.kind === 'zone'
        ? [
            {
              id: p.id,
              type: String(p.properties.type ?? 'zone'),
              rings: [p.shape, ...p.holes] as unknown as Point[][],
            },
          ]
        : [],
    )
    const floorChanged = this.floor !== scene.floor.id
    this.floor = scene.floor.id
    this.layoutFloors()
    this.placeLocations()
    this.placeShownZones()
    if (!this.fitted || (floorChanged && this.floorDisplay === 'current')) this.fit()
    else if (floorChanged && this.mode === '3d') this.lookAtFloor()
    for (const id of this.model.entities.keys()) this.sync(id)
    this.drawFace()
  }

  /**
   * Another floor of the view, drawn in 3D when more than the current floor is
   * shown (`setFloorDisplay`); in 2D only the current floor is ever drawn.
   */
  addFloorScene(scene: FloorScene): void {
    if (scene.floor.id === this.floor) return
    this.floorScenes.set(scene.floor.id, scene)
    this.layoutFloors()
    for (const id of this.model.entities.keys()) this.sync(id)
  }

  /** The scene of the floor shown (walls, racks... to pick from). */
  get floorScene(): FloorScene | null {
    return this.currentScene
  }

  /** A floor's scene, if given (`loadScene`, `addFloorScene`). */
  sceneOf(floor: string): FloorScene | undefined {
    return this.floorScenes.get(floor)
  }

  /** The floors given so far (loaded scenes), by id. */
  get loadedFloors(): readonly string[] {
    return [...this.floorScenes.keys()]
  }

  /**
   * The view's floors' elevations (its `elevations`), metres: which is above which, for
   * the ends of routes that go from one to another (ADR-0067). Floors whose scenes the
   * engine has say their own.
   */
  setFloorElevations(elevations: Readonly<Record<string, number | undefined>>): void {
    this.elevations = {}
    for (const [floor, elevation] of Object.entries(elevations)) {
      if (elevation !== undefined) this.elevations[floor] = elevation
    }
  }

  /** In 3D: the current floor only, every loaded floor, or those pulled apart. */
  setFloorDisplay(display: FloorDisplay): void {
    if (display === this.floorDisplay) return
    this.floorDisplay = display
    this.layoutFloors()
    for (const id of this.model.entities.keys()) this.sync(id)
    if (this.mode !== '3d') return
    // With the floors below, the current one is still the one looked at.
    if (display === 'current' || display === 'below') this.lookAtFloor()
    else this.frameFloors()
  }

  /** In 3D, move the camera back to see the whole stack of floors shown. */
  private frameFloors(): void {
    const bounds = this.sceneBounds
    if (!bounds) return
    const shown = [...this.otherFloors.keys(), this.floor ?? '']
    const bases = shown.map((id) => this.floorBase(id))
    const bottom = Math.min(...bases)
    // Up to the top of the highest storey: its height, else a storey's of 4 m.
    const top = Math.max(
      ...shown.map((id) => this.floorBase(id) + (this.floorScenes.get(id)?.floor.height ?? STOREY)),
    )
    const center = {
      x: (bounds.min[0] + bounds.max[0]) / 2,
      y: (bounds.min[1] + bounds.max[1]) / 2,
    }
    const across = Math.max(bounds.max[0] - bounds.min[0], bounds.max[1] - bounds.min[1])
    const camera = oblique(
      topDown(
        center,
        Math.max(across, top - bottom) * 1.4,
        (bottom + top) / 2,
        DEFAULT_FOV,
        this.view.rotation,
      ),
    )
    this.setCamera3D(camera, true)
  }

  get floorsShown(): FloorDisplay {
    return this.floorDisplay
  }

  /**
   * In 3D, how the walls of the floors shown are drawn (iteration 19): whole (`high`), cut
   * down to the plinth where the camera looks into a building (`cut`), or all down (`low`);
   * walls that say so are never cut down, or always down when walls are cut.
   */
  setWalls(walls: Partial<WallView>): void {
    this.walls = { ...this.walls, ...walls }
    this.cutWalls(performance.now())
  }

  /** The walls of the floors shown put where `walls` says, going there from `now` (ms) on. */
  private cutWalls(now: number): void {
    const eye = this.eye()
    const started = performance.now()
    for (const layer of this.wallLayers()) layer.setWalls?.(this.walls, eye, now)
    this.cutMs = performance.now() - started
    this.cuts++
    this.cutFrom = { eye, at: now }
  }

  /**
   * In 3D, walls cut down again where the camera looks as it moves (at most every
   * `RECUT_MS`), and those going up or down moved on.
   */
  private followWalls(now: number): void {
    if (this.walls.mode === 'cut' && now - this.cutFrom.at >= RECUT_MS) {
      const eye = this.eye()
      const last = this.cutFrom.eye
      const moved = (a: Pt, b: Pt) => Math.hypot(a[0] - b[0], a[1] - b[1]) > RECUT_MOVE
      if (eye && (!last || moved(eye.camera, last.camera) || moved(eye.target, last.target)))
        this.cutWalls(now)
    }
    for (const layer of this.wallLayers()) layer.stepWalls?.(now)
  }

  /**
   * In 3D, the current floor's room labels (and its sketch's, in the editor) shown where
   * they are on the screen, fit their room and no wall stands between them and the camera.
   * Those of other floors stay hidden.
   */
  private placeRoomLabels(): void {
    const base = this.floorBase(this.floor)
    const camera = this.perspective.position
    const world = (p: readonly number[]) =>
      new THREE.Vector3(...siteToWorld(p[0]!, p[1]!, (p[2] ?? 0) + base))
    const eye: LabelEye = {
      camera: [camera.x, -camera.z, camera.y - base],
      inView: (p) => {
        const at = world(p).project(this.perspective)
        return Math.abs(at.x) <= 1 && Math.abs(at.y) <= 1 && at.z < 1
      },
      scaleAt: (p) =>
        this.viewport.height /
        (2 * world(p).distanceTo(camera) * Math.tan((this.perspective.fov * Math.PI) / 360)),
    }
    for (const layer of [this.primitives, ...this.overlayScenes.values()]) layer?.setEye?.(eye)
  }

  /** The layers that have walls: the current floor's, the others shown, the overlays. */
  private wallLayers(): PrimitiveLayer[] {
    return [
      ...(this.primitives ? [this.primitives] : []),
      ...this.otherFloors.values(),
      ...this.overlayScenes.values(),
    ]
  }

  /** In 3D, the camera and its target in plan (site metres); `null` in 2D. */
  private eye(): Eye | null {
    if (this.mode !== '3d') return null
    const camera = this.perspective.position
    const target = this.orbit?.target ?? new THREE.Vector3()
    return { camera: [camera.x, -camera.z], target: [target.x, -target.z] }
  }

  get wallsShown(): WallView {
    return this.walls
  }

  /** Stack the floors, and draw the other floors that are shown (3D). */
  private layoutFloors(): void {
    const levels = [...this.floorScenes.values()].map((s) => ({
      id: s.floor.id,
      elevation: s.floor.elevation,
    }))
    this.bases = floorBases(levels, this.floorDisplay)
    const height = this.floorBase(this.floor)
    if (this.primitives) this.primitives.group.position.y = height
    for (const layer of this.overlayScenes.values()) layer.group.position.y = height
    if (this.locationLayer) this.locationLayer.group.position.y = height
    this.placeHeatmap()
    for (const [id, layer] of this.otherFloors) {
      this.scene.remove(layer.group)
      layer.dispose()
      this.otherFloors.delete(id)
    }
    if (this.mode === '3d' && this.floorDisplay !== 'current') {
      for (const [id, scene] of this.floorScenes) {
        if (id === this.floor || !this.shown(id)) continue
        const layer = createPrimitiveRenderer('3d', this.options.widgets).build(scene)
        layer.setLayers(this.layerSelection)
        layer.setWalls?.(this.walls, this.eye())
        layer.group.position.y = this.floorBase(id)
        if (this.ghosts) {
          this.ghostify(layer.group)
          layer.openings?.ghost()
        }
        this.otherFloors.set(id, layer)
        this.scene.add(layer.group)
      }
    }
    this.collectOccluders()
    this.fitSun()
  }

  /**
   * The opaque, non-instanced meshes of the floors shown (racks, slabs) but their walls,
   * which `checkLabel` tests in plan: a ray against their every triangle, a label at a
   * time, took the frame (iteration 20).
   */
  private collectOccluders(): void {
    const found: THREE.Object3D[] = []
    const groups = [this.primitives?.group, ...[...this.otherFloors.values()].map((l) => l.group)]
    for (const group of groups) {
      group?.traverse((object) => {
        if (!(object instanceof THREE.Mesh) || object instanceof THREE.InstancedMesh) return
        if (object.userData.ceiling) return // seen from below only (iteration 19)
        if (isWallBatch(object)) return
        const material = object.material as THREE.Material
        if (!material.transparent) found.push(object)
      })
    }
    this.occluders = this.mode === '3d' ? found : []
    this.occluded.clear()
  }

  /**
   * Draw the other floors shown as translucent ghosts (the 3D editor: the floor
   * edited is solid, the others only show where things are).
   */
  setGhosts(on: boolean): void {
    if (on === this.ghosts) return
    this.ghosts = on
    this.layoutFloors()
  }

  private ghostify(group: THREE.Object3D): void {
    this.ghostMaterials ??= {
      surface: new THREE.MeshBasicNodeMaterial({
        color: new THREE.Color('#8a8f98'),
        transparent: true,
        opacity: 0.15,
        depthWrite: false,
        side: THREE.DoubleSide,
      }),
      line: new THREE.LineBasicNodeMaterial({
        color: new THREE.Color('#8a8f98'),
        transparent: true,
        opacity: 0.4,
        depthWrite: false,
      }),
    }
    const { surface, line } = this.ghostMaterials
    group.traverse((object) => {
      if (object instanceof THREE.Line) {
        object.material = line
        // Ghosts' walls go down with no outline of what is cut off: they only show where.
        if (object.userData.outline) object.visible = false
      } else if (object instanceof THREE.Mesh) {
        object.material = cutLike(object, surface)
        object.castShadow = false
        // A ceiling, seen from below only, would be a ghost seen from anywhere.
        if (object.userData.ceiling) {
          object.userData.ghost = true
          object.visible = false
        }
      }
    })
  }

  /** World height of a floor's level: its elevation in 3D (pulled apart when exploded), 0 in 2D. */
  private floorBase(floor: string | null): number {
    if (this.mode !== '3d' || floor === null) return 0
    return this.bases.get(floor) ?? this.floorScenes.get(floor)?.floor.elevation ?? 0
  }

  /** Whether a floor's entities are drawn. */
  private shown(floor: string): boolean {
    if (this.mode !== '3d') return floor === this.floor
    const elevations = new Map([...this.floorScenes].map(([id, s]) => [id, s.floor.elevation]))
    return floorShown(
      floor,
      this.floor,
      this.floorDisplay,
      new Set(this.floorScenes.keys()),
      elevations,
    )
  }

  /** Move the 3D camera's target to the current floor, keeping its angle and distance. */
  private lookAtFloor(): void {
    const camera = this.camera3D()
    const height = this.floorBase(this.floor) - camera.target[2]
    this.setCamera3D(
      {
        position: [camera.position[0], camera.position[1], camera.position[2] + height],
        target: [camera.target[0], camera.target[1], camera.target[2] + height],
        fov: camera.fov,
      },
      true,
    )
  }

  /**
   * Draw with another widget library (the server's widgets changed): fixtures and
   * entities are drawn again with it, the view stays where it is.
   */
  setWidgets(widgets: WidgetLibrary): void {
    this.options.widgets = widgets
    this.watchWidgets()
    this.resetGroups()
    if (this.currentScene) this.loadScene(this.currentScene)
    else for (const id of this.model.entities.keys()) this.sync(id)
  }

  /** Draw again the entities of a widget whose procedural variant has just arrived. */
  private watchWidgets(): void {
    this.unwatchWidgets?.()
    this.unwatchWidgets = this.options.widgets.watch((widget) => {
      for (const [id, { entity }] of this.model.entities) {
        if (entity.widget.widget === widget) this.sync(id)
      }
    })
  }

  /** Forget every instance group: entities are put in new ones at their next sync. */
  private resetGroups(): void {
    for (const group of this.groups.values()) {
      this.scene.remove(group.root)
      group.dispose()
    }
    this.groups.clear()
    this.membership.clear()
  }

  /** The zones of the floor shown, for dragging constraints. */
  get zones(): readonly DragZone[] {
    return this.sceneZones
  }

  /** The floor shown, if any. */
  get floorId(): string | null {
    return this.floor
  }

  /** Where an entity is drawn now (site metres and heading), if it is. */
  drawnPose(id: string): { x: number; y: number; theta: number } | undefined {
    const drawn = this.drawn.get(id)
    return drawn && { x: drawn.x, y: drawn.y, theta: drawn.theta }
  }

  /** Draw an entity at `pose` instead of where its data puts it (a drag); `null` to stop. */
  setPoseOverride(id: string, pose: Pose | null): void {
    if (pose) this.poseOverrides.set(id, pose)
    else this.poseOverrides.delete(id)
  }

  /** The entity selected (its ring and popup), if any. */
  get selectedId(): string | null {
    return this.selected
  }

  /** A click at a container pixel, as if the user clicked there (for input handlers). */
  pickAt(x: number, y: number): void {
    const entityId = this.entityAt(x, y)
    const linkId = entityId ? null : this.linkAt(x, y)
    this.events.emit('pick', {
      entityId,
      linkId,
      location: entityId || linkId ? null : this.locationAt(x, y),
      screen: { x, y },
      site: this.screenToSite(x, y),
    })
  }

  /** Route pointer gestures to a handler (the map editor), or back to panning with `null`. */
  setInputHandler(handler: InputHandler | null): void {
    this.inputHandler = handler
  }

  /**
   * Draw more primitives over the floor scene (the sketch being edited), under
   * `name`; `null` removes them. They stack with the scene by `draw_order`.
   */
  setOverlayScene(
    name: string,
    scene: FloorScene | null,
    layers: LayerSelection | null = null,
  ): void {
    const current = this.overlayScenes.get(name)
    if (current) {
      this.scene.remove(current.group)
      current.dispose()
      this.overlayScenes.delete(name)
    }
    if (!scene) return
    const layer = createPrimitiveRenderer(this.mode, this.options.widgets).build(scene)
    layer.setLayers(layers)
    layer.setScale?.(this.view.scale)
    layer.setWalls?.(this.walls, this.eye())
    layer.group.position.y = this.floorBase(this.floor) // on the current floor
    this.overlayScenes.set(name, layer)
    this.scene.add(layer.group)
    this.drawFace()
  }

  /**
   * In 3D, light up a face of a wall of the floor or of its sketch (the 3D editor's pointer
   * over a selected wall, iteration 19); `null` puts it out. It follows the walls as they
   * are drawn again.
   */
  showFace(face: WallFaceShown | null): void {
    const key = face ? JSON.stringify(face) : null
    if (key === this.faceKey) return
    this.faceKey = key
    this.faceShown = face
    this.drawFace()
  }

  private drawFace(): void {
    if (this.faceObject) {
      this.scene.remove(this.faceObject)
      this.faceObject.traverse((o) => {
        if (o instanceof THREE.Mesh || o instanceof THREE.LineSegments) o.geometry.dispose()
      })
      this.faceObject = null
    }
    const face = this.faceShown
    if (!face || this.mode !== '3d') return
    const positions: number[] = []
    for (const layer of [
      ...this.overlayScenes.values(),
      ...(this.primitives ? [this.primitives] : []),
    ])
      layer.group.traverse((object) => {
        if (!(object instanceof THREE.Mesh)) return
        for (const v of faceTriangles(object, face.wall, face.face, face.lines)) positions.push(v)
      })
    if (!positions.length) return
    this.faceMaterials ??= {
      veil: new THREE.MeshBasicNodeMaterial({
        color: new THREE.Color(FACE_COLOR),
        transparent: true,
        opacity: 0.25,
        depthWrite: false,
        side: THREE.DoubleSide,
        polygonOffset: true,
        polygonOffsetFactor: -2,
        polygonOffsetUnits: -2,
      }),
      line: new THREE.LineBasicNodeMaterial({ color: new THREE.Color(FACE_COLOR) }),
    }
    const geometry = new THREE.BufferGeometry()
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
    const veil = new THREE.Mesh(geometry, this.faceMaterials.veil)
    const outline = new THREE.LineSegments(
      new THREE.EdgesGeometry(geometry, 10),
      this.faceMaterials.line,
    )
    veil.renderOrder = outline.renderOrder = 10 // over the wall it is on
    veil.raycast = outline.raycast = () => {} // never picked
    const group = new THREE.Group()
    group.name = 'face'
    group.add(veil, outline)
    this.scene.add(group)
    this.faceObject = group
  }

  /** Draw something above the scene and the entities (the editor overlay). */
  addOverlay(object: THREE.Object3D): void {
    this.scene.add(object)
  }

  removeOverlay(object: THREE.Object3D): void {
    this.scene.remove(object)
  }

  /**
   * How opaque the floor's scene is drawn, 1 by default: the editor fades the drawings to
   * trace over them (iteration 15). Overlays, entities and other floors keep theirs.
   */
  setSceneOpacity(opacity: number): void {
    this.sceneOpacity = Math.max(0, Math.min(1, opacity))
    if (this.primitives) fade(this.primitives.group, this.sceneOpacity)
  }

  /** Which layers to draw (a view's `layers`). */
  setLayers(selection: LayerSelection | null): void {
    this.layerSelection = selection
    this.primitives?.setLayers(selection)
    for (const layer of this.otherFloors.values()) layer.setLayers(selection)
  }

  /** The part of the site the 2D view shows, in site metres; `null` in 3D. */
  shownArea(): { min: [number, number]; max: [number, number] } | null {
    if (this.mode === '3d') return null
    const { width, height } = this.viewport
    const corners = [
      [0, 0],
      [width, 0],
      [0, height],
      [width, height],
    ].map(([x, y]) => this.view.screenToSite(x!, y!, this.viewport))
    const xs = corners.map((c) => c.x)
    const ys = corners.map((c) => c.y)
    return { min: [Math.min(...xs), Math.min(...ys)], max: [Math.max(...xs), Math.max(...ys)] }
  }

  fit(): void {
    if (!this.sceneBounds) return
    this.view.fit(this.sceneBounds, this.viewport)
    this.fitted = true
    if (this.mode === '3d') this.applyCamera3D(oblique(this.topDownCamera()))
  }

  // --- 2D and 3D -----------------------------------------------------------------------------

  /** The mode drawn now. */
  get renderMode(): RenderMode {
    return this.mode
  }

  /**
   * Switch between 2D and 3D. The camera moves from what the 2D view shows to
   * an oblique 3D view (or back to it), unless `animate` is false.
   */
  setMode(mode: RenderMode, animate = true): void {
    if (mode === this.mode && !this.transition) return
    const duration = animate ? TRANSITION_MS : 0
    if (mode === '3d') {
      const from = this.topDownCamera()
      this.enter3D()
      this.applyCamera3D(from)
      this.moveCamera(from, oblique(from), duration)
    } else {
      const from = this.camera3D()
      const to = straightDown(from, this.view.rotation) // the 2D view turned as before
      this.moveCamera(from, to, duration, () => {
        this.view.center = { x: to.target[0], y: to.target[1] }
        this.view.scale = scaleOf(to, this.viewport.height)
        this.leave3D()
      })
    }
  }

  /**
   * Turn the view: the site by `rotation` radians counter-clockwise on the screen, `0`
   * drawing its `+y` up, `-north` drawing north up (ADR-0059). Coordinates do not change;
   * in 3D the camera turns around what it looks at.
   */
  turn(rotation: number): void {
    this.view.rotation = Math.atan2(Math.sin(rotation), Math.cos(rotation))
    if (this.mode === '3d') this.setCamera3D(oblique(this.topDownCamera()), true)
  }

  /** Where geographic north is on the plan (the scene's), radians from `+y`; `null`: unknown. */
  get north(): number | null {
    return this.currentScene?.north ?? null
  }

  /** Which way north points on the screen now, radians counter-clockwise from up: what a
   * compass shows. In 3D, from the camera's heading. `null` when north is unknown. */
  northOnScreen(): number | null {
    const north = this.north
    if (north === null) return null
    const turned = this.mode === '3d' ? heading(this.camera3D()) : this.view.rotation
    return Math.atan2(Math.sin(north + turned), Math.cos(north + turned))
  }

  /** The 3D camera, in site coordinates (also while in 2D: the top-down camera). */
  camera3D(): Camera3D {
    if (this.mode !== '3d') return this.topDownCamera()
    const p = this.perspective.position
    const t = this.orbit?.target ?? new THREE.Vector3()
    return { position: [p.x, -p.z, p.y], target: [t.x, -t.z, t.y], fov: this.perspective.fov }
  }

  /** Put the 3D camera there (in 3D mode), animated or not. */
  setCamera3D(camera: Camera3D, animate = false): void {
    if (this.mode !== '3d') return
    this.moveCamera(this.camera3D(), camera, animate ? TRANSITION_MS : 0)
  }

  /** Shadows of the 3D scene (off by default: they double the work). */
  setShadows(on: boolean): void {
    this.shadows = on
    this.renderer.shadowMap.enabled = on
    const sun = this.lights?.getObjectByName('sun') as THREE.DirectionalLight | undefined
    if (sun) sun.castShadow = on
    this.fitSun()
  }

  /**
   * The sun over the scene shown: its shadows' box around the floor's bounds, so that the
   * whole floor has its shadows (by default, three.js's box is 10 m across the origin).
   */
  private fitSun(): void {
    const sun = this.lights?.getObjectByName('sun') as THREE.DirectionalLight | undefined
    const bounds = this.sceneBounds
    if (!sun || !bounds) return
    const across = Math.hypot(bounds.max[0] - bounds.min[0], bounds.max[1] - bounds.min[1])
    const radius = across / 2 + STOREY
    const center = new THREE.Vector3(
      ...siteToWorld(
        (bounds.min[0] + bounds.max[0]) / 2,
        (bounds.min[1] + bounds.max[1]) / 2,
        this.floorBase(this.floor),
      ),
    )
    sun.target.position.copy(center)
    sun.position.copy(center).add(SUN.clone().setLength(radius * 2))
    const box = sun.shadow.camera
    box.left = box.bottom = -radius
    box.right = box.top = radius
    box.near = 0.1
    box.far = radius * 4
    box.updateProjectionMatrix()
  }

  private topDownCamera(): Camera3D {
    const elevation = this.mode === '3d' ? this.floorBase(this.floor) : 0
    return topDown(
      this.view.center,
      this.viewport.height / this.view.scale,
      elevation,
      DEFAULT_FOV,
      this.view.rotation,
    )
  }

  private enter3D(): void {
    this.mode = '3d'
    // Trails and routes lie on the floor: in 3D, walls and racks hide them.
    ;(this.trailStrips.material as THREE.Material).depthTest = true
    ;(this.routeStrips.material as THREE.Material).depthTest = true
    if (!this.lights) {
      const lights = new THREE.Group()
      lights.add(new THREE.HemisphereLight('#ffffff', '#8a8f98', 1.6))
      const sun = new THREE.DirectionalLight('#ffffff', 1.4)
      sun.name = 'sun'
      sun.position.copy(SUN)
      sun.shadow.mapSize.set(2048, 2048)
      lights.add(sun, sun.target)
      this.lights = lights
    }
    this.scene.add(this.lights)
    this.setShadows(this.shadows)
    if (!this.orbit) {
      const orbit = new OrbitControls(this.perspective, this.renderer.domElement)
      orbit.enableDamping = true
      orbit.zoomToCursor = true
      orbit.screenSpacePanning = false // pan along the floor
      orbit.maxPolarAngle = Math.PI / 2 - 0.05 // never below the floor
      orbit.minDistance = 1
      orbit.maxDistance = 2000
      this.orbit = orbit
    }
    this.rebuildScene()
    this.events.emit('mode', { mode: '3d' })
  }

  private leave3D(): void {
    this.mode = '2d'
    ;(this.trailStrips.material as THREE.Material).depthTest = false
    ;(this.routeStrips.material as THREE.Material).depthTest = false
    if (this.lights) this.scene.remove(this.lights)
    this.orbit?.dispose()
    this.orbit = null
    this.rebuildScene()
    this.events.emit('mode', { mode: '2d' })
  }

  /** Draw the floor and the entities again with the current mode's renderer and meshes. */
  private rebuildScene(): void {
    this.resetGroups()
    if (this.currentScene) this.loadScene(this.currentScene)
    else {
      this.layoutFloors()
      for (const id of this.model.entities.keys()) this.sync(id)
    }
    for (const [name, layer] of this.overlayScenes) {
      this.scene.remove(layer.group)
      layer.dispose()
      this.overlayScenes.delete(name)
    }
    this.setHeatmap(this.heatmapLayer?.heatmap ?? null) // with the mode's depth test
  }

  // --- storage locations ---------------------------------------------------------------------

  /**
   * Show the current floor's storage locations, coloured by `occupancy` (ADR-0040): its
   * racks' slots with codes and the locations drawn by hand; `null` hides them.
   */
  setLocations(occupancy: OccupancyOf | null): void {
    this.locationOccupancy = occupancy
    this.placeLocations()
  }

  /** Their states changed: colour them again. */
  updateLocations(): void {
    if (this.locationLayer && this.locationOccupancy)
      this.locationLayer.colour(this.locationOccupancy)
  }

  /** The storage location under a container pixel: a slot in 3D, a column of slots in 2D. */
  locationAt(x: number, y: number): LocationCell | null {
    const layer = this.locationLayer
    if (!layer) return null
    if (this.mode === '3d') {
      this.raycaster.setFromCamera(this.ndc(x, y), this.perspective)
      return layer.cellOnRay(this.raycaster)
    }
    const site = this.screenToSite(x, y)
    return layer.cellAt(site.x, site.y)
  }

  /**
   * Ring a storage location (ADR-0040), shown by occupancy or not, or none (`null`): its cell
   * on the current floor, if the floor has it. It stays ringed across modes, while on that
   * floor.
   */
  highlightLocation(map: string | null, code = ''): LocationCell | null {
    return this.highlightLocations(map !== null && code ? [{ map, code }] : [])[0] ?? null
  }

  /** Ring these storage locations (none: stop); the current floor's cells that hold them. */
  highlightLocations(marks: readonly LocationMark[]): LocationCell[] {
    this.locationMarks = [...marks]
    return this.placeLocationMarks()
  }

  /**
   * Mark what the agent in a live view speaks of (ADR-0072): a ring around each of these
   * entities, which follows it, and the outline of each of these zones where the floor
   * shown has them; nothing: stop.
   */
  markShown(entities: readonly string[], zones: readonly string[] = []): void {
    for (const ring of this.shownRings.values()) {
      this.scene.remove(ring)
      ;(ring.material as THREE.Material).dispose() // the circle is the selection's
    }
    this.shownRings.clear()
    for (const id of new Set(entities)) {
      const ring = new THREE.Line(
        this.selection.geometry,
        new THREE.LineBasicNodeMaterial({
          color: new THREE.Color(AGENT_COLOR),
          depthTest: false,
          depthWrite: false,
          transparent: true,
        }),
      )
      ring.renderOrder = ENTITY_ORDER + 1
      ring.visible = false
      this.shownRings.set(id, ring)
      this.scene.add(ring)
    }
    this.shownZoneIds = [...new Set(zones)]
    this.placeShownZones()
  }

  /** The entities and zones marked (`markShown`) that the floor shown has. */
  get marked(): { entities: string[]; zones: string[] } {
    const here = new Set(this.sceneZones.map((z) => z.id))
    return {
      entities: [...this.shownRings.keys()].filter(
        (id) => this.drawn.get(id)?.floor === this.floor,
      ),
      zones: this.shownZoneIds.filter((id) => here.has(id)),
    }
  }

  /** Where what is marked lies on the floor shown, in the site's metres, to frame it. */
  shownBounds(): FloorScene['bounds'] | null {
    const xs: number[] = []
    const ys: number[] = []
    const { entities, zones } = this.marked
    for (const id of entities) {
      const drawn = this.drawn.get(id)!
      const reach = Math.max(drawn.length, drawn.width) / 2
      xs.push(drawn.x - reach, drawn.x + reach)
      ys.push(drawn.y - reach, drawn.y + reach)
    }
    const wanted = new Set(zones)
    for (const zone of this.sceneZones)
      if (wanted.has(zone.id))
        for (const point of zone.rings[0] ?? []) {
          xs.push(point[0])
          ys.push(point[1])
        }
    if (!xs.length) return null
    return { min: [Math.min(...xs), Math.min(...ys)], max: [Math.max(...xs), Math.max(...ys)] }
  }

  private placeShownZones(): void {
    if (this.shownOutlines) {
      this.scene.remove(this.shownOutlines)
      this.shownOutlines.traverse((part) => {
        if (part instanceof THREE.Mesh) {
          part.geometry.dispose()
          ;(part.material as THREE.Material).dispose()
        }
      })
      this.shownOutlines = null
    }
    const wanted = new Set(this.shownZoneIds)
    const zones = this.sceneZones.filter((z) => wanted.has(z.id))
    if (!zones.length) return
    const group = new THREE.Group()
    group.name = 'agent-shown'
    // A band some pixels wide at the scale shown: a line would hide in the zone's own edge.
    const width = Math.max(0.15, 4 / this.view.scale)
    for (const zone of zones) {
      const ring = zone.rings[0] ?? []
      if (ring.length < 2) continue
      const geometry = new THREE.BufferGeometry()
      geometry.setAttribute(
        'position',
        new THREE.Float32BufferAttribute(ribbon(ring, width, true), 3),
      )
      geometry.translate(0, 0.04, 0)
      const outline = new THREE.Mesh(
        geometry,
        new THREE.MeshBasicMaterial({
          color: AGENT_COLOR,
          transparent: true,
          opacity: 0.9,
          depthTest: false,
          depthWrite: false,
          side: THREE.DoubleSide,
        }),
      )
      outline.renderOrder = ENTITY_ORDER + 1
      group.add(outline)
    }
    group.position.y = this.floorBase(this.floor)
    this.shownOutlines = group
    this.scene.add(group)
  }

  private placeLocationMarks(): LocationCell[] {
    if (this.locationRing) {
      this.scene.remove(this.locationRing)
      this.locationRing.traverse((part) => {
        if (part instanceof THREE.Mesh || part instanceof THREE.LineSegments) {
          part.geometry.dispose()
          ;(part.material as THREE.Material).dispose()
        }
      })
      this.locationRing = null
    }
    if (!this.locationMarks.length || !this.currentScene) return []
    const cells = cellsHolding(this.currentScene, this.mode, this.locationMarks)
    if (!cells.length) return []
    this.locationRing = new THREE.Group()
    this.locationRing.name = 'location-highlights'
    for (const cell of cells) this.locationRing.add(cellOutline(cell, this.mode, SELECTION_COLOR))
    this.locationRing.position.y = this.floorBase(this.floor)
    this.scene.add(this.locationRing)
    return cells
  }

  /** The current floor's cells, in the current mode, when locations are shown. */
  private placeLocations(): void {
    if (this.locationLayer) {
      this.scene.remove(this.locationLayer.group)
      this.locationLayer.dispose()
      this.locationLayer = null
    }
    this.placeLocationMarks()
    if (!this.locationOccupancy || !this.currentScene) return
    const layer = new LocationLayer(this.currentScene, this.mode)
    layer.group.position.y = this.floorBase(this.floor)
    layer.group.updateMatrixWorld(true)
    layer.colour(this.locationOccupancy)
    this.locationLayer = layer
    this.scene.add(layer.group)
  }

  // --- heatmaps ------------------------------------------------------------------------------

  /** Lay a heatmap over its floor, under the entities (ADR-0023); `null` takes it away. */
  setHeatmap(heatmap: Heatmap | null): void {
    if (this.heatmapLayer) {
      this.scene.remove(this.heatmapLayer.mesh)
      this.heatmapLayer.dispose()
      this.heatmapLayer = null
    }
    if (!heatmap) return
    this.heatmapLayer = new HeatmapLayer(heatmap, this.mode)
    this.scene.add(this.heatmapLayer.mesh)
    this.placeHeatmap()
  }

  get heatmap(): Heatmap | null {
    return this.heatmapLayer?.heatmap ?? null
  }

  /** The heatmap's value at a site point (see `heatmapValue`), when there is one. */
  heatmapAt(x: number, y: number): number | null | undefined {
    const heatmap = this.heatmap
    return heatmap ? heatmapValue(heatmap, x, y) : undefined
  }

  /** On its floor's level, drawn while that floor is. */
  private placeHeatmap(): void {
    const layer = this.heatmapLayer
    if (!layer) return
    const floor = layer.heatmap.floor
    layer.setBase(this.floorBase(floor))
    layer.mesh.visible = this.mode === '3d' ? this.shown(floor) : floor === this.floor
  }

  private moveCamera(from: Camera3D, to: Camera3D, duration: number, done?: () => void): void {
    if (duration <= 0) {
      this.transition = null
      this.applyCamera3D(to)
      done?.()
      return
    }
    this.transition = { from, to, start: performance.now(), done }
    if (this.orbit) this.orbit.enabled = false
  }

  private applyCamera3D(camera: Camera3D): void {
    const [px, py, pz] = camera.position
    const [tx, ty, tz] = camera.target
    this.perspective.position.set(px, pz, -py)
    this.perspective.fov = camera.fov
    this.perspective.up.set(0, 1, 0)
    this.perspective.lookAt(tx, tz, -ty)
    this.orbit?.target.set(tx, tz, -ty)
  }

  /** The site point on the floor under a container pixel. */
  /** In 3D, on the level `z` metres above the current floor. */
  private screenToSite(x: number, y: number, z = 0): SitePoint {
    if (this.mode !== '3d') return this.view.screenToSite(x, y, this.viewport)
    const ndc = new THREE.Vector2(
      (x / this.viewport.width) * 2 - 1,
      -(y / this.viewport.height) * 2 + 1,
    )
    this.raycaster.setFromCamera(ndc, this.perspective)
    const floor = new THREE.Plane(new THREE.Vector3(0, 1, 0), -(this.floorBase(this.floor) + z))
    const hit = this.raycaster.ray.intersectPlane(floor, new THREE.Vector3())
    return hit ? { x: hit.x, y: -hit.z } : this.view.screenToSite(x, y, this.viewport)
  }

  /** A site point (metres, z up) on the screen, in container pixels. */
  private siteToScreen(x: number, y: number, z = 0): { x: number; y: number } {
    if (this.mode !== '3d') return this.view.siteToScreen(x, y, this.viewport)
    const point = new THREE.Vector3(x, z, -y).project(this.perspective)
    return {
      x: ((point.x + 1) / 2) * this.viewport.width,
      y: ((1 - point.y) / 2) * this.viewport.height,
    }
  }

  /** Show a part of the floor, at least `minSize` metres across (not too close for a point). */
  showArea(bounds: FloorScene['bounds'], minSize = 12): void {
    const cx = (bounds.min[0] + bounds.max[0]) / 2
    const cy = (bounds.min[1] + bounds.max[1]) / 2
    const half = Math.max(bounds.max[0] - bounds.min[0], bounds.max[1] - bounds.min[1], minSize) / 2
    this.view.fit({ min: [cx - half, cy - half], max: [cx + half, cy + half] }, this.viewport, 0.1)
    // In 3D, lean over the area from the bottom of the screen.
    const above = topDown(
      { x: cx, y: cy },
      half * 2.4,
      this.floorBase(this.floor),
      DEFAULT_FOV,
      this.view.rotation,
    )
    this.setCamera3D(oblique(above), true)
  }

  // --- live entities -----------------------------------------------------------------

  apply(message: WsMessage): void {
    switch (message.type) {
      case 'snapshot':
        this.applySnapshot(message)
        break
      case 'delta':
        this.applyDelta(message)
        break
      case 'removed':
        this.applyRemoved(message)
        break
      default:
        break
    }
  }

  applySnapshot(message: Pick<WsSnapshot, 'entities'> & Partial<Pick<WsSnapshot, 'links'>>): void {
    this.changed(this.model.applySnapshot(message, Date.now()))
    this.links.applySnapshot(message)
  }

  applyDelta(message: Pick<WsDelta, 'entities'> & Partial<Pick<WsDelta, 'links'>>): void {
    this.changed(this.model.applyDelta(message, Date.now()))
    this.links.applyDelta(message)
  }

  applyRemoved(message: Pick<WsRemoved, 'ids'> & Partial<Pick<WsRemoved, 'links'>>): void {
    this.changed(this.model.applyRemoved(message))
    this.links.applyRemoved(message)
  }

  /**
   * Positions of entities already here, measured at `time` (ms on the browser's
   * clock): a replay's tracks (ADR-0023), without a whole entity for each.
   */
  movePositions(moves: readonly { id: string; time: number; pose: Pose }[]): void {
    const now = Date.now()
    for (const move of moves)
      this.model.entities.get(move.id)?.motion.push(move.time, now, move.pose)
  }

  /**
   * How much faster than the clock the data goes (a replay at 10×): trails keep
   * their widget's length in the data's time.
   */
  setTimeScale(scale: number): void {
    this.timeScale = scale > 0 ? scale : 1
  }

  /** A link the server sent, by id. */
  link(id: string): LiveLink | undefined {
    return this.links.links.get(id)
  }

  /** The link under a container pixel (within a few pixels of its route). */
  linkAt(x: number, y: number): string | null {
    return this.linkLayer.linkAt(x, y, (p, floor) =>
      this.siteToScreen(p[0], p[1], this.mode === '3d' ? this.floorBase(floor) + p[2] : 0),
    )
  }

  entity(id: string): LiveEntity | undefined {
    return this.model.entities.get(id)?.entity
  }

  /** Highlight an entity (or none). */
  select(id: string | null): void {
    this.selected = id
  }

  /**
   * Ring an entity instead of the selection for now (its window is hovered, a host page
   * points at it), in a colour of its own if given; or stop.
   */
  highlight(id: string | null, color?: string): void {
    this.highlighted = id
    this.highlightColor = (id && color) || SELECTION_COLOR
  }

  /** Select a link (its whole route shows, trays included), or none. */
  selectLink(id: string | null): void {
    this.selectedLink = id
    this.refreshLinkLabel()
  }

  get selectedLinkId(): string | null {
    return this.selectedLink
  }

  /** The links shown whole now: the one selected, and those traced from the entity selected. */
  revealedLinks(): Set<string> {
    const revealed = new Set<string>()
    if (this.selected) {
      const entity = this.model.entities.get(this.selected)?.entity
      const primary = entity
        ? (this.options.widgets.info(entity.widget.widget)?.spec.relations?.[0]?.id ?? null)
        : null
      const traced = traceFrom(
        this.selected,
        this.links.links.values(),
        {
          parent: (id) => this.model.entities.get(id)?.entity.parent ?? null,
          children: (id) => this.children(id).map((e) => e.id),
        },
        primary,
      )
      for (const id of traced) revealed.add(id)
    }
    if (this.selectedLink) revealed.add(this.selectedLink)
    return revealed
  }

  /** Where an entity is drawn now, on the site and its floor, or `null`; `height` is its
   * world height (its floor's level and `z`, in 3D). */
  drawnAt(id: string): { x: number; y: number; floor: string; height: number } | null {
    const drawn = this.drawn.get(id)
    return drawn ? { x: drawn.x, y: drawn.y, floor: drawn.floor, height: drawn.z } : null
  }

  /**
   * Bring a site point to the middle of the view: in 2D the view's centre; in 3D the
   * camera's target, at world height `height` (the current floor's level when not given),
   * the camera keeping its angle and distance. A move of the camera under way, not
   * animated, ends there instead.
   */
  centerOn(x: number, y: number, height?: number, animate = false): void {
    this.view.center = { x, y }
    if (this.mode !== '3d') return
    const z = height ?? this.floorBase(this.floor)
    const transition = animate ? null : this.transition
    const camera = transition ? transition.to : this.camera3D()
    const [tx, ty, tz] = camera.target
    const shift = ([px, py, pz]: SiteVec3): SiteVec3 => [px + x - tx, py + y - ty, pz + z - tz]
    const to = { position: shift(camera.position), target: shift(camera.target), fov: camera.fov }
    if (transition) transition.to = to
    else this.setCamera3D(to, animate)
  }

  /** Bring an entity to the middle of the view (`centerOn`), at its height in 3D; `false`
   * when it has no position. */
  lookAtEntity(id: string, animate = true): boolean {
    const drawn = this.drawnAt(id)
    if (drawn) {
      this.centerOn(drawn.x, drawn.y, drawn.height, animate)
      return true
    }
    const pose = this.model.entities.get(id)?.motion.latest
    if (!pose) return false
    this.centerOn(pose.x, pose.y, this.floorBase(pose.floor) + pose.z, animate)
    return true
  }

  /** Where an entity is drawn on the screen (container pixels), or `null`. */
  project(id: string): { x: number; y: number } | null {
    const drawn = this.drawn.get(id)
    if (!drawn) return null
    // In 3D, popups point at the top of the model.
    return drawn.solid
      ? this.siteToScreen(drawn.x, drawn.y, drawn.solid.z + drawn.solid.max[2])
      : this.siteToScreen(drawn.x, drawn.y)
  }

  /**
   * What is drawn now, for checks and debugging: the mode and floors, the
   * scene's primitives by kind (racks' shelves counted), and each entity drawn
   * with its mesh (`<mode>:<widget>/<mesh>`) and floor height.
   */
  inspect(): EngineInspection {
    const kinds: Record<string, number> = {}
    let shelves = 0
    for (const group of [
      this.primitives?.group,
      ...[...this.otherFloors.values()].map((l) => l.group),
    ]) {
      for (const child of group?.children ?? []) {
        const { kind, primitives } = child.userData as { kind?: string; primitives?: number }
        // A merged batch of the plan counts the primitives it draws.
        kinds[kind ?? 'unknown'] = (kinds[kind ?? 'unknown'] ?? 0) + (primitives ?? 1)
        if (child.getObjectByName('shelves')) shelves++
      }
    }
    const entities: EngineInspection['entities'] = {}
    for (const [id, drawn] of this.drawn) {
      const entity = this.model.entities.get(id)?.entity
      const found = entity && this.meshOf(entity)
      entities[id] = {
        mesh: drawn.groupKey,
        floor: this.model.entities.get(id)?.motion.latest?.floor ?? null,
        base: drawn.base,
        z: drawn.z,
        bottom: drawn.solid ? drawn.solid.min[2] : 0,
        height: drawn.solid ? drawn.solid.max[2] : 0,
        flat: found?.flat ?? true,
        parts: found
          ? partsOf(found.mesh.geometry, this.options.widgets.parts(entity.widget.widget))
          : [],
      }
    }
    const openings: EngineInspection['openings'] = {}
    for (const layer of [this.primitives, ...this.otherFloors.values()]) {
      Object.assign(openings, layer?.openings?.inspect() ?? {})
      for (const child of layer?.group.children ?? []) {
        const opening = openingOf(child)
        if (opening)
          openings[opening.opening] = {
            kind: String((child.userData as { kind?: string }).kind),
            openness: opening.openness,
            color: opening.color,
          }
      }
    }
    const links: EngineInspection['links'] = {}
    for (const [id, routes] of this.linkLayer.routes()) {
      const link = this.links.links.get(id)
      if (!link || !routes.length) continue
      links[id] = {
        a: link.a.id,
        b: link.b.id,
        origin: link.origin,
        kind: link.kind,
        floors: routes.map((r) => r.floor),
        points: routes.flatMap((r) => r.points),
        routes: routes.map((r) => ({ floor: r.floor, points: r.points, tray: r.tray ?? null })),
        widget: link.widget.widget,
        states: [...link.widget.states],
        width: link.widget.line.width,
        dash: [...link.widget.line.dash],
        color: link.widget.line.color,
      }
    }
    return {
      backend: this.backend,
      mode: this.mode,
      floor: this.floor,
      floorsShown: this.floorDisplay,
      loadedFloors: [...this.floorScenes.keys()],
      primitives: kinds,
      racksWithShelves: shelves,
      shadows: this.shadows,
      entities,
      selected: this.selected,
      highlighted: this.highlighted,
      links,
      openings,
      trails: Object.fromEntries(
        [...this.trails].filter(([, t]) => t.length > 1).map(([id, t]) => [id, t.length]),
      ),
      routes: Object.fromEntries([...this.routes].map(([id, r]) => [id, r.points.length])),
      routeLabels: this.labelsByEntity(),
      locations: this.locationLayer && {
        cells: this.locationLayer.cells.length,
        coloured: { ...this.locationLayer.coloured },
      },
      highlightedLocations: {
        marks: this.locationMarks.map((m) => `${m.map}:${m.code}`),
        ringed: this.locationRing?.children.length ?? 0,
      },
      heatmap: this.heatmapLayer && {
        floor: this.heatmapLayer.heatmap.floor,
        metric: this.heatmapLayer.heatmap.metric,
        columns: this.heatmapLayer.heatmap.columns,
        rows: this.heatmapLayer.heatmap.rows,
        cells: this.heatmapLayer.heatmap.values.filter((v) => v !== null).length,
        visible: this.heatmapLayer.mesh.visible,
        height: this.heatmapLayer.mesh.position.y,
      },
      walls: this.inspectWalls(),
      rooms: this.inspectRooms(),
      flights: this.wallLayers().reduce(
        (all, layer) => {
          const found = layer.inspectFlights?.()
          return found ? { drawn: all.drawn + found.drawn, meshes: all.meshes + found.meshes } : all
        },
        { drawn: 0, meshes: 0 },
      ),
      floorsDrawn: [
        ...(this.mode === '3d' && this.primitives && this.floor ? [this.floor] : []),
        ...this.otherFloors.keys(),
      ],
      objects: this.objectsDrawn(),
    }
  }

  /** The ceilings and rooms' labels of the floors shown in 3D: how many are shown, of how
   * many (iteration 19). */
  private inspectRooms(): EngineInspection['rooms'] {
    const rooms = { ceilings: { shown: 0, of: 0 }, labels: { shown: 0, of: 0 } }
    for (const layer of this.wallLayers()) {
      const found = layer.inspectRooms?.()
      if (!found) continue
      for (const key of ['ceilings', 'labels'] as const) {
        rooms[key].shown += found[key].shown
        rooms[key].of += found[key].of
      }
    }
    return rooms
  }

  /** The walls of the floors shown (iteration 19): how they are drawn, their runs, those set
   * lower than their top, their meshes, and how long the last cut took. */
  private inspectWalls(): EngineInspection['walls'] {
    const down = new Set<string>()
    let runs = 0
    let meshes = 0
    for (const layer of this.wallLayers()) {
      const found = layer.inspectWalls?.()
      if (!found) continue
      runs += found.runs
      meshes += found.meshes
      for (const id of found.down) down.add(id)
    }
    return {
      mode: this.walls.mode,
      plinth: this.walls.plinth,
      runs,
      down: [...down].sort(),
      meshes,
      cutMs: Math.round(this.cutMs * 1000) / 1000,
      cuts: this.cuts,
    }
  }

  /** Meshes, lines, points and sprites the scene draws now: about its draw calls. */
  private objectsDrawn(): number {
    let count = 0
    this.scene.traverseVisible((object) => {
      const o = object as THREE.Object3D &
        Partial<Record<'isMesh' | 'isLine' | 'isPoints' | 'isSprite', boolean>>
      if (o.isMesh || o.isLine || o.isPoints || o.isSprite) count++
    })
    return count
  }

  /** World height of the current floor's level (0 in 2D; its elevation, or more when exploded, in 3D). */
  floorHeight(): number {
    return this.floorBase(this.floor)
  }

  /** Pixels per metre now: the 2D zoom, or in 3D at the distance of what the camera looks at. */
  pixelScale(): number {
    if (this.mode !== '3d') return this.view.scale
    const distance = this.perspective.position.distanceTo(this.orbit?.target ?? new THREE.Vector3())
    return this.viewport.height / visibleHeightAt(distance, this.perspective.fov)
  }

  /** The pointer's ray at a container pixel, in site coordinates (z up); `null` in 2D. */
  pointerRay(x: number, y: number): Ray | null {
    if (this.mode !== '3d') return null
    this.raycaster.setFromCamera(this.ndc(x, y), this.perspective)
    const { origin, direction } = this.raycaster.ray
    return {
      origin: [origin.x, -origin.z, origin.y],
      direction: [direction.x, -direction.z, direction.y],
    }
  }

  /** Where a site point (z: metres above the current floor) is on the screen, container pixels. */
  screenOf(x: number, y: number, z = 0): { x: number; y: number } {
    return this.siteToScreen(x, y, z + this.floorBase(this.floor))
  }

  /**
   * In 3D, what the pointer's ray hits first on the current floor: the sketch
   * being edited (overlay scenes) before the scene, as the primitive's id, the
   * point (site metres, z above the floor) and the surface's normal (site).
   */
  raycastScene(x: number, y: number, exclude?: ReadonlySet<string>): SceneHit | null {
    if (this.mode !== '3d') return null
    this.raycaster.setFromCamera(this.ndc(x, y), this.perspective)
    const layers = [...this.overlayScenes.values(), ...(this.primitives ? [this.primitives] : [])]
    const base = this.floorBase(this.floor)
    for (const layer of layers) {
      const hits = this.raycaster.intersectObject(layer.group, true)
      for (const found of hits) {
        if (!found.object.visible) continue
        // A wall as it is drawn, cut down or not (iteration 19).
        const hit = cutHit(found, this.raycaster.ray)
        if (!hit) continue
        const id = primitiveIdOf(layer.group, hit)
        if (!id || exclude?.has(id)) continue
        const normal = hit.face
          ? hit.face.normal.clone().transformDirection(hit.object.matrixWorld)
          : new THREE.Vector3(0, 1, 0)
        const on = runFaceOf(hit)
        return {
          id,
          point: [hit.point.x, -hit.point.z, hit.point.y - base],
          normal: [normal.x, -normal.z, normal.y],
          ...(on ? { wall: { wall: on.run.wall, face: on.face, along: on.along } } : {}),
        }
      }
    }
    return null
  }

  /**
   * The site point under a container pixel: on the current floor, or in 3D on the
   * level `z` metres above it (where a model was grabbed, say).
   */
  siteAt(x: number, y: number, z = 0): SitePoint {
    return this.screenToSite(x, y, z)
  }

  /** The entity under a container pixel. */
  entityAt(x: number, y: number): string | null {
    return this.entityHitAt(x, y)?.id ?? null
  }

  /**
   * The entity under a container pixel, and how high above the current floor the
   * pointer meets it: in 3D where its ray enters the entity's box, 0 in 2D.
   */
  entityHitAt(x: number, y: number): { id: string; z: number } | null {
    if (this.mode === '3d') {
      this.raycaster.setFromCamera(this.ndc(x, y), this.perspective)
      const { origin, direction } = this.raycaster.ray
      const solids = [...this.drawn.values()].flatMap((d) => (d.solid ? [d.solid] : []))
      const hit = hitSolid(
        solids,
        {
          origin: [origin.x, -origin.z, origin.y],
          direction: [direction.x, -direction.z, direction.y],
        },
        0.05,
      )
      if (!hit) return null
      const z = origin.y + direction.y * hit.distance - this.floorBase(this.floor)
      return { id: hit.id, z: Math.max(0, z) }
    }
    const site = this.screenToSite(x, y)
    const id = pick(this.drawn.values(), site.x, site.y, 4 / this.view.scale)
    return id === null ? null : { id, z: 0 }
  }

  private ndc(x: number, y: number): THREE.Vector2 {
    return new THREE.Vector2((x / this.viewport.width) * 2 - 1, -(y / this.viewport.height) * 2 + 1)
  }

  /** An entity's box in 3D: its mesh's bounds, placed, turned and scaled as drawn. */
  private solidOf(id: string, mesh: THREE.BufferGeometry, placement: Placement): Solid {
    let bounds = this.meshBounds.get(mesh)
    if (!bounds) {
      mesh.computeBoundingBox()
      bounds = mesh.boundingBox?.clone() ?? new THREE.Box3()
      this.meshBounds.set(mesh, bounds)
    }
    // Mesh space is y-up with z = -site y: along x, across -z, up y.
    const sl = placement.scaleLength
    const sw = placement.scaleWidth
    const sh = placement.scaleHeight ?? 1
    return {
      id,
      x: placement.x,
      y: placement.y,
      z: placement.z,
      theta: placement.theta,
      min: [bounds.min.x * sl, -bounds.max.z * sw, bounds.min.y * sh],
      max: [bounds.max.x * sl, -bounds.min.z * sw, Math.max(bounds.max.y * sh, 0.05)],
    }
  }

  dispose(): void {
    this.renderer.setAnimationLoop(null)
    this.orbit?.dispose()
    for (const cleanup of this.cleanups) cleanup()
    this.unwatchWidgets?.()
    for (const group of this.groups.values()) group.dispose()
    this.groups.clear()
    for (const label of this.labels.values()) label.element.remove()
    this.primitives?.dispose()
    for (const layer of this.otherFloors.values()) layer.dispose()
    for (const layer of this.overlayScenes.values()) layer.dispose()
    this.overlayScenes.clear()
    this.heatmapLayer?.dispose()
    this.locationLayer?.dispose()
    this.highlightLocation(null)
    this.showFace(null)
    this.faceMaterials?.veil.dispose()
    this.faceMaterials?.line.dispose()
    this.trailStrips.geometry.dispose()
    this.routeStrips.geometry.dispose()
    this.selection.geometry.dispose()
    this.linkLayer.dispose()
    this.linkLabel?.element.remove()
    for (const label of this.routeLabels.values()) label.element.remove()
    this.routeLabels.clear()
    for (const { object } of this.badges.values()) object.element.remove()
    this.events.clear()
    this.renderer.dispose()
    this.renderer.domElement.remove()
    this.labelRenderer.domElement.remove()
  }

  private changed(changes: EntityChanges): void {
    for (const id of [...changes.added, ...changes.updated]) this.sync(id)
    for (const id of changes.removed) this.forget(id)
    this.updateBadges()
    this.events.emit('entities', changes)
  }

  /** The entities directly inside an entity (a cabinet's switches), sorted. */
  children(id: string): LiveEntity[] {
    return [...this.model.entities.values()]
      .map((t) => t.entity)
      .filter((e) => e.parent === id)
      .sort((a, b) => a.id.localeCompare(b.id))
  }

  private updateBadges(): void {
    const badges = containerBadges([...this.model.entities.values()].map((t) => t.entity))
    for (const [id, shown] of this.badges) {
      if (!badges.has(id)) {
        this.scene.remove(shown.object)
        shown.object.element.remove()
        this.badges.delete(id)
      }
    }
    for (const [id, badge] of badges) {
      let shown = this.badges.get(id)
      if (!shown) {
        const element = document.createElement('div')
        element.className = 'fm-badge'
        Object.assign(element.style, {
          font: '600 10px/16px system-ui, sans-serif',
          minWidth: '16px',
          padding: '0 4px',
          borderRadius: '8px',
          textAlign: 'center',
          color: '#fff',
          transform: 'translate(14px, -14px)',
        })
        const object = new CSS2DObject(element)
        this.scene.add(object)
        shown = { object, badge }
        this.badges.set(id, shown)
      }
      shown.badge = badge
      const element = shown.object.element
      element.textContent = String(badge.count)
      element.style.background = severityColor(badge.severity)
      element.dataset.severity = badge.severity ?? ''
      element.dataset.container = id
      element.title = texts().inside(badge.count, badge.severity ?? null)
    }
  }

  /** Put an entity in the instance group of its current look (or in none, on another floor). */
  private sync(id: string): void {
    const tracked = this.model.entities.get(id)
    if (!tracked) return
    const { entity } = tracked
    const widget = entity.widget
    const found = this.meshOf(entity)
    const key = found && this.shown(entity.position.floor) ? `${this.mode}:${found.id}` : null
    const current = this.membership.get(id) ?? null
    if (current !== key) {
      if (current) this.groups.get(current)?.remove(id)
      if (key && found) {
        let group = this.groups.get(key)
        if (!group) {
          group = new InstanceGroup(
            key,
            found.mesh.geometry,
            this.options.widgets.parts(widget.widget),
            {
              lit: this.mode === '3d',
            },
          )
          this.groups.set(key, group)
          this.scene.add(group.root)
        }
        group.add(id)
        this.membership.set(id, key)
      } else this.membership.delete(id)
    }
    if (key) {
      const group = this.groups.get(key)
      group?.setStyle(id, widget.parts, widget.view2d.opacity)
      if (this.mode === '3d')
        group?.setOffsets(id, bindingOffsets(widget.view3d.bindings, group.parts))
    }
    this.syncLabel(entity)
  }

  private forget(id: string): void {
    const key = this.membership.get(id)
    if (key) this.groups.get(key)?.remove(id)
    this.membership.delete(id)
    this.drawn.delete(id)
    this.trails.delete(id)
    this.routes.delete(id)
    const label = this.labels.get(id)
    if (label) {
      this.scene.remove(label)
      label.element.remove()
      this.labels.delete(id)
    }
    if (this.selected === id) this.selected = null
  }

  private syncLabel(entity: LiveEntity): void {
    if (this.options.labels === false) return
    const text = this.options.labels ? this.options.labels(entity) : entity.id
    let label = this.labels.get(entity.id)
    if (text === null) {
      if (label) {
        this.scene.remove(label)
        label.element.remove()
        this.labels.delete(entity.id)
      }
      return
    }
    if (!label) {
      // CSS2DRenderer owns the outer element's transform: offset the text inside it.
      const holder = document.createElement('div')
      holder.style.paddingBottom = '14px'
      const text = document.createElement('div')
      text.className = 'floormesh-label'
      Object.assign(text.style, {
        font: '11px/1.2 system-ui, sans-serif',
        color: '#1f2328',
        background: 'rgba(255, 255, 255, 0.8)',
        padding: '1px 4px',
        borderRadius: '3px',
        whiteSpace: 'nowrap',
      })
      holder.append(text)
      label = new CSS2DObject(holder)
      label.center.set(0.5, 1)
      this.labels.set(entity.id, label)
      this.scene.add(label)
    }
    const badge = entity.widget.view2d.badge
    const badgeUrl = badge ? this.options.widgets.fileUrl(entity.widget.widget, badge) : undefined
    const element = label.element.firstElementChild as HTMLElement
    const signature = `${text}\u0000${badgeUrl ?? ''}`
    if (element.dataset.signature === signature) return
    element.dataset.signature = signature
    element.textContent = text
    if (badgeUrl) {
      const img = document.createElement('img')
      img.src = badgeUrl
      img.alt = ''
      Object.assign(img.style, { height: '12px', marginLeft: '3px', verticalAlign: 'middle' })
      element.append(img)
    }
  }

  // --- frame -------------------------------------------------------------------------------

  private frame(time: number): void {
    this.keepFrameRate(time)
    if (this.mode === '3d') this.followWalls(performance.now())
    const now = Date.now()
    const delay = this.options.interpolationDelay ?? DEFAULT_DELAY
    const minScale = this.options.labelMinScale ?? 6
    const showLabels = this.mode === '3d' || this.view.scale >= minScale
    if (this.view.scale !== this.labelScale) {
      // Areas' labels (rooms', ADR-0062) shown while their areas can hold them.
      this.labelScale = this.view.scale
      this.primitives?.setScale?.(this.labelScale)
      for (const overlay of this.overlayScenes.values()) overlay.setScale?.(this.labelScale)
    }
    const checkOcclusion = this.mode === '3d' && now - this.lastOcclusion > OCCLUSION_MS
    if (checkOcclusion) {
      this.lastOcclusion = now
      this.placeRoomLabels()
    }
    const slotted: [string, SlotUse][] = []
    for (const [id, tracked] of this.model.entities) {
      const key = this.membership.get(id)
      const pose = this.poseOverrides.get(id) ?? tracked.motion.at(now, delay, this.elevationOf)
      const group = key ? this.groups.get(key) : undefined
      const label = this.labels.get(id)
      // Inside a container the view shows, an entity is not drawn: its container's badge
      // counts it (ADR-0021). In 3D, one with a slot is drawn in it, once it is placed.
      const contained =
        tracked.entity.parent != null && this.model.entities.has(tracked.entity.parent)
      const slot = contained && this.mode === '3d' ? slotOf(tracked.entity) : null
      if (slot) slotted.push([id, slot])
      // Where it goes, on whatever floor: drawn on the floors shown (`updateTrails`).
      const view2d = tracked.entity.widget.view2d
      if (pose && !contained && view2d.trail > 0) {
        let trail = this.trails.get(id)
        if (!trail) this.trails.set(id, (trail = new Trail()))
        trail.record(now, pose.x, pose.y, view2d.trail / this.timeScale, pose.z, pose.floor)
      } else this.trails.delete(id)
      if (pose && !contained && view2d.route.length) {
        const { x, y, floor } = pose
        this.routes.set(id, {
          x,
          y,
          floor,
          points: view2d.route,
          floors: view2d.route_floors ?? [],
        })
      } else this.routes.delete(id)
      if (!pose || !group || !this.shown(pose.floor) || contained) {
        group?.place(id, null)
        this.drawn.delete(id)
        if (label) label.visible = false
        continue
      }
      const base = this.floorBase(pose.floor)
      const placement = this.placement(tracked.entity, pose)
      placement.z += base
      group.place(id, placement)
      const geometry = this.mode === '3d' ? this.meshOf(tracked.entity)?.mesh.geometry : undefined
      const solid = geometry ? this.solidOf(id, geometry, placement) : null
      this.drawn.set(id, {
        id,
        floor: pose.floor,
        x: pose.x,
        y: pose.y,
        theta: placement.theta,
        length: view2d.size[0],
        width: view2d.size[1],
        groupKey: key ?? null,
        base,
        z: placement.z,
        solid,
      })
      if (label) {
        const top = solid ? solid.z + solid.max[2] + 0.1 : pose.z + base
        const [wx, wy, wz] = siteToWorld(pose.x, pose.y, top)
        label.position.set(wx, wy, wz)
        if (this.mode === '3d') {
          if (checkOcclusion) this.checkLabel(id, label.position, minScale)
          label.visible = !this.occluded.has(id)
        } else label.visible = showLabels
      }
    }
    for (const [id, use] of slotted) this.placeInSlot(id, use)
    for (const group of this.groups.values()) group.flush()
    this.updateOpenings()
    this.updateLinks(now)
    if (now - this.lastTrailUpdate > 100) {
      this.updateTrails()
      this.updateRoutes()
      this.lastTrailUpdate = now
    }
    this.updateSelection()
    this.updateCamera()
    const camera = this.mode === '3d' ? this.perspective : this.camera
    this.renderer.render(this.scene, camera)
    this.labelRenderer.render(this.scene, camera)
    this.events.emit('frame', { time })
  }

  /** Draw a device in its container's slot (3D, ADR-0022), when the container has slots. */
  private placeInSlot(id: string, use: SlotUse): void {
    const tracked = this.model.entities.get(id)!
    const key = this.membership.get(id)
    const group = key ? this.groups.get(key) : undefined
    const parentId = tracked.entity.parent!
    const container = this.drawn.get(parentId)
    const slots = this.model.entities.get(parentId)?.entity.widget.view3d.slots
    const found = this.meshOf(tracked.entity)
    if (!group || !container || !slots || !found || found.flat) return
    const geometry = found.mesh.geometry
    if (!geometry.boundingBox) geometry.computeBoundingBox()
    const at = slotPlacement(container, slots, use, geometry.boundingBox!.max.x)
    const placement: Placement = { ...at, scaleLength: 1, scaleWidth: 1 }
    group.place(id, placement)
    this.drawn.set(id, {
      id,
      floor: container.floor,
      x: at.x,
      y: at.y,
      theta: at.theta,
      length: tracked.entity.widget.view2d.size[0],
      width: tracked.entity.widget.view2d.size[1],
      groupKey: key ?? null,
      base: container.base,
      z: at.z,
      solid: this.solidOf(id, geometry, placement),
    })
  }

  /**
   * The mesh an entity is drawn with: in 3D its widget's model (or procedural
   * stand-in), when the library has it; otherwise its icon, flat.
   */
  private meshOf(entity: LiveEntity): { id: string; mesh: WidgetMesh; flat: boolean } | undefined {
    const widget = entity.widget
    const widgets = this.options.widgets
    // From afar, uploaded models give way to icons; procedural models are cheaper than icons.
    const model = widget.view3d.model
    const procedural = model?.startsWith('fallback') ?? false
    if (this.mode === '3d' && model && (!this.farIcons || procedural)) {
      const found = widgets.model(widget.widget, model)
      if (found) return { ...found, flat: false }
    }
    const found = widgets.mesh(widget.widget, widget.view2d.icon)
    return found && { ...found, flat: true }
  }

  private placement(entity: LiveEntity, pose: Pose): Placement {
    const view2d = entity.widget.view2d
    const found = this.meshOf(entity)
    if (found && !found.flat) {
      // Models are in metres, and turn with the heading, plus the widget's offset.
      const offset = (entity.widget.view3d.rotation_offset * Math.PI) / 180
      return {
        x: pose.x,
        y: pose.y,
        z: pose.z,
        theta: (pose.theta ?? 0) + offset,
        scaleLength: 1,
        scaleWidth: 1,
      }
    }
    const baked = found?.mesh.size ?? [1, 1]
    return {
      x: pose.x,
      y: pose.y,
      z: this.mode === '3d' ? pose.z + 0.02 : 0.01,
      theta: view2d.rotate && pose.theta !== null ? pose.theta : 0,
      scaleLength: view2d.size[0] / (baked[0] || 1),
      scaleWidth: view2d.size[1] / (baked[1] || 1),
    }
  }

  /**
   * In 3D, a label is hidden when a volume of the scene stands between it and
   * the camera, or when its entity is too far to read (fewer pixels per metre
   * than `labelMinScale`, as in 2D).
   */
  private checkLabel(id: string, at: THREE.Vector3, minScale: number): void {
    const camera = this.perspective.position
    const direction = at.clone().sub(camera)
    const distance = direction.length()
    const scale =
      this.viewport.height / (2 * distance * Math.tan((this.perspective.fov * Math.PI) / 360))
    let hidden = scale < minScale || this.wallsBetween(camera, at)
    if (!hidden && this.occluders.length) {
      this.raycaster.set(camera, direction.normalize())
      this.raycaster.far = distance - 0.05
      const { ray, far } = this.raycaster
      // Walls as they are drawn: the top of one cut down may lie past the label.
      hidden = this.raycaster.intersectObjects(this.occluders, false).some((hit) => {
        const drawn = cutHit(hit, ray)
        return drawn !== null && drawn.distance < far
      })
      this.raycaster.far = Infinity
    }
    if (hidden) this.occluded.add(id)
    else this.occluded.delete(id)
  }

  /**
   * Whether the walls of a floor shown stand between the camera and a point (world), short
   * of it by as much as the volumes' rays are: its own wall, say a door's, does not hide it.
   */
  private wallsBetween(camera: THREE.Vector3, at: THREE.Vector3): boolean {
    const distance = camera.distanceTo(at)
    if (distance <= 0.05) return false
    const end = at.clone().lerp(camera, 0.05 / distance)
    const site = (p: THREE.Vector3, base: number) => [p.x, -p.z, p.y - base]
    const layers = [this.primitives, ...this.otherFloors.values()]
    return layers.some((layer) => {
      if (!layer?.wallsHide) return false
      const base = layer.group.position.y
      return layer.wallsHide(site(camera, base), site(end, base))
    })
  }

  /**
   * Draw the trails: each point on its floor, while that floor is shown (in 3D `z` above
   * it, up the stairs); where its floor is not, the trail has a gap (ADR-0065).
   */
  private updateTrails(): void {
    let count = 0
    for (const trail of this.trails.values()) count += Math.max(0, trail.length - 1)
    const needed = count * PIECE_FLOATS
    if (needed > this.trailBuffer.length) {
      this.trailBuffer = new Float32Array(Math.max(needed, this.trailBuffer.length * 2))
      this.trailStrips.geometry.setAttribute('position', dynamicPositions(this.trailBuffer))
    }
    const metresPerPixel = 1 / this.pixelScale()
    const half = (TRAIL_PX / 2) * metresPerPixel
    const step = TRAIL_STEP_PX * metresPerPixel
    const bases = new Map<string, number | null>()
    const baseOf = (floor: string): number | null => {
      let base = bases.get(floor)
      if (base === undefined)
        bases.set(floor, (base = this.shown(floor) ? this.floorBase(floor) : null))
      return base
    }
    const lifted = this.mode === '3d'
    let o = 0
    for (const trail of this.trails.values()) {
      if (this.trailHeights.length < trail.end) {
        this.trailHeights = new Float64Array(Math.max(trail.end, this.trailHeights.length * 2))
      }
      const heights = this.trailHeights
      let from = -1
      for (let i = trail.start; i <= trail.end; i++) {
        const base = i < trail.end ? baseOf(trail.floorAt(i)) : null
        if (base !== null) {
          heights[i] = base + (lifted ? trail.zs[i]! : 0) + 0.005
          if (from < 0) from = i
        } else if (from >= 0) {
          const run = { xs: trail.xs, ys: trail.ys, start: from, end: i }
          if (i - from > 1) o = writeStrip(this.trailBuffer, o, run, heights, half, step)
          from = -1
        }
      }
    }
    uploadUsed(this.trailStrips.geometry, o)
    this.trailStrips.geometry.setDrawRange(0, o / 3)
    this.trailStrips.visible = o > 0 // WebGPU warns about draws of no vertices
  }

  /**
   * Draw the routes ahead (ADR-0047): each part on its floor while that floor is shown,
   * in 3D two shown floors' parts joined straight up in a shaft, and otherwise a label
   * where a route leaves a floor shown or comes onto one (ADR-0067).
   */
  private updateRoutes(): void {
    const heights = new Map<string, number | null>()
    const heightOf = (floor: string): number | null => {
      let height = heights.get(floor)
      if (height === undefined) {
        heights.set(floor, (height = this.shown(floor) ? this.floorBase(floor) : null))
      }
      return height
    }
    const elevations = { ...this.elevations }
    for (const [id, scene] of this.floorScenes) elevations[id] ??= scene.floor.elevation
    const flat: [number, number, number, number, number][] = []
    const upright: [number, number, number, number][] = []
    const labels = new Map<string, { x: number; y: number; height: number; text: string }>()
    for (const [id, routed] of this.routes) {
      const parts = routeParts(routed, routed.points, routed.floors)
      const drawing = drawRoute(parts, heightOf, elevations, this.mode === '3d')
      flat.push(...drawing.flat)
      upright.push(...drawing.upright)
      drawing.labels.forEach((label, i) => labels.set(`${id}:${i}`, label))
    }
    const needed = (flat.length + 2 * upright.length) * PIECE_FLOATS
    if (needed > this.routeBuffer.length) {
      this.routeBuffer = new Float32Array(Math.max(needed, this.routeBuffer.length * 2))
      this.routeStrips.geometry.setAttribute('position', dynamicPositions(this.routeBuffer))
    }
    const half = ROUTE_PX / 2 / this.pixelScale()
    let o = 0
    for (const [x1, y1, x2, y2, base] of flat) {
      o = writeSegment(this.routeBuffer, o, x1, y1, x2, y2, base + 0.006, half) // over trails
    }
    for (const [x, y, from, to] of upright) {
      o = writeVertical(this.routeBuffer, o, x, y, from + 0.006, to + 0.006, half)
    }
    uploadUsed(this.routeStrips.geometry, o)
    this.routeStrips.geometry.setDrawRange(0, o / 3)
    this.routeStrips.visible = o > 0 // WebGPU warns about draws of no vertices
    this.placeRouteLabels(labels)
  }

  /** The labels at routes' ends by entity (their keys are `id:index`), for `inspect`. */
  private labelsByEntity(): Record<string, string[]> {
    const found: Record<string, string[]> = {}
    for (const [key, label] of this.routeLabels) {
      const id = key.slice(0, key.lastIndexOf(':'))
      ;(found[id] ??= []).push(label.element.textContent ?? '')
    }
    return found
  }

  /** The labels at routes' ends, made, moved or removed as the routes now have them. */
  private placeRouteLabels(
    wanted: ReadonlyMap<string, { x: number; y: number; height: number; text: string }>,
  ): void {
    for (const [key, label] of this.routeLabels) {
      if (wanted.has(key)) continue
      this.scene.remove(label)
      label.element.remove()
      this.routeLabels.delete(key)
    }
    for (const [key, { x, y, height, text }] of wanted) {
      let label = this.routeLabels.get(key)
      if (!label) {
        const element = document.createElement('div')
        element.className = 'fm-route-label'
        Object.assign(element.style, {
          font: '11px/1.3 system-ui, sans-serif',
          padding: '0 4px',
          borderRadius: '3px',
          background: 'rgba(255, 255, 255, 0.9)',
          border: `1px solid ${ROUTE_COLOR}`,
          color: '#1f2328',
          whiteSpace: 'nowrap',
          pointerEvents: 'none',
        })
        label = new CSS2DObject(element)
        this.routeLabels.set(key, label)
        this.scene.add(label)
      }
      if (label.element.textContent !== text) label.element.textContent = text
      const [wx, wy, wz] = siteToWorld(x, y, height + 0.05)
      label.position.set(wx, wy, wz)
    }
  }

  /**
   * Doors, gates and windows as open as their live entity (same id) says: its
   * `openness` (0 closed, 1 open), and its leaves coloured by its widget's part `leaf`.
   */
  private updateOpenings(): void {
    const state = (id: string) => {
      const entity = this.model.entities.get(id)?.entity
      const openness = entity?.attributes.openness
      return {
        openness: typeof openness === 'number' ? openness : 0,
        color: entity?.widget.parts.leaf?.color ?? null,
      }
    }
    const layers = [this.primitives, ...this.otherFloors.values()]
    for (const layer of layers) {
      // In 3D, instances of a box (iteration 21); in 2D, an object each.
      layer?.openings?.update(state)
      for (const child of layer?.group.children ?? []) {
        const opening = openingOf(child)
        if (!opening) continue
        const { openness, color } = state(opening.opening)
        setOpenness(child, openness)
        setLeafColor(child, color)
      }
    }
  }

  /** Links between where their ends are drawn now, and the label of the one under the pointer. */
  private updateLinks(now: number): void {
    this.linkLayer.update(this.links, {
      mode: this.mode,
      // An end inside a container is where its container is drawn.
      ends: (id) => {
        const parent = this.model.entities.get(id)?.entity.parent
        return this.drawn.get(id) ?? (parent ? this.drawn.get(parent) : undefined)
      },
      shown: (floor) => this.shown(floor),
      base: (floor) => this.floorBase(floor),
      pixelsPerMetre: this.pixelScale(),
      time: now,
      revealed: this.revealedLinks(),
    })
    for (const [id, { object }] of this.badges) {
      const drawn = this.drawn.get(id)
      object.visible = Boolean(drawn)
      if (drawn) {
        const top = drawn.solid ? drawn.solid.z + drawn.solid.max[2] : drawn.base
        object.position.set(...siteToWorld(drawn.x, drawn.y, top))
      }
    }
    const label = this.linkLabel
    const labelled = this.hoveredLink ?? this.selectedLink
    const routes = labelled ? this.linkLayer.routes().get(labelled) : undefined
    const middle = routes ? midpoint(routes) : null
    if (label) label.visible = Boolean(middle)
    if (label && middle) {
      const [x, y, z] = middle.point
      const height = this.floorBase(middle.floor) + (this.mode === '3d' ? z : 0)
      label.position.set(...siteToWorld(x, y, height))
    }
  }

  private hoverLink(id: string | null): void {
    if (id === this.hoveredLink) return
    this.hoveredLink = id
    this.linkLayer.hovered = id
    this.refreshLinkLabel()
  }

  /** The label of the link under the pointer, or else of the one selected. */
  private refreshLinkLabel(): void {
    if (this.linkLabel) {
      this.scene.remove(this.linkLabel)
      this.linkLabel.element.remove()
      this.linkLabel = null
    }
    const id = this.hoveredLink ?? this.selectedLink
    const link = id ? this.links.links.get(id) : undefined
    if (!link) return
    const element = document.createElement('div')
    element.className = 'fm-link-label'
    element.textContent =
      this.options.linkLabel?.(link) ?? texts().link(link.kind, texts().number(link.length, 1))
    Object.assign(element.style, {
      font: '11px/1.3 system-ui, sans-serif',
      padding: '1px 5px',
      borderRadius: '3px',
      background: 'rgba(255, 255, 255, 0.9)',
      border: `1px solid ${link.widget.line.color}`,
      color: '#1f2328',
      whiteSpace: 'nowrap',
    })
    this.linkLabel = new CSS2DObject(element)
    this.linkLabel.visible = false
    this.scene.add(this.linkLabel)
  }

  private updateSelection(): void {
    for (const [id, ring] of this.shownRings) {
      const drawn = this.drawn.get(id)
      ring.visible = drawn !== undefined && drawn.floor === this.floor
      if (!drawn || !ring.visible) continue
      const radius = Math.max(drawn.length, drawn.width) * 0.75 + 6 / this.view.scale
      const [wx, wy, wz] = siteToWorld(drawn.x, drawn.y, drawn.base + 0.02)
      ring.position.set(wx, wy, wz)
      ring.scale.set(radius, 1, radius)
    }
    const ringed = this.highlighted ?? this.selected
    const drawn = ringed ? this.drawn.get(ringed) : undefined
    this.selection.visible = Boolean(drawn)
    if (!drawn) return
    const material = this.selection.material as THREE.LineBasicNodeMaterial
    material.color.set(this.highlighted ? this.highlightColor : SELECTION_COLOR)
    const radius = Math.max(drawn.length, drawn.width) * 0.75 + 4 / this.view.scale
    const [wx, wy, wz] = siteToWorld(drawn.x, drawn.y, drawn.base + 0.02)
    this.selection.position.set(wx, wy, wz)
    this.selection.scale.set(radius, 1, radius)
  }

  private updateCamera(): void {
    if (this.mode === '3d' || this.transition) {
      this.updatePerspective()
      if (this.mode === '3d') return
    }
    const { halfWidth, halfHeight } = this.view.halfExtents(this.viewport)
    const camera = this.camera
    camera.left = -halfWidth
    camera.right = halfWidth
    camera.top = halfHeight
    camera.bottom = -halfHeight
    camera.near = 0.1
    camera.far = 1000
    const [cx, , cz] = siteToWorld(this.view.center.x, this.view.center.y)
    camera.position.set(cx, 500, cz)
    // What is up on the screen: the site's +y, turned (ADR-0059).
    camera.up.set(Math.sin(this.view.rotation), 0, -Math.cos(this.view.rotation))
    camera.lookAt(cx, 0, cz)
    camera.updateProjectionMatrix()
  }

  /** Adapt the pixel ratio to the frame times, and in 3D swap models for icons from afar. */
  private keepFrameRate(time: number): void {
    if (this.adaptive && this.lastFrame) {
      const before = this.adaptive.ratio
      const ratio = this.adaptive.frame(time - this.lastFrame)
      if (ratio !== before) this.renderer.setPixelRatio(ratio)
    }
    this.lastFrame = time
    if (this.mode !== '3d' || this.transition) return
    const distance = this.perspective.position.distanceTo(this.orbit?.target ?? new THREE.Vector3())
    const scale =
      this.viewport.height / (2 * distance * Math.tan((this.perspective.fov * Math.PI) / 360))
    const far = iconsFromAfar(scale, this.farIcons)
    if (far !== this.farIcons) {
      this.farIcons = far
      this.resetGroups()
      for (const id of this.model.entities.keys()) this.sync(id)
    }
  }

  private updatePerspective(): void {
    this.perspective.aspect = this.viewport.width / this.viewport.height
    const transition = this.transition
    if (transition) {
      const f = ease((performance.now() - transition.start) / TRANSITION_MS)
      this.applyCamera3D(lerpCamera(transition.from, transition.to, f))
      if (f >= 1) {
        this.transition = null
        if (this.orbit) this.orbit.enabled = true
        transition.done?.()
      }
    } else this.orbit?.update()
    const distance = this.perspective.position.distanceTo(this.orbit?.target ?? new THREE.Vector3())
    this.perspective.near = Math.max(0.05, distance / 1000)
    this.perspective.far = Math.max(1000, distance * 20)
    this.perspective.updateProjectionMatrix()
  }

  // --- input ---------------------------------------------------------------------------------

  private resize(): void {
    const width = Math.max(1, this.container.clientWidth)
    const height = Math.max(1, this.container.clientHeight)
    this.viewport = { width, height }
    this.renderer.setSize(width, height)
    this.labelRenderer.setSize(width, height)
    if (!this.fitted) this.fit()
  }

  private listen(): void {
    const canvas = this.renderer.domElement
    const observer = new ResizeObserver(() => this.resize())
    observer.observe(this.container)
    this.cleanups.push(() => observer.disconnect())

    let drag: { id: number; x: number; y: number; moved: boolean; handled: boolean } | null = null
    let space = false
    const local = (event: PointerEvent | WheelEvent) => {
      const rect = canvas.getBoundingClientRect()
      return { x: event.clientX - rect.left, y: event.clientY - rect.top }
    }
    const input = (event: PointerEvent): EngineInput => {
      const screen = local(event)
      return {
        site: this.screenToSite(screen.x, screen.y),
        screen,
        button: event.button,
        shift: event.shiftKey,
        alt: event.altKey,
        mod: event.ctrlKey || event.metaKey,
        space,
        time: event.timeStamp,
      }
    }
    const down = (event: PointerEvent) => {
      const handled = event.button === 0 && (this.inputHandler?.down(input(event)) ?? false)
      drag = { id: event.pointerId, ...local(event), moved: false, handled }
      canvas.setPointerCapture(event.pointerId)
      // A gesture the handler owns (an edit, a drag) is not also an orbit.
      if (handled && this.orbit) this.orbit.enabled = false
    }
    const move = (event: PointerEvent) => {
      const point = local(event)
      if (drag && drag.id === event.pointerId) {
        if (drag.handled) {
          this.inputHandler?.move(input(event))
          return
        }
        const dx = point.x - drag.x
        const dy = point.y - drag.y
        if (drag.moved || Math.hypot(dx, dy) > DRAG_THRESHOLD) {
          drag.moved = true
          if (this.mode !== '3d') this.view.panBy(dx, dy) // in 3D, the orbit controls move
          drag.x = point.x
          drag.y = point.y
        }
        return
      }
      this.inputHandler?.move(input(event))
      const hovered = this.entityAt(point.x, point.y)
      const hoveredLink = hovered ? null : this.linkAt(point.x, point.y)
      if (hovered !== this.hovered || hoveredLink !== this.hoveredLink) {
        this.hovered = hovered
        this.hoverLink(hoveredLink)
        canvas.style.cursor = hovered || hoveredLink ? 'pointer' : ''
        this.events.emit('hover', { entityId: hovered, linkId: hoveredLink })
      }
    }
    const up = (event: PointerEvent) => {
      if (!drag || drag.id !== event.pointerId) return
      const { moved: wasDrag, handled } = drag
      drag = null
      if (handled) {
        this.inputHandler?.up(input(event))
        if (this.orbit && !this.transition) this.orbit.enabled = true
        return
      }
      if (wasDrag) return
      const point = local(event)
      const entityId = this.entityAt(point.x, point.y)
      const linkId = entityId ? null : this.linkAt(point.x, point.y)
      this.events.emit('pick', {
        entityId,
        linkId,
        location: entityId || linkId ? null : this.locationAt(point.x, point.y),
        screen: point,
        site: this.screenToSite(point.x, point.y),
      })
    }
    const keys = (event: KeyboardEvent) => {
      if (event.key === ' ') space = event.type === 'keydown'
    }
    const blur = () => (space = false)
    window.addEventListener('keydown', keys)
    window.addEventListener('keyup', keys)
    window.addEventListener('blur', blur)
    this.cleanups.push(() => {
      window.removeEventListener('keydown', keys)
      window.removeEventListener('keyup', keys)
      window.removeEventListener('blur', blur)
    })
    const wheel = (event: WheelEvent) => {
      event.preventDefault()
      if (this.mode === '3d') return // the orbit controls zoom
      const point = local(event)
      this.view.zoomAt(Math.exp(-event.deltaY * 0.0015), point.x, point.y, this.viewport)
    }
    const leave = () => this.inputHandler?.leave?.()
    canvas.addEventListener('pointerdown', down)
    canvas.addEventListener('pointermove', move)
    canvas.addEventListener('pointerup', up)
    canvas.addEventListener('pointerleave', leave)
    canvas.addEventListener('wheel', wheel, { passive: false })
    this.cleanups.push(() => {
      canvas.removeEventListener('pointerdown', down)
      canvas.removeEventListener('pointermove', move)
      canvas.removeEventListener('pointerup', up)
      canvas.removeEventListener('pointerleave', leave)
      canvas.removeEventListener('wheel', wheel)
    })
  }
}

/** Each material's own opacity and transparency, before any fading. */
const ownOpacity = new WeakMap<THREE.Material, { opacity: number; transparent: boolean }>()

/** Every material under `root` at `opacity` times its own, see-through below 1. */
export function fade(root: THREE.Object3D, opacity: number): void {
  root.traverse((object) => {
    const held = (object as THREE.Mesh).material as THREE.Material | THREE.Material[] | undefined
    for (const material of Array.isArray(held) ? held : held ? [held] : []) {
      let own = ownOpacity.get(material)
      if (!own) {
        own = { opacity: material.opacity, transparent: material.transparent }
        ownOpacity.set(material, own)
      }
      const transparent = own.transparent || opacity < 1
      if (material.transparent !== transparent) material.needsUpdate = true
      material.transparent = transparent
      material.opacity = own.opacity * opacity
    }
  })
}

function circle(radius: number, segments: number): THREE.BufferGeometry {
  const points: THREE.Vector3[] = []
  for (let i = 0; i <= segments; i++) {
    const angle = (i / segments) * Math.PI * 2
    points.push(new THREE.Vector3(Math.cos(angle) * radius, 0, Math.sin(angle) * radius))
  }
  return new THREE.BufferGeometry().setFromPoints(points)
}

/**
 * The geometry of strips rewritten at every update (trails, routes). It has its
 * `position` attribute from the start: three.js builds an object's shader on the first
 * frame that draws it, from the attributes its geometry has then, and an attribute added
 * later never reaches it, so the strips would never show. Swapping the
 * attribute for a bigger one later is fine.
 */
function stripsGeometry(points: Float32Array): THREE.BufferGeometry {
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', dynamicPositions(points))
  geometry.setDrawRange(0, 0)
  return geometry
}

/** Send the GPU the first `floats` of the positions only: the buffer grows by doubling. */
function uploadUsed(geometry: THREE.BufferGeometry, floats: number): void {
  const positions = geometry.getAttribute('position') as THREE.BufferAttribute
  positions.clearUpdateRanges()
  positions.addUpdateRange(0, floats)
  positions.needsUpdate = true
}

function dynamicPositions(points: Float32Array): THREE.BufferAttribute {
  const attribute = new THREE.BufferAttribute(points, 3)
  attribute.setUsage(THREE.DynamicDrawUsage)
  return attribute
}

/** Flat and translucent, seen from above or below; over the floor in 2D (`enter3D` turns depth on). */
function stripMaterial(color: string, opacity: number): THREE.MeshBasicNodeMaterial {
  return new THREE.MeshBasicNodeMaterial({
    color: new THREE.Color(color),
    transparent: true,
    opacity,
    depthTest: false,
    depthWrite: false,
    side: THREE.DoubleSide,
  })
}
