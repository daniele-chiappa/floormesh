<script setup lang="ts">
/**
 * The map editor for one floor of a map's draft (ADR-0016): the floor's
 * drawings as a read-only background, the sketch drawn on top with the editor
 * core, saved automatically with the draft's ETag, previewed by the server.
 */
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  reactive,
  ref,
  shallowRef,
  watch,
} from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { ApiError } from '@/api/http'
import { LiveClient } from '@/api/live'
import { entityIdsOfMap } from '@/api/views'
import {
  buildingRooms,
  checkDraft,
  fetchMap,
  fillArea,
  fetchSketch,
  openDraft,
  previewFloor,
  publishMap,
  editFloor,
  saveSketch,
  takenIds,
  uploadFile,
  zoneFromUnion,
} from '@/api/maps'
import AgentPanel from '@/components/editor/AgentPanel.vue'
import ArrangePanel from '@/components/editor/ArrangePanel.vue'
import LayersPanel from '@/components/editor/LayersPanel.vue'
import NorthCompass from '@/components/NorthCompass.vue'
import PropertiesPanel from '@/components/editor/PropertiesPanel.vue'
import WallPanel from '@/components/editor/WallPanel.vue'
import OpeningPanel from '@/components/editor/OpeningPanel.vue'
import StairsPanel from '@/components/editor/StairsPanel.vue'
import ElevatorPanel from '@/components/editor/ElevatorPanel.vue'
import FlightPanel from '@/components/editor/FlightPanel.vue'
import HelpLink from '@/components/HelpLink.vue'
import WidgetPalette from '@/components/WidgetPalette.vue'
import AddFloorDialog from '@/components/AddFloorDialog.vue'
import { addFloor, floorsOf } from '@/lib/floors'
import { useI18n } from 'vue-i18n'
import { copyToFloor } from '@/lib/copy-floor'
import { formatNumber } from '@/lib/format'
import { phrasesText, phraseText } from '@/lib/phrases'
import { DEFAULT_WALLS, Engine, type WallMode, WidgetLibrary } from '@floormesh/engine'
import {
  connectEditor,
  convertTo,
  convertToSketch,
  doubleLineWalls,
  EditorController,
  formatArea,
  geometry,
  referenceItems,
  RoomsUpkeep,
  shapes,
  sidesOf,
  targetsOf,
  DEFAULT_OPENING,
  DEFAULT_STAIRS,
  type ConvertTarget,
  type OpeningSettings,
  type StairsDrawn,
  type StairsSettings,
  type PreviewOptions,
  type ReferenceItem,
  type StairsShape,
  type WallSide,
  sketchScene,
  storeyHeight,
  type DrawKind,
  type EditorItem,
  type Pt,
  type SketchModel,
  type ToolName,
} from '@floormesh/engine/editor'
import { draftJourney, draftNavigation, type Avoid } from '@/api/mapping'
import type {
  FillResult,
  FloorScene,
  Issue,
  Journey,
  MapInfo,
  NavigationInfo,
  SketchFeature,
  SketchGeometry,
  WallType,
  WsDraftAgent,
  WsDraftElements,
} from '@floormesh/contracts'
import { changedBy, EditorSession, type SaveState } from '@/lib/editor-session'
import { useSession } from '@/stores/session'
import { fetchAgentStatus } from '@/api/agent'
import type { AgentStatus, EditorContext } from '@/lib/agent-types'
import { useOrientation } from '@/lib/orientation'
import { rememberedWall, rememberWall } from '@/lib/wall-settings'
import { noticeState } from '@/lib/notices'
import { depthFirst, placesOfScene, type PlaceRow } from '@/lib/places'
import { rememberedWalls, rememberWalls, WALL_MODES } from '@/lib/walls'
import {
  bandOf,
  describeJourney,
  describeLeg,
  journeyScene,
  legTime,
  profilesOf,
  type RouteEnd,
} from '@/lib/routes'
import {
  WALL_TYPES,
  PRESETS,
  newShape,
  presetFor,
  WIDGET_DRAG_TYPE,
  ZONE_TYPES,
  type DrawPreset,
} from '@/lib/sketch-layers'
import { usePageSubject } from '@/lib/page-title'

const route = useRoute()
const router = useRouter()
const slug = String(route.params.slug)
const floor = String(route.params.floor)

const TOOLS: { name: ToolName; key: string }[] = [
  { name: 'select', key: 'V' },
  { name: 'rectangle', key: 'R' },
  { name: 'polygon', key: 'P' },
  { name: 'polyline', key: 'L' },
  { name: 'wall', key: 'W' },
  { name: 'stairs', key: 'S' },
  { name: 'opening', key: 'D' },
  { name: 'point', key: 'O' },
  { name: 'fill', key: 'F' },
  { name: 'measure', key: 'M' },
]
const TOOL_KINDS: Record<ToolName, DrawKind | null> = {
  select: null,
  rectangle: 'polygon',
  polygon: 'polygon',
  polyline: 'line',
  wall: null,
  stairs: null,
  opening: null,
  point: 'point',
  fill: null,
  measure: null,
}
const GRIDS = [null, 0.1, 0.25, 0.5, 1, 2]

const stage = ref<HTMLDivElement>()
const map = ref<MapInfo | null>(null)
usePageSubject(() => map.value?.title)
const failure = ref<string | null>(null)
const notice = ref<string | null>(null)
const account = useSession()
/** Whose agent is at work on the draft (ADR-0071): the editor stays read-only meanwhile. */
const agentAt = ref<WsDraftAgent | null>(null)
const readOnly = computed(() => agentAt.value !== null)
const mine = computed(() => agentAt.value !== null && agentAt.value.user === account.user?.id)
/** Where the last revision someone else made changed the floor, to show it again. */
const touchedArea = ref<{ min: [number, number]; max: [number, number] } | null>(null)
/** Handed over by the floor this page was opened from, following an agent there. */
const handedOver = takeHandedOver()
/** The map editor's agent (ADR-0071): whether it is on, and its panel open. */
const agentStatus = ref<AgentStatus | null>(null)
const AGENT_OPEN = 'floormesh.editor.agent-open'
const agentOpen = ref(remembered(AGENT_OPEN) === 'true')

function remembered(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function toggleAgent(): void {
  agentOpen.value = !agentOpen.value
  try {
    localStorage.setItem(AGENT_OPEN, String(agentOpen.value))
  } catch {
    // A convenience only.
  }
}

/** Ids the agent's protocol takes (`Identifier`). */
const IDENTIFIER = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/

/** What the editor shows when the person says something to the agent (ADR-0071). */
function agentContext(): EditorContext {
  const ids = [...(editor.value?.selection.ids ?? [])].filter((id) => IDENTIFIER.test(id))
  const selection = ids.slice(0, 200).map((id) => {
    const properties = model.get(id)?.properties
    const kind = String(properties?.generator ?? properties?.layer ?? '').slice(0, 64)
    return { id, kind: kind || null }
  })
  const area = engine.value?.shownArea() ?? null
  const shown = area && area.max[0] > area.min[0] && area.max[1] > area.min[1]
  return {
    floor,
    selection,
    selected: ids.length,
    view_box: shown
      ? { min_x: area.min[0], min_y: area.min[1], max_x: area.max[0], max_y: area.max[1] }
      : null,
  }
}

/** A drawing for the agent, uploaded to the draft's `drawings/`: its path there. */
async function uploadForAgent(file: File): Promise<string> {
  const name = file.name.replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^[^A-Za-z0-9]+/, '')
  const path = `drawings/${name || 'drawing'}`
  await session.adopt(uploadFile(slug, path, file))
  return path
}

/** Before a turn: the editor's changes saved, so that the agent works on them. */
async function saveForAgent(): Promise<boolean> {
  await session.save()
  return session.state === 'saved'
}
const engine = shallowRef<Engine>()
const editor = shallowRef<EditorController>()
const widgetIds = ref<string[]>([])
/** Live entities of a view of this map: the devices a door can be linked to. */
const entityIds = ref<string[]>([])
const library = shallowRef<WidgetLibrary | null>(null)

const state = reactive({
  tool: 'select' as ToolName,
  canUndo: false,
  canRedo: false,
  save: 'saved' as SaveState,
  error: null as string | null,
  selection: [] as string[],
  version: 0,
  snapping: true,
  grid: 0.5 as number | null,
  snapToDrawings: true,
  preset: PRESETS.find((p) => p.id === 'zone:picking')!,
  widget: null as string | null,
  warnings: [] as string[],
  /** The picked element of the drawings, to hide or convert, and all those picked. */
  drawing: null as ReferenceItem | null,
  drawings: [] as ReferenceItem[],
  /** What picked elements of the drawings become (ADR-0057, iteration 15). */
  convert: {
    target: 'wall' as Target,
    /** Walls from double lines (ADR-0062): how far apart their faces may be, in cm. */
    fromCm: 5,
    toCm: 60,
    thickness: 0.2,
    height: 3,
    side: 'axis' as WallSide,
    zoneType: 'storage' as string,
    /** Stairs filling a rectangle: one flight or two side by side (ADR-0064). */
    shape: 'straight' as StairsShape,
    /** Stairs and ramps on a line: metres; empty, theirs. */
    width: '' as number | '',
    /** Stairs, ramps and shafts: the floor they reach; empty, the next one up. */
    to: '',
  },
  /** The fill tool's last area (iteration 15): what it is kept as, the gaps it closes. */
  fill: {
    toleranceCm: 5,
    as: 'zone:picking',
    result: null as FillResult | null,
    busy: false,
  },
  hidden: [] as string[],
  busy: false,
  /** The last check of the draft (every floor), or `null` before the first one. */
  issues: null as Issue[] | null,
  /** The floor's places (ADR-0025), as the server last built the draft. */
  places: [] as PlaceRow[],
  /** What the Wall tool draws next (ADR-0062), as this browser last left it. */
  wall: rememberedWall(),
  opening: { ...DEFAULT_OPENING } as OpeningSettings,
  /** What the Stairs tool draws next (ADR-0064). */
  stairs: { ...DEFAULT_STAIRS } as StairsSettings,
  /** Every wall's dimensions shown, not only the selection's. */
  dimensions: rememberedDimensions(),
})
/** Where the Wall tool asks the next segment's thickness, on the screen. */
const wallPrompt = ref<{ x: number; y: number; thickness: number } | null>(null)
const wallPromptInput = ref<HTMLInputElement | null>(null)

watch(
  () => state.wall,
  (settings) => {
    if (editor.value) editor.value.wallSettings = settings
    rememberWall(settings)
  },
)
watch(
  () => state.opening,
  (settings) => {
    if (editor.value) editor.value.openingSettings = settings
  },
)
watch(
  () => state.stairs,
  (settings) => {
    if (editor.value) editor.value.stairsSettings = settings
  },
)
/** The stairs the Stairs tool is drawing, with their steps, for its panel. */
const stairsDrawn = ref<StairsDrawn | null>(null)

/** The Wall tool's question, where its last point is on the screen. */
function placeWallPrompt(): void {
  const asked = editor.value?.wallPrompt ?? null
  const screen = asked ? engine.value?.screenOf(asked.at[0], asked.at[1]) : null
  const before = wallPrompt.value
  wallPrompt.value =
    asked && screen ? { x: screen.x, y: screen.y, thickness: asked.thickness } : null
  if (wallPrompt.value && !before) void nextTick(() => wallPromptInput.value?.select())
}

function answerWallPrompt(event: Event): void {
  const input = event.target as HTMLInputElement
  editor.value?.answerWall(Number(input.value))
  input.blur()
}
const hiddenDrawings = reactive(new Set<string>())
/** Drawings (files) hidden whole, and how opaque the drawings are drawn (iteration 15). */
const hiddenSources = reactive(new Set<string>())
const drawingsOpacity = ref(rememberedOpacity())
const hiddenSketch = reactive(new Set<string>())
const lockedSketch = reactive(new Set<string>())

const session = new EditorSession(slug, floor, {
  openDraft,
  fetchSketch,
  saveSketch,
  previewFloor,
  publishMap,
  editFloor,
  checkDraft,
})

/** The map's kinds of walls (ADR-0062): built in, its own over them, as the draft has them
 * (read again whenever the session's draft changes). */
const draftVersion = ref(0)
const ownWallTypes = computed<WallType[]>(() => {
  void draftVersion.value
  return session.wallTypes
})
const wallTypes = computed(() => {
  const found = new Map(WALL_TYPES.map((t) => [t.id, t]))
  for (const type of ownWallTypes.value) found.set(type.id, type)
  return found
})
const wallTypeList = computed(() => [...wallTypes.value.values()])

watch(wallTypes, (types) => {
  if (editor.value) editor.value.wallTypes = types
  renderSketch()
})

/** A kind of wall kept in the map, a new one or a new version of one. */
async function saveWallType(type: WallType): Promise<void> {
  const others = ownWallTypes.value.filter((t) => t.id !== type.id)
  await session.saveWallTypes([...others, type])
}

async function deleteWallType(id: string): Promise<void> {
  if (await session.saveWallTypes(ownWallTypes.value.filter((t) => t.id !== id))) {
    if (state.wall.type === id) state.wall = { ...state.wall, type: null }
  }
}

let follower: LiveClient | null = null
/** Publishing from here: the draft's news is not followed any more, since loading the floor
 * again would open a new draft on the map just published, ahead of it for nothing. */
let publishing = false
/** Zone ids other published maps use: new shapes never take them (iteration 17). */
let elsewhere: string[] = []
/** Whether the draft's changes reach the editor (its first `draft` message came). */
const following = ref(false)
let model: SketchModel = session.model
let disconnect: (() => void) | null = null
let cleanups: (() => void)[] = []
let frame: number | null = null

const canWrite = computed(() => map.value?.access === 'write' || map.value?.access === 'admin')
/** The device roles of the station widgets (ADR-0025), for their fixtures' devices. */
const stationRoles = computed<Record<string, string[]>>(() => {
  const found: Record<string, string[]> = {}
  for (const id of widgetIds.value) {
    const station = library.value?.info(id)?.spec.station
    if (station) found[id] = station.devices.map((d) => d.role)
  }
  return found
})

/** The floor's zones, for a zone to name its place. */
const zoneIds = computed(() => {
  void state.version
  const drawn = (session.base?.primitives ?? []).filter((p) => p.kind === 'zone').map((p) => p.id)
  const sketched = model.ids().filter((id) => model.get(id)!.properties.generator === 'zone')
  return [...new Set([...drawn, ...sketched])].sort()
})
/** Areas united into zones of a use (ADR-0062), added in one undo; why not, if not. */
async function uniteAreas(
  ids: string[],
  use: string,
  name: string | null,
  gap: number,
): Promise<string | null> {
  const features = ids.flatMap((id) => {
    const item = model.get(id)
    return item ? [{ type: 'Feature', geometry: item.geometry, properties: item.properties }] : []
  }) as SketchFeature[]
  if (!features.length) return t('editorPage.chooseAreas')
  try {
    const request = { features: features as [SketchFeature, ...SketchFeature[]], use, name, gap }
    const found = await zoneFromUnion(slug, floor, request)
    editor.value?.addItems(found.zones, 'Zone from union')
    return null
  } catch (error) {
    return error instanceof Error ? error.message : String(error)
  }
}

/** The floor's buildings, for an area to be one's (ADR-0062). */
const buildingIds = computed(() => {
  void state.version
  return model.ids().filter((id) => model.get(id)!.properties.generator === 'building')
})
const selectedItems = computed<EditorItem[]>(() => {
  void state.version
  return state.selection.flatMap((id) => model.get(id) ?? [])
})
/** An elevator's shaft selected alone: its floors and doors' panel (ADR-0064). */
const selectedElevator = computed(() => {
  const [item, ...more] = selectedItems.value
  return item && !more.length && item.properties.generator === 'elevator' ? item : null
})
/** A stairs or a ramp selected alone: who takes it (ADR-0066). */
const selectedFlight = computed(() => {
  const [item, ...more] = selectedItems.value
  const generator = item?.properties.generator
  return item && !more.length && (generator === 'stairs' || generator === 'ramp') ? item : null
})
const sketchLayers = computed(() => {
  void state.version
  return countLayers(model.ids().map((id) => model.get(id)!.properties.layer))
})
const drawingLayers = ref<{ name: string; count: number }[]>([])

function countLayers(names: string[]): { name: string; count: number }[] {
  const counts = new Map<string, number>()
  for (const name of names) counts.set(name, (counts.get(name) ?? 0) + 1)
  return [...counts]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([name, count]) => ({ name, count }))
}

/** Layer names are matched as globs by views; these are exact names. */
function exact(name: string): string {
  return name.replace(/[*?[\]]/g, (c) => `[${c}]`)
}

// --- scene ---------------------------------------------------------------------------------

/** The drawings, without those hidden whole: the floor's only one hides every primitive. */
function withoutHiddenSources(base: FloorScene): FloorScene {
  const hidden = (session.preview?.sources ?? []).filter((s) => hiddenSources.has(s.file))
  if (!hidden.length) return base
  if (hidden.some((s) => s.ids === null)) return { ...base, primitives: [] }
  const ids = new Set(hidden.flatMap((s) => s.ids ?? []))
  return { ...base, primitives: base.primitives.filter((p) => !ids.has(p.id)) }
}

function baseScene(): FloorScene {
  const base = session.base ?? {
    schema_version: 1,
    north: null,
    site: slug,
    floor: { id: floor, name: null, elevation: 0, height: null, slab: 0.25, ceiling: null },
    bounds: { min: [0, 0], max: [0, 0] },
    primitives: [],
  }
  if (base.primitives.length) return withoutHiddenSources(base)
  // No drawings (a map drawn from scratch): fit on the sketch, or on a default area.
  const box = geometry.boundsOf(
    model.ids().flatMap((id) => shapes.allPoints(model.get(id)!.geometry)),
  )
  const bounds: FloorScene['bounds'] =
    box && box.maxX > box.minX && box.maxY > box.minY
      ? { min: [box.minX, box.minY], max: [box.maxX, box.maxY] }
      : { min: [0, 0], max: [40, 30] }
  return { ...base, bounds }
}

let fittedToDrawings = false
let oriented = false

function showBase(): void {
  const current = engine.value
  if (!current) return
  const base = baseScene()
  current.loadScene(base)
  // Turned as this browser last turned this map, once its north is known (ADR-0059).
  if (!oriented && current.north !== null) {
    oriented = true
    if (rememberedOrientation() === 'north') orient('north', false)
  }
  // Fit once the server's preview has arrived, not on the placeholder shown until then.
  if (session.base && !fittedToDrawings) {
    current.fit()
    // Following the agent from another floor: as that floor was looked at (ADR-0071).
    if (handedOver?.view) {
      current.view.center = { ...handedOver.view.center }
      current.view.scale = handedOver.view.scale
    }
    fittedToDrawings = true
  }
  current.setLayers({ show: [], hide: [...hiddenDrawings].map(exact) })
  drawingLayers.value = countLayers(base.primitives.map((p) => p.layer))
  drawingSources.value = (session.preview?.sources ?? []).map((s) => ({
    name: s.file,
    count: s.primitives,
  }))
  // Every drawing's ids, those hidden whole too, and other maps' zones: new shapes never
  // take them (publishing refuses a zone id another published map has).
  model.reserve([...(session.base?.primitives ?? []).map((p) => p.id), ...elsewhere])
  editor.value?.setDrawings(
    referenceItems(base, (p) => !hiddenDrawings.has(p.layer)),
    { snap: state.snapToDrawings },
  )
  state.hidden = session.hidden
  const report = session.preview?.report
  state.warnings = phrasesText(report?.warnings ?? [], report?.warning_phrases)
  state.places = session.preview ? depthFirst(placesOfScene(session.preview.scene)) : []
  renderSketch()
}

/** Which way the editor is turned (ADR-0059), for each map in this browser. */
const {
  orientation,
  northOnScreen,
  orient,
  remembered: rememberedOrientation,
  follow: followNorth,
} = useOrientation(engine, () => `floormesh.orientation.editor:${slug}`)

function opacityKey(): string {
  return `floormesh.editor.opacity:${slug}`
}

function rememberedOpacity(): number {
  try {
    const kept = Number(localStorage.getItem(opacityKey()))
    return kept >= 0.1 && kept <= 1 ? kept : 1
  } catch {
    return 1
  }
}

/** The drawings faded to trace over them, as this browser last faded this map's. */
function setDrawingsOpacity(opacity: number): void {
  drawingsOpacity.value = opacity
  engine.value?.setSceneOpacity(opacity)
  try {
    localStorage.setItem(opacityKey(), String(opacity))
  } catch {
    // Storage refused: the choice lasts as long as the page.
  }
}

function toggleSource(file: string): void {
  toggle(hiddenSources, file)
  showBase()
}

/** The floor's drawings by file, as the last preview built them. */
const drawingSources = ref<{ name: string; count: number }[]>([])

/** 2D or 3D (ADR-0020): the same sketch and tools, the same history. */
const mode = ref<'2d' | '3d'>('2d')

function switchMode(next: '2d' | '3d'): void {
  engine.value?.setMode(next)
}

/**
 * How walls are drawn in 3D (iteration 19): cut down where the camera looks into a building
 * until this browser chooses otherwise for the map. The walls selected stand whole, and with
 * the Opening tool the wall pointed at (`connectEditor`).
 */
const WALLS_KEY = `floormesh.editor.walls.${slug}`
const wallMode = ref<WallMode>(rememberedWalls(WALLS_KEY, 'cut'))

function setWalls(mode: WallMode): void {
  wallMode.value = mode
  engine.value?.setWalls({ mode, plinth: DEFAULT_WALLS.plinth })
  rememberWalls(WALLS_KEY, mode)
}

/** The draft's other floors, to show as ghosts in 3D and to copy items to. */
const otherFloors = computed(() => {
  void state.version
  const floors = (session.draft?.manifest?.floors ?? []) as { id?: unknown }[]
  return floors.flatMap((f) => (typeof f.id === 'string' && f.id !== floor ? [f.id] : []))
})
type Ghosts = 'none' | 'below' | 'all'
const ghosts = ref<Ghosts>('none')

/**
 * In 3D, the other floors of the draft as translucent ghosts at their elevations: none,
 * those below the floor edited (iteration 19), or all of them.
 */
async function showGhosts(shown: Ghosts): Promise<void> {
  const current = engine.value
  if (!current) return
  ghosts.value = shown
  if (shown !== 'none') {
    try {
      for (const other of otherFloors.value) {
        current.addFloorScene((await previewFloor(slug, other)).scene)
      }
    } catch (error) {
      failure.value = t('editorPage.cannotGhosts', {
        why: error instanceof ApiError ? error.message : String(error),
      })
    }
  }
  current.setGhosts(shown !== 'none')
  current.setFloorDisplay(shown === 'none' ? 'current' : shown)
}

const copyTarget = ref('')

/** Copy the selection to another floor of the draft (after saving this one). */
async function copySelection(): Promise<void> {
  const target = copyTarget.value
  const items = state.selection.flatMap((id) => {
    const item = model.get(id)
    return item ? [item] : []
  })
  if (!target || !items.length) return
  try {
    await saveNow()
    const { data, etag } = await fetchSketch(slug, target)
    const { sketch, ids } = copyToFloor(items, data, target)
    const saved = await saveSketch(slug, target, sketch, session.etag ?? etag)
    session.etag = saved.etag
    notice.value = t('editorPage.copied', { n: ids.length, floor: target }, ids.length)
    if (ghosts.value !== 'none')
      engine.value?.addFloorScene((await previewFloor(slug, target)).scene)
  } catch (error) {
    failure.value = t('editorPage.cannotCopy', {
      why: error instanceof ApiError ? error.message : String(error),
    })
  }
}

/** What the sketch's walls are built as besides the sketch: the storey's height, the map's
 * kinds of walls. */
function previewOptions(): PreviewOptions {
  const floors = (session.draft?.manifest?.floors ?? []) as Parameters<typeof storeyHeight>[0]
  return {
    storeyHeight: storeyHeight(floors, floor),
    wallTypes: wallTypes.value,
    floors: floorLevels.value,
    floor,
  }
}

/** The draft's floors and their elevations, for stairs (ADR-0064). */
const floorLevels = computed(() =>
  ((session.draft?.manifest?.floors ?? []) as { id?: unknown; elevation?: unknown }[]).flatMap(
    (f) =>
      typeof f.id === 'string' ? [{ id: f.id, elevation: Number(f.elevation ?? 0) || 0 }] : [],
  ),
)

/** The draft's floors with their names, for the elevator's panel. */
// --- the draft's floors: another opened, one added ------------------------------------------

const { t, te } = useI18n()
const floorMenu = ref(false)
const addingFloor = ref<InstanceType<typeof AddFloorDialog> | null>(null)
const draftFloors = computed(() => {
  void state.version
  return floorsOf(session.draft?.manifest)
})
const floorShown = computed(() => draftFloors.value.find((f) => f.id === floor)?.name ?? floor)

/** Another floor opened, this one's changes saved first. */
async function goToFloor(id: string): Promise<void> {
  floorMenu.value = false
  if (id === floor) return
  await saveNow()
  await router.push({ name: 'map-edit', params: { slug, floor: id } })
}

function askForFloor(): void {
  floorMenu.value = false
  addingFloor.value?.open()
}

/** A floor added to the draft, this one's changes saved first; then it opens. */
async function createFloor(fields: { name: string; elevation: number }): Promise<void> {
  await saveNow()
  const added = await addFloor(slug, draftFloors.value, fields, session.etag)
  await session.adopt(Promise.resolve(added.draft))
  await router.push({ name: 'map-edit', params: { slug, floor: added.floor } })
}

function leaveFloorMenu(event: FocusEvent): void {
  const into = event.relatedTarget as Node | null
  if (!into || !(event.currentTarget as HTMLElement).contains(into)) floorMenu.value = false
}

const namedFloors = computed(() => {
  const named = (session.draft?.manifest?.floors ?? []) as { id?: unknown; name?: unknown }[]
  return floorLevels.value.map((f) => {
    const name = named.find((n) => n.id === f.id)?.name
    return { ...f, name: typeof name === 'string' && name ? name : null }
  })
})

/**
 * Stairs, a ramp or a shaft drawn on another floor, picked among what the build put here
 * (its void, its walls, its door: ADR-0064): edited on the floor it is drawn on.
 */
const ghost = computed(() => {
  const picked = state.drawings.length === 1 ? state.drawing : null
  const said = (picked?.primitive.properties ?? {}) as Record<string, unknown>
  const from = said.from
  const id =
    typeof said.vertical === 'string'
      ? said.vertical
      : typeof said.elevator === 'string'
        ? said.elevator
        : null
  if (typeof from !== 'string' || !from || from === floor || !id) return null
  const of = typeof said.of === 'string' ? said.of : 'elevator'
  const kind = of === 'stairs' || of === 'ramp' ? of : 'elevator'
  const name = namedFloors.value.find((f) => f.id === from)?.name ?? from
  return { id, kind, from, name }
})

/** Open the floor something is drawn on, with it selected. */
async function editOn(from: string, id: string): Promise<void> {
  await saveNow()
  await router.push({ name: 'map-edit', params: { slug, floor: from }, query: { select: id } })
}

/** The floors above this one, nearest first: those stairs drawn here may reach. */
const floorsAbove = computed(() => {
  const own = floorLevels.value.find((f) => f.id === floor)
  const named = (session.draft?.manifest?.floors ?? []) as { id?: unknown; name?: unknown }[]
  return floorLevels.value
    .filter((f) => own && f.elevation > own.elevation)
    .sort((a, b) => a.elevation - b.elevation)
    .map((f) => {
      const name = named.find((n) => n.id === f.id)?.name
      return { id: f.id, name: typeof name === 'string' && name ? name : null }
    })
})

function renderSketch(): void {
  if (frame !== null) return
  frame = requestAnimationFrame(() => {
    frame = null
    engine.value?.setOverlayScene('sketch', sketchScene(model, baseScene(), previewOptions()), {
      show: [],
      hide: [...hiddenSketch].map(exact),
    })
  })
}

// --- the editor ----------------------------------------------------------------------------

function create(kind: DrawKind, geometry: SketchGeometry): Omit<EditorItem, 'id'> | null {
  const preset = presetFor(kind, state.preset)
  state.preset = preset
  if (preset.generator === 'fixture' && !state.widget) {
    notice.value = t('editorPage.chooseWidget')
    return null
  }
  return {
    geometry,
    properties: {
      ...newShape(preset),
      ...(preset.generator === 'fixture' ? { widget: state.widget } : {}),
    } as EditorItem['properties'],
  }
}

function setup(next: SketchModel): void {
  for (const cleanup of cleanups) cleanup()
  disconnect?.()
  editor.value?.dispose()
  model = next
  knowBuildings()
  const controller = new EditorController({
    document: model,
    scale: () => engine.value?.pixelScale() ?? 10,
    preview: previewOptions,
    create,
    locked: (item) =>
      lockedSketch.has(item.properties.layer) || hiddenSketch.has(item.properties.layer),
    snap: { grid: state.grid },
  })
  controller.snapping = state.snapping
  controller.wallSettings = state.wall
  controller.openingSettings = state.opening
  controller.stairsSettings = state.stairs
  controller.wallTypes = wallTypes.value
  controller.dimensions = state.dimensions
  editor.value = controller
  // Opened to edit something drawn here (`?select=`, from another floor): selected, shown.
  const asked = route.query.select
  if (typeof asked === 'string' && model.get(asked))
    focusIssue({ floor, ids: [asked], layer: null })
  // A building's rooms are worked out again after each change to its walls (ADR-0062).
  const rooms = new RoomsUpkeep(
    controller.history,
    (building, features) => buildingRooms(slug, floor, { building, features }),
    {
      failed: (error) => {
        const message = error instanceof Error ? error.message : String(error)
        notice.value = t('editorPage.roomsFailed', { why: message })
      },
    },
  )
  // Development builds hand the editor to the benches, as the engine to acceptance tests.
  if (import.meta.env.DEV && stage.value) Object.assign(stage.value, { editor: controller })
  cleanups = [
    () => rooms.dispose(),
    session.attach(controller.history),
    controller.history.on('change', ({ canUndo, canRedo }) => {
      state.canUndo = canUndo
      state.canRedo = canRedo
    }),
    controller.selection.on('change', ({ ids }) => (state.selection = [...ids])),
    controller.on('drawing', ({ item, items }) => {
      state.drawing = item
      state.drawings = [...items]
      proposeTarget()
    }),
    controller.on('fill', ({ point }) => void fillAt(point)),
    controller.on('overlay', placeWallPrompt),
    controller.on('overlay', () => (stairsDrawn.value = controller.stairsDrawn)),
    controller.on('dimension', askDimension),
    // Escape gives the area up: the panel lets it go too.
    controller.on('area', ({ ring }) => {
      if (!ring && state.fill.result?.closed) state.fill.result = null
    }),
    controller.on('tool', ({ tool }) => {
      state.tool = tool
      state.fill.result = null
      const kind = TOOL_KINDS[tool]
      if (kind) state.preset = presetFor(kind, state.preset)
    }),
    model.on('change', () => {
      state.version++
      renderSketch()
      sayBuildings()
    }),
  ]
  state.selection = []
  state.canUndo = false
  state.canRedo = false
  state.version++
  if (engine.value) disconnect = connectEditor(engine.value, controller)
  showBase()
}

// --- filling areas (iteration 15) -----------------------------------------------------------

/** What a filled area can be kept as. */
const FILL_AS = PRESETS.filter((p) => p.generator === 'zone' || p.generator === 'floor')
let fills = 0

/** The area a click of the fill tool lands in, worked out by the server on the floor as
 * saved: the sketch is saved first, so that walls just drawn bound it. */
async function fillAt(point: Pt): Promise<void> {
  const asked = ++fills
  state.fill.busy = true
  state.fill.result = null
  editor.value?.showFill(null)
  try {
    await session.save()
    const tolerance = Math.min(0.5, Math.max(0.005, state.fill.toleranceCm / 100))
    const result = await fillArea(slug, floor, { point: [point[0], point[1]], tolerance })
    if (asked !== fills) return // a later click won
    state.fill.result = result
    if (result.polygon && result.area !== null && result.area !== undefined) {
      editor.value?.showFill(result.polygon, formatArea(result.area))
    }
  } catch (error) {
    if (asked !== fills) return
    const message = error instanceof Error ? error.message : String(error)
    state.fill.result = { closed: false, polygon: null, area: null, message }
  } finally {
    if (asked === fills) state.fill.busy = false
  }
}

/** Keep the area found as a zone or a floor, in one undoable step; it is selected. */
function keepFilled(): void {
  const ring = state.fill.result?.polygon
  const preset = FILL_AS.find((p) => p.id === state.fill.as)
  if (!ring || !preset || !editor.value) return
  state.preset = preset
  const coordinates = [[...ring, ring[0]!].map(([x, y]) => [x, y])]
  editor.value.place('polygon', { type: 'Polygon', coordinates } as SketchGeometry)
  state.fill.result = null
  editor.value.showFill(null)
}

// --- walking routes (ADR-0028), between floors too (ADR-0065) ------------------------------

/** The ends picked so far while trying a route, or `null` when not trying one. */
const routing = ref<RouteEnd[] | null>(null)
/** The floor the route ends on: the second click is a point of it. */
const routeTo = ref(floor)
const avoidStairs = ref(false)
const avoidElevators = ref(false)
/** Who the route is tried as: a profile of the draft (ADR-0066). */
const routeAs = ref('person')
const routeResult = ref<{
  ends: RouteEnd[]
  journey: Journey | null
  navigation: NavigationInfo
  as: string
} | null>(null)

/** The draft's profiles: the built-in ones and its manifest's. */
const draftProfiles = computed(() => profilesOf(session.draft?.manifest ?? null))
const drives = computed(
  () => draftProfiles.value.find((p) => p.id === routeResult.value?.as)?.kind === 'vehicle',
)

/** The floor as last built, in short: who takes its stairs, ramps and elevators. */
const floorNavigation = ref<NavigationInfo | null>(null)
const selectedVertical = computed(() => selectedElevator.value ?? selectedFlight.value)
const verticalInfo = computed(() => {
  const id = selectedVertical.value?.properties.id
  return floorNavigation.value?.verticals.find((v) => v.id === id) ?? null
})
let navigationOf: unknown = null
watch([() => session.preview, selectedVertical], async ([preview, vertical]) => {
  if (!preview || !vertical || navigationOf === preview) return
  navigationOf = preview
  try {
    floorNavigation.value = await draftNavigation(slug, floor)
  } catch {
    navigationOf = null // asked again next time
  }
})

const elevations = computed(() =>
  Object.fromEntries(floorLevels.value.map((f) => [f.id, f.elevation])),
)

function drawRoute(ends: RouteEnd[], journey: Journey | null, as = 'person'): void {
  const band = journey ? bandOf(draftProfiles.value.find((p) => p.id === as)) : null
  engine.value?.setOverlayScene(
    'route',
    journeyScene(baseScene(), ends, journey, elevations.value, band),
  )
}

/** The next two clicks on the map are the route's ends (the editor's tools wait). */
function startRouting(): void {
  const current = engine.value
  if (!current || !session.preview) return
  disconnect?.()
  disconnect = null
  routing.value = []
  current.setInputHandler({
    down: (input) => {
      if (input.button !== 0 || input.space) return false
      void pickRouteEnd([input.site.x, input.site.y])
      return true
    },
    move: () => undefined,
    up: () => undefined,
  })
}

function stopRouting(): void {
  routing.value = null
  engine.value?.setInputHandler(null)
  if (engine.value && editor.value) disconnect = connectEditor(engine.value, editor.value)
}

async function pickRouteEnd(point: [number, number]): Promise<void> {
  const picked = routing.value ?? []
  const ends = [...picked, { floor: picked.length ? routeTo.value : floor, point }]
  routing.value = ends
  drawRoute(ends, null)
  if (ends.length < 2 || !session.preview) return
  stopRouting()
  await findRoute(ends)
}

/** The journey between the two ends on the draft as saved, and this floor's walkable area. */
async function findRoute(ends: RouteEnd[]): Promise<void> {
  const avoid: Avoid[] = [
    ...(avoidStairs.value ? (['stairs'] as const) : []),
    ...(avoidElevators.value ? (['elevators'] as const) : []),
  ]
  const [start, goal] = ends as [RouteEnd, RouteEnd]
  const at = (end: RouteEnd) => ({ floor: end.floor, x: end.point[0], y: end.point[1] })
  const as = routeAs.value
  try {
    await saveNow()
    const [journey, navigation] = await Promise.all([
      draftJourney(slug, at(start), at(goal), avoid, as),
      draftNavigation(slug, floor),
    ])
    routeResult.value = { ends, journey, navigation, as }
    floorNavigation.value = navigation
    drawRoute(ends, journey, as)
  } catch (error) {
    failure.value = error instanceof Error ? error.message : String(error)
  }
}

/** A floor of the draft by its name, else its id. */
function floorName(id: string): string {
  return namedFloors.value.find((f) => f.id === id)?.name ?? id
}

/** The route tried, drawn again (the scene was: 2D or 3D). */
function redrawRoute(): void {
  const result = routeResult.value
  if (result) drawRoute(result.ends, result.journey, result.as)
  else if (routing.value?.length) drawRoute(routing.value, null)
}

/** The options changed: the same ends, again. */
function routeAgain(): void {
  if (routeResult.value) void findRoute(routeResult.value.ends)
}

/** The floor it ends on changed: the same point, on that floor. */
function endOnAgain(): void {
  if (!routeResult.value) return
  const [start, goal] = routeResult.value.ends as [RouteEnd, RouteEnd]
  void findRoute([start, { ...goal, floor: routeTo.value }])
}

function clearRoute(): void {
  routeResult.value = null
  engine.value?.setOverlayScene('route', null)
}

function selectTool(name: ToolName): void {
  editor.value?.setTool(name)
}

function setGrid(value: string): void {
  state.grid = value === '' ? null : Number(value)
  if (editor.value) editor.value.grid = state.grid
}

function toggleSnapping(): void {
  state.snapping = !state.snapping
  if (editor.value) editor.value.snapping = state.snapping
}

const DIMENSIONS_KEY = 'floormesh.editor.dimensions'

/** Every wall's dimensions shown, as this browser last chose; else the selection's only. */
function rememberedDimensions(): boolean {
  try {
    return localStorage.getItem(DIMENSIONS_KEY) === 'all'
  } catch {
    return false
  }
}

function toggleDimensions(): void {
  state.dimensions = !state.dimensions
  if (editor.value) editor.value.dimensions = state.dimensions
  try {
    localStorage.setItem(DIMENSIONS_KEY, state.dimensions ? 'all' : 'selection')
  } catch {
    // Storage refused: the choice lasts as long as the page.
  }
}

/** A wall's dimension being typed again, where it is on the screen. */
const dimensionAsked = ref<{
  item: string
  segment: number
  x: number
  y: number
  length: number
} | null>(null)
const dimensionInput = ref<HTMLInputElement | null>(null)

function askDimension(asked: { item: string; segment: number; at: Pt; length: number }): void {
  const screen = engine.value?.screenOf(asked.at[0], asked.at[1])
  if (!screen) return
  dimensionAsked.value = {
    item: asked.item,
    segment: asked.segment,
    x: screen.x,
    y: screen.y,
    length: Math.round(asked.length * 1000) / 1000,
  }
  void nextTick(() => dimensionInput.value?.select())
}

function answerDimension(event: Event): void {
  const asked = dimensionAsked.value
  const value = Number((event.target as HTMLInputElement).value.replace(',', '.'))
  dimensionAsked.value = null
  if (asked && value > 0) editor.value?.setLength(asked.item, asked.segment, value)
}

function toggle(set: Set<string>, name: string): void {
  if (set.has(name)) set.delete(name)
  else set.add(name)
}

function toggleDrawing(name: string): void {
  toggle(hiddenDrawings, name)
  showBase()
}

function toggleSketch(name: string): void {
  toggle(hiddenSketch, name)
  editor.value?.selection.retain((id) => !hiddenSketch.has(model.get(id)?.properties.layer ?? ''))
  renderSketch()
}

/** The picked elements as they are in the sketch (those the sketch can hold). */
const asIs = computed(() => state.drawings.flatMap((d) => convertToSketch(d) ?? []))

/** What picked elements become: a target of each, or walls from pairs of them (ADR-0062). */
type Target = ConvertTarget | 'double-wall'
/** What the picked elements can become, those most can become first. */
const convertTargets = computed<Target[]>(() => {
  const counts = new Map<Target, number>()
  for (const d of state.drawings)
    for (const t of targetsOf(d)) counts.set(t, (counts.get(t) ?? 0) + 1)
  const order: Target[] = [
    'zone',
    'wall',
    'rack',
    'floor',
    'location',
    'door',
    'stairs',
    'ramp',
    'elevator',
  ]
  const found = order.filter((t) => counts.has(t)).sort((a, b) => counts.get(b)! - counts.get(a)!)
  // Two lines or more may be walls' faces.
  return (counts.get('wall') ?? 0) >= 2 ? [...found, 'double-wall'] : found
})
/** Walls from the picked elements' double lines, and the elements none of whose lines
 * found a pair (ADR-0062). */
const doubled = computed(() =>
  state.convert.target === 'double-wall'
    ? doubleLineWalls(state.drawings, {
        minimum: state.convert.fromCm / 100,
        maximum: state.convert.toCm / 100,
        height: state.convert.height,
      })
    : null,
)
/** The wall sides every picked line or outline allows. */
const wallSides = computed<WallSide[]>(() => {
  const all = state.drawings.map(sidesOf).filter((sides) => sides.length)
  return all.length ? all.reduce((a, b) => a.filter((s) => b.includes(s))) : ['axis']
})
const converted = computed(
  () =>
    doubled.value?.walls ??
    state.drawings.flatMap(
      (d) =>
        convertTo(d, state.convert.target as ConvertTarget, {
          thickness: state.convert.thickness,
          height: state.convert.height,
          side: state.convert.side,
          zoneType: state.convert.zoneType,
          shape: state.convert.shape,
          ...(typeof state.convert.width === 'number' && state.convert.width > 0
            ? { width: state.convert.width }
            : {}),
          ...(state.convert.to ? { to: state.convert.to } : {}),
        }) ?? [],
    ),
)
/** Stairs or a ramp, or a shaft: what goes up to another floor. */
const climbs = computed(() => ['stairs', 'ramp', 'elevator'].includes(state.convert.target))
/** Picked lines, which stairs and ramps walk along, and outlines, which they fill. */
const pickedLines = computed(() => state.drawings.some((d) => sidesOf(d).includes('left')))
const pickedOutlines = computed(() => state.drawings.some((d) => sidesOf(d).includes('inside')))
/** The sides stairs and ramps take of the line they are drawn along. */
const stairsSide = (side: WallSide) => side === 'axis' || side === 'left' || side === 'right'
const pickedLayers = computed(() => {
  const counts = new Map<string, number>()
  for (const d of state.drawings) counts.set(d.layer, (counts.get(d.layer) ?? 0) + 1)
  return [...counts].sort((a, b) => b[1] - a[1])
})
const convertLabel = computed(() => {
  const n = converted.value.length
  const what =
    state.convert.target === 'zone'
      ? t('drawingPanel.zoneOf', {
          type: t(`fields.zone.type.options.${state.convert.zoneType}`),
        })
      : t(`drawingPanel.targets.${state.convert.target}`)
  return t('drawingPanel.convert', { n, what }, n)
})

/** A target that fits what was picked: an outline becomes a zone, a line a wall. */
function proposeTarget(): void {
  if (!convertTargets.value.includes(state.convert.target)) {
    state.convert.target = convertTargets.value[0] ?? 'wall'
  }
  if (!wallSides.value.includes(state.convert.side)) state.convert.side = 'axis'
}

/** Keep only the picked elements of one layer: a box picks every layer it crosses. */
function onlyLayer(layer: string): void {
  editor.value?.selectDrawings(state.drawings.filter((d) => d.layer === layer))
}

async function busy(action: () => Promise<unknown>): Promise<void> {
  state.busy = true
  try {
    await action()
  } finally {
    state.busy = false
  }
}

/** Hide the picked elements of the drawings (the floor's `suppress`). */
const hideDrawing = () =>
  busy(async () => {
    const ids = state.drawings.map((d) => d.id)
    if (!ids.length) return
    editor.value?.selectDrawing(null)
    await session.suppress(ids)
  })

/** Copy the picked elements into the sketch as they are, with their ids, and hide them. */
const convertDrawing = () => convertMany(asIs.value, 'Convert to sketch')

/** Make the picked elements walls, zones, racks... in the sketch, and hide them. */
const convertDrawingsTo = () =>
  convertMany(converted.value, `Convert to ${state.convert.target}`, doubled.value?.used)

function convertMany(items: EditorItem[], label: string, originals?: string[]): Promise<void> {
  return busy(async () => {
    if (!items.length) return
    editor.value?.selectDrawing(null)
    if (await session.convertMany(items, label, originals)) {
      editor.value?.selection.set(items.map((item) => item.id))
    }
  })
}

const restore = (id: string) => busy(() => session.suppress([id], false))

function setSnapToDrawings(on: boolean): void {
  state.snapToDrawings = on
  showBase()
}

function setPreset(preset: DrawPreset): void {
  state.preset = preset
}

/** What the tool chosen draws as: the presets of its kind of shape (none: it does not). */
const toolPresets = computed(() => {
  const kind = TOOL_KINDS[state.tool]
  return kind ? PRESETS.filter((p) => p.kinds.includes(kind)) : []
})
const presetName = (preset: DrawPreset) =>
  te(`presets.${preset.id}`) ? t(`presets.${preset.id}`) : preset.label
const floorLabel = (id: string) => draftFloors.value.find((f) => f.id === id)?.name ?? id

const FIXTURES = PRESETS.find((p) => p.generator === 'fixture')!

function pickWidget(id: string): void {
  state.widget = id
  state.preset = FIXTURES
}

function dragOver(event: DragEvent): void {
  if (event.dataTransfer?.types.includes(WIDGET_DRAG_TYPE)) {
    event.preventDefault()
    event.dataTransfer.dropEffect = 'copy'
  }
}

/** A widget dropped from the library becomes a fixture where it was dropped. */
function drop(event: DragEvent): void {
  const id = event.dataTransfer?.getData(WIDGET_DRAG_TYPE)
  if (!id || !engine.value || !editor.value || !stage.value) return
  event.preventDefault()
  const rect = stage.value.getBoundingClientRect()
  const site = engine.value.siteAt(event.clientX - rect.left, event.clientY - rect.top)
  pickWidget(id)
  const [x, y] = editor.value.snap([site.x, site.y])
  editor.value.place('point', { type: 'Point', coordinates: [x, y] })
}

// --- saving and publishing -------------------------------------------------------------------

async function saveNow(overwrite = false): Promise<void> {
  await session.save(overwrite)
}

async function reload(): Promise<void> {
  await session.reload()
}

async function refreshPreview(): Promise<void> {
  await session.refreshPreview()
}

async function publish(): Promise<void> {
  if (!window.confirm(t('mapPage.publish.ask'))) return
  publishing = true
  try {
    const published = await session.publish((warnings) =>
      window.confirm(t('editorPage.publish.warnings', { n: warnings }, warnings)),
    )
    if (!published) {
      publishing = false
      notice.value = session.check?.ok
        ? t('editorPage.publish.not')
        : t('editorPage.publish.errors')
      return
    }
    notice.value = t('editorPage.publish.done')
    // Said again on the map's page: here it would be gone as soon as shown.
    await router.push({
      name: 'map',
      params: { slug },
      state: noticeState(t('editorPage.publish.done')),
    })
  } catch (error) {
    publishing = false
    failure.value = error instanceof Error ? error.message : String(error)
  }
}

const runCheck = () => busy(() => session.runCheck())

/** Select what an issue is about (and show it), or open the floor it is on. */
/** Select a place of the tree on the map. */
function focusPlace(id: string): void {
  focusIssue({ floor, ids: [id], layer: null })
}

function focusIssue(issue: Pick<Issue, 'floor' | 'ids' | 'layer'>): void {
  const controller = editor.value
  if (!controller || !engine.value) return
  if (issue.floor && issue.floor !== floor) {
    void router.push({ name: 'map-edit', params: { slug, floor: issue.floor } })
    return
  }
  const inSketch = issue.ids.filter((id) => model.get(id))
  const ids = inSketch.length
    ? inSketch
    : issue.ids.length || !issue.layer
      ? []
      : model.ids().filter((id) => model.get(id)!.properties.layer === issue.layer)
  const points: geometry.Pt[] = []
  if (ids.length) {
    controller.selection.set(ids)
    for (const id of ids) points.push(...shapes.allPoints(model.get(id)!.geometry))
  } else {
    const drawing = referenceItems(baseScene()).find((d) => issue.ids.includes(d.id))
    if (!drawing) return
    controller.selectDrawing(drawing)
    points.push(...shapes.allPoints(drawing.geometry))
  }
  const box = geometry.boundsOf(points)
  if (box) engine.value.showArea({ min: [box.minX, box.minY], max: [box.maxX, box.maxY] })
}

function onKey(event: KeyboardEvent): void {
  const target = event.target as HTMLElement | null
  if (target?.closest('input, textarea, select, [contenteditable]')) return
  const mod = event.ctrlKey || event.metaKey
  if (mod && event.key.toLowerCase() === 's') {
    event.preventDefault()
    if (editor.value) void saveNow()
    return
  }
  if (event.key === ' ') return // held for panning
  const used = editor.value?.key({ key: event.key, shift: event.shiftKey, alt: event.altKey, mod })
  if (used) event.preventDefault()
}

function beforeUnload(event: BeforeUnloadEvent): void {
  if (session.state !== 'saved') event.preventDefault()
}

onMounted(async () => {
  // Keys reach the tools as soon as their buttons are enabled, before the floor's build.
  window.addEventListener('keydown', onKey)
  window.addEventListener('beforeunload', beforeUnload)
  try {
    map.value = await fetchMap(slug)
    if (!canWrite.value) return
    elsewhere = await takenIds(slug).then(
      (taken) => [...taken.zones],
      () => [], // publishing still refuses a clash: the check says which
    )
    const widgets = await WidgetLibrary.load()
    library.value = widgets
    widgetIds.value = widgets.ids.filter((id) => id !== 'generic').sort()
    entityIdsOfMap(slug).then(
      (ids) => (entityIds.value = ids),
      () => (entityIds.value = []), // no view shows the map yet: no suggestions
    )
    state.widget = widgetIds.value[0] ?? null
    engine.value = await Engine.create(stage.value!, { widgets, labels: false })
    engine.value.setWalls({ mode: wallMode.value, plinth: DEFAULT_WALLS.plinth })
    // The scene is drawn again when the mode changes: put the sketch back on it.
    // Development builds hand the engine to acceptance tests and the console.
    if (import.meta.env.DEV) Object.assign(stage.value!, { engine: engine.value })
    engine.value.on('mode', ({ mode: now }) => {
      mode.value = now
      renderSketch()
      redrawRoute()
    })
    engine.value.on('frame', followNorth)
    engine.value.setSceneOpacity(drawingsOpacity.value)
    session.on('loaded', ({ model: loaded }) => setup(loaded))
    session.on('change', () => {
      draftVersion.value++
      state.save = session.state
      state.error = session.error
      state.issues = session.check ? [...session.check.issues] : null
      // A new preview (after loading and saving) brings the drawings and the warnings.
      showBaseIfChanged()
    })
    await session.load()
    fetchAgentStatus(slug)
      .then((status) => (agentStatus.value = status))
      .catch(() => (agentStatus.value = null)) // the editor works without it
    // What an agent or another person changes in the draft meanwhile (iteration 16).
    follower = new LiveClient(
      { map: slug },
      {
        message: (message) => {
          if (message.type !== 'draft' || publishing) return
          if (message.change === 'current') following.value = true
          atWork(message.agent ?? null)
          if (message.change === 'agent') return
          const touched = message.elements ?? null
          // The agent one asked works on another floor: the editor goes there (ADR-0071).
          if (touched && touched.floor !== floor && message.via === 'agent' && mine.value) {
            followAgentTo(touched)
            return
          }
          const here = touched?.floor === floor ? touched : null
          const gone = here ? here.removed.flatMap((id) => model.get(id) ?? []) : []
          void session.followed(message).then((done) => {
            if (done !== 'reloaded' && done !== 'loaded') return
            // Drawings shown again are outlined once the floor is built again.
            if (here?.shown.length) void session.previewed().then(() => showTouched(here, gone))
            else if (here) showTouched(here, gone)
            if (done !== 'reloaded') return
            // While an agent works, the banner says so: no notice at each of its changes.
            if (message.via === 'agent' && agentAt.value) return
            notice.value =
              message.change === 'current'
                ? t('editorPage.reloaded')
                : t('editorPage.reloadedBy', { who: changedBy(message) })
          })
        },
        closed: () => (following.value = false),
      },
    )
    follower.start()
    if (handedOver?.touched.length)
      showTouched(
        {
          floor,
          added: handedOver.touched,
          changed: [],
          removed: [],
          shown: [],
          hidden: [],
          more: 0,
        },
        [],
      )
  } catch (error) {
    failure.value =
      error instanceof ApiError || error instanceof Error ? error.message : String(error)
  }
})

// --- the agent at work (ADR-0071) ---------------------------------------------------------

/** Someone's agent began a turn on the draft (`agent`), or ended it (`null`). */
function atWork(agent: WsDraftAgent | null): void {
  agentAt.value = agent
  session.lock(agent !== null)
  if (agent && state.tool !== 'select') selectTool('select')
}

const TOUCHED_MS = 4000
let fading = 0

/** Draw what a revision touched on this floor, bright, then faded away. */
// --- buildings born of walls closed round, said (ADR-0062) -----------------------------------

/** The buildings the sketch has, and those just made whose rooms are awaited. */
const buildingsKnown = new Set<string>()
const roomsAwaited = new Set<string>()

const isBuilding = (item: EditorItem) => item.properties.generator === 'building'
const roomsOf = (building: string) =>
  model.ids().flatMap((id) => {
    const p = model.get(id)!.properties
    return p.generator === 'zone' && p.type === 'room' && p.building === building
      ? [{ id, number: String(p.number ?? '') }]
      : []
  })

function knowBuildings(): void {
  buildingsKnown.clear()
  roomsAwaited.clear()
  for (const id of model.ids()) if (isBuilding(model.get(id)!)) buildingsKnown.add(id)
}

/**
 * A building the Wall tool made, walls closed round: said at once, then with its rooms when
 * the server has worked them out, building and rooms flashed.
 */
function sayBuildings(): void {
  for (const id of model.ids()) {
    const item = model.get(id)!
    if (!isBuilding(item) || buildingsKnown.has(id)) continue
    buildingsKnown.add(id)
    // Only those the Wall tool makes: not the sketch loading, nor another editor's.
    if (state.tool !== 'wall') continue
    roomsAwaited.add(id)
    notice.value = t('editorNotices.building')
  }
  // Deleting the element being visited is safe in a set's for…of.
  for (const id of roomsAwaited) {
    const building = model.get(id)
    if (!building) {
      roomsAwaited.delete(id) // undone
      continue
    }
    const rooms = roomsOf(id)
    if (!rooms.length) continue
    roomsAwaited.delete(id)
    const numbers = rooms
      .map((r) => r.number)
      .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }))
    notice.value = t(
      'editorNotices.rooms',
      {
        number: String(building.properties.number ?? ''),
        n: rooms.length,
        rooms: numbers.join(', '),
      },
      rooms.length,
    )
    flash([id, ...rooms.map((r) => r.id)])
  }
}

/** What the editor did by itself, outlined, then faded. */
function flash(ids: string[]): void {
  editor.value?.markTouched(ids)
  fadeTouched()
}

function showTouched(touched: WsDraftElements, gone: EditorItem[]): void {
  const controller = editor.value
  if (!controller) return
  const shown = new Set(touched.shown)
  const drawings = shown.size ? referenceItems(baseScene()).filter((d) => shown.has(d.id)) : []
  controller.markTouched([...touched.added, ...touched.changed], gone, drawings)
  const points = [
    ...controller.touchedIds.flatMap((id) => shapes.allPoints(model.get(id)!.geometry)),
    ...gone.flatMap((item) => shapes.allPoints(item.geometry)),
    ...drawings.flatMap((d) => shapes.allPoints(d.geometry)),
  ]
  const box = geometry.boundsOf(points)
  touchedArea.value = box ? { min: [box.minX, box.minY], max: [box.maxX, box.maxY] } : null
  fadeTouched()
}

/** What was touched, bright for a while, then faded out. */
function fadeTouched(): void {
  cancelAnimationFrame(fading)
  const started = performance.now()
  const step = (now: number): void => {
    const t = (now - started) / TOUCHED_MS
    editor.value?.fadeTouched(t < 0.4 ? 1 : Math.max(0, 1 - (t - 0.4) / 0.6))
    if (t < 1) {
      fading = requestAnimationFrame(step)
      return
    }
    editor.value?.clearTouched()
    editor.value?.fadeTouched(1)
  }
  fading = requestAnimationFrame(step)
}

function showTouchedArea(): void {
  if (touchedArea.value) engine.value?.showArea(touchedArea.value)
}

interface HandedOver {
  slug: string
  floor: string
  at: number
  view: { center: { x: number; y: number }; scale: number } | null
  touched: string[]
}

const HANDED_OVER = 'floormesh.editor.handed-over'

/** Go to the floor the agent changes, looked at as this one is, its changes shown. */
function followAgentTo(touched: WsDraftElements): void {
  const view = engine.value?.view
  const handed: HandedOver = {
    slug,
    floor: touched.floor,
    at: Date.now(),
    view: view ? { center: { ...view.center }, scale: view.scale } : null,
    touched: [...touched.added, ...touched.changed],
  }
  try {
    sessionStorage.setItem(HANDED_OVER, JSON.stringify(handed))
  } catch {
    // No storage: the floor opens fitted, as any other.
  }
  void router.push({ name: 'map-edit', params: { slug, floor: touched.floor } })
}

function takeHandedOver(): HandedOver | null {
  try {
    const raw = sessionStorage.getItem(HANDED_OVER)
    sessionStorage.removeItem(HANDED_OVER)
    const handed = raw ? (JSON.parse(raw) as HandedOver) : null
    const fresh = handed && Date.now() - handed.at < 30_000
    return fresh && handed.slug === slug && handed.floor === floor ? handed : null
  } catch {
    return null
  }
}

let shownBase: FloorScene | null = null
function showBaseIfChanged(): void {
  if (session.base === shownBase) return
  shownBase = session.base
  showBase()
}

onBeforeUnmount(() => {
  cancelAnimationFrame(fading)
  follower?.stop()
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('beforeunload', beforeUnload)
  if (session.state === 'unsaved') void session.save()
  for (const cleanup of cleanups) cleanup()
  disconnect?.()
  editor.value?.dispose()
  session.dispose()
  if (frame !== null) cancelAnimationFrame(frame)
  engine.value?.dispose()
})
</script>

<template>
  <main class="editor-page">
    <header class="toolbar">
      <RouterLink :to="{ name: 'map', params: { slug } }" class="back"
        >← {{ map?.title ?? slug }}</RouterLink
      >
      <div class="floor-menu" @keydown.escape="floorMenu = false" @focusout="leaveFloorMenu">
        <button
          type="button"
          class="floor"
          name="floor"
          :aria-expanded="floorMenu"
          aria-controls="floor-menu"
          @click="floorMenu = !floorMenu"
        >
          <span class="visually-hidden">{{ `${t('editorFloors.label')}: ` }}</span
          >{{ floorShown }}<span aria-hidden="true">{{ ' ▾' }}</span>
        </button>
        <ul v-show="floorMenu" id="floor-menu" class="floor-list">
          <li v-for="f in draftFloors" :key="f.id">
            <a
              :href="router.resolve({ name: 'map-edit', params: { slug, floor: f.id } }).href"
              :aria-current="f.id === floor ? 'page' : undefined"
              @click.prevent="goToFloor(f.id)"
              >{{ f.name ?? f.id }}</a
            >
          </li>
          <li>
            <button type="button" name="add-floor" @click="askForFloor">
              {{ t('editorFloors.add') }}
            </button>
          </li>
        </ul>
        <AddFloorDialog ref="addingFloor" :floors="draftFloors" :create="createFloor" />
      </div>
      <div class="group view" role="group" :aria-label="t('editorBar.view')">
        <span class="modes" role="group" :aria-label="t('editorBar.mode')">
          <button
            v-for="m in ['2d', '3d'] as const"
            :key="m"
            type="button"
            :name="`mode-${m}`"
            :aria-pressed="mode === m"
            :disabled="!engine"
            @click="switchMode(m)"
          >
            {{ m.toUpperCase() }}
          </button>
        </span>
        <span
          v-if="mode === '3d'"
          class="modes walls"
          role="group"
          :aria-label="t('editorBar.walls.label')"
        >
          <span class="walls-label">{{ t('editorBar.walls.label') }}</span>
          <button
            v-for="w in WALL_MODES"
            :key="w"
            type="button"
            :name="`walls-${w}`"
            :aria-pressed="wallMode === w"
            :title="t(`editorBar.walls.${w}.title`)"
            @click="setWalls(w)"
          >
            {{ t(`editorBar.walls.${w}.name`) }}
          </button>
        </span>
        <label v-if="mode === '3d' && otherFloors.length" class="ghosts">
          {{ t('editorBar.ghosts.label') }}
          <select
            name="other-floors"
            :value="ghosts"
            @change="showGhosts(($event.target as HTMLSelectElement).value as Ghosts)"
          >
            <option value="none">{{ t('editorBar.ghosts.none') }}</option>
            <option value="below">{{ t('editorBar.ghosts.below') }}</option>
            <option value="all">{{ t('editorBar.ghosts.all') }}</option>
          </select>
        </label>
        <span
          v-if="northOnScreen !== null"
          class="modes"
          role="group"
          :aria-label="t('editorBar.orientation.label')"
        >
          <button
            type="button"
            name="orient-drawing"
            :aria-pressed="orientation === 'drawing'"
            @click="orient('drawing')"
          >
            {{ t('editorBar.orientation.drawing') }}
          </button>
          <button
            type="button"
            name="orient-north"
            :aria-pressed="orientation === 'north'"
            @click="orient('north')"
          >
            {{ t('editorBar.orientation.north') }}
          </button>
        </span>
      </div>
      <div class="tools" role="toolbar" :aria-label="t('editorBar.tools.label')">
        <button
          v-for="tool in TOOLS"
          :key="tool.name"
          type="button"
          :aria-pressed="state.tool === tool.name"
          :title="`${t(`editorBar.tools.${tool.name}`)} (${tool.key})`"
          :disabled="!editor || (readOnly && tool.name !== 'select')"
          @click="selectTool(tool.name)"
        >
          {{ t(`editorBar.tools.${tool.name}`) }}
        </button>
      </div>
      <label v-if="toolPresets.length" class="draw-as">
        {{ t('editorBar.drawAs') }}
        <select
          name="preset"
          :value="state.preset.id"
          @change="
            setPreset(PRESETS.find((p) => p.id === ($event.target as HTMLSelectElement).value)!)
          "
        >
          <option v-for="p in toolPresets" :key="p.id" :value="p.id">{{ presetName(p) }}</option>
        </select>
      </label>
      <span v-if="toolPresets.length && state.preset.generator === 'fixture'" class="placing">{{
        t('editorBar.placing', { widget: state.widget ?? t('editorBar.noWidget') })
      }}</span>
      <div class="group" role="group" :aria-label="t('editorBar.editing')">
        <button
          type="button"
          :title="t('editorBar.undoTitle')"
          :disabled="!state.canUndo || readOnly"
          @click="editor?.undo()"
        >
          {{ t('editorBar.undo') }}
        </button>
        <button
          type="button"
          :title="t('editorBar.redoTitle')"
          :disabled="!state.canRedo || readOnly"
          @click="editor?.redo()"
        >
          {{ t('editorBar.redo') }}
        </button>
        <button
          type="button"
          :title="t('editorBar.snapTitle')"
          :aria-pressed="state.snapping"
          @click="toggleSnapping"
        >
          {{ t('editorBar.snap') }}
        </button>
        <button
          type="button"
          name="dimensions"
          :title="t('editorBar.dimensionsTitle')"
          :aria-pressed="state.dimensions"
          @click="toggleDimensions"
        >
          {{ t('editorBar.dimensions') }}
        </button>
        <label>
          {{ t('editorBar.grid') }}
          <select
            name="grid"
            :value="state.grid ?? ''"
            @change="setGrid(($event.target as HTMLSelectElement).value)"
          >
            <option v-for="g in GRIDS" :key="String(g)" :value="g ?? ''">
              {{ g === null ? t('editorBar.gridOff') : `${formatNumber(g)} m` }}
            </option>
          </select>
        </label>
        <span v-if="state.selection.length && otherFloors.length" class="copy">
          <select v-model="copyTarget" name="copy-floor" :aria-label="t('editorBar.copyTo')">
            <option value="">{{ t('editorBar.copyToFloor') }}</option>
            <option v-for="f in otherFloors" :key="f" :value="f">{{ floorLabel(f) }}</option>
          </select>
          <button type="button" :disabled="!copyTarget" @click="copySelection">
            {{ t('editorBar.copy') }}
          </button>
        </span>
      </div>
      <span
        class="status"
        :data-state="state.save"
        :data-following="following ? 'true' : undefined"
        role="status"
        >{{ t(`editorBar.saveState.${state.save}`) }}</span
      >
      <div class="group end" role="group" :aria-label="t('editorBar.draft')">
        <button
          type="button"
          :disabled="state.save === 'saved' || state.save === 'saving' || readOnly"
          @click="saveNow()"
        >
          {{ t('editorBar.save') }}
        </button>
        <button type="button" @click="refreshPreview">{{ t('editorBar.preview') }}</button>
        <button
          v-if="agentStatus?.enabled"
          type="button"
          name="agent"
          :aria-pressed="agentOpen"
          :title="t('editorBar.agentTitle')"
          @click="toggleAgent"
        >
          {{ t('editorBar.agent') }}
        </button>
        <button type="button" class="primary" :disabled="readOnly" @click="publish">
          {{ t('editorBar.publish') }}
        </button>
      </div>
    </header>
    <p v-if="editor && !readOnly" class="hint" role="status">
      {{ t(`editorBar.hints.${state.tool}`) }}
    </p>

    <p v-if="failure" class="error banner" role="alert">{{ failure }}</p>
    <p v-else-if="map && !canWrite" class="error banner" role="alert">
      {{ t('editorPage.needsWrite') }}
    </p>
    <div v-if="state.save === 'conflict'" class="banner conflict" role="alert">
      {{ state.error }} {{ t('editorPage.conflict.unsaved') }}
      <button type="button" @click="reload">{{ t('editorPage.conflict.reload') }}</button>
      <button type="button" class="danger" @click="saveNow(true)">
        {{ t('editorPage.conflict.overwrite') }}
      </button>
    </div>
    <p v-else-if="state.save === 'error' && state.error" class="error banner" role="alert">
      {{ state.error }}
    </p>
    <p v-if="agentAt" class="banner agent-at-work" role="status" data-agent="at-work">
      {{ mine ? t('editorPage.agentMine') : t('editorPage.agentOf', { who: agentAt.by }) }}
      <button v-if="touchedArea" type="button" name="show-touched" @click="showTouchedArea">
        {{ t('editorPage.showTouched') }}
      </button>
    </p>
    <p v-if="notice" class="banner" role="status" @click="notice = null">
      {{ notice }}
      <button
        v-if="touchedArea && !agentAt"
        type="button"
        name="show-touched"
        @click="showTouchedArea"
      >
        {{ t('editorPage.showTouched') }}
      </button>
    </p>

    <div class="workspace" :class="{ 'with-agent': agentOpen && agentStatus?.enabled }">
      <div class="left">
        <LayersPanel
          :drawing-layers="drawingLayers"
          :drawing-sources="drawingSources"
          :hidden-sources="hiddenSources"
          :drawings-opacity="drawingsOpacity"
          :sketch-layers="sketchLayers"
          :hidden-drawings="hiddenDrawings"
          :hidden-sketch="hiddenSketch"
          :locked-sketch="lockedSketch"
          :snap-to-drawings="state.snapToDrawings"
          :hidden="state.hidden"
          :busy="state.busy || readOnly"
          @restore="restore"
          @toggle-drawing="toggleDrawing"
          @toggle-source="toggleSource"
          @drawings-opacity="setDrawingsOpacity"
          @toggle-sketch="toggleSketch"
          @toggle-lock="(name) => toggle(lockedSketch, name)"
          @snap-to-drawings="setSnapToDrawings"
        />
        <section class="library" :aria-label="t('editorPage.library.label')">
          <h2>{{ t('editorPage.library.title') }}</h2>
          <WidgetPalette
            v-if="library"
            :library="library"
            :selected="state.widget"
            draggable
            hide-generic
            @select="pickWidget"
          />
        </section>
      </div>
      <div ref="stage" class="stage" :data-tool="state.tool" @dragover="dragOver" @drop="drop">
        <NorthCompass v-if="northOnScreen !== null" :north-on-screen="northOnScreen" />
        <input
          v-if="wallPrompt"
          ref="wallPromptInput"
          class="wall-prompt"
          name="wall-next-thickness"
          type="number"
          min="0.01"
          max="5"
          step="0.05"
          :aria-label="t('editorPage.nextThickness')"
          :value="wallPrompt.thickness"
          :style="{ left: `${wallPrompt.x + 12}px`, top: `${wallPrompt.y + 12}px` }"
          @keydown.enter.prevent="answerWallPrompt"
          @keydown.escape.prevent="($event.target as HTMLInputElement).blur()"
        />
        <input
          v-if="dimensionAsked"
          ref="dimensionInput"
          class="wall-prompt"
          name="wall-length"
          inputmode="decimal"
          :aria-label="t('editorPage.length')"
          :value="dimensionAsked.length"
          :style="{ left: `${dimensionAsked.x}px`, top: `${dimensionAsked.y}px` }"
          @keydown.enter.prevent="answerDimension"
          @keydown.escape.prevent="dimensionAsked = null"
          @blur="dimensionAsked = null"
        />
      </div>
      <div class="side">
        <WallPanel
          v-if="state.tool === 'wall'"
          v-model="state.wall"
          :types="wallTypeList"
          :own="ownWallTypes.map((t) => t.id)"
          @save-type="saveWallType"
          @delete-type="deleteWallType"
        />
        <OpeningPanel v-if="state.tool === 'opening'" v-model="state.opening" />
        <StairsPanel
          v-if="state.tool === 'stairs'"
          v-model="state.stairs"
          :above="floorsAbove"
          :drawn="stairsDrawn"
        />
        <ElevatorPanel
          v-if="editor && selectedElevator"
          :editor="editor"
          :item="selectedElevator"
          :floor="floor"
          :floors="namedFloors"
          :info="verticalInfo"
          :profiles="draftProfiles"
        />
        <FlightPanel
          v-if="selectedFlight"
          :item="selectedFlight"
          :info="verticalInfo"
          :profiles="draftProfiles"
        />
        <section v-if="state.tool === 'fill'" class="fill" :aria-label="t('fillPanel.label')">
          <div class="section-head">
            <h2>{{ t('fillPanel.label') }}</h2>
            <HelpLink guide="editor" section="filling-an-area" :topic="t('fillPanel.label')" />
          </div>
          <p class="muted">{{ t('fillPanel.about') }}</p>
          <label>
            {{ t('fillPanel.tolerance') }}
            <input
              v-model.number="state.fill.toleranceCm"
              name="fill-tolerance"
              type="number"
              min="0.5"
              max="50"
              step="0.5"
            />
          </label>
          <p v-if="state.fill.busy" class="muted">{{ t('fillPanel.working') }}</p>
          <template v-else-if="state.fill.result?.closed">
            <p class="found">
              {{ t('fillPanel.area', { area: formatArea(state.fill.result.area ?? 0) }) }}
            </p>
            <label>
              {{ t('fillPanel.keepAs') }}
              <select v-model="state.fill.as" name="fill-as">
                <option v-for="p in FILL_AS" :key="p.id" :value="p.id">{{ presetName(p) }}</option>
              </select>
            </label>
            <div class="actions">
              <button type="button" class="primary" name="fill-keep" @click="keepFilled">
                {{ t('fillPanel.keep') }}
              </button>
            </div>
          </template>
          <p v-else-if="state.fill.result" class="message">{{ state.fill.result.message }}</p>
        </section>
        <section v-if="ghost" class="drawing ghost" :aria-label="t('ghostPanel.label')">
          <div class="section-head">
            <h2>{{ t(`ghostPanel.kinds.${ghost.kind}`) }}</h2>
            <HelpLink
              guide="editor"
              section="stairs-ramps-and-elevators"
              :topic="t(`ghostPanel.kinds.${ghost.kind}`)"
            />
          </div>
          <i18n-t keypath="ghostPanel.about" tag="p" scope="global">
            <template #id
              ><code>{{ ghost.id }}</code></template
            >
            <template #floor>{{ ghost.name }}</template>
          </i18n-t>
          <button
            type="button"
            class="primary"
            name="edit-on"
            @click="editOn(ghost.from, ghost.id)"
          >
            {{ t('ghostPanel.editOn', { floor: ghost.name }) }}
          </button>
        </section>
        <section
          v-else-if="state.drawings.length"
          class="drawing"
          :aria-label="t('drawingPanel.label')"
        >
          <div class="section-head">
            <h2>{{ t('drawingPanel.title') }}</h2>
            <HelpLink
              guide="editor"
              section="correcting-the-drawings"
              :topic="t('drawingPanel.title')"
            />
          </div>
          <p v-if="state.drawing && state.drawings.length === 1">
            <code>{{ state.drawing.id }}</code> · {{ state.drawing.layer }} ·
            {{ state.drawing.kind }}
          </p>
          <template v-else>
            <p>{{ t('drawingPanel.elements', { n: state.drawings.length }) }}</p>
            <ul class="picked-layers">
              <li v-for="[layer, n] in pickedLayers" :key="layer">
                {{ layer }} <span class="muted">({{ n }})</span>
                <button
                  v-if="pickedLayers.length > 1"
                  type="button"
                  class="link"
                  :name="`only-${layer}`"
                  @click="onlyLayer(layer)"
                >
                  {{ t('drawingPanel.only') }}
                </button>
              </li>
            </ul>
          </template>
          <p class="muted">{{ t('drawingPanel.about') }}</p>
          <div v-if="convertTargets.length" class="convert">
            <label>
              {{ t('drawingPanel.convertTo') }}
              <select v-model="state.convert.target" name="convert-target">
                <option v-for="target in convertTargets" :key="target" :value="target">
                  {{ t(`drawingPanel.targets.${target}`) }}
                </option>
              </select>
            </label>
            <template v-if="state.convert.target === 'wall'">
              <label>
                {{ t('drawingPanel.thickness') }}
                <input
                  v-model.number="state.convert.thickness"
                  name="convert-thickness"
                  type="number"
                  min="0.01"
                  step="0.01"
                />
              </label>
              <label>
                {{ t('drawingPanel.height') }}
                <input
                  v-model.number="state.convert.height"
                  name="convert-height"
                  type="number"
                  min="0.1"
                  step="0.1"
                />
              </label>
              <label>
                {{ t('drawingPanel.side') }}
                <select v-model="state.convert.side" name="convert-side">
                  <option v-for="s in wallSides" :key="s" :value="s">
                    {{ t(`drawingPanel.sides.${s}`) }}
                  </option>
                </select>
              </label>
            </template>
            <template v-if="state.convert.target === 'double-wall'">
              <label>
                {{ t('drawingPanel.facesFrom') }}
                <input
                  v-model.number="state.convert.fromCm"
                  name="convert-double-from"
                  type="number"
                  min="1"
                  step="1"
                />
              </label>
              <label>
                {{ t('drawingPanel.facesTo') }}
                <input
                  v-model.number="state.convert.toCm"
                  name="convert-double-to"
                  type="number"
                  min="1"
                  step="1"
                />
              </label>
              <label>
                {{ t('drawingPanel.height') }}
                <input
                  v-model.number="state.convert.height"
                  name="convert-height"
                  type="number"
                  min="0.1"
                  step="0.1"
                />
              </label>
              <p v-if="doubled?.unpaired.length" class="muted" name="convert-unpaired">
                {{ t('drawingPanel.unpaired', { n: doubled.unpaired.length }) }}
              </p>
            </template>
            <label v-if="state.convert.target === 'zone'">
              {{ t('drawingPanel.zoneType') }}
              <select v-model="state.convert.zoneType" name="convert-zone-type">
                <option v-for="type in ZONE_TYPES" :key="type" :value="type">
                  {{ t(`fields.zone.type.options.${type}`) }}
                </option>
              </select>
            </label>
            <template v-if="state.convert.target === 'stairs' || state.convert.target === 'ramp'">
              <label v-if="state.convert.target === 'stairs' && pickedOutlines">
                {{ t('drawingPanel.inOutline') }}
                <select v-model="state.convert.shape" name="convert-shape">
                  <option value="straight">{{ t('drawingPanel.straight') }}</option>
                  <option value="U">{{ t('drawingPanel.twoFlights') }}</option>
                </select>
              </label>
              <template v-if="pickedLines">
                <label>
                  {{ t('drawingPanel.width') }}
                  <input
                    v-model.number="state.convert.width"
                    name="convert-width"
                    type="number"
                    min="0.1"
                    step="0.05"
                    :placeholder="state.convert.target === 'ramp' ? '1.5' : '1.2'"
                  />
                </label>
                <label>
                  {{ t('drawingPanel.lineIs') }}
                  <select v-model="state.convert.side" name="convert-stairs-side">
                    <option v-for="s in wallSides.filter(stairsSide)" :key="s" :value="s">
                      {{ t(`stairsSides.${s}`) }}
                    </option>
                  </select>
                </label>
              </template>
            </template>
            <template v-if="climbs">
              <label>
                {{ t('drawingPanel.upTo') }}
                <select v-model="state.convert.to" name="convert-to">
                  <option value="">{{ t('drawingPanel.floorAbove') }}</option>
                  <option v-for="f in floorsAbove" :key="f.id" :value="f.id">
                    {{ f.name ?? f.id }}
                  </option>
                </select>
              </label>
              <p v-if="!floorsAbove.length" class="muted">{{ t('stairsPanel.noFloorAbove') }}</p>
              <p v-else-if="state.convert.target !== 'elevator'" class="muted">
                {{ t('drawingPanel.climb') }}
              </p>
            </template>
          </div>
          <div class="actions">
            <button type="button" :disabled="state.busy || readOnly" @click="hideDrawing">
              {{ t('drawingPanel.hide') }}
            </button>
            <button
              type="button"
              :disabled="state.busy || readOnly || !asIs.length"
              :title="asIs.length ? '' : t('drawingPanel.cannotAsIs')"
              @click="convertDrawing"
            >
              {{ t('drawingPanel.asIs') }}
            </button>
            <button
              v-if="convertTargets.length"
              type="button"
              class="primary"
              name="convert"
              :disabled="state.busy || readOnly || !converted.length"
              @click="convertDrawingsTo"
            >
              {{ convertLabel }}
            </button>
          </div>
          <p v-if="converted.length && converted.length < state.drawings.length" class="muted">
            {{
              t('drawingPanel.cannot', {
                n: state.drawings.length - converted.length,
                what: t(`drawingPanel.targets.${state.convert.target}`),
              })
            }}
          </p>
        </section>
        <PropertiesPanel
          v-else-if="editor"
          :editor="editor"
          :items="selectedItems"
          :widgets="widgetIds"
          :entities="entityIds"
          :zones="zoneIds"
          :buildings="buildingIds"
          :unite="uniteAreas"
          :station-roles="stationRoles"
          :wall-types="wallTypeList"
        />
        <ArrangePanel
          v-if="editor && selectedItems.length"
          :editor="editor"
          :items="selectedItems"
        />
        <section v-if="session.preview" class="routes" :aria-label="t('routesPanel.label')">
          <div class="section-head">
            <h2>
              {{ t('routesPanel.label') }}
              <span class="muted">{{ t('editorPage.asLastBuilt') }}</span>
            </h2>
            <HelpLink
              guide="editor"
              section="walkways-amenities-and-privacy-zones"
              :topic="t('routesPanel.label')"
            />
          </div>
          <p class="muted">{{ t('routesPanel.about') }}</p>
          <label v-if="floorLevels.length > 1" class="ends-on"
            >{{ t('routesPanel.endsOn') }}
            <select v-model="routeTo" name="route-to" @change="endOnAgain">
              <option v-for="f in namedFloors" :key="f.id" :value="f.id">
                {{ f.id === floor ? t('routesPanel.thisFloor') : (f.name ?? f.id) }}
              </option>
            </select>
          </label>
          <label class="as"
            >{{ t('routesPanel.as') }}
            <select v-model="routeAs" name="route-as" @change="routeAgain">
              <option v-for="p in draftProfiles" :key="p.id" :value="p.id">
                {{ p.name ?? p.id }}
              </option>
            </select>
          </label>
          <div class="avoid">
            <label class="check"
              ><input
                v-model="avoidStairs"
                type="checkbox"
                name="route-no-stairs"
                @change="routeAgain"
              />
              {{ t('routesPanel.noStairs') }}</label
            >
            <label class="check"
              ><input
                v-model="avoidElevators"
                type="checkbox"
                name="route-no-elevators"
                @change="routeAgain"
              />
              {{ t('routesPanel.noElevators') }}</label
            >
          </div>
          <div class="actions">
            <button
              type="button"
              name="test-route"
              :aria-pressed="routing !== null"
              @click="routing === null ? startRouting() : stopRouting()"
            >
              {{ routing === null ? t('routesPanel.try') : t('routesPanel.stop') }}
            </button>
            <button v-if="routeResult" type="button" @click="clearRoute">
              {{ t('routesPanel.clear') }}
            </button>
          </div>
          <p v-if="routing !== null" class="hint" role="status">
            {{ routing.length ? t('routesPanel.clickEnd') : t('routesPanel.clickStart') }}
          </p>
          <template v-if="routeResult">
            <p class="route" :data-found="routeResult.journey ? '' : undefined">
              {{ describeJourney(routeResult.journey) }}
            </p>
            <ol
              v-if="routeResult.journey && routeResult.journey.legs.length > 1"
              class="legs"
              :aria-label="t('routesPanel.legs')"
            >
              <li
                v-for="(leg, n) in routeResult.journey.legs"
                :key="n"
                :data-kind="leg.kind"
                :data-elsewhere="
                  (
                    leg.kind === 'walk'
                      ? leg.floor !== floor
                      : leg.floor !== floor && leg.to !== floor
                  )
                    ? ''
                    : undefined
                "
              >
                {{ describeLeg(leg, floorName, drives) }}
                <span class="muted">{{ legTime(leg) }}</span>
              </li>
            </ol>
            <p class="muted">
              {{
                routeResult.navigation.islands === 1
                  ? t('routesPanel.connected')
                  : t('routesPanel.islands', { n: routeResult.navigation.islands })
              }}
              <template v-if="routeResult.navigation.amenities.length">
                {{
                  t('routesPanel.amenities', {
                    list: routeResult.navigation.amenities
                      .map((a) => `${a.name ?? a.id} (${a.kind.replace(/_/g, ' ')})`)
                      .join(', '),
                  })
                }}
              </template>
            </p>
          </template>
        </section>
        <section v-if="state.places.length" class="places" :aria-label="t('placesPanel.label')">
          <div class="section-head">
            <h2>
              {{ t('placesPanel.label') }}
              <span class="muted">{{ t('editorPage.asLastBuilt') }}</span>
            </h2>
            <HelpLink guide="maps" section="places" :topic="t('placesPanel.label')" />
          </div>
          <ul>
            <li
              v-for="place in state.places"
              :key="place.id"
              :data-place="place.id"
              :style="{ paddingLeft: `${place.depth * 14}px` }"
            >
              <button type="button" class="link" @click="focusPlace(place.id)">
                {{ place.name ?? place.id }}
              </button>
              <span v-if="place.level" class="muted level">{{ place.level }}</span>
            </li>
          </ul>
        </section>
        <section class="warnings" :aria-label="t('checkPanel.label')">
          <div class="section-head">
            <h2>{{ t('checkPanel.label') }}</h2>
            <HelpLink
              guide="editor"
              section="checking-and-publishing"
              :topic="t('checkPanel.label')"
            />
          </div>
          <div class="actions">
            <button type="button" :disabled="state.busy" @click="runCheck">
              {{ t('checkPanel.run') }}
            </button>
          </div>
          <template v-if="state.issues">
            <p v-if="!state.issues.length" class="ok">{{ t('checkPanel.ok') }}</p>
            <ul v-else class="issues">
              <li
                v-for="(issue, i) in state.issues"
                :key="i"
                :data-severity="issue.severity"
                :data-code="issue.code"
              >
                <button type="button" class="link" @click="focusIssue(issue)">
                  <span class="severity">{{ t(`checkPanel.severity.${issue.severity}`) }}</span>
                  <span v-if="issue.floor && issue.floor !== floor" class="muted">{{
                    `[${issue.floor}]`
                  }}</span>
                  {{ phraseText(issue.phrase, issue.message) }}
                </button>
              </li>
            </ul>
          </template>
          <template v-else>
            <p v-if="!state.warnings.length" class="muted">{{ t('checkPanel.noWarnings') }}</p>
            <ul v-else>
              <li v-for="w in state.warnings" :key="w">{{ w }}</li>
            </ul>
          </template>
        </section>
      </div>
      <AgentPanel
        v-if="agentOpen && agentStatus?.enabled"
        :slug="slug"
        :status="agentStatus"
        :agent-at="agentAt"
        :mine="mine"
        :save-first="saveForAgent"
        :context="agentContext"
        :upload="uploadForAgent"
        :floor="floor"
        @close="toggleAgent"
      />
    </div>
  </main>
</template>

<style scoped>
.editor-page {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 45px);
}

.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding: 6px 12px;
  border-bottom: 1px solid var(--fm-border);
  font-size: 13px;
}

.modes {
  display: inline-flex;
}

.modes button + button {
  margin-left: -1px;
}

.modes button[aria-pressed='true'] {
  border-color: var(--fm-accent);
  background: var(--fm-accent);
  color: var(--fm-on-accent);
}

.walls {
  align-items: center;
}

.walls-label {
  margin-right: 4px;
}

.floor-menu {
  position: relative;
}

.floor {
  padding: 2px 6px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: none;
  color: inherit;
  font: inherit;
  font-weight: 600;
  cursor: pointer;
}

.floor:hover,
.floor[aria-expanded='true'] {
  border-color: var(--fm-border);
}

.floor-list {
  position: absolute;
  z-index: 30;
  top: calc(100% + 4px);
  left: 0;
  min-width: 180px;
  margin: 0;
  padding: 6px;
  list-style: none;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 8px;
  box-shadow: 0 6px 24px rgb(0 0 0 / 12%);
}

.floor-list a,
.floor-list button {
  display: block;
  width: 100%;
  padding: 6px 10px;
  border: 0;
  border-radius: 6px;
  background: none;
  color: var(--fm-fg);
  font: inherit;
  text-align: left;
  text-decoration: none;
  cursor: pointer;
}

.floor-list a:hover,
.floor-list button:hover,
.floor-list a:focus-visible,
.floor-list button:focus-visible {
  background: var(--fm-bg);
}

.floor-list a[aria-current='page'] {
  font-weight: 600;
}

.tools,
.group {
  display: flex;
  flex-wrap: wrap; /* the tools go on below at 200 % zoom (WCAG 1.4.10) */
  gap: 4px;
  align-items: center;
}

/* The groups apart: what is shown, the tools, editing, the draft. */
.view,
.tools,
.group:not(.view) {
  padding-left: 10px;
  border-left: 1px solid var(--fm-border);
}

.draw-as {
  display: flex;
  gap: 6px;
  align-items: center;
}

.placing {
  color: var(--fm-muted);
}

.hint {
  margin: 0;
  padding: 4px 12px;
  border-bottom: 1px solid var(--fm-border);
  color: var(--fm-muted);
  font-size: 13px;
}

.end {
  margin-left: auto;
}

button[aria-pressed='true'] {
  background: var(--fm-accent);
  border-color: var(--fm-accent);
  color: var(--fm-on-accent);
}

.status {
  color: var(--fm-muted);
}

.status[data-state='unsaved'],
.status[data-state='saving'] {
  color: var(--fm-fg);
}

.status[data-state='conflict'],
.status[data-state='error'] {
  color: var(--fm-error);
  font-weight: 600;
}

.banner {
  margin: 0;
  padding: 6px 12px;
  border-bottom: 1px solid var(--fm-border);
  font-size: 13px;
}

.conflict {
  display: flex;
  gap: 8px;
  align-items: center;
  color: var(--fm-error);
}

.workspace {
  display: grid;
  grid-template-columns: 220px 1fr 270px;
  flex: 1;
  min-height: 0;
}

.workspace.with-agent {
  grid-template-columns: 220px 1fr 270px 340px;
}

.left {
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow-y: auto;
}

.left > * {
  flex: none;
}

.library {
  padding: 10px 12px;
  border-top: 1px solid var(--fm-border);
}

.library h2 {
  margin: 0 0 6px;
  font-size: 14px;
}

.stage {
  position: relative;
  min-width: 0;
  overflow: hidden;
  isolation: isolate;
  border-inline: 1px solid var(--fm-border);
}

.wall-prompt {
  position: absolute;
  z-index: 2;
  width: 5.5rem;
}

.stage:not([data-tool='select']) {
  cursor: crosshair;
}

.side {
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow-y: auto;
}

/* Each panel as tall as it is: the side scrolls, none is squeezed. */
.side > * {
  flex-shrink: 0;
}

.drawing {
  padding: 10px 12px;
  font-size: 13px;
}

.drawing h2 {
  margin: 0 0 6px;
  font-size: 14px;
}

.drawing .convert {
  display: grid;
  gap: 0.5rem;
  margin: 0.5rem 0;
}

.drawing .convert label {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  font-size: 0.85rem;
}

.picked-layers {
  margin: 0 0 0.5rem;
  padding-left: 1rem;
  font-size: 0.85rem;
}

.picked-layers .link {
  margin-left: 0.25rem;
  padding: 0;
  border: none;
  background: none;
  color: var(--fm-accent);
  font-size: 0.8rem;
  cursor: pointer;
}

.drawing .actions {
  display: flex;
  gap: 6px;
}

.fill {
  display: grid;
  gap: 0.5rem;
  padding: 10px 12px;
  border-bottom: 1px solid var(--fm-border);
  font-size: 13px;
}

.fill h2 {
  margin: 0;
  font-size: 14px;
}

.fill p {
  margin: 0;
}

.fill label {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  font-size: 0.85rem;
}

.fill .found {
  font-weight: 600;
}

.fill .message {
  color: var(--fm-error);
}

.routes .route {
  font-weight: 600;
}

.routes .legs {
  margin: 0;
  padding-left: 1.2rem;
}

.routes .legs li[data-elsewhere] {
  color: var(--fm-muted);
}

.routes .ends-on,
.routes .as {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
}

.routes .avoid {
  display: flex;
  gap: 0.8rem;
}

.routes .route:not([data-found]) {
  color: var(--fm-error);
}

.routes .hint {
  color: var(--fm-accent);
}

.routes,
.places {
  padding: 10px 12px;
  border-top: 1px solid var(--fm-border);
  font-size: 13px;
}

.routes h2,
.places h2 {
  margin: 0 0 6px;
  font-size: 14px;
}

.routes p {
  margin: 0 0 6px;
}

.places ul {
  margin: 0;
  padding: 0;
  list-style: none;
}

.places .level {
  margin-left: 6px;
}

.warnings {
  padding: 10px 12px;
  border-top: 1px solid var(--fm-border);
  font-size: 13px;
}

.warnings h2 {
  margin: 0 0 6px;
  font-size: 14px;
}

.warnings ul {
  margin: 0;
  padding-left: 16px;
}

.warnings .actions {
  margin-bottom: 6px;
}

.issues {
  list-style: none;
  padding: 0 !important;
}

.issues li {
  margin-bottom: 4px;
}

.issues button.link {
  border: none;
  background: none;
  padding: 0;
  text-align: left;
  color: inherit;
  cursor: pointer;
}

.issues .severity {
  font-weight: 600;
  text-transform: uppercase;
  font-size: 10px;
  margin-right: 4px;
}

.issues [data-severity='error'] .severity {
  color: var(--fm-error);
}

.issues [data-severity='warning'] .severity {
  color: #b35900;
}

.muted {
  color: var(--fm-muted);
}
</style>
