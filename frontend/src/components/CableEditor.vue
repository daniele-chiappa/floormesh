<script setup lang="ts">
/**
 * Cables of a view, for people with `links:edit` (ADR-0021): a new cable from
 * one entity to another, and a cable's properties and route. Its waypoints are
 * handles on the map: click the cable to add one, drag them, Alt-click one to
 * remove it; undo and redo go through the editor core's history. "Follow
 * walls" collects walls clicked on the map, "Freeze" keeps the route as it
 * runs. Saves carry the cable's revision (`If-Match`).
 */
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { ApiError } from '@/api/http'
import {
  changeCable,
  createCable,
  deleteCable,
  followWalls,
  getCable,
  pinCable,
  previewRoute,
} from '@/api/links'
import type { Engine } from '@floormesh/engine'
import { commands, History, type EditorItem, type SketchModel } from '@floormesh/engine/editor'
import type { CableInfo, LinkEndpoint, LinkSpec, LiveLink } from '@floormesh/contracts'
import {
  addWaypoint,
  heightAt,
  portsOf,
  ReplaceAll,
  suggestId,
  volumeAt,
  waypointFloors,
  waypointModel,
  waypointsOf,
} from '@/lib/cable-edit'
import { formatNumber } from '@/lib/format'

const props = defineProps<{ engine: Engine; view: string }>()
const emit = defineEmits<{ notice: [message: string]; close: [] }>()
const { t, te } = useI18n()

/** A cable's states, as its spec says them (`LinkStatus`). */
const STATUSES = ['planned', 'installed', 'faulty', 'retired'] as const

type Mode = 'select' | 'connect' | 'walls'
const mode = ref<Mode>('select')
/** The cable being edited, as saved, and its waypoints as edited. */
const cable = ref<CableInfo | null>(null)
const spec = ref<LinkSpec | null>(null)
const model = shallowRef<SketchModel | null>(null)
const history = shallowRef<History | null>(null)
const version = ref(0)
const busy = ref(false)
const error = ref<string | null>(null)
const conflict = ref(false)
/** A new cable: its ends as clicked, then its form. */
const ends = ref<string[]>([])
const draft = ref({
  id: '',
  kind: 'ethernet',
  /** The entity at each end: the one clicked, or one inside it (a switch in its cabinet). */
  aEntity: '',
  bEntity: '',
  aPort: '',
  bPort: '',
  mode: 'auto' as 'auto' | 'straight',
})
const walls = ref<string[]>([])
const handles = ref<{ id: string; x: number; y: number }[]>([])

const dirty = computed(() => {
  void version.value
  if (!cable.value || !spec.value) return false
  return (
    JSON.stringify(current()) !==
    JSON.stringify({ ...cable.value.spec, route: cable.value.spec.route })
  )
})
const canUndo = computed(() => (void version.value, history.value?.canUndo ?? false))
const canRedo = computed(() => (void version.value, history.value?.canRedo ?? false))
const portsA = computed(() => portsOf(props.engine.entity(draft.value.aEntity)))
const portsB = computed(() => portsOf(props.engine.entity(draft.value.bEntity)))
/** What an end clicked can be: itself, or an entity inside it. */
const devicesA = computed(() => devicesOf(ends.value[0]))
const devicesB = computed(() => devicesOf(ends.value[1]))

/** The cable's ends, its revision and its length, in a line. */
const summary = computed(() => {
  if (!cable.value || !spec.value) return ''
  const end = (e: LinkEndpoint) => (e.entity ?? '') + (e.port ? ':' + e.port : '')
  return t('cableEditor.summary', {
    a: end(spec.value.a),
    b: end(spec.value.b),
    revision: cable.value.revision,
    length: formatNumber(cable.value.route.length, {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
      useGrouping: false,
    }),
  })
})
/** What is wrong with the route (`dangling`), in the interface's language. */
const problem = computed(() => {
  const code = cable.value?.route.problem
  if (!code) return null
  const key = `cableEditor.problems.${code}`
  return te(key) ? t(key) : code
})

function devicesOf(id: string | undefined): string[] {
  return id ? [id, ...props.engine.children(id).map((e) => e.id)] : []
}

function message(failure: unknown): string {
  return failure instanceof Error ? failure.message : String(failure)
}

/** The cable as edited: its fields, and its waypoints from the history's document. */
function current(): LinkSpec | null {
  if (!spec.value || !model.value) return null
  return { ...spec.value, route: { ...spec.value.route, waypoints: waypointsOf(model.value) } }
}

function load(info: CableInfo): void {
  cable.value = info
  spec.value = structuredClone(info.spec)
  const document = waypointModel(info.spec.route.waypoints)
  model.value = document
  const next = new History(document)
  next.on('change', () => {
    version.value++
    schedulePreview()
  })
  history.value = next
  conflict.value = false
  error.value = null
  version.value++
  props.engine.selectLink(info.spec.id)
}

async function open(id: string): Promise<void> {
  try {
    load(await getCable(props.view, id))
  } catch (failure) {
    error.value = message(failure)
  }
}

function close(): void {
  cable.value = null
  spec.value = null
  model.value = null
  history.value = null
  handles.value = []
  props.engine.selectLink(null)
}

// --- the route while editing -----------------------------------------------------------

let previewTimer: ReturnType<typeof setTimeout> | undefined

function schedulePreview(): void {
  clearTimeout(previewTimer)
  previewTimer = setTimeout(() => void preview(), 250)
}

/** Draw the route the server would give, before saving (the cable's own line moves). */
async function preview(): Promise<void> {
  const edited = current()
  const link = edited ? props.engine.link(edited.id) : undefined
  if (!edited || !link) return
  try {
    const route = await previewRoute(props.view, { a: edited.a, b: edited.b, route: edited.route })
    const moved: LiveLink = { ...link, segments: route.segments, length: route.length }
    props.engine.links.applyDelta({ links: [moved] })
  } catch (failure) {
    error.value = message(failure)
  }
}

function placeHandles(): void {
  const document = model.value
  if (!document) return
  // Only the points on the floor shown (a cable between floors has some on each).
  const start = cable.value ? props.engine.link(cable.value.spec.id)?.a.floor : undefined
  const floors = waypointFloors(start ?? '', waypointsOf(document))
  const floor = props.engine.floorId
  handles.value = document
    .ids()
    .filter((_, i) => !start || floors[i] === floor)
    .map((id) => {
      const [x, y] = document.get(id)!.geometry.coordinates as [number, number]
      const at = props.engine.screenOf(x, y, 0)
      return { id, x: at.x, y: at.y }
    })
}

let dragging: { id: string; merge: string } | null = null
let drags = 0

function grab(event: PointerEvent, id: string): void {
  event.stopPropagation()
  const document = model.value
  if (!document || !history.value) return
  if (event.altKey) {
    history.value.execute(new commands.Remove([id]))
    return
  }
  dragging = { id, merge: `waypoint-${++drags}` }
  ;(event.target as HTMLElement).setPointerCapture(event.pointerId)
}

function drag(event: PointerEvent): void {
  if (!dragging || !model.value || !history.value) return
  const stage = (event.target as HTMLElement).closest('.live-map')?.querySelector('.stage')
  const rect = stage?.getBoundingClientRect()
  if (!rect) return
  const site = props.engine.siteAt(event.clientX - rect.left, event.clientY - rect.top)
  const item = model.value.get(dragging.id)
  if (!item) return
  const moved: EditorItem = {
    ...item,
    geometry: { type: 'Point', coordinates: [site.x, site.y] as [number, number] },
  }
  history.value.execute(new commands.Replace('Move a point', [item], [moved], dragging.merge))
}

function drop(): void {
  dragging = null
  history.value?.seal()
}

// --- clicks on the map (LiveMap hands them over while cables are edited) ---------------

/** A click on the map: `true` when this editor used it. */
function pick(picked: {
  entityId: string | null
  linkId?: string | null
  site: { x: number; y: number }
}): boolean {
  if (mode.value === 'connect') {
    if (picked.entityId && !ends.value.includes(picked.entityId)) {
      ends.value = [...ends.value, picked.entityId].slice(0, 2)
      if (ends.value.length === 2) {
        draft.value = {
          ...draft.value,
          aEntity: ends.value[0]!,
          bEntity: ends.value[1]!,
          aPort: '',
          bPort: '',
        }
        const taken = new Set(props.engine.links.links.keys())
        draft.value.id = suggestId(ends.value[0]!, ends.value[1]!, taken)
      }
    }
    return true
  }
  if (mode.value === 'walls') {
    const id = volumeAt(props.engine.floorScene, picked.site.x, picked.site.y)
    if (id && !walls.value.includes(id)) walls.value = [...walls.value, id]
    return true
  }
  if (picked.linkId && picked.linkId === cable.value?.spec.id && history.value && current()) {
    // On the cable being edited: a new point there.
    const link = props.engine.link(picked.linkId)!
    const floor = props.engine.floorId
    const at: [number, number] = [picked.site.x, picked.site.y]
    addWaypoint(
      history.value,
      [link.a.anchor[0], link.a.anchor[1]],
      [link.b.anchor[0], link.b.anchor[1]],
      at,
      heightAt(link.segments, floor, at), // at the cable's height there (in a tray, the tray's)
      link.a.floor === link.b.floor ? null : floor, // between floors: on the one shown
    )
    return true
  }
  if (picked.linkId) {
    const link = props.engine.link(picked.linkId)
    if (link?.origin === 'link') void open(picked.linkId)
    return true
  }
  close()
  return false
}

// --- saving --------------------------------------------------------------------------------

async function save(): Promise<void> {
  const edited = current()
  if (!edited || !cable.value) return
  busy.value = true
  try {
    const fields: Partial<LinkSpec> = { ...edited }
    delete fields.id // the path names the cable
    const state = history.value?.state
    const saved = await changeCable(props.view, edited.id, fields, cable.value.revision)
    // Keep the history: undo goes on across saves.
    cable.value = saved
    spec.value = structuredClone(saved.spec)
    history.value?.markSaved(state)
    version.value++
    emit('notice', t('cableEditor.saved', { id: edited.id }))
  } catch (failure) {
    if (failure instanceof ApiError && failure.status === 412) conflict.value = true
    error.value = message(failure)
  } finally {
    busy.value = false
  }
}

async function create(): Promise<void> {
  const [a, b] = ends.value
  if (!a || !b) return
  busy.value = true
  try {
    const info = await createCable(props.view, {
      id: draft.value.id,
      kind: draft.value.kind,
      a: { entity: draft.value.aEntity || a, port: draft.value.aPort || null, fixture: null },
      b: { entity: draft.value.bEntity || b, port: draft.value.bPort || null, fixture: null },
      route: {
        mode: draft.value.mode,
        prefer: 'trays',
        orthogonal: false,
        clearance: 0.1,
        waypoints: [],
        pinned: false,
      },
    })
    ends.value = []
    mode.value = 'select'
    load(info)
    emit('notice', t('cableEditor.created', { id: info.spec.id }))
  } catch (failure) {
    error.value = message(failure)
  } finally {
    busy.value = false
  }
}

async function applyWalls(): Promise<void> {
  const edited = current()
  if (!edited || !history.value || !model.value || !walls.value.length) return
  try {
    const { waypoints } = await followWalls(props.view, {
      a: edited.a,
      b: edited.b,
      walls: walls.value as [string, ...string[]],
    })
    // One entry in the history: the old points out, the new ones in.
    const fresh = waypointModel(waypoints)
    history.value.execute(
      new ReplaceAll(
        fresh.ids().map((id) => fresh.get(id)!),
        'Follow walls',
      ),
    )
    spec.value = { ...spec.value!, route: { ...spec.value!.route, mode: 'straight' } }
    walls.value = []
    mode.value = 'select'
  } catch (failure) {
    error.value = message(failure)
  }
}

async function freeze(): Promise<void> {
  if (!cable.value) return
  try {
    load(await pinCable(props.view, cable.value.spec.id, cable.value.revision))
    emit('notice', t('cableEditor.frozen', { id: cable.value.spec.id }))
  } catch (failure) {
    error.value = message(failure)
  }
}

async function remove(): Promise<void> {
  if (!cable.value || !confirm(t('cableEditor.removeAsk', { id: cable.value.spec.id }))) return
  try {
    await deleteCable(props.view, cable.value.spec.id, cable.value.revision)
    emit('notice', t('cableEditor.removed', { id: cable.value.spec.id }))
    close()
  } catch (failure) {
    error.value = message(failure)
  }
}

function onKey(event: KeyboardEvent): void {
  const target = event.target as HTMLElement | null
  if (target?.closest('input, textarea, select')) return
  const mod = event.ctrlKey || event.metaKey
  if (mod && event.key.toLowerCase() === 'z' && !event.shiftKey) {
    event.preventDefault()
    history.value?.undo()
  } else if (
    mod &&
    (event.key.toLowerCase() === 'y' || (event.shiftKey && event.key.toLowerCase() === 'z'))
  ) {
    event.preventDefault()
    history.value?.redo()
  } else if (event.key === 'Escape') {
    if (mode.value !== 'select') {
      mode.value = 'select'
      ends.value = []
      walls.value = []
    } else close()
  }
}

let stopFrame: (() => void) | undefined
onMounted(() => {
  stopFrame = props.engine.on('frame', placeHandles)
  window.addEventListener('keydown', onKey)
})
onBeforeUnmount(() => {
  stopFrame?.()
  window.removeEventListener('keydown', onKey)
  clearTimeout(previewTimer)
  props.engine.selectLink(null)
})
watch(mode, () => (error.value = null))

defineExpose({ pick, open })
</script>

<template>
  <div class="cable-editor">
    <button
      v-for="handle in handles"
      :key="handle.id"
      type="button"
      class="waypoint"
      :data-waypoint="handle.id"
      :style="{ transform: `translate(${handle.x}px, ${handle.y}px)` }"
      :aria-label="t('cableEditor.point', { id: handle.id })"
      :title="t('cableEditor.pointHint')"
      @pointerdown="grab($event, handle.id)"
      @pointermove="drag"
      @pointerup="drop"
    />
    <section class="panel" :aria-label="t('cableEditor.title')">
      <header>
        <strong>{{ t('cableEditor.title') }}</strong>
        <button
          type="button"
          class="link"
          :aria-label="t('cableEditor.close')"
          @click="emit('close')"
        >
          ×
        </button>
      </header>
      <div class="tools">
        <button
          type="button"
          name="new-cable"
          :aria-pressed="mode === 'connect'"
          @click="((mode = mode === 'connect' ? 'select' : 'connect'), (ends = []))"
        >
          {{ t('cableEditor.newCable') }}
        </button>
      </div>
      <p v-if="error" class="error" role="alert">
        {{ error }}
        <button v-if="conflict && cable" type="button" class="link" @click="open(cable.spec.id)">
          {{ t('cableEditor.reload') }}
        </button>
      </p>

      <template v-if="mode === 'connect'">
        <p class="muted">
          {{
            ends.length === 0
              ? t('cableEditor.clickFirst')
              : ends.length === 1
                ? t('cableEditor.clickOther', { a: ends[0] })
                : t('cableEditor.fromTo', { a: ends[0], b: ends[1] })
          }}
        </p>
        <form v-if="ends.length === 2" class="form" @submit.prevent="create">
          <label
            >{{ t('cableEditor.id') }} <input v-model="draft.id" name="cable-id" required
          /></label>
          <label
            >{{ t('cableEditor.kind') }}
            <input v-model="draft.kind" name="cable-kind" list="cable-kinds" required
          /></label>
          <datalist id="cable-kinds">
            <option value="ethernet" />
            <option value="fiber" />
            <option value="power" />
          </datalist>
          <label v-if="devicesA.length > 1"
            >{{ t('cableEditor.at', { end: ends[0] }) }}
            <select v-model="draft.aEntity" name="cable-end-a" @change="draft.aPort = ''">
              <option v-for="d in devicesA" :key="d" :value="d">{{ d }}</option>
            </select>
          </label>
          <label v-if="devicesB.length > 1"
            >{{ t('cableEditor.at', { end: ends[1] }) }}
            <select v-model="draft.bEntity" name="cable-end-b" @change="draft.bPort = ''">
              <option v-for="d in devicesB" :key="d" :value="d">{{ d }}</option>
            </select>
          </label>
          <label
            >{{ t('cableEditor.portAt', { entity: draft.aEntity }) }}
            <select v-if="portsA.length" v-model="draft.aPort" name="cable-port-a">
              <option value="">—</option>
              <option v-for="p in portsA" :key="p" :value="p">{{ p }}</option>
            </select>
            <input
              v-else
              v-model="draft.aPort"
              name="cable-port-a"
              :placeholder="t('cableEditor.noPort')"
            />
          </label>
          <label
            >{{ t('cableEditor.portAt', { entity: draft.bEntity }) }}
            <select v-if="portsB.length" v-model="draft.bPort" name="cable-port-b">
              <option value="">—</option>
              <option v-for="p in portsB" :key="p" :value="p">{{ p }}</option>
            </select>
            <input
              v-else
              v-model="draft.bPort"
              name="cable-port-b"
              :placeholder="t('cableEditor.noPort')"
            />
          </label>
          <label
            >{{ t('cableEditor.route') }}
            <select v-model="draft.mode" name="cable-mode">
              <option value="auto">{{ t('cableEditor.modes.auto') }}</option>
              <option value="straight">{{ t('cableEditor.modes.straight') }}</option>
            </select>
          </label>
          <button type="submit" :disabled="busy">{{ t('cableEditor.create') }}</button>
        </form>
      </template>

      <template v-else-if="cable && spec">
        <p class="muted">
          <code>{{ spec.id }}</code> · {{ summary }}
          <template v-if="problem"> · {{ problem }}</template>
        </p>
        <form class="form" @submit.prevent="save">
          <label
            >{{ t('cableEditor.kind') }} <input v-model="spec.kind" name="cable-kind" required
          /></label>
          <label
            >{{ t('cableEditor.status') }}
            <select v-model="spec.status" name="cable-status">
              <option v-for="s in STATUSES" :key="s" :value="s">
                {{ t(`cableEditor.statuses.${s}`) }}
              </option>
            </select>
          </label>
          <label>{{ t('cableEditor.name') }} <input v-model="spec.name" name="cable-name" /></label>
          <label
            >{{ t('cableEditor.route') }}
            <select v-model="spec.route.mode" name="cable-mode" @change="schedulePreview">
              <option value="auto">{{ t('cableEditor.modes.auto') }}</option>
              <option value="straight">{{ t('cableEditor.modes.throughPoints') }}</option>
            </select>
          </label>
          <template v-if="spec.route.mode === 'auto'">
            <label
              >{{ t('cableEditor.prefer') }}
              <select v-model="spec.route.prefer" name="cable-prefer" @change="schedulePreview">
                <option value="trays">{{ t('cableEditor.prefers.trays') }}</option>
                <option value="walls">{{ t('cableEditor.prefers.walls') }}</option>
                <option value="any">{{ t('cableEditor.prefers.any') }}</option>
              </select>
            </label>
            <label class="check"
              ><input
                v-model="spec.route.orthogonal"
                type="checkbox"
                name="cable-orthogonal"
                @change="schedulePreview"
              />
              {{ t('cableEditor.rightAngles') }}</label
            >
          </template>
          <p class="muted">
            {{ t('cableEditor.points', { n: formatNumber(handles.length) }) }}
          </p>
          <div class="actions">
            <button type="button" :disabled="!canUndo" @click="history?.undo()">
              {{ t('cableEditor.undo') }}
            </button>
            <button type="button" :disabled="!canRedo" @click="history?.redo()">
              {{ t('cableEditor.redo') }}
            </button>
            <button type="submit" name="save-cable" :disabled="busy || !dirty">
              {{ t('cableEditor.save') }}
            </button>
          </div>
        </form>
        <div class="actions">
          <button
            type="button"
            name="follow-walls"
            :aria-pressed="mode === 'walls'"
            @click="((mode = mode === 'walls' ? 'select' : 'walls'), (walls = []))"
          >
            {{ t('cableEditor.followWalls') }}
          </button>
          <button type="button" name="freeze-route" :disabled="dirty" @click="freeze">
            {{ t('cableEditor.freeze') }}
          </button>
          <button type="button" name="delete-cable" class="danger" @click="remove">
            {{ t('cableEditor.remove') }}
          </button>
        </div>
        <p v-if="mode === 'walls'" class="muted">
          {{
            t('cableEditor.wallsToFollow', {
              walls: walls.join(', ') || t('cableEditor.noneYet'),
            })
          }}
          <button type="button" :disabled="!walls.length" @click="applyWalls">
            {{ t('cableEditor.followThem') }}
          </button>
        </p>
      </template>
      <p v-else class="muted">{{ t('cableEditor.empty') }}</p>
    </section>
  </div>
</template>

<style scoped>
.cable-editor {
  position: absolute;
  inset: 0;
  pointer-events: none;
}

/* A target of 24 px (WCAG 2.5.8) round a dot of 14 px. */
.waypoint {
  position: absolute;
  left: -12px;
  top: -12px;
  width: 24px;
  height: 24px;
  padding: 0;
  border: none;
  border-radius: 50%;
  background: transparent;
  cursor: grab;
  pointer-events: auto;
}

.waypoint::before {
  content: '';
  position: absolute;
  inset: 5px;
  border: 2px solid #fff;
  border-radius: 50%;
  background: #1f6feb;
  box-shadow: 0 0 0 1px rgb(0 0 0 / 30%);
}

.panel {
  position: absolute;
  /* Over the alarm bar (6), which may run under it: the tool at work comes first. */
  z-index: 7;
  right: 10px;
  top: 52px;
  width: 280px;
  max-height: calc(100% - 64px);
  overflow: auto;
  padding: 8px 10px;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  background: var(--fm-surface, #fff);
  font-size: 12px;
  pointer-events: auto;
  box-shadow: 0 2px 8px rgb(0 0 0 / 12%);
}

.panel header {
  display: flex;
  justify-content: space-between;
  margin-bottom: 6px;
}

.form {
  display: grid;
  gap: 6px;
}

.form label {
  display: grid;
  gap: 2px;
}

/* The box beside its words, a target of 24 px at least (WCAG 2.5.8). */
.form label.check {
  display: flex;
  gap: 6px;
  align-items: center;
  min-height: 24px;
}

/* Every button a target of 24 px at least (WCAG 2.5.8), the × too. */
.panel button {
  min-width: 24px;
  min-height: 24px;
}

.actions,
.tools {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 6px 0;
}

button[aria-pressed='true'] {
  border-color: var(--fm-accent);
  background: var(--fm-accent);
  color: var(--fm-on-accent);
}

.error {
  color: #c62828;
}

.danger {
  color: #c62828;
}
</style>
