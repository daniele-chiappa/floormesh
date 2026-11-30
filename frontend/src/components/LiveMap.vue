<script setup lang="ts">
/**
 * A live view: the scene engine, the WebSocket subscription, floors, popups
 * and the side panel. Pages give it a subscription target and a way to load
 * floor scenes (a view or a share link); the server decides what arrives.
 *
 * With `replay`, its timeline goes back in time (ADR-0023): the WebSocket stops
 * and a `ReplaySource` plays the view as it was into the same engine, until
 * **Live** subscribes again, without reloading. Its heatmaps lie on the floor:
 * the last stretch while live, the timeline's while replaying.
 *
 * A click opens the entity's popup (the current one), on the entity or in a
 * window; detached, a popup stays open in a window of its own while the map
 * moves, until closed. Windows dock at the left, right and bottom of the map,
 * in a column or as tabs, and each viewer's layout of a view stays in their
 * browser (ADR-0024).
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
import { useI18n } from 'vue-i18n'

import {
  DRAGGED_ASSIGNMENT,
  createAssignment,
  withTarget,
  type DraggedAssignment,
} from '@/api/assignments'
import { createEntity, moveEntity } from '@/api/entities'
import { fetchEvacuation } from '@/api/evacuation'
import { ApiError } from '@/api/http'
import { LiveClient, type LiveTarget } from '@/api/live'
import { fetchHeatmap, fetchReplay, fetchReplayEvents } from '@/api/replay'
import { searchView } from '@/api/search'
import { rememberedWalls, rememberWalls, WALL_MODES, wallName, wallTitle } from '@/lib/walls'
import { listConnectors } from '@/api/views'
import {
  cellOf,
  DEFAULT_FOV,
  enableDragging,
  DEFAULT_WALLS,
  Engine,
  type FloorDisplay,
  iconUrl,
  type LocationCell,
  type LocationMark,
  type OccupancyOf,
  ReplaySource,
  type ReplayState,
  SPEEDS,
  type WallMode,
  WidgetLibrary,
} from '@floormesh/engine'
import type {
  AlarmOccurrence,
  Camera,
  ConnectorHealth,
  EmbedLocation,
  Evacuation,
  FloorScene,
  Heatmap,
  HeatmapMetric,
  LayerSelection,
  LiveEntity,
  LiveEvent,
  PersonCount,
  PlaceSummary,
  ReplayEvent,
  SearchHit,
  SearchResults,
  ViewLayout,
  ViewSearch,
  ViewWalls,
  WsErrorCode,
  WsMessage,
  WsView,
} from '@floormesh/contracts'
import { beep, notifyOf } from '@/lib/alarm-signals'
import { AlarmBook, alarmsAt, alarmsFocus, someWaiting } from '@/lib/alarms'
import { LocationBook } from '@/lib/locations'
import { useOrientation } from '@/lib/orientation'
import { CARD_KIND, cardOf, isCard } from '@/lib/cards'
import type { MapCommand, Refusal } from '@/lib/embed'
import { hitsToShow } from '@/lib/search'
import { HEATMAP_METRICS } from '@/lib/heatmaps'
import { placesOfScene } from '@/lib/places'
import { currentLocale } from '@/i18n'
import { renderTemplate } from '@/lib/templates'
import { parseAt, SPANS, spanAround, type Span } from '@/lib/timeline'
import {
  fromViewLayout,
  inside,
  layoutKey,
  loadLayout,
  MAX_WINDOWS,
  parseLayout,
  NARROW,
  preferAutoOpen,
  preferMode,
  preferredAutoOpen,
  preferredMode,
  storeLayout,
  toViewLayout,
  WindowSet,
  type AreaId,
  type Bounds,
  type DropTarget,
  type MapWindow,
  type Point,
  type PopupMode,
  type Rect,
  type SavedLayout,
  type WindowPlace,
} from '@/lib/windows'
import { useSession } from '@/stores/session'
import AlarmBar from './AlarmBar.vue'
import AlarmsPanel from './AlarmsPanel.vue'
import AssignmentsPanel from './AssignmentsPanel.vue'
import RollCallPanel from './RollCallPanel.vue'
import CableEditor from './CableEditor.vue'
import EntityPanel from './EntityPanel.vue'
import LinkPanel from './LinkPanel.vue'
import EntityTooltip from './EntityTooltip.vue'
import MapCard from './MapCard.vue'
import NorthCompass from './NorthCompass.vue'
import EntityWindow from './EntityWindow.vue'
import HelpLink from './HelpLink.vue'
import PlacesPanel from './PlacesPanel.vue'
import EnergyPanel from './EnergyPanel.vue'
import OeePanel from './OeePanel.vue'
import SearchPanel from './SearchPanel.vue'
import HeatmapLegend from './HeatmapLegend.vue'
import LocationPanel from './LocationPanel.vue'
import ReplayBar from './ReplayBar.vue'
import SidePanel from './SidePanel.vue'
import AgentPanel from './editor/AgentPanel.vue'
import type { AgentStatus, ShownOnMap, ViewContext } from '@/lib/agent-types'

const props = defineProps<{
  target: LiveTarget
  layers: LayerSelection | null
  camera: Camera | null
  /** The view's mode; the toolbar switches it without reloading. */
  mode?: '2d' | '3d'
  /** How the view draws walls in 3D (iteration 19); none: cut down, as a view's default. */
  walls?: ViewWalls | null
  loadScene: (floor: string) => Promise<FloorScene>
  /** Embed mode: the map only, for iframes and wall screens. */
  embed?: boolean
  /** Show connector health (signed-in users). */
  showConnectors?: boolean
  /** The view's past may be replayed here (ADR-0023). */
  replay?: boolean
  /** Open replaying this instant (ISO 8601, a page's `?at=`). */
  at?: string | null
  /** The windows the view opens with, for viewers without a layout of their own (ADR-0024). */
  defaultLayout?: ViewLayout | null
  /** The user writes the view: they add its cards and write them (ADR-0038). */
  canWrite?: boolean
  /** The kinds the view shows (none: every kind): only those are offered to add. */
  kinds?: readonly string[]
  /** The view shows its storage locations and their state (ADR-0040). */
  locations?: boolean
  /** What its viewers may look for (ADR-0040); none: no search. */
  search?: ViewSearch | null
  /** The agent, when it is on in the view for the person signed in (ADR-0072). */
  agent?: AgentStatus | null
}>()
const emit = defineEmits<{
  /** The view or one of its maps changed: reload what the page shows about it. */
  viewChanged: []
  /** The subscription ended for good (link revoked, view gone, session ended). */
  ended: [code: WsErrorCode | null]
  /** The instant replayed, to share (`null`: live again). */
  at: [at: string | null]
  /** The first snapshot is in: the map takes commands. */
  opened: []
  /** A click on the map: an entity, else a link, else nothing (for a host page, ADR-0035). */
  pick: [entity: string | null, link: string | null]
  /** The entity selected now, or none. */
  selection: [entity: string | null]
  /** Alarms raised, or raised again, by the last message. */
  alarms: [fresh: AlarmOccurrence[]]
}>()

const { t } = useI18n()

const mapElement = ref<HTMLDivElement>()
const stage = ref<HTMLDivElement>()
const engine = shallowRef<Engine>()
let widgets: WidgetLibrary | undefined
let live: LiveClient | undefined

const view = ref<WsView | null>(null)
const floor = ref<string | null>(null)
const floorName = ref<string | null>(null)
const counts = ref<PersonCount[] | null>(null)
/** The people on the map, for an embedded map's toolbar. */
const people = computed(() => {
  const n = counts.value?.find((c) => c.zone === null)?.count ?? 0
  return t('liveMap.people', { n }, n)
})
const events = ref<LiveEvent[]>([])
const entities = shallowRef<LiveEntity[]>([])
const connectors = ref<ConnectorHealth[] | null>(null)
const STATUSES = ['connecting', 'live', 'reconnecting', 'busy', 'ended', 'replay'] as const
const status = ref<(typeof STATUSES)[number]>('connecting')
const endedMessage = ref<string | null>(null)
const failure = ref<string | null>(null)
const selected = ref<string | null>(null)
/** The current popup and the windows kept open; the current one closes when its event ends. */
const windows = reactive(new WindowSet())
const popupMode = ref<PopupMode>(preferredMode())
/** Events open their entities' popups by themselves (this browser's choice). */
const autoOpen = ref(preferredAutoOpen())
const mapSize = ref<Bounds>({ width: 1, height: 1 })
const toolbarElement = ref<HTMLElement | null>(null)
/** The bottom of the toolbar, in the map's viewport: anchored windows stay under it. */
const toolbarBottom = ref(0)
/** The alarm bar, when it shows. */
const alarmBar = ref<InstanceType<typeof AlarmBar> | null>(null)
/** From the bottom of the viewport to the top of the alarm bar (its height and offset), or 0. */
const alarmBand = ref(0)
/** The dock areas, the floor in what is left, and where each window goes. */
const layoutNow = computed(() => windows.layout(mapSize.value))
/** How far from the map's bottom an anchored window stays: over the alarm bar, when shown. */
const anchorBottom = computed(() => {
  if (!alarmBand.value) return 0
  const viewport = layoutNow.value.viewport
  return mapSize.value.height - (viewport.y + viewport.height) + alarmBand.value
})
/**
 * What an anchored window opens beside, when it can: the dock areas holding windows,
 * and the windows kept floating. Never its own place: anchored, it has none.
 */
const keptRects = computed<Rect[]>(() => [
  ...layoutNow.value.areas.map((a) => a.rect),
  ...[...layoutNow.value.places.values()].flatMap((p) =>
    p.rect && !p.area && !p.hidden ? [p.rect] : [],
  ),
])
/** How many windows each area in a column holds, said. */
const openIn = computed(
  () =>
    new Map(
      layoutNow.value.areas.map((a) => [
        a.area,
        t('liveMap.areas.open', { n: a.keys.length }, a.keys.length),
      ]),
    ),
)
const narrow = computed(() => mapSize.value.width < NARROW)
/** A window's header being dragged: where it was grabbed, and its size then. */
let dragging: { key: string; dx: number; dy: number; width: number; height: number } | null = null
/** Where the window dragged would dock. */
const dropping = ref<DropTarget | null>(null)
const session = useSession()
/** Where this viewer's layout of the view is kept, once the view is known. */
let layoutStore: string | null = null
let layoutTimer: ReturnType<typeof setTimeout> | undefined
const hovered = ref<string | null>(null)
const version = ref(0)
/** Widgets people may add to the view (`interaction.create`), when they may move things. */
const creatable = ref<Creatable[]>([])
/** The view's cards, drawn over the map (ADR-0038). */
const cardIds = ref<string[]>([])
/** The widget being placed: the next click on the map adds one there. */
const placing = ref<string | null>(null)
/** Cables are being edited (`links:edit`, ADR-0021): clicks go to the cable editor. */
const editingCables = ref(false)
const cableEditor = ref<InstanceType<typeof CableEditor> | null>(null)
const toast = ref<string | null>(null)
let toastTimer: ReturnType<typeof setTimeout> | undefined
let stopDragging: (() => void) | undefined
let resized: ResizeObserver | undefined

const viewSlug = computed(() => ('view' in props.target ? props.target.view : null))
/** The panels' «?» lead to the guides, which need a session: none in share links or embeds. */
const helps = computed(() => viewSlug.value !== null && !props.embed)

/** Tool panels this map can show (the tool slot's): the others of a layout are left out. */
const TOOLS = ['alarms', 'rollcall', 'search', 'places', 'energy', 'oee', 'assignments'] as const
type Tool = (typeof TOOLS)[number]
const isTool = (id: string): id is Tool => (TOOLS as readonly string[]).includes(id)

/**
 * The toolbar's and the dock areas' words, once per language: the map renders again at every
 * frame while it turns or replays, and they never change with it.
 */
const words = computed(() => ({
  status: Object.fromEntries(STATUSES.map((s) => [s, t(`liveMap.status.${s}`)])) as Record<
    (typeof STATUSES)[number],
    string
  >,
  tools: Object.fromEntries(
    TOOLS.map((tool) => [
      tool,
      { name: t(`liveMap.tools.${tool}.name`), about: t(`liveMap.tools.${tool}.about`) },
    ]),
  ) as Record<Tool, { name: string; about: string }>,
  walls: Object.fromEntries(
    WALL_MODES.map((mode) => [mode, { name: wallName(mode), title: wallTitle(mode) }]),
  ) as Record<WallMode, { name: string; title: string }>,
  metrics: HEATMAP_METRICS.map((m) => ({ metric: m.metric, label: m.label })),
  agent: t('liveMap.agent.name'),
  agentShows: t('liveMap.agent.shows'),
  stopShowing: t('liveMap.agent.stop'),
  floor: t('liveMap.floor'),
  floors: {
    label: t('liveMap.floors.label'),
    current: t('liveMap.floors.current'),
    below: t('liveMap.floors.below'),
    all: t('liveMap.floors.all'),
    exploded: t('liveMap.floors.exploded'),
  },
  shadows: t('liveMap.shadows'),
  locations: t('liveMap.locations'),
  orientation: {
    label: t('editorBar.orientation.label'),
    drawing: t('editorBar.orientation.drawing'),
    north: t('editorBar.orientation.north'),
  },
  mode: t('editorBar.mode'),
  wallsLabel: t('editorBar.walls.label'),
  heatmap: t('liveMap.heatmap.label'),
  heatmapOff: t('liveMap.heatmap.off'),
  timeline: t('replayBar.label'),
  linkWindow: t('helpTopics.linkWindow'),
  cables: t('liveMap.cables'),
  add: t('liveMap.add'),
  popups: {
    label: t('liveMap.popups.label'),
    anchored: t('liveMap.popups.anchored'),
    floating: t('liveMap.popups.floating'),
    onEvents: t('liveMap.popups.onEvents'),
    onEventsAbout: t('liveMap.popups.onEventsAbout'),
  },
  placing: t('liveMap.placing'),
  areas: {
    modes: t('liveMap.areas.modes'),
    column: t('liveMap.areas.column'),
    columnAbout: t('liveMap.areas.columnAbout'),
    tabs: t('liveMap.areas.tabs'),
    tabsAbout: t('liveMap.areas.tabsAbout'),
    resize: t('liveMap.areas.resize'),
  },
  goToAlarms: t('liveMap.goToAlarms'),
}))

/** A widget of the Add menu; a card's is for the view's writers. */
interface Creatable {
  id: string
  name: string
  icon: string | null
  kind: string | null
  card: boolean
}
// --- replay (ADR-0023) ---------------------------------------------------------------------

let source: ReplaySource | undefined
const replaying = ref(false)
const replayTime = ref<number | null>(null)
const replayState = ref<ReplayState>('paused')
const replaySpeed = ref(1)
const spanLength = ref<number>(SPANS[1].ms)
const span = ref<Span>({ since: 0, until: 0 })
const replayEvents = ref<ReplayEvent[]>([])
/** An instant to replay once the view is known (its floors come with the live snapshot). */
let pendingAt: number | null = parseAt(props.at)

// --- heatmaps (ADR-0023) -------------------------------------------------------------------

const heatmapMetric = ref<HeatmapMetric | null>(null)
const heatmap = shallowRef<Heatmap | null>(null)
const heatmapLoading = ref(false)
/** A range chosen in the Analysis panel, instead of the last stretch or the timeline's. */
const heatmapRange = ref<Span | null>(null)
let heatmapAsked = 0
let heatmapTimer: ReturnType<typeof setInterval> | undefined

/** Moving by hand: a signed-in view (never a share link), and `entities:move` on it. */
const canMove = computed(
  () => !props.embed && !replaying.value && viewSlug.value !== null && !!view.value?.can_move,
)
/** Running widgets' actions (`entities:operate`, ADR-0025): signed in, live, and allowed. */
const canOperate = computed(
  () => !props.embed && !replaying.value && viewSlug.value !== null && !!view.value?.can_operate,
)
/** The Assignments panel (ADR-0041): planners, signed in and live; writing it, those
 * with `assignments:edit` on the view. */
const canPlan = computed(
  () =>
    !props.embed &&
    !replaying.value &&
    viewSlug.value !== null &&
    (!!view.value?.can_assign || !!session.user?.can_manage_people),
)
const canAssign = computed(() => canPlan.value && !!view.value?.can_assign)
/** Bumped when someone dropped on the map was assigned: the panel reads them again. */
const assignmentsVersion = ref(0)

/** Writing cards (ADR-0038): signed in, live, and write access to the view. */
const canWriteCards = computed(
  () => !props.embed && !replaying.value && viewSlug.value !== null && !!props.canWrite,
)
/** What the Add menu offers: of the kinds the view shows, cards to its writers, the rest
 * to its movers. */
const addable = computed(() =>
  creatable.value.filter(
    (w) =>
      (!props.kinds?.length || (w.kind !== null && props.kinds.includes(w.kind))) &&
      (w.card ? canWriteCards.value : canMove.value),
  ),
)
/** The view shows cables (not just relations): readers get their report (not share links). */
const hasCables = computed(() => {
  void version.value
  if (!viewSlug.value || !engine.value) return false
  return [...engine.value.links.links.values()].some((l) => l.origin === 'link')
})
const canEditLinks = computed(
  () => !props.embed && !replaying.value && viewSlug.value !== null && !!view.value?.can_edit_links,
)
/** Windows in their stacking order, bottom first: z-indexes 20 and up (toasts stay above). */
const stacked = computed(() => [...windows.all].sort((a, b) => a.z - b.z))

function zIndexOf(w: MapWindow): number {
  return 20 + stacked.value.indexOf(w)
}

function goneOf(w: MapWindow): boolean {
  void version.value
  if (w.kind === 'link') return !engine.value?.link(w.id)
  return w.kind === 'entity' && !engine.value?.entity(w.id)
}

/** The car an entity's window says it is in (`riding`), or the shaft with no car shown. */
/** What an entity's window says it is in: the server's `riding`, a car or a shaft as its
 * `riding_in` says (a car the view leaves out is a car all the same). */
function ridingOf(w: MapWindow): { id: string; car: boolean; shown: boolean } | null {
  void version.value
  if (w.kind !== 'entity') return null
  const said = engine.value?.entity(w.id)?.attributes
  const riding = said?.riding
  if (typeof riding !== 'string' || !riding) return null
  const shown = !!engine.value?.entity(riding)
  return { id: riding, car: said?.riding_in === 'car' || (said?.riding_in == null && shown), shown }
}

function titleOf(w: MapWindow | undefined): string {
  if (!w) return ''
  void version.value
  if (w.kind === 'tool') return isTool(w.id) ? words.value.tools[w.id].name : w.id
  if (w.kind === 'link') {
    const link = engine.value?.link(w.id)
    return link ? (link.name ?? `${link.a.id} – ${link.b.id}`) : w.id
  }
  const entity = engine.value?.entity(w.id)
  return (entity && labelOf(entity)) ?? w.id
}

function placeOf(w: MapWindow): WindowPlace {
  return layoutNow.value.places.get(w.key) ?? { rect: w.rect, hidden: false, area: null }
}

/** Windows of a side area's column collapse to their header. */
function collapsibleOf(w: MapWindow): boolean {
  const area = placeOf(w).area
  if (!area || area === 'bottom') return false
  return layoutNow.value.areas.find((a) => a.area === area)?.mode === 'column'
}

function rectStyle(rect: Rect): Record<string, string> {
  return {
    left: `${rect.x}px`,
    top: `${rect.y}px`,
    width: `${rect.width}px`,
    height: `${rect.height}px`,
  }
}

function bounds(): Bounds {
  const el = mapElement.value
  return { width: el?.clientWidth ?? 1, height: el?.clientHeight ?? 1 }
}

function notify(message: string): void {
  toast.value = message
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => (toast.value = null), 4000)
}

function failure_(error: unknown): string {
  return error instanceof ApiError || error instanceof Error ? error.message : String(error)
}

async function placeAt(site: { x: number; y: number }): Promise<void> {
  const widget = placing.value
  placing.value = null
  if (!widget || !viewSlug.value || !floor.value) return
  try {
    const card = creatable.value.find((w) => w.id === widget)?.card
    const placed = await createEntity(viewSlug.value, {
      widget,
      x: site.x,
      y: site.y,
      floor: floor.value,
      ...(card ? { attributes: { title: t('liveMap.newCard') } } : {}),
    })
    notify(t('liveMap.added', { id: placed.entity.id }))
  } catch (error) {
    notify(t('liveMap.notAdded', { why: failure_(error) }))
  }
}

/** An entity deleted from its window: its windows close. */
function entityDeleted(id: string): void {
  windows.closeEntity(id)
  if (selected.value === id) closePopup()
}

/** Measure the alarm bar, when it shows (as the toolbar is): anchored windows stay over it. */
function measureAlarmBar(): void {
  const el = alarmBar.value?.$el as Node | null | undefined
  const parent = el instanceof HTMLElement ? el.offsetParent : null
  alarmBand.value = el instanceof HTMLElement && parent ? parent.clientHeight - el.offsetTop : 0
}

const seen = new Set<string>()
let priming = false
let loadedFloor: string | null = null
let cameraApplied = false
let lastError: WsErrorCode | null = null
let refresh: ReturnType<typeof setTimeout> | undefined
let poll: ReturnType<typeof setInterval> | undefined

/** Why the live view ended, when the server says it: each has its sentence. */
const ENDED = [
  'access_ended',
  'not_found',
  'unauthenticated',
  'password_required',
  'forbidden_origin',
] as const satisfies readonly WsErrorCode[]

function endedBecause(code: WsErrorCode | null): string {
  const known = ENDED.find((c) => c === code)
  return known ? t(`liveMap.ended.${known}`) : t('liveMap.ended.closed')
}

/** A person's name when the view shows it; nothing for anonymized people; a card's title;
 * the id for the rest. */
function labelOf(entity: LiveEntity): string | null {
  if (isCard(entity)) return cardOf(entity).title || entity.id
  const name = entity.attributes.name
  if (typeof name === 'string' && name) return name
  return entity.kind === 'person' ? null : entity.id
}

// --- templates -------------------------------------------------------------------------

function html(id: string, template: string): string | null {
  void version.value // re-render when the entity changes
  const entity = engine.value?.entity(id)
  const file = entity?.widget.templates[template]
  const source = file && widgets ? widgets.file(entity.widget.widget, file) : undefined
  return entity && source !== undefined ? renderTemplate(source, entity, currentLocale()) : null
}

const tooltipHtml = computed(() =>
  hovered.value && hovered.value !== windows.current?.id ? html(hovered.value, 'tooltip') : null,
)

/** Open an entity's popup, when its widget has the template; a window of it already kept rises.
 * A card's opens as a kept window, floating: the card itself already stands over its place,
 * and the popups that open by themselves (an AGV in a danger zone) must not replace it, its
 * editor with them. */
function openPopup(id: string, template = 'popup', occurrence?: string): void {
  selected.value = id
  engine.value?.select(id)
  const entity = engine.value?.entity(id)
  if (!entity?.widget.templates[template]) {
    windows.closeCurrent()
    return
  }
  if (!isCard(entity)) {
    windows.open(id, template, { mode: popupMode.value, bounds: bounds(), occurrence })
  } else if (windows.open(id, template, { mode: 'floating', bounds: bounds() })) {
    windows.detach(null, bounds())
  }
}

/**
 * The popup an event opens by itself (`auto_open`: an AGV entering a danger zone). It takes
 * the current popup's place only when an event opened that one too: next to one someone
 * opened, it opens in a window of its own, one at a time, and the selection stays.
 */
function openByItself(id: string, template: string, occurrence: string): void {
  const current = windows.current
  if (current && current.occurrence === undefined && current.id !== id) {
    if (engine.value?.entity(id)?.widget.templates[template]) {
      windows.openAside(id, template, { bounds: bounds(), occurrence })
    }
    return
  }
  openPopup(id, template, occurrence)
}

function onKey(event: KeyboardEvent): void {
  if (event.key !== 'Escape') return
  if (placing.value) placing.value = null
  else if (windows.current) closePopup()
}

/** Close the current popup (kept windows stay). */
function closePopup(): void {
  if (windows.current?.kind === 'link') engine.value?.selectLink(null)
  windows.closeCurrent()
  selected.value = null
  engine.value?.select(null)
}

function closeWindow(w: MapWindow): void {
  if (w === windows.current) closePopup()
  else windows.close(w.key)
  engine.value?.highlight(null)
  if (w.kind === 'link') engine.value?.selectLink(null)
}

/** A cable's route, in the cable editor (`links:edit`). */
async function editRoute(linkId: string): Promise<void> {
  editingCables.value = true
  await nextTick()
  await cableEditor.value?.open(linkId)
}

/** Centre the map on a link: the middle of its route on the floor shown, or its A end. */
function locateLink(linkId: string): void {
  const link = engine.value?.link(linkId)
  if (!link || !engine.value) return
  const segment = link.segments.find((s) => s.floor === floor.value) ?? link.segments[0]
  const points = segment?.points ?? []
  const middle = points[Math.floor(points.length / 2)]
  if (!segment || !middle) return
  if (segment.floor !== floor.value) void selectFloor(segment.floor)
  engine.value.view.center = { x: middle[0], y: middle[1] }
  engine.value.selectLink(linkId)
}

function onGrab(key: string, grab: { dx: number; dy: number; rect: Rect }): void {
  dragging = { key, dx: grab.dx, dy: grab.dy, width: grab.rect.width, height: grab.rect.height }
  windows.raise(key)
}

/**
 * A window's header dragged to `pointer`: an anchored popup is detached, a
 * floating window follows (and may dock where it is), a docked one goes back
 * to floating once out of its area.
 */
function onDrag(key: string, pointer: Point): void {
  const d = dragging
  const w = windows.find(key)
  if (!d || d.key !== key || !w) return
  const size = bounds()
  const at = (width: number, height: number): Rect => ({
    x: pointer.x - d.dx,
    y: pointer.y - d.dy,
    width,
    height,
  })
  if (w === windows.current && !w.rect) {
    detach(at(d.width, d.height))
    return
  }
  const place = placeOf(w)
  if (place.area) {
    const area = layoutNow.value.areas.find((a) => a.area === place.area)
    if (area && inside(pointer, area.rect)) {
      dropping.value = windows.dropTarget(key, pointer, size) // somewhere else in its area
      return
    }
    // Out of its area: floating again, under the pointer, at a floating window's size.
    d.width = Math.min(d.width, 320)
    d.height = Math.min(d.height, 260)
    d.dx = Math.min(d.dx, d.width - 40)
    d.dy = Math.min(d.dy, 12)
    windows.undock(key, at(d.width, d.height), size)
    dropping.value = null
    return
  }
  windows.place(key, at(w.rect?.width ?? d.width, w.rect?.height ?? d.height), size)
  dropping.value = windows.dropTarget(key, pointer, size)
}

/** Dropped where it docks: into that area (the current popup is kept first). */
function onDrop(key: string): void {
  const target = dropping.value
  dragging = null
  dropping.value = null
  if (!target) return
  if (key === windows.current?.key && !windows.detach(null, bounds())) {
    notify(t('liveMap.tooManyWindows', { n: MAX_WINDOWS }))
    return
  }
  windows.dock(key, target.area, target.index)
}

/** Drag the inner edge of a dock area to resize it. */
function resizeArea(area: AreaId, event: PointerEvent): void {
  const box = mapElement.value!.getBoundingClientRect()
  const follow = (e: PointerEvent) => {
    const size =
      area === 'left'
        ? e.clientX - box.left
        : area === 'right'
          ? box.right - e.clientX
          : box.bottom - e.clientY
    windows.resizeArea(area, size, bounds())
  }
  const end = () => {
    window.removeEventListener('pointermove', follow)
    window.removeEventListener('pointerup', end)
  }
  window.addEventListener('pointermove', follow)
  window.addEventListener('pointerup', end)
  event.preventDefault()
}

function withKnownTools(layout: SavedLayout): SavedLayout {
  return { ...layout, windows: layout.windows.filter((w) => w.kind !== 'tool' || isTool(w.id)) }
}

/** Open this viewer's windows of the view again, as they left them, or the view's default. */
function restoreLayout(view: WsView): void {
  if (layoutStore) return
  const viewer = 'view' in props.target ? (session.user?.id ?? 'guest') : 'share'
  layoutStore = layoutKey(viewer, view.view)
  const saved = parseLayout(loadLayout(layoutStore))
  if (saved) windows.restore(withKnownTools(saved), bounds())
  else resetLayout()
}

/** Back to the view's default layout (nothing open, without one). */
function resetLayout(): void {
  windows.closeAll()
  if (props.defaultLayout)
    windows.restore(withKnownTools(fromViewLayout(props.defaultLayout)), bounds())
}

/** The windows open now, as a view's default; people are left out (never pinned). */
function layoutForView(): { layout: ViewLayout; people: number } {
  const saved = windows.save()
  const kept = saved.windows.filter(
    (w) => w.kind !== 'entity' || engine.value?.entity(w.id)?.kind !== 'person',
  )
  return {
    layout: toViewLayout({ ...saved, windows: kept }),
    people: saved.windows.length - kept.length,
  }
}

watch(
  () => JSON.stringify(windows.save()),
  () => {
    if (!layoutStore) return
    clearTimeout(layoutTimer)
    layoutTimer = setTimeout(() => layoutStore && storeLayout(layoutStore, windows.save()), 300)
  },
)

/** Keep the current popup open where it is; with too many windows, it only floats. */
function detach(rect: Rect): void {
  const current = windows.current
  if (!current) return
  if (!windows.detach(rect, bounds())) {
    windows.place(current.key, rect, bounds())
    notify(t('liveMap.tooManyWindows', { n: MAX_WINDOWS }))
  }
}

function setPopupMode(mode: PopupMode): void {
  popupMode.value = mode
  preferMode(mode)
}

function setAutoOpen(on: boolean): void {
  autoOpen.value = on
  preferAutoOpen(on)
}

// --- live data -------------------------------------------------------------------------

// --- alarms (ADR-0027) -----------------------------------------------------------------------

const alarmBook = new AlarmBook()

/** The storage locations' state (ADR-0040), drawn by occupancy while shown. */
const locationBook = new LocationBook()
const locationsShown = ref(true)
const locationsVersion = ref(0)
const locationCell = ref<LocationCell | null>(null)
const occupancyOf: OccupancyOf = (map, code) => locationBook.get(map, code)?.occupancy ?? null

function showLocations(on: boolean): void {
  locationsShown.value = on
  engine.value?.setLocations(on && props.locations ? occupancyOf : null)
  if (!on) locationCell.value = null
}

/** The location window closes: its cell is ringed no more. */
function closeLocation(): void {
  locationCell.value = null
  engine.value?.highlightLocation(null)
}

/**
 * The scene of the view's floor that has a location: of its `map` when said; else of the
 * map of the floor `near` (an entity's), then of the others.
 */
async function sceneWithLocation(
  code: string,
  options: { map?: string | null; near?: string | null } = {},
): Promise<FloorScene | undefined> {
  const current = engine.value
  const floors = view.value?.floors ?? []
  if (!current) return undefined
  let home = options.map ?? undefined
  const elsewhere: FloorScene[] = []
  for (const id of new Set([options.near, floor.value, ...floors])) {
    if (!id || !floors.includes(id)) continue
    const scene = current.sceneOf(id) ?? (await props.loadScene(id).catch(() => undefined))
    if (!scene) continue
    home ??= scene.site
    if (options.map && scene.site !== options.map) continue
    if (!cellOf(scene, '2d', scene.site, code)) continue
    if (scene.site === home) return scene
    elsewhere.push(scene)
  }
  return elsewhere[0]
}

/**
 * Show a storage location an entity names (an attribute of type `location`): its floor,
 * its cell ringed and in view, and its window when the view shows locations. A code is
 * looked for in the entity's map first, then in the view's others.
 */
async function showLocation(code: string, entityId: string): Promise<void> {
  const near = engine.value?.model.entities.get(entityId)?.motion.latest?.floor
  const found = await sceneWithLocation(code, { near })
  if (!found) {
    notify(t('liveMap.notALocation', { code }))
    return
  }
  await ringLocations([{ map: found.site, code }], found.floor.id)
}

/**
 * Ring storage locations a host page names (ADR-0040): those of the first one's floor
 * (its own, or the one that has it); the others are counted.
 */
async function highlightLocations(locations: readonly EmbedLocation[]): Promise<Refusal | null> {
  const [first] = locations
  if (!first) return null
  let floorId = first.floor
  let site = first.map
  if (!floorId || !site) {
    const scene = await sceneWithLocation(first.code, { map: first.map })
    if (!scene) return { code: 'not_found', message: `There is no location ${first.code} here.` }
    floorId ??= scene.floor.id
    site ??= scene.site
  }
  if (!view.value?.floors.includes(floorId)) {
    return { code: 'not_found', message: `There is no floor ${floorId} in this view.` }
  }
  const marks = locations
    .filter((l) => (l.floor ?? floorId) === floorId)
    .map((l) => ({ map: l.map ?? site!, code: l.code }))
  const cells = await ringLocations(marks, floorId)
  const ringed = (m: LocationMark) => cells.some((c) => c.map === m.map && c.codes.includes(m.code))
  const missing = locations.length - marks.filter(ringed).length
  if (!cells.length)
    return { code: 'not_found', message: `There is no location ${first.code} here.` }
  if (missing) notify(t('liveMap.moreNotHere', { n: missing }, missing))
  return null
}

/** Search the view as its panel does, and show what it found if `show` (a host's command). */
async function searchFor(query: string, show = true): Promise<SearchResults> {
  const results = await searchView(props.target, query)
  if (show) await showHits(hitsToShow(results))
  return results
}

/**
 * Show storage locations of a floor: the floor, their cells ringed and in view, and the
 * window of the one cell when the view shows locations.
 */
async function ringLocations(marks: LocationMark[], floorId: string): Promise<LocationCell[]> {
  const current = engine.value
  if (!current) return []
  if (floorId !== floor.value) await selectFloor(floorId)
  const cells = current.highlightLocations(marks)
  locationCell.value = null
  if (!cells.length) return cells
  const xs = cells.flatMap((cell) => cell.corners.map((c) => c[0]))
  const ys = cells.flatMap((cell) => cell.corners.map((c) => c[1]))
  current.showArea(
    { min: [Math.min(...xs), Math.min(...ys)], max: [Math.max(...xs), Math.max(...ys)] },
    8,
  )
  if (cells.length === 1 && props.locations && locationsShown.value) locationCell.value = cells[0]!
  return cells
}

/** The view can be searched (ADR-0040): one of its providers at least. */
const searchable = computed(() => {
  const search = props.search
  return !!search && (search.entities || search.locations || search.articles !== null)
})

/**
 * Show what a search found: an entity, a location, or the locations holding an article
 * (those of the first one's floor; the others are counted).
 */
async function showHits(hits: SearchHit[]): Promise<void> {
  const [first] = hits
  if (!first?.floor) return
  if (first.entity) {
    engine.value?.highlightLocation(null)
    focus(first.entity)
    return
  }
  const here = hits.filter((h) => h.floor === first.floor && h.map && h.code)
  const marks = here.map((h) => ({ map: h.map!, code: h.code! }))
  const cells = await ringLocations(marks, first.floor)
  const elsewhere = hits.length - here.length
  if (!cells.length) notify(t('liveMap.notOnMap', { what: first.code ?? first.label }))
  else if (elsewhere) notify(t('liveMap.moreElsewhere', { n: elsewhere }, elsewhere))
}

function locationState(code: string) {
  return locationCell.value ? locationBook.get(locationCell.value.map, code) : undefined
}
const alarms = ref<AlarmOccurrence[]>([])
/** The view's alarms: to signed-in viewers of a view (never through share links). */
const showsAlarms = computed(() => !props.embed && viewSlug.value !== null)

/** The alarms to show: live, or as they were at the replay's time (from its events). */
const shownAlarms = computed(() =>
  replaying.value && replayTime.value !== null
    ? alarmsAt(replayEvents.value, replayTime.value)
    : alarms.value,
)

function entityAlarms(id: string): AlarmOccurrence[] {
  return shownAlarms.value.filter((a) => a.subject_type === 'entity' && a.subject === id)
}

function alarmChanged(alarm: AlarmOccurrence): void {
  alarmBook.update(alarm)
  alarms.value = alarmBook.list()
}

/** Alarms wait for someone (as the alarm bar shows): a link leads the keyboard to them. */
const alarmsWaiting = computed(
  () => showsAlarms.value && !replaying.value && someWaiting(alarms.value),
)

/**
 * The link to the alarms, the live map's first stop for the keyboard while alarms wait:
 * it opens the Alarms panel, as the toolbar's button does, and puts the focus on the first
 * waiting alarm's «Acknowledge».
 */
async function goToAlarms(): Promise<void> {
  openTool('alarms')
  await nextTick()
  alarmsFocus(mapElement.value?.querySelector('.entity-window[data-tool=alarms]'))?.focus()
}

function locateAlarm(alarm: AlarmOccurrence): void {
  if (alarm.subject_type === 'entity') {
    focus(alarm.subject)
    return
  }
  const at = typeof alarm.data.floor === 'string' ? alarm.data.floor : floor.value
  if (at) void locatePlace({ id: alarm.subject, floor: at })
}

// --- evacuation (ADR-0028) ----------------------------------------------------------------

const evacuation = ref<Evacuation | null>(null)
let evacuationTimer: ReturnType<typeof setInterval> | undefined
/** The banner of an evacuation under way: who is missing, of those present. */
const evacuationBanner = computed(() => {
  const call = evacuation.value?.roll_call[0]
  return t('liveMap.evacuation', { missing: call?.missing ?? 0, present: call?.present ?? 0 })
})

/** Keep the evacuation's state current, from now on. */
function watchEvacuation(): void {
  if (evacuationTimer) return
  void pollEvacuation()
  evacuationTimer = setInterval(() => void pollEvacuation(), 3000)
}

async function pollEvacuation(): Promise<void> {
  if (!viewSlug.value) return
  try {
    evacuation.value = await fetchEvacuation(viewSlug.value)
  } catch {
    // the view stays usable without it
  }
}

function onMessage(message: WsMessage): void {
  const first = message.type === 'snapshot' && !view.value
  if (message.type === 'snapshot') priming = first
  if (message.type === 'snapshot' && showsAlarms.value) watchEvacuation()
  if (message.type === 'snapshot' || message.type === 'alarms') {
    const fresh = alarmBook.apply(message)
    alarms.value = alarmBook.list()
    if (fresh.length && !first) emit('alarms', fresh)
    if (fresh.length && !first && showsAlarms.value) {
      beep(fresh)
      notifyOf(fresh, message.type === 'snapshot' ? message.view.title : (view.value?.title ?? ''))
    }
  }
  if (
    (message.type === 'snapshot' || message.type === 'locations') &&
    locationBook.apply(message)
  ) {
    engine.value?.updateLocations()
    locationsVersion.value++
  }
  engine.value?.apply(message)
  priming = false
  if (first) emit('opened')
  switch (message.type) {
    case 'snapshot':
      view.value = message.view
      restoreLayout(message.view)
      counts.value = message.persons
      status.value = 'live'
      if (!floor.value || !message.view.floors.includes(floor.value)) {
        void selectFloor(message.view.floors[0] ?? null)
      }
      if (pendingAt !== null && props.replay) {
        const at = pendingAt
        pendingAt = null
        void startReplay(at)
      }
      break
    case 'delta':
      if (message.persons) counts.value = message.persons
      break
    case 'event':
      events.value = [message.event, ...events.value].slice(0, 50)
      break
    case 'error':
      lastError = message.code
      break
    case 'widgets':
      void reloadWidgets()
      break
    default:
      break
  }
}

/** The server's widgets changed: draw with the new ones (the snapshot that follows too). */
async function reloadWidgets(): Promise<void> {
  const fresh = await WidgetLibrary.load().catch(() => null)
  if (!fresh || !engine.value) return
  widgets = fresh
  engine.value.setWidgets(fresh)
  creatable.value = creatableWidgets(fresh)
}

/** The widgets people may add entities of, for the Add menu. */
function creatableWidgets(library: WidgetLibrary): Creatable[] {
  return library.ids
    .filter((id) => library.info(id)?.spec.interaction?.create)
    .map((id) => ({
      id,
      name: library.info(id)?.name ?? id,
      icon: iconUrl(library, id),
      kind: library.info(id)?.spec.match.kind ?? null,
      card: library.info(id)?.spec.match.kind === CARD_KIND,
    }))
}

function onEntities(changed: { added: string[]; updated: string[]; removed: string[] }): void {
  for (const id of [...changed.added, ...changed.updated]) {
    const open = engine.value?.entity(id)?.widget.auto_open
    if (!open || seen.has(open.event)) continue
    seen.add(open.event)
    // Events already under way when the view opened are not announced again.
    if (!priming && autoOpen.value && engine.value?.entity(id)?.position.floor === floor.value) {
      openByItself(id, open.template, open.event)
    }
  }
  const over = (w: MapWindow) =>
    w.occurrence !== undefined &&
    engine.value?.entity(w.id)?.widget.auto_open?.event !== w.occurrence
  const shown = windows.current
  if (shown && changed.removed.includes(shown.id)) closePopup()
  else if (shown && over(shown)) closePopup() // the event that opened it is over
  for (const w of windows.kept.filter(over)) windows.close(w.key)
  if (changed.added.length || changed.removed.length) {
    cardIds.value = [...(engine.value?.model.entities.values() ?? [])]
      .map((t) => t.entity)
      .filter(isCard)
      .map((e) => e.id)
  }
  version.value++
  refresh ??= setTimeout(() => {
    refresh = undefined
    entities.value = [...(engine.value?.model.entities.values() ?? [])].map((t) => t.entity)
  }, 400)
}

async function selectFloor(id: string | null): Promise<void> {
  const current = engine.value
  if (!id || !current || id === loadedFloor) return
  floor.value = id
  try {
    const scene = await props.loadScene(id)
    loadedFloor = id
    current.loadScene(scene)
    if (!cameraApplied && current.north !== null && rememberedOrientation() === 'north') {
      orient('north', false) // the first floor shown, as this browser last turned the view
      current.fit()
    }
    current.setLayers(props.layers)
    floorName.value = scene.floor.name
    hasPlaces.value = placesOfScene(scene).length > 0
    floorsByDefault(scene)
    if (heatmapMetric.value) void loadHeatmap()
    if (!cameraApplied && props.camera) {
      current.view.center = { x: props.camera.center[0], y: props.camera.center[1] }
      current.view.scale *= props.camera.zoom
      const { position, target, fov } = props.camera
      if (current.renderMode === '3d' && position && target) {
        current.setCamera3D({ position, target, fov: fov ?? DEFAULT_FOV })
      }
    }
    cameraApplied = true
  } catch (error) {
    failure.value = t('liveMap.noFloor', { floor: id, why: failure_(error) })
  }
}

const mode = ref<'2d' | '3d'>(props.mode ?? '2d')

function switchMode(next: '2d' | '3d'): void {
  if (!engine.value || next === mode.value) return
  engine.value.setMode(next)
  mode.value = next
  floorsByDefault(engine.value.floorScene)
}

/** Which way the view is turned when the map knows its north (ADR-0059), kept in this
 * browser for each view or share; and where north points on the screen, for the compass. */
const {
  orientation,
  northOnScreen,
  orient,
  remembered: rememberedOrientation,
  follow: followNorth,
} = useOrientation(
  engine,
  () =>
    `floormesh.orientation.${'view' in props.target ? props.target.view : `share:${props.target.share}`}`,
)

/**
 * How walls are drawn in 3D (iteration 19): the view's way, or the one this browser last
 * chose for it (kept for each view or share), unless the view keeps its own (`locked`).
 */
const wallsLocked = computed(() => props.walls?.locked ?? false)
const wallMode = ref<WallMode>(viewersWalls())

function wallsKey(): string {
  return `floormesh.walls.${'view' in props.target ? props.target.view : `share:${props.target.share}`}`
}

function viewersWalls(): WallMode {
  const own = props.walls?.mode ?? DEFAULT_WALLS.mode
  return props.walls?.locked ? own : rememberedWalls(wallsKey(), own)
}

function setWalls(mode: WallMode, remember = true): void {
  wallMode.value = mode
  engine.value?.setWalls({ mode, plinth: props.walls?.plinth ?? DEFAULT_WALLS.plinth })
  if (remember) rememberWalls(wallsKey(), mode)
}

// The view changed (its editor saved it): its way again, or this browser's.
watch(
  () => props.walls,
  () => setWalls(viewersWalls(), false),
  { deep: true },
)

const shadows = ref(false)

function setShadows(on: boolean): void {
  shadows.value = on
  engine.value?.setShadows(on)
}

/** In 3D, with several floors: the current one, those under it too, all of them, or pulled
 * apart. Who looks chooses; until then, the floors below with a map's buildings. */
const floorDisplay = ref<FloorDisplay>('current')
let floorsChosen = false

function chooseFloors(display: FloorDisplay): void {
  floorsChosen = true
  void showFloors(display)
}

/**
 * In 3D, the floors under the current one too, for a map with buildings on several floors
 * (iteration 19): what is below shows round them, never what is above.
 */
function floorsByDefault(scene: FloorScene | null | undefined): void {
  if (floorsChosen || mode.value !== '3d' || !scene || (view.value?.floors.length ?? 0) < 2) return
  const buildings = scene.primitives.some(
    (p) => p.kind === 'floor' && p.properties.building === p.id,
  )
  if (buildings && floorDisplay.value === 'current') void showFloors('below')
}

async function showFloors(display: FloorDisplay): Promise<void> {
  const current = engine.value
  if (!current || !view.value) return
  floorDisplay.value = display
  if (display !== 'current') {
    const missing = view.value.floors.filter((f) => !current.loadedFloors.includes(f))
    try {
      for (const scene of await Promise.all(missing.map((f) => props.loadScene(f)))) {
        current.addFloorScene(scene)
      }
    } catch (error) {
      failure.value = t('liveMap.noFloors', { why: failure_(error) })
    }
  }
  current.setFloorDisplay(display)
}

/** The floor shown has places (ADR-0025): the toolbar offers their panel. */
const hasPlaces = ref(false)

/** Show a place on the map: its floor, and its outline in view. */
async function locatePlace(place: Pick<PlaceSummary, 'id' | 'floor'>): Promise<void> {
  if (place.floor !== floor.value) await selectFloor(place.floor)
  const zone = engine.value?.floorScene?.primitives.find((p) => p.id === place.id)
  if (!zone || !('shape' in zone) || !engine.value) return
  const xs = zone.shape.map((p) => p[0])
  const ys = zone.shape.map((p) => p[1])
  engine.value.showArea(
    { min: [Math.min(...xs), Math.min(...ys)], max: [Math.max(...xs), Math.max(...ys)] },
    4,
  )
}

/** Show a place of the floor shown, by its id (the Energy panel's places). */
function locatePlaceHere(id: string): void {
  if (floor.value) void locatePlace({ id, floor: floor.value })
}

/** Centre the map on an entity: its floor first, then in 3D the camera glides to it, at its
 * height (ADR-0065). */
function locate(id: string): void {
  void lookAt(id)
}

async function lookAt(id: string): Promise<void> {
  const current = engine.value
  const pose = current?.model.entities.get(id)?.motion.latest
  if (!current || !pose) return
  if (pose.floor !== floor.value) await selectFloor(pose.floor)
  current.lookAtEntity(id)
}

function focus(id: string): void {
  locate(id)
  openPopup(id)
}

/** Go back in time: the WebSocket stops, the view as it was plays into the engine. */
async function startReplay(at: number): Promise<void> {
  const current = engine.value
  if (!current) return
  live?.stop()
  source?.stop()
  editingCables.value = false
  placing.value = null
  closePopup()
  replaying.value = true
  status.value = 'replay'
  span.value = spanAround(at, spanLength.value, Date.now())
  const target = props.target
  source = new ReplaySource(current, (since, until) => fetchReplay(target, since, until), {
    time: (t) => (replayTime.value = t.getTime()),
    persons: (c) => (counts.value = c),
    state: (s) => {
      replayState.value = s
      if (s === 'paused' || s === 'ended') share()
    },
    error: (message) => notify(t('liveMap.replayFailed', { why: message })),
  })
  await seekTo(at)
  void loadEvents()
  if (heatmapMetric.value) void loadHeatmap()
}

async function seekTo(at: number, event?: ReplayEvent): Promise<void> {
  if (!source) return
  priming = true // events already under way then do not open their popups
  try {
    await source.seek(at)
  } finally {
    priming = false
  }
  replayTime.value = source.time
  if (at < span.value.since || at > span.value.until) {
    span.value = spanAround(at, spanLength.value, Date.now())
    void loadEvents()
    if (heatmapMetric.value) void loadHeatmap()
  }
  share()
  if (event?.entity_id && engine.value?.entity(event.entity_id)) openPopup(event.entity_id)
}

/** Tell the page the instant shown (paused), for a link to it. */
function share(): void {
  if (source && replayState.value !== 'playing' && replayState.value !== 'loading') {
    emit('at', new Date(source.time).toISOString())
  }
}

async function loadEvents(): Promise<void> {
  try {
    const found = await fetchReplayEvents(
      props.target,
      new Date(span.value.since),
      new Date(span.value.until),
    )
    replayEvents.value = [...found.events]
  } catch (error) {
    notify(t('liveMap.replayEventsFailed', { why: failure_(error) }))
  }
}

function setSpan(length: number): void {
  spanLength.value = length
  heatmapRange.value = null
  if (replaying.value) {
    span.value = spanAround(replayTime.value ?? Date.now(), length, Date.now())
    void loadEvents()
  }
  if (heatmapMetric.value) void loadHeatmap()
}

function setReplaySpeed(speed: (typeof SPEEDS)[number]): void {
  replaySpeed.value = speed
  source?.setSpeed(speed)
}

/** Back to live, without reloading: the WebSocket subscribes again. */
function goLive(): void {
  source?.stop()
  source = undefined
  replaying.value = false
  replayTime.value = null
  replayEvents.value = []
  closePopup()
  engine.value?.applySnapshot({ entities: [] })
  status.value = 'connecting'
  emit('at', null)
  live?.start()
  if (heatmapMetric.value) void loadHeatmap()
}

/**
 * The heatmap of the floor shown: over the timeline's stretch while replaying,
 * else the last one until now (again every minute).
 */
async function loadHeatmap(): Promise<void> {
  const current = engine.value
  const metric = heatmapMetric.value
  clearInterval(heatmapTimer)
  heatmapTimer = undefined
  if (!current || !metric || !floor.value) {
    heatmapAsked++
    heatmap.value = null
    heatmapLoading.value = false
    current?.setHeatmap(null)
    return
  }
  const asked = ++heatmapAsked
  const now = Date.now()
  const range =
    heatmapRange.value ??
    (replaying.value ? span.value : { since: now - spanLength.value, until: now })
  if (!replaying.value && !heatmapRange.value) {
    heatmapTimer = setInterval(() => void loadHeatmap(), 60_000)
  }
  heatmapLoading.value = true
  try {
    const found = await fetchHeatmap(props.target, {
      floor: floor.value,
      metric,
      since: new Date(range.since),
      until: new Date(range.until),
    })
    if (asked !== heatmapAsked) return // overtaken
    heatmap.value = found
    current.setHeatmap(found)
  } catch (error) {
    if (asked === heatmapAsked) notify(t('liveMap.heatmapFailed', { why: failure_(error) }))
  } finally {
    if (asked === heatmapAsked) heatmapLoading.value = false
  }
}

function showHeatmap(metric: HeatmapMetric | null, range: Span | null = null): void {
  heatmapMetric.value = metric
  heatmapRange.value = range
  void loadHeatmap()
}

async function pollConnectors(): Promise<void> {
  try {
    connectors.value = await listConnectors()
  } catch {
    connectors.value = null
  }
}

onMounted(async () => {
  try {
    widgets = await WidgetLibrary.load()
    engine.value = await Engine.create(stage.value!, {
      widgets,
      labels: labelOf,
      mode: props.mode ?? '2d',
    })
    mode.value = engine.value.renderMode
    setWalls(wallMode.value, false)
    // Development builds hand the engine to acceptance tests and the console.
    if (import.meta.env.DEV) Object.assign(stage.value!, { engine: engine.value })
  } catch (error) {
    failure.value = t('liveMap.noStart', { why: failure_(error) })
    return
  }
  const current = engine.value
  current.on('entities', onEntities)
  current.on('pick', ({ entityId, linkId, location, site }) => {
    if (editingCables.value && cableEditor.value?.pick({ entityId, linkId, site })) return
    emit('pick', entityId, entityId ? null : (linkId ?? null))
    current.selectLink(null)
    locationCell.value = null
    current.highlightLocation(location ? location.map : null, location?.codes[0])
    if (placing.value) void placeAt(site)
    else if (entityId) openPopup(entityId)
    else {
      closePopup()
      // A cable or a relation: its whole route shows, trays included, and its window opens.
      if (linkId) {
        current.selectLink(linkId)
        windows.openLink(linkId, bounds())
      } else if (location) locationCell.value = location
    }
  })
  if (props.locations) current.setLocations(occupancyOf)
  creatable.value = creatableWidgets(widgets)
  stopDragging = enableDragging(current, {
    canMove: (entity) =>
      (canMove.value || (canWriteCards.value && isCard(entity))) &&
      !placing.value &&
      !editingCables.value,
    async onMove(move) {
      await moveEntity(viewSlug.value!, move.entityId, {
        x: move.x,
        y: move.y,
        floor: move.floor,
        theta: move.theta,
      })
    },
    onRefused: (id, message) => notify(t('liveMap.notMoved', { id, why: message })),
  })
  current.on('hover', ({ entityId }) => (hovered.value = entityId))
  current.on('frame', () => {
    source?.tick()
    keepFollowing()
    followNorth()
  })
  live = new LiveClient(props.target, {
    message: onMessage,
    closed({ retry, error }) {
      if (retry) {
        // Past its capacity the server lets new live views wait (ADR-0033): it tries again.
        status.value = error === 'server_busy' ? 'busy' : 'reconnecting'
        return
      }
      status.value = 'ended'
      // Access ended: stop showing live data, keep only the floor plan.
      engine.value?.applySnapshot({ entities: [] })
      counts.value = null
      closePopup()
      windows.closeAll() // what they showed is no longer ours to see
      const code = error ?? lastError
      endedMessage.value = endedBecause(code)
      emit('ended', code)
    },
    viewChanged() {
      loadedFloor = null
      emit('viewChanged')
      void selectFloor(floor.value)
    },
  })
  live.start()
  window.addEventListener('keydown', onKey)
  mapSize.value = bounds()
  resized = new ResizeObserver(() => {
    mapSize.value = bounds()
    windows.fit(mapSize.value)
    const bar = toolbarElement.value
    toolbarBottom.value = bar ? bar.offsetTop + bar.offsetHeight : 0
    measureAlarmBar()
  })
  resized.observe(mapElement.value!)
  if (toolbarElement.value) resized.observe(toolbarElement.value) // it wraps, narrower
  if (props.showConnectors && !props.embed) {
    void pollConnectors()
    poll = setInterval(() => void pollConnectors(), 5000)
  }
})

onBeforeUnmount(() => {
  clearInterval(evacuationTimer)
  source?.stop()
  clearInterval(heatmapTimer)
  stopDragging?.()
  resized?.disconnect()
  clearTimeout(toastTimer)
  clearTimeout(layoutTimer)
  window.removeEventListener('keydown', onKey)
  live?.stop()
  engine.value?.dispose()
  if (refresh) clearTimeout(refresh)
  if (poll) clearInterval(poll)
})

/** A person dragged from the Assignments panel may be dropped on the map. */
function allowAssignment(event: DragEvent): void {
  if (canAssign.value && event.dataTransfer?.types.includes(DRAGGED_ASSIGNMENT)) {
    event.preventDefault()
    event.dataTransfer.dropEffect = 'copy'
  }
}

/** Dropped on a bench (or anything the view shows but people): assigned to it, when the
 * panel said. */
async function assignDropped(event: DragEvent): Promise<void> {
  const raw = event.dataTransfer?.getData(DRAGGED_ASSIGNMENT)
  const current = engine.value
  if (!raw || !current || !canAssign.value || !viewSlug.value) return
  event.preventDefault()
  const box = stage.value!.getBoundingClientRect()
  const id = current.entityAt(event.clientX - box.left, event.clientY - box.top)
  if (!id || isCard(current.entity(id))) {
    notify(t('liveMap.dropOnBench'))
    return
  }
  const dragged = JSON.parse(raw) as DraggedAssignment
  try {
    await createAssignment(viewSlug.value, withTarget(dragged, { kind: 'entity', id }))
    assignmentsVersion.value += 1
    notify(t('liveMap.assigned', { name: dragged.name, id, when: dragged.when }))
  } catch (failure) {
    notify(failure instanceof Error ? failure.message : String(failure))
  }
}

/** Open a tool panel (its content comes from the `tool` slot), docked at the right. */
function openTool(tool: string, area: AreaId = 'right'): void {
  if (!windows.openTool(tool, bounds(), area)) {
    notify(t('liveMap.tooManyWindows', { n: MAX_WINDOWS }))
  }
}

watch(selected, (id) => emit('selection', id))
// The alarm bar comes and goes with the alarms waiting, and with a replay.
watch([showsAlarms, replaying, alarms], measureAlarmBar, { flush: 'post' })
// Which floor is above which, for the ends of routes from one to another (ADR-0067).
watch([engine, view], ([current, shown]) => current?.setFloorElevations(shown?.elevations ?? {}))

// --- a host page's commands (ADR-0035) -----------------------------------------------------

/** The entity the map keeps centred on, if any: on its floor, at its height in 3D. */
const following = ref<string | null>(null)

/** Follow an entity from its window, or stop. */
function toggleFollow(id: string): void {
  following.value = following.value === id ? null : id
  if (following.value) locate(id)
}
let highlightTimer: ReturnType<typeof setTimeout> | undefined
onBeforeUnmount(() => clearTimeout(highlightTimer))

function keepFollowing(): void {
  const current = engine.value
  const id = following.value
  if (!id || !current) return
  const at = current.drawnAt(id)
  // On another floor: the map shows that one (in 3D, it is the current floor).
  const on = at?.floor ?? current.model.entities.get(id)?.motion.latest?.floor
  if (on && on !== floor.value) void selectFloor(on)
  if (at) current.centerOn(at.x, at.y, at.height)
}

/** Do what the page that embeds the map asks; `null` once done, else why not. */
function command(message: MapCommand): Refusal | null | Promise<Refusal | null> {
  const current = engine.value
  if (!current) return { code: 'not_found', message: 'The map is not open yet.' }
  const entity = 'entity' in message ? message.entity : null
  if (entity && !current.entity(entity)) {
    return { code: 'not_found', message: `There is no entity ${entity} in this view.` }
  }
  switch (message.type) {
    case 'floormesh:select':
      if (!entity) closePopup()
      else if (message.open) focus(entity)
      else {
        locate(entity)
        windows.closeCurrent()
        selected.value = entity
        current.select(entity)
      }
      break
    case 'floormesh:follow':
      following.value = entity
      if (entity) locate(entity)
      break
    case 'floormesh:highlight':
      clearTimeout(highlightTimer)
      if (message.locations) return highlightLocations(message.locations)
      if (message.place) {
        const place = message.place
        if (!view.value?.floors.includes(place.floor)) {
          return { code: 'not_found', message: `There is no floor ${place.floor} in this view.` }
        }
        void locatePlace(place)
      } else if (entity) {
        locate(entity)
        current.highlight(entity, message.color ?? undefined)
        highlightTimer = setTimeout(() => current.highlight(null), message.duration_ms)
      }
      break
    case 'floormesh:fit':
      following.value = null
      current.fit()
      break
    case 'floormesh:walls':
      if (wallsLocked.value) return { code: 'locked', message: 'The view keeps its walls.' }
      setWalls(message.mode, false)
      break
    case 'floormesh:open-window':
      if (message.tool === 'rollcall') watchEvacuation()
      if (message.tool) openTool(message.tool)
      else if (entity) {
        if (!current.entity(entity)?.widget.templates[message.template]) {
          return { code: 'not_found', message: `${entity} has no ${message.template} template.` }
        }
        locate(entity)
        openPopup(entity, message.template)
      }
      break
  }
  return null
}

// --- the agent in the view (ADR-0072) -------------------------------------------------------

const sidePanel = ref<InstanceType<typeof SidePanel>>()
const agentPanel = ref<InstanceType<typeof AgentPanel>>()
/** What the agent shows on the map now, until the next message or the note's ×. */
const agentShown = ref<ShownOnMap | null>(null)
/** The agent's note on the map, else how many things it shows. */
const agentNote = computed(() => {
  const shown = agentShown.value
  if (!shown) return ''
  const n = shown.entities.length + shown.places.length + shown.locations.length
  return shown.note ?? t('liveMap.agent.shown', { n })
})
const agentOn = computed(() => !props.embed && viewSlug.value !== null && !!props.agent?.enabled)

/** What the view shows when a message is sent: "this AGV", "here", "now". */
function agentContext(): ViewContext {
  const current = windows.current
  const kept = windows.all.filter((w) => w.kind === 'entity' && w !== current).map((w) => w.id)
  const area = engine.value?.shownArea() ?? null
  return {
    floor: floor.value,
    selected: current?.kind === 'entity' ? current.id : selected.value,
    // The contracts type a bounded list as tuples: 20 at most, as the protocol says.
    windows: [...new Set(kept)].slice(0, 20) as ViewContext['windows'],
    view_box:
      area && area.min[0] < area.max[0] && area.min[1] < area.max[1]
        ? { min_x: area.min[0], min_y: area.min[1], max_x: area.max[0], max_y: area.max[1] }
        : null,
    replay_at:
      replaying.value && replayTime.value ? new Date(replayTime.value).toISOString() : null,
    time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone || null,
  }
}

/** Show what the agent speaks of: its floor, the entities and zones marked, all framed. */
async function showFromAgent(shown: ShownOnMap): Promise<void> {
  const current = engine.value
  if (!current) return
  agentShown.value = shown
  // A proposal names what it acts on, not its floor: the first entity's.
  const at =
    shown.floor ?? entities.value.find((e) => shown.entities.includes(e.id))?.position.floor
  if (at && at !== floor.value && view.value?.floors.includes(at)) await selectFloor(at)
  current.markShown(
    shown.entities,
    shown.places.map((p) => p.id),
  )
  if (shown.locations.length) {
    await highlightLocations(shown.locations)
    return // framed with their cells
  }
  const bounds = current.shownBounds()
  if (bounds) current.showArea(bounds, 8)
}

function clearShown(): void {
  agentShown.value = null
  engine.value?.markShown([])
  engine.value?.highlightLocations([])
}

/** Bring the Agent tab up, the cursor in its message (the view's Agent button). */
function openAgent(): void {
  sidePanel.value?.open('agent')
  void nextTick(() => agentPanel.value?.focusMessage())
}

defineExpose({
  engine,
  focus,
  windows,
  openTool,
  layoutForView,
  resetLayout,
  command,
  searchFor,
  openAgent,
})
</script>

<template>
  <div class="live-map" :class="{ embed }">
    <div ref="mapElement" class="map">
      <div
        class="viewport"
        :style="rectStyle(layoutNow.viewport)"
        @dragover="allowAssignment"
        @drop="assignDropped"
      >
        <a v-if="alarmsWaiting" href="#alarms" class="to-alarms" @click.prevent="goToAlarms">{{
          words.goToAlarms
        }}</a>
        <div ref="stage" class="stage" />
        <NorthCompass v-if="northOnScreen !== null" :north-on-screen="northOnScreen" />
        <p v-if="agentShown" class="agent-note" role="status" :aria-label="words.agentShows">
          <strong>{{ words.agent }}</strong>
          <span>{{ agentNote }}</span>
          <button
            type="button"
            name="agent-unshow"
            :aria-label="words.stopShowing"
            @click="clearShown"
          >
            ×
          </button>
        </p>
        <div ref="toolbarElement" class="toolbar">
          <label v-if="view && view.floors.length > 1" class="floor">
            {{ words.floor }}
            <select
              :value="floor"
              @change="selectFloor(($event.target as HTMLSelectElement).value)"
            >
              <option v-for="f in view.floors" :key="f" :value="f">{{ f }}</option>
            </select>
          </label>
          <span v-else-if="floor" class="floor">{{ floorName ?? floor }}</span>
          <span class="status" :data-status="status">{{ words.status[status] }}</span>
          <label v-if="mode === '3d' && view && view.floors.length > 1" class="floors">
            {{ words.floors.label }}
            <select
              name="floor-display"
              :value="floorDisplay"
              @change="chooseFloors(($event.target as HTMLSelectElement).value as FloorDisplay)"
            >
              <option value="current">{{ words.floors.current }}</option>
              <option value="below">{{ words.floors.below }}</option>
              <option value="all">{{ words.floors.all }}</option>
              <option value="exploded">{{ words.floors.exploded }}</option>
            </select>
          </label>
          <label v-if="mode === '3d'" class="shadows"
            ><input
              type="checkbox"
              name="shadows"
              :checked="shadows"
              @change="setShadows(($event.target as HTMLInputElement).checked)"
            />
            {{ words.shadows }}</label
          >
          <label v-if="locations" class="locations"
            ><input
              type="checkbox"
              name="locations"
              :checked="locationsShown"
              @change="showLocations(($event.target as HTMLInputElement).checked)"
            />
            {{ words.locations }}</label
          >
          <span
            v-if="northOnScreen !== null"
            class="modes orientation"
            role="group"
            :aria-label="words.orientation.label"
          >
            <button
              type="button"
              name="orient-drawing"
              :aria-pressed="orientation === 'drawing'"
              @click="orient('drawing')"
            >
              {{ words.orientation.drawing }}
            </button>
            <button
              type="button"
              name="orient-north"
              :aria-pressed="orientation === 'north'"
              @click="orient('north')"
            >
              {{ words.orientation.north }}
            </button>
          </span>
          <span class="modes" role="group" :aria-label="words.mode">
            <button
              v-for="m in ['2d', '3d'] as const"
              :key="m"
              type="button"
              :name="`mode-${m}`"
              :aria-pressed="mode === m"
              @click="switchMode(m)"
            >
              {{ m.toUpperCase() }}
            </button>
          </span>
          <span
            v-if="mode === '3d' && !wallsLocked"
            class="modes walls"
            role="group"
            :aria-label="words.wallsLabel"
          >
            <span class="walls-label">{{ words.wallsLabel }}</span>
            <button
              v-for="w in WALL_MODES"
              :key="w"
              type="button"
              :name="`walls-${w}`"
              :aria-pressed="wallMode === w"
              :title="words.walls[w].title"
              @click="setWalls(w)"
            >
              {{ words.walls[w].name }}
            </button>
          </span>
          <label v-if="replay && !embed && view" class="heatmap">
            {{ words.heatmap }}
            <select
              name="heatmap-metric"
              :value="heatmapMetric ?? ''"
              @change="
                showHeatmap(
                  (($event.target as HTMLSelectElement).value || null) as HeatmapMetric,
                  heatmapRange,
                )
              "
            >
              <option value="">{{ words.heatmapOff }}</option>
              <option v-for="m in words.metrics" :key="m.metric" :value="m.metric">
                {{ m.label }}
              </option>
            </select>
          </label>
          <button
            v-if="canEditLinks"
            type="button"
            name="edit-cables"
            :aria-pressed="editingCables"
            @click="editingCables = !editingCables"
          >
            {{ words.cables }}
          </button>
          <label v-if="addable.length" class="add">
            {{ words.add }}
            <select
              name="add-widget"
              :value="placing ?? ''"
              @change="placing = ($event.target as HTMLSelectElement).value || null"
            >
              <option value="">…</option>
              <option v-for="w in addable" :key="w.id" :value="w.id">{{ w.name }}</option>
            </select>
          </label>
          <button
            v-if="showsAlarms"
            type="button"
            name="alarms"
            :title="words.tools.alarms.about"
            @click="openTool('alarms')"
          >
            {{ words.tools.alarms.name
            }}<span v-if="alarms.length" class="alarm-count">{{ alarms.length }}</span>
          </button>
          <button
            v-if="showsAlarms && (evacuation?.can_call || evacuation?.active)"
            type="button"
            name="rollcall"
            :title="words.tools.rollcall.about"
            @click="openTool('rollcall')"
          >
            {{ words.tools.rollcall.name }}
          </button>
          <button
            v-if="searchable && !embed"
            type="button"
            name="search"
            :title="words.tools.search.about"
            @click="openTool('search')"
          >
            {{ words.tools.search.name }}
          </button>
          <button
            v-if="hasPlaces && !embed"
            type="button"
            name="places"
            :title="words.tools.places.about"
            @click="openTool('places')"
          >
            {{ words.tools.places.name }}
          </button>
          <button
            v-if="hasPlaces && !embed"
            type="button"
            name="energy"
            :title="words.tools.energy.about"
            @click="openTool('energy')"
          >
            {{ words.tools.energy.name }}
          </button>
          <button
            v-if="!embed"
            type="button"
            name="oee"
            :title="words.tools.oee.about"
            @click="openTool('oee')"
          >
            {{ words.tools.oee.name }}
          </button>
          <button
            v-if="canPlan"
            type="button"
            name="assignments"
            :title="words.tools.assignments.about"
            @click="openTool('assignments')"
          >
            {{ words.tools.assignments.name }}
          </button>
          <label v-if="!embed" class="popup-mode">
            {{ words.popups.label }}
            <select
              name="popup-mode"
              :value="popupMode"
              @change="setPopupMode(($event.target as HTMLSelectElement).value as PopupMode)"
            >
              <option value="anchored">{{ words.popups.anchored }}</option>
              <option value="floating">{{ words.popups.floating }}</option>
            </select>
          </label>
          <label v-if="!embed" class="auto-open" :title="words.popups.onEventsAbout"
            ><input
              type="checkbox"
              name="auto-open"
              :checked="autoOpen"
              @change="setAutoOpen(($event.target as HTMLInputElement).checked)"
            />
            {{ words.popups.onEvents }}</label
          >
          <span v-if="placing" class="placing">{{ words.placing }}</span>
          <span v-if="embed && counts" class="people">{{ people }}</span>
        </div>
        <CableEditor
          v-if="engine && editingCables && viewSlug"
          ref="cableEditor"
          :engine="engine"
          :view="viewSlug"
          @notice="notify"
          @close="editingCables = false"
        />
        <template v-if="engine">
          <MapCard
            v-for="id in cardIds"
            :key="`card/${id}`"
            :engine="engine"
            :entity-id="id"
            :version="version"
            :operate-in="canOperate ? viewSlug : null"
            :widgets="widgets"
            @open="openPopup"
            @done="notify"
            @failed="notify"
          />
        </template>
        <EntityTooltip
          v-if="engine && hovered && tooltipHtml"
          :key="`tooltip/${hovered}`"
          :engine="engine"
          :entity-id="hovered"
          :html="tooltipHtml"
        />
        <LocationPanel
          v-if="locationCell"
          :cell="locationCell"
          :state-of="locationState"
          :version="locationsVersion"
          @close="closeLocation"
        />
        <HeatmapLegend
          v-if="heatmapMetric"
          :heatmap="heatmap"
          :loading="heatmapLoading"
          :length="spanLength"
          @length="setSpan"
          @close="showHeatmap(null)"
        >
          <HelpLink v-if="helps" guide="views" section="heatmaps" :topic="words.heatmap" />
        </HeatmapLegend>
        <ReplayBar
          v-if="replay && !embed && view"
          :replaying="replaying"
          :time="replayTime"
          :state="replayState"
          :speed="replaySpeed"
          :span="span"
          :length="spanLength"
          :events="replayEvents"
          @replay="startReplay(Date.now() - 10 * 60_000)"
          @live="goLive"
          @play="source?.play()"
          @pause="source?.pause()"
          @speed="setReplaySpeed"
          @seek="seekTo"
          @length="setSpan"
        >
          <HelpLink
            v-if="helps && !replaying"
            guide="views"
            section="replays"
            :topic="words.timeline"
          />
        </ReplayBar>
        <button
          v-if="showsAlarms && evacuation?.active"
          type="button"
          class="evacuation-banner"
          role="alert"
          @click="openTool('rollcall')"
        >
          {{ evacuationBanner }}
        </button>
        <AlarmBar
          v-if="showsAlarms && !replaying"
          ref="alarmBar"
          :alarms="alarms"
          @open="openTool('alarms')"
          @locate="locateAlarm"
        />
        <div v-if="toast" class="toast" role="status">{{ toast }}</div>
        <div v-if="endedMessage || failure" class="notice" role="alert">
          {{ failure ?? endedMessage }}
        </div>
      </div>
      <div
        v-for="a in layoutNow.areas"
        :key="a.area"
        class="dock-area"
        :data-area="a.area"
        :data-mode="a.mode"
        :style="rectStyle(a.rect)"
      >
        <div class="area-bar">
          <div v-if="a.mode === 'tabs'" class="tabs" role="tablist">
            <button
              v-for="k in a.keys"
              :key="k"
              type="button"
              role="tab"
              class="tab"
              :aria-selected="k === a.active"
              :data-window="k"
              @click="windows.bringUp(k)"
            >
              {{ titleOf(windows.find(k)) }}
            </button>
          </div>
          <span v-else class="area-count">{{ openIn.get(a.area) }}</span>
          <span v-if="!narrow" class="area-modes" role="group" :aria-label="words.areas.modes">
            <button
              type="button"
              name="area-column"
              :aria-pressed="a.mode === 'column'"
              :title="words.areas.columnAbout"
              @click="windows.setMode(a.area, 'column')"
            >
              {{ words.areas.column }}
            </button>
            <button
              type="button"
              name="area-tabs"
              :aria-pressed="a.mode === 'tabs'"
              :title="words.areas.tabsAbout"
              @click="windows.setMode(a.area, 'tabs')"
            >
              {{ words.areas.tabs }}
            </button>
          </span>
        </div>
        <div
          class="splitter"
          :title="words.areas.resize"
          @pointerdown="resizeArea(a.area, $event)"
        />
      </div>
      <div v-if="dropping" class="drop-preview" :style="rectStyle(dropping.preview)" />
      <div v-if="dropping?.marker" class="drop-marker" :style="rectStyle(dropping.marker)" />
      <template v-if="engine && widgets">
        <EntityWindow
          v-for="w in windows.all"
          :key="w.key"
          :engine="engine"
          :window="w"
          :place="placeOf(w)"
          :offset="layoutNow.viewport"
          :bounds="mapSize"
          :clear="layoutNow.viewport.y + toolbarBottom"
          :bottom="anchorBottom"
          :avoid="keptRects"
          :current="w === windows.current"
          :gone="goneOf(w)"
          :can-detach="!windows.full"
          :collapsible="collapsibleOf(w)"
          :title="titleOf(w)"
          :z-index="zIndexOf(w)"
          @close="closeWindow(w)"
          @detach="detach"
          @grab="(grab) => onGrab(w.key, grab)"
          @drag="(pointer) => onDrag(w.key, pointer)"
          @drop="onDrop(w.key)"
          @resize="(rect) => windows.place(w.key, rect, bounds())"
          @raise="windows.raise(w.key)"
          :following="w.kind === 'entity' && following === w.id"
          :riding="ridingOf(w)"
          @locate="w.kind === 'link' ? locateLink(w.id) : locate(w.id)"
          @follow="toggleFollow(w.id)"
          @open="focus"
          @collapse="windows.toggleCollapsed(w.key)"
          @hover="(on) => engine?.highlight(on && w.kind === 'entity' ? w.id : null)"
        >
          <template v-if="helps && w.kind !== 'entity'" #help>
            <HelpLink
              v-if="w.kind === 'link'"
              guide="links"
              section="a-links-window"
              :topic="words.linkWindow"
            />
            <HelpLink
              v-else-if="w.id === 'alarms'"
              guide="alarms"
              section="in-the-web-client"
              :topic="words.tools.alarms.name"
            />
            <HelpLink
              v-else-if="w.id === 'rollcall'"
              guide="alarms"
              section="evacuation-and-roll-call"
              :topic="words.tools.rollcall.name"
            />
            <HelpLink
              v-else-if="w.id === 'search'"
              guide="views"
              section="search"
              :topic="words.tools.search.name"
            />
            <HelpLink
              v-else-if="w.id === 'places'"
              guide="views"
              section="places"
              :topic="words.tools.places.name"
            />
            <HelpLink
              v-else-if="w.id === 'energy'"
              guide="energy"
              section="the-energy-panel"
              :topic="words.tools.energy.name"
            />
            <HelpLink
              v-else-if="w.id === 'oee'"
              guide="oee"
              section="the-oee-panel"
              :topic="words.tools.oee.name"
            />
            <HelpLink
              v-else-if="w.id === 'assignments'"
              guide="people"
              section="the-assignments-panel"
              :topic="words.tools.assignments.name"
            />
          </template>
          <template v-if="w.kind === 'entity'">
            <AlarmsPanel
              v-if="showsAlarms && entityAlarms(w.id).length"
              class="entity-alarms"
              compact
              :alarms="entityAlarms(w.id)"
              :view="viewSlug"
              :can-acknowledge="!replaying && !!view?.can_acknowledge_alarms"
              :can-shelve="!replaying && !!view?.can_shelve_alarms"
              @changed="alarmChanged"
              @failed="notify"
            />
            <EntityPanel
              :engine="engine"
              :entity-id="w.id"
              :template="w.template"
              :widgets="widgets"
              :version="version"
              :actions-in="canMove ? viewSlug : null"
              :operate-in="canOperate ? viewSlug : null"
              :journal-in="viewSlug"
              :brief="w === windows.current"
              :journal-until="replaying ? replayTime : null"
              :asset-in="viewSlug"
              :writes-in="canWriteCards ? viewSlug : null"
              @done="notify"
              @failed="notify"
              @deleted="entityDeleted"
              @show-location="(code) => showLocation(code, w.id)"
            />
          </template>
          <LinkPanel
            v-else-if="w.kind === 'link' && engine"
            :engine="engine"
            :link-id="w.id"
            :widgets="widgets"
            :version="version"
            :can-edit="canEditLinks"
            @open-entity="focus"
            @edit="editRoute"
          />
          <PlacesPanel v-else-if="w.id === 'places'" :target="target" @locate="locatePlace" />
          <EnergyPanel v-else-if="w.id === 'energy'" :target="target" @locate="locatePlaceHere" />
          <OeePanel
            v-else-if="w.id === 'oee'"
            :target="target"
            @locate="locatePlaceHere"
            @open="focus"
          />
          <AssignmentsPanel
            v-else-if="w.id === 'assignments' && viewSlug && canPlan"
            :view="viewSlug"
            :can-edit="canAssign"
            :version="assignmentsVersion"
            @done="notify"
            @failed="notify"
            @locate="(t) => t.kind === 'entity' && focus(t.id)"
          />
          <SearchPanel
            v-else-if="w.id === 'search' && search"
            :target="target"
            :search="search"
            @show="showHits"
          />
          <RollCallPanel
            v-else-if="w.id === 'rollcall' && viewSlug"
            :evacuation="evacuation"
            :view="viewSlug"
            @changed="(e) => (evacuation = e)"
            @failed="notify"
          />
          <AlarmsPanel
            v-else-if="w.id === 'alarms'"
            :alarms="shownAlarms"
            :view="viewSlug"
            :can-acknowledge="!replaying && !!view?.can_acknowledge_alarms"
            :can-shelve="!replaying && !!view?.can_shelve_alarms"
            @locate="locateAlarm"
            @changed="alarmChanged"
            @failed="notify"
          />
          <slot v-else name="tool" :tool="w.id" />
        </EntityWindow>
      </template>
    </div>
    <SidePanel
      v-if="!embed"
      ref="sidePanel"
      :entities="entities"
      :selected="selected"
      :counts="counts"
      :events="events"
      :connectors="showConnectors ? connectors : null"
      :cables-of="hasCables ? viewSlug : null"
      :history="replay ? target : null"
      @select="focus"
      @heatmap="(metric, since, until) => showHeatmap(metric, { since, until })"
    >
      <template v-if="agentOn && agent && viewSlug" #agent>
        <AgentPanel
          ref="agentPanel"
          on="view"
          :slug="viewSlug"
          :status="agent"
          :context="agentContext"
          :replay-at="replaying && replayTime ? new Date(replayTime).toISOString() : null"
          :closable="false"
          @show="showFromAgent"
          @clear="clearShown"
          @proposed="sidePanel?.open('agent')"
        />
      </template>
    </SidePanel>
  </div>
</template>

<style scoped>
.live-map {
  display: flex;
  height: 100%;
  min-height: 0;
}

.map {
  position: relative;
  flex: 1;
  min-width: 0;
  overflow: hidden;
}

.viewport {
  position: absolute;
}

.stage {
  position: absolute;
  inset: 0;
  /* Labels get z-indexes from CSS2DRenderer: keep them below popups and the toolbar. */
  z-index: 0;
  isolation: isolate;
}

.modes {
  display: inline-flex;
}

/* Targets of 24 × 24 px at least (WCAG 2.5.8): as tall as that, no wider than their words
   already make them, so the toolbar wraps as before. */
.modes button {
  box-sizing: border-box;
  min-width: 24px;
  min-height: 24px;
  padding: 1px 6px;
  font-size: 12px;
}

.modes button + button {
  margin-left: -1px;
}

.modes button[aria-pressed='true'] {
  border-color: var(--fm-accent);
  color: var(--fm-accent);
}

.walls {
  align-items: center;
}

.walls-label {
  margin-right: 4px;
}

.agent-note {
  position: absolute;
  top: 10px;
  left: 50%;
  z-index: 13;
  display: flex;
  gap: 8px;
  align-items: center;
  max-width: min(520px, calc(100% - 40px));
  margin: 0;
  padding: 4px 6px 4px 10px;
  transform: translateX(-50%);
  border: 1px solid #8250df;
  border-radius: 6px;
  background: var(--fm-surface);
  box-shadow: 0 1px 4px rgb(0 0 0 / 15%);
  font-size: 13px;
}

.agent-note strong {
  color: #8250df;
}

.agent-note button {
  padding: 0 6px;
}

/* The link to the alarms: out of sight until the keyboard reaches it, then over the
   toolbar's corner. */
.to-alarms {
  position: absolute;
  top: 10px;
  left: 10px;
  z-index: 14; /* over the toolbar (12) and the agent's note (13) */
  padding: 0.35rem 0.8rem;
  border: 2px solid var(--fm-error);
  border-radius: 5px;
  background: var(--fm-surface);
  color: var(--fm-fg);
  font-size: 13px;
  font-weight: 600;
  text-decoration: none;
}

.to-alarms:not(:focus) {
  width: 1px;
  height: 1px;
  padding: 0;
  overflow: hidden;
  border: 0;
  clip-path: inset(50%);
  white-space: nowrap;
}

.toolbar {
  position: absolute;
  top: 10px;
  left: 10px;
  z-index: 12; /* above the map's cards (10): a card never hides the tools */
  display: flex;
  flex-wrap: wrap; /* within the map: never under the windows docked beside it */
  max-width: calc(100% - 20px);
  gap: 8px;
  align-items: center;
  padding: 4px 8px;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  font-size: 13px;
}

.status {
  color: var(--fm-muted);
}

.status[data-status='live'] {
  color: var(--fm-ok);
}

.status[data-status='ended'],
.status[data-status='busy'],
.status[data-status='reconnecting'] {
  color: var(--fm-error);
}

.placing {
  color: var(--fm-accent);
}

.dock-area {
  position: absolute;
  z-index: 15;
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  background: var(--fm-surface);
  border: 0 solid var(--fm-border);
}

.dock-area[data-area='left'] {
  border-right-width: 1px;
}

.dock-area[data-area='right'] {
  border-left-width: 1px;
}

.dock-area[data-area='bottom'] {
  border-top-width: 1px;
}

.area-bar {
  display: flex;
  flex: none;
  gap: 4px;
  align-items: center;
  box-sizing: border-box;
  height: 28px;
  padding: 0 4px 0 8px;
  border-bottom: 1px solid var(--fm-border);
  font-size: 12px;
}

.area-count {
  flex: 1;
  color: var(--fm-muted);
}

.tabs {
  display: flex;
  flex: 1;
  gap: 2px;
  min-width: 0;
  overflow-x: auto;
}

.tab {
  /* Targets of 24 × 24 px at least (WCAG 2.5.8), in a bar 28 px tall. */
  box-sizing: border-box;
  min-width: 24px;
  min-height: 24px;
  max-width: 140px;
  overflow: hidden;
  padding: 2px 8px;
  border: 1px solid transparent;
  border-radius: 4px 4px 0 0;
  background: none;
  color: var(--fm-muted);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: pointer;
}

.tab[aria-selected='true'] {
  border-color: var(--fm-border);
  color: var(--fm-fg);
  background: var(--fm-bg);
}

.area-modes {
  display: inline-flex;
}

.area-modes button {
  box-sizing: border-box;
  min-width: 24px;
  min-height: 24px;
  padding: 0 6px;
  border: 1px solid var(--fm-border);
  background: none;
  color: var(--fm-muted);
  font-size: 11px;
  line-height: 18px;
  cursor: pointer;
}

.area-modes button + button {
  margin-left: -1px;
}

.area-modes button[aria-pressed='true'] {
  border-color: var(--fm-accent);
  color: var(--fm-accent);
}

.splitter {
  position: absolute;
  z-index: 1;
  touch-action: none;
}

.dock-area[data-area='left'] .splitter {
  top: 0;
  right: -4px;
  bottom: 0;
  width: 8px;
  cursor: ew-resize;
}

.dock-area[data-area='right'] .splitter {
  top: 0;
  bottom: 0;
  left: -4px;
  width: 8px;
  cursor: ew-resize;
}

.dock-area[data-area='bottom'] .splitter {
  top: -4px;
  right: 0;
  left: 0;
  height: 8px;
  cursor: ns-resize;
}

.drop-preview {
  position: absolute;
  z-index: 45;
  box-sizing: border-box;
  border: 2px dashed var(--fm-accent);
  background: color-mix(in srgb, var(--fm-accent) 12%, transparent);
  pointer-events: none;
}

.drop-marker {
  position: absolute;
  z-index: 46;
  background: var(--fm-accent);
  pointer-events: none;
}

.evacuation-banner {
  position: absolute;
  top: 52px;
  left: 50%;
  z-index: 7;
  padding: 6px 14px;
  border: 0;
  border-radius: 6px;
  background: var(--fm-error);
  color: var(--fm-on-error);
  font-weight: 700;
  transform: translateX(-50%);
  cursor: pointer;
  animation: evacuation 1s steps(2) infinite;
}

@keyframes evacuation {
  50% {
    opacity: 0.75;
  }
}

.alarm-count {
  margin-left: 4px;
  padding: 0 5px;
  border-radius: 8px;
  background: var(--fm-error);
  color: var(--fm-on-error);
  font-size: 10px;
}

.entity-alarms {
  margin-bottom: 6px;
  padding-bottom: 4px;
  border-bottom: 2px solid var(--fm-error);
}

.toast {
  position: absolute;
  bottom: 16px;
  left: 50%;
  z-index: 40;
  transform: translateX(-50%);
  padding: 6px 12px;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.15);
  font-size: 13px;
}

.notice {
  position: absolute;
  top: 50%;
  left: 50%;
  z-index: 40;
  transform: translate(-50%, -50%);
  max-width: 420px;
  padding: 16px 20px;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 8px;
  box-shadow: 0 4px 24px rgba(0, 0, 0, 0.2);
  text-align: center;
}
</style>
