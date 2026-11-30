<script setup lang="ts">
/**
 * A map. First where it stands, in words (published, a draft in progress, the views that
 * show it) and what to do now (publish, preview the draft); then its floors, each opened
 * in the editor or given a drawing, added and taken away; its drawings; a preview; its
 * settings; its versions. The site manifest's YAML, the layer rules and the build report
 * are under «Advanced».
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { phrasesText, phraseText } from '@/lib/phrases'
import { useRoute, useRouter } from 'vue-router'

import { ApiError } from '@/api/http'
import { listGenerators, type RuleDraft } from '@/api/mapping'
import {
  buildDraft,
  checkDraft,
  deleteFile,
  deleteMap,
  discardDraft,
  editFloors,
  fetchMap,
  fetchMapScene,
  fetchSketch,
  listMapViews,
  listVersions,
  openDraft,
  previewFloor as buildFloorPreview,
  publishMap,
  rollbackMap,
  saveManifest,
  updateMap,
  uploadFile,
} from '@/api/maps'
import { fetchAgentStatus } from '@/api/agent'
import { LiveClient } from '@/api/live'
import AddFloorDialog from '@/components/AddFloorDialog.vue'
import AgentPanel from '@/components/editor/AgentPanel.vue'
import LayerRulesEditor from '@/components/LayerRulesEditor.vue'
import FloorsEditor from '@/components/FloorsEditor.vue'
import HelpLink from '@/components/HelpLink.vue'
import { takeNotice } from '@/lib/notices'
import ScenePreview from '@/components/ScenePreview.vue'
import type {
  BuildReport,
  DraftInfo,
  WsDraft,
  WsDraftAgent,
  FloorScene,
  GeneratorInfo,
  Issue,
  MapInfo,
  MapVersionInfo,
  MapViews,
  Visibility,
} from '@floormesh/contracts'
import { parseYaml, starterManifest, toYaml, validate, type Problem } from '@/lib/documents'
import { addFloor, floorsOf, sketchOf, type FloorRow } from '@/lib/floors'
import { changedBy } from '@/lib/changed-by'
import type { AgentStatus } from '@/lib/agent-types'
import { useSession } from '@/stores/session'
import { formatDateTime, formatNumber, formatTime } from '@/lib/format'
import { usePageSubject } from '@/lib/page-title'

const VISIBILITIES: Visibility[] = ['private', 'workspace', 'public']
const UNITS = ['m', 'cm', 'mm', 'in', 'ft'] as const

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const slug = computed(() => String(route.params.slug))

const map = ref<MapInfo | null>(null)
usePageSubject(() => map.value?.title)
const versions = ref<MapVersionInfo[]>([])
const draft = ref<DraftInfo | null>(null)
const report = ref<BuildReport | null>(null)
const views = ref<MapViews | null>(null)
const manifestText = ref('')
const message = ref<string | null>(null)
const error = ref<string | null>(null)
const busy = ref(false)

const title = ref('')
const visibility = ref<Visibility>('private')
const upload = ref<File | null>(null)
const starter = ref({ floor: '', floorName: '', units: 'm' as (typeof UNITS)[number] })

const generators = ref<GeneratorInfo[]>([])
const issues = ref<Issue[] | null>(null)
const rulesOpen = ref(false)
const floorsOpen = ref(false)
const loadedLayers = ref<Record<string, number>>({})
const adding = ref<InstanceType<typeof AddFloorDialog> | null>(null)

/** The manifest as an object, when its YAML reads (the rules table edits its layer rules). */
const manifestValue = computed(() => {
  const parsed = parseYaml(manifestText.value)
  return !parsed.error && parsed.value && typeof parsed.value === 'object'
    ? (parsed.value as Record<string, unknown>)
    : null
})
const rules = computed<RuleDraft[]>(() => {
  const value = manifestValue.value?.layer_rules
  return Array.isArray(value) ? (value as RuleDraft[]) : []
})
/** Layers of the floors, from the last build or loaded on demand. */
const floorLayers = computed(() => {
  const counts: Record<string, number> = { ...loadedLayers.value }
  for (const floor of report.value?.floors ?? []) {
    for (const [name, n] of Object.entries(floor.layers))
      counts[name] = Math.max(counts[name] ?? 0, n ?? 0)
  }
  return Object.entries(counts)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([name, count]) => ({ name, count }))
})

/** Why a floor's sources left something out, as they asked (ADR-0057). */
const LEFT_OUT = [
  'layer_off',
  'layer_frozen',
  'invisible',
  'layer_excluded',
  'block_dropped',
  'outside_crop',
  'under_min_size',
] as const
function leftOut(skipped: Record<string, number | undefined>): string {
  const parts = Object.entries(skipped).map(([why, n]) =>
    (LEFT_OUT as readonly string[]).includes(why)
      ? t(`mapPage.leftOut.${why as (typeof LEFT_OUT)[number]}`, { n })
      : `${n} ${why}`,
  )
  return parts.join(', ') || '—'
}

/** A CAD drawing, which the import assistant reads (ADR-0057). */
const isDrawing = (path: string) => /\.(dxf|dwg)$/i.test(path)

function setRules(next: RuleDraft[]): void {
  if (!manifestValue.value) return
  manifestText.value = toYaml({ ...manifestValue.value, layer_rules: next })
}

/** The manifest's floors, for their table: names, elevations, storey heights (ADR-0062). */
const manifestFloors = computed<Record<string, unknown>[]>(() => {
  const floors = manifestValue.value?.floors
  return Array.isArray(floors) ? (floors as Record<string, unknown>[]) : []
})

function setFloors(next: Record<string, unknown>[]): void {
  if (!manifestValue.value) return
  manifestText.value = toYaml({ ...manifestValue.value, floors: next })
}

/** The draft's floors, from the lowest: what the floors' section lists. */
const floors = computed<FloorRow[]>(() => floorsOf(draft.value?.manifest))

const loadLayers = () =>
  run(async () => {
    const counts: Record<string, number> = {}
    for (const floor of draft.value?.version.floors ?? []) {
      const preview = await buildFloorPreview(slug.value, floor)
      for (const [name, n] of Object.entries(preview.report.layers))
        counts[name] = (counts[name] ?? 0) + (n ?? 0)
    }
    loadedLayers.value = counts
  })

const previewSource = ref<'published' | 'draft'>('published')
const previewFloor = ref<string | null>(null)
const scene = ref<FloorScene | null>(null)
const previewCard = ref<HTMLElement | null>(null)

const canWrite = computed(() => map.value?.access === 'write' || map.value?.access === 'admin')
const canAdmin = computed(() => map.value?.access === 'admin')
const previewFloors = computed(() => {
  if (previewSource.value === 'draft') {
    return report.value?.floors.map((f) => f.floor) ?? draft.value?.version.floors ?? []
  }
  return map.value?.published?.floors ?? []
})
const manifestProblems = computed<Problem[]>(() => {
  if (!manifestText.value.trim()) return []
  const parsed = parseYaml(manifestText.value)
  if (parsed.error) return [{ path: '', message: parsed.error }]
  return validate('SiteManifest', parsed.value)
})

/** Where the map stands, in words. */
const stateLine = computed(() => {
  const m = map.value
  if (!m) return ''
  const parts: string[] = []
  if (m.published) {
    const n = m.published.floors.length
    parts.push(t('mapPage.state.published', { version: m.published.number, n }, n))
    if (m.draft && m.draft.number > m.published.number)
      parts.push(t('mapPage.state.ahead', { version: m.draft.number }))
  } else {
    parts.push(
      m.draft
        ? t('mapPage.state.draftOnly', { version: m.draft.number })
        : t('mapPage.state.nothing'),
    )
  }
  return parts.join(' · ')
})

/** The views that show it, the ones the person may not read counted. */
const shownIn = computed(() => {
  const found = views.value
  if (!found) return null
  const names = found.views.map((v) => v.title)
  if (found.others) names.push(t('mapPage.views.others', { n: found.others }, found.others))
  return names.length
    ? t('mapPage.views.some', { names: names.join(', ') })
    : t('mapPage.views.none')
})

async function run(action: () => Promise<void>, done?: string): Promise<void> {
  busy.value = true
  error.value = null
  message.value = null
  try {
    await action()
    if (done) message.value = done
  } catch (failure) {
    error.value = failure instanceof ApiError ? failure.message : String(failure)
  } finally {
    busy.value = false
  }
}

async function load(): Promise<void> {
  map.value = await fetchMap(slug.value)
  title.value = map.value.title
  visibility.value = map.value.visibility
  views.value = await listMapViews(slug.value).catch(() => null)
  if (canWrite.value) {
    versions.value = await listVersions(slug.value)
    generators.value = await listGenerators()
    if (map.value.draft) setDraft(await openDraft(slug.value))
  }
  if (!map.value.published && map.value.draft) previewSource.value = 'draft'
}

/** Revisions of the draft this page made: their `draft` messages are its own. */
const made = new Set<string>()
/** Who else changed the draft while the page is open (an agent, through MCP, says so). */
const changedElsewhere = ref<string | null>(null)
let follower: LiveClient | null = null

async function onDraft(change: WsDraft): Promise<void> {
  agentAt.value = change.agent ?? null
  // `agent`: an agent's turn began or ended, the draft unchanged (ADR-0071).
  if (change.change === 'current' || change.change === 'agent' || busy.value) return
  if (change.etag !== null && made.has(change.etag)) return
  changedElsewhere.value = t(`mapPage.changed.${change.change}`, {
    by: changedBy(change),
    at: formatTime(change.at),
  })
  map.value = await fetchMap(slug.value)
  if (map.value.draft && canWrite.value) setDraft(await openDraft(slug.value))
  else draft.value = null
}

function setDraft(info: DraftInfo): void {
  made.add(info.etag)
  // The manifest's text follows the draft unless the person is editing it.
  const unedited = manifestUnchanged()
  draft.value = info
  if (unedited) manifestText.value = info.manifest ? toYaml(info.manifest) : ''
}

/** Objects with their keys in order, so that two manifests compare as data. */
const canonical = (value: unknown): string =>
  JSON.stringify(value ?? null, (_key, v: unknown) =>
    v && typeof v === 'object' && !Array.isArray(v)
      ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)))
      : v,
  )

/** Whether the manifest's text says what the draft's manifest says (or nothing). */
function manifestUnchanged(): boolean {
  if (!manifestText.value.trim()) return true
  const parsed = parseYaml(manifestText.value)
  return !parsed.error && canonical(parsed.value) === canonical(draft.value?.manifest)
}

// --- floors ---------------------------------------------------------------------------------

/** A floor added: the draft follows, the floor's editor is a click away. */
async function createFloor(fields: { name: string; elevation: number }): Promise<void> {
  if (!manifestUnchanged()) throw new Error(t('mapPage.floors.saveFirst'))
  busy.value = true // the floor, then its sketch: two revisions of the page's own
  try {
    const added = await addFloor(slug.value, floors.value, fields, draft.value?.etag ?? null)
    setDraft(added.draft)
    message.value = t('mapPage.floors.added', { name: fields.name })
    changedElsewhere.value = null
  } finally {
    busy.value = false
  }
}

/** A floor asked for: on a published map without a draft, the draft is opened first, so that
 * adding a floor is one gesture there too. */
async function askForFloor(): Promise<void> {
  if (!draft.value) await run(async () => setDraft(await openDraft(slug.value)))
  if (!draft.value) return
  await nextTick()
  adding.value?.open()
}

/** A floor taken away, once the person knows what goes with it. */
const removeFloor = (floor: FloorRow) =>
  run(async () => {
    if (!manifestUnchanged()) throw new Error(t('mapPage.floors.saveFirst'))
    const name = floor.name ?? floor.id
    const lines = [t('mapPage.floors.removeAsk', { name })]
    if (floor.sources.includes(sketchOf(floor.id))) {
      const n = (await fetchSketch(slug.value, floor.id)).data.features?.length ?? 0
      lines.push(t('mapPage.floors.removeSketch', { n }, n))
    }
    const drawings = floor.sources.filter((s) => s !== sketchOf(floor.id))
    if (drawings.length)
      lines.push(t('mapPage.floors.removeDrawings', { files: drawings.join(', ') }))
    const showing = (views.value?.views ?? []).filter(
      (v) => !v.floors.length || v.floors.includes(floor.id),
    )
    if (showing.length)
      lines.push(t('mapPage.floors.removeViews', { names: showing.map((v) => v.title).join(', ') }))
    lines.push(t('mapPage.floors.removeKept'))
    if (!window.confirm(lines.join('\n\n'))) return
    const changed = await editFloors(
      slug.value,
      { remove: [floor.id], force: true },
      draft.value?.etag ?? null,
    )
    setDraft(changed.draft)
    message.value = t('mapPage.floors.removed', { name })
  })

const storeFloors = () =>
  run(
    async () => setDraft(await saveManifest(slug.value, manifestText.value, draft.value?.etag)),
    t('mapPage.floors.saved'),
  )

// --- the agent, for a map with no floor yet (ADR-0071) -----------------------------------

const account = useSession()
const agentStatus = ref<AgentStatus | null>(null)
const agentOpen = ref(false)
/** Someone's agent at work on the draft. */
const agentAt = ref<WsDraftAgent | null>(null)
const agentMine = computed(() => agentAt.value?.user === account.user?.id)

/** Before a turn: nothing left unsaved in the manifest, which the agent would not see. */
async function manifestSaved(): Promise<boolean> {
  return manifestUnchanged()
}

/** A drawing for the agent, uploaded to the draft's `drawings/`: its path there. */
async function uploadForAgent(file: File): Promise<string> {
  const path = `drawings/${safeName(file.name)}`
  setDraft(await uploadFile(slug.value, path, file))
  return path
}

const safeName = (name: string) =>
  name.replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^[^A-Za-z0-9]+/, '') || 'drawing'

const startDraft = () =>
  run(async () => setDraft(await openDraft(slug.value)), t('mapPage.messages.draftReady'))

const saveDetails = () =>
  run(async () => {
    map.value = await updateMap(slug.value, {
      title: title.value,
      ...(canAdmin.value ? { visibility: visibility.value } : {}),
    })
  }, t('mapPage.messages.saved'))

function pickFile(event: Event): void {
  upload.value = (event.target as HTMLInputElement).files?.[0] ?? null
}

/** The drawing's path in the draft: `maps/` and its name; one of the same name, replaced. */
const uploadPath = computed(() => (upload.value ? `maps/${safeName(upload.value.name)}` : ''))

const sendFile = () =>
  run(async () => {
    if (!upload.value) return
    const path = uploadPath.value
    if (
      draft.value?.files.some((f) => f.path === path) &&
      !window.confirm(t('mapPage.files.replace', { path }))
    )
      return
    setDraft(await uploadFile(slug.value, path, upload.value, draft.value?.etag))
    upload.value = null
    message.value = t('mapPage.files.uploaded', { path })
  })

const removeFile = (path: string) =>
  window.confirm(t('mapPage.files.removeAsk', { path })) &&
  run(async () => setDraft(await deleteFile(slug.value, path, draft.value?.etag)))

function generateManifest(): void {
  manifestText.value = starterManifest({
    site: slug.value,
    title: map.value?.title ?? slug.value,
    floor: starter.value.floor,
    floorName: starter.value.floorName || undefined,
    files: draft.value?.files.map((f) => f.path) ?? [],
    units: starter.value.units,
  })
}

const storeManifest = () =>
  run(
    async () => setDraft(await saveManifest(slug.value, manifestText.value, draft.value?.etag)),
    t('mapPage.messages.manifestSaved'),
  )

const build = () =>
  run(async () => {
    report.value = await buildDraft(slug.value)
    previewSource.value = 'draft'
    previewFloor.value = report.value.floors[0]?.floor ?? null
    await showPreview()
    previewCard.value?.scrollIntoView({ block: 'start' })
  }, t('mapPage.messages.built'))

const publish = () =>
  window.confirm(t('mapPage.publish.ask')) &&
  run(async () => {
    const check = await checkDraft(slug.value)
    issues.value = check.issues
    const warnings = check.issues.filter((i) => i.severity === 'warning').length
    if (!check.ok) throw new Error(t('mapPage.publish.errors'))
    if (warnings && !window.confirm(t('mapPage.publish.warnings', { n: warnings }, warnings)))
      return
    map.value = await publishMap(slug.value)
    issues.value = null
    draft.value = null
    report.value = null
    manifestText.value = ''
    versions.value = await listVersions(slug.value)
    previewSource.value = 'published'
    await showPreview()
  }, t('mapPage.publish.done'))

const discard = () =>
  window.confirm(t('mapPage.discard.ask')) &&
  run(async () => {
    draft.value = null
    manifestText.value = ''
    issues.value = null
    report.value = null
    setDraft(await discardDraft(slug.value))
    map.value = await fetchMap(slug.value)
    previewSource.value = 'published'
    await showPreview()
  }, t('mapPage.discard.done'))

const rollback = (number: number) =>
  window.confirm(t('mapPage.versions.again', { number })) &&
  run(
    async () => {
      map.value = await rollbackMap(slug.value, number)
      versions.value = await listVersions(slug.value)
      await showPreview()
    },
    t('mapPage.versions.againDone', { number }),
  )

const remove = () =>
  window.confirm(t('mapPage.settings.deleteAsk', { title: map.value?.title })) &&
  run(async () => {
    await deleteMap(slug.value)
    await router.push({ name: 'maps' })
  })

async function showPreview(): Promise<void> {
  const shown = previewFloors.value
  if (!previewFloor.value || !shown.includes(previewFloor.value))
    previewFloor.value = shown[0] ?? null
  scene.value = previewFloor.value
    ? await fetchMapScene(slug.value, previewFloor.value, previewSource.value === 'draft').catch(
        () => null,
      )
    : null
}

/** A floor's name, from the draft's manifest when it has one. */
const floorName = (id: string) => floors.value.find((f) => f.id === id)?.name ?? id

watch([previewSource, previewFloor], () => void showPreview())
onMounted(async () => {
  await run(load, takeNotice() ?? undefined)
  await showPreview()
  if (!canWrite.value) return
  fetchAgentStatus(slug.value)
    .then((status) => {
      agentStatus.value = status
      // A new map started with the agent: its panel open at once.
      if (route.query.agent === '1' && status.enabled) agentOpen.value = true
    })
    .catch(() => (agentStatus.value = null)) // the page works without it
  follower = new LiveClient(
    { map: slug.value },
    { message: (m) => void (m.type === 'draft' && onDraft(m)) },
  )
  follower.start()
})

onBeforeUnmount(() => follower?.stop())
</script>

<template>
  <main v-if="map" class="page map-page">
    <header class="heading">
      <div class="section-head">
        <h1>
          {{ map.title }} <span class="muted">{{ `· ${map.slug}` }}</span>
        </h1>
        <HelpLink guide="views" section="map-lifecycle" :topic="t('helpTopics.mapLifecycle')" />
      </div>
      <p class="state" data-testid="map-state">{{ stateLine }}</p>
      <p v-if="shownIn" class="muted">{{ shownIn }}</p>
      <div v-if="canWrite && draft" class="actions">
        <button
          class="primary"
          type="button"
          name="publish"
          :disabled="busy || !draft.manifest"
          @click="publish"
        >
          {{ t('mapPage.actions.publish') }}
        </button>
        <button type="button" name="preview" :disabled="busy || !draft.manifest" @click="build">
          {{ t('mapPage.actions.preview') }}
        </button>
        <button
          v-if="map.published"
          class="danger"
          type="button"
          :disabled="busy"
          data-testid="discard-draft"
          @click="discard"
        >
          {{ t('mapPage.actions.discard') }}
        </button>
      </div>
      <p v-if="canWrite && draft" class="muted">{{ t('mapPage.draftHidden') }}</p>
      <p v-if="canWrite && !draft && map.draft" class="muted">{{ t('mapPage.loadingDraft') }}</p>
      <div v-else-if="canWrite && !draft" class="actions">
        <button class="primary" type="button" :disabled="busy" @click="startDraft">
          {{ t('mapPage.actions.startDraft') }}
        </button>
      </div>
    </header>

    <p v-if="message" class="ok" role="status">{{ message }}</p>
    <p v-if="changedElsewhere" class="ok" role="status" data-testid="draft-changed">
      {{ changedElsewhere }}
    </p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <ul v-if="issues?.length" class="issues" :aria-label="t('mapPage.issues.label')">
      <li v-for="(issue, i) in issues" :key="i" :class="issue.severity">
        <strong>{{ t(`mapPage.issues.${issue.severity}`) }}</strong>
        <span v-if="issue.floor" class="muted">{{ ` [${floorName(issue.floor)}]` }}</span>
        {{ phraseText(issue.phrase, issue.message) }}
        <RouterLink
          v-if="issue.floor && floors.some((f) => f.id === issue.floor)"
          :to="{ name: 'map-edit', params: { slug: map.slug, floor: issue.floor } }"
          >{{ t('mapPage.issues.open') }}</RouterLink
        >
      </li>
    </ul>

    <section v-if="canWrite && (draft || !map.draft)" class="card" aria-labelledby="floors-title">
      <div class="section-head">
        <h2 id="floors-title">{{ t('mapPage.floors.title') }}</h2>
        <HelpLink guide="maps" section="in-the-web-client" :topic="t('mapPage.floors.title')" />
      </div>
      <template v-if="!draft">
        <p class="muted">
          {{
            t(
              'mapPage.floors.published',
              { n: map.published?.floors.length ?? 0 },
              map.published?.floors.length ?? 0,
            )
          }}
        </p>
        <div class="actions">
          <button type="button" name="add-floor" :disabled="busy" @click="askForFloor">
            {{ t('mapPage.floors.add') }}
          </button>
        </div>
      </template>
      <template v-else-if="!floors.length">
        <p class="muted">
          {{ agentStatus?.enabled ? t('mapPage.floors.noneAgent') : t('mapPage.floors.none') }}
        </p>
        <div v-if="agentStatus?.enabled && !agentOpen" class="actions">
          <button type="button" name="agent" @click="agentOpen = true">
            {{ t('mapPage.floors.askAgent') }}
          </button>
        </div>
      </template>
      <div v-else class="scroll" tabindex="0">
        <table class="list-table floors">
          <thead>
            <tr>
              <th>{{ t('mapPage.floors.name') }}</th>
              <th>{{ t('mapPage.floors.elevation') }}</th>
              <th>{{ t('mapPage.floors.height') }}</th>
              <th>
                <span class="visually-hidden">{{ t('mapPage.floors.actions') }}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="f in floors" :key="f.id">
              <td>
                {{ f.name ?? f.id }} <code v-if="f.name" class="muted">{{ f.id }}</code>
              </td>
              <td>{{ `${formatNumber(f.elevation)} m` }}</td>
              <td>{{ f.height === null ? '—' : `${formatNumber(f.height)} m` }}</td>
              <td class="row-actions">
                <RouterLink :to="{ name: 'map-edit', params: { slug: map.slug, floor: f.id } }"
                  >{{ t('mapPage.floors.edit')
                  }}<span class="visually-hidden">{{ ` — ${f.name ?? f.id}` }}</span></RouterLink
                >
                <RouterLink
                  :to="{
                    name: 'map-import',
                    params: { slug: map.slug },
                    query: { floor: f.id, name: f.name ?? undefined },
                  }"
                  >{{ t('mapPage.floors.import')
                  }}<span class="visually-hidden">{{ ` — ${f.name ?? f.id}` }}</span></RouterLink
                >
                <button
                  type="button"
                  class="danger"
                  :name="`remove-floor-${f.id}`"
                  :disabled="busy || floors.length < 2"
                  :title="floors.length < 2 ? t('mapPage.floors.lastOne') : undefined"
                  :aria-label="t('mapPage.floors.remove', { name: f.name ?? f.id })"
                  @click="removeFloor(f)"
                >
                  ×
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="draft" class="actions">
        <button type="button" name="add-floor" :disabled="busy" @click="askForFloor">
          {{ t('mapPage.floors.add') }}
        </button>
      </div>
      <details
        v-if="manifestValue && manifestFloors.length"
        class="more"
        :open="floorsOpen"
        @toggle="floorsOpen = ($event.target as HTMLDetailsElement).open"
      >
        <summary>{{ t('mapPage.floors.levels') }}</summary>
        <FloorsEditor v-if="floorsOpen" :floors="manifestFloors" @update:floors="setFloors" />
        <p class="muted">{{ t('mapPage.floors.levelsHelp') }}</p>
        <div class="actions">
          <button
            type="button"
            name="save-floors"
            :disabled="busy || manifestUnchanged() || manifestProblems.length > 0"
            @click="storeFloors"
          >
            {{ t('mapPage.floors.save') }}
          </button>
        </div>
      </details>
      <AddFloorDialog ref="adding" :floors="floors" :create="createFloor" />

      <div v-if="agentOpen && agentStatus?.enabled" class="map-agent">
        <AgentPanel
          :slug="map.slug"
          :status="agentStatus"
          :agent-at="agentAt"
          :mine="agentMine"
          :save-first="manifestSaved"
          :upload="uploadForAgent"
          @close="agentOpen = false"
        />
      </div>
    </section>

    <section v-if="canWrite && draft" class="card" aria-labelledby="files-title">
      <div class="section-head">
        <h2 id="files-title">{{ t('mapPage.files.title') }}</h2>
        <HelpLink
          guide="cad-plans"
          section="1-upload-the-drawing"
          :topic="t('mapPage.files.title')"
        />
      </div>
      <p class="muted">{{ t('mapPage.files.about') }}</p>
      <div class="scroll" tabindex="0">
        <table class="list-table">
          <tbody>
            <tr v-for="f in draft.files" :key="f.path">
              <td>{{ f.path }}</td>
              <td class="muted">
                {{
                  t('mapPage.files.size', {
                    kib: formatNumber(f.size / 1024, { maximumFractionDigits: 1 }),
                  })
                }}
              </td>
              <td>
                <RouterLink
                  v-if="isDrawing(f.path)"
                  :to="{ name: 'map-import', params: { slug: map.slug }, query: { file: f.path } }"
                  >{{ t('mapPage.files.import') }}</RouterLink
                >
              </td>
              <td>
                <button
                  class="danger"
                  type="button"
                  :disabled="busy"
                  :aria-label="t('mapPage.files.remove', { path: f.path })"
                  @click="removeFile(f.path)"
                >
                  {{ t('mapPage.files.removeShort') }}
                </button>
              </td>
            </tr>
            <tr v-if="!draft.files.length">
              <td class="muted">{{ t('mapPage.files.none') }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <form class="actions upload" @submit.prevent="sendFile">
        <label>
          {{ t('mapPage.files.choose') }}
          <input type="file" name="file" accept=".svg,.dxf,.dwg" @change="pickFile" />
        </label>
        <button type="submit" :disabled="busy || !upload">{{ t('mapPage.files.upload') }}</button>
        <span v-if="upload" class="muted">{{ t('mapPage.files.as', { path: uploadPath }) }}</span>
      </form>
    </section>

    <section ref="previewCard" class="card" aria-labelledby="preview-title">
      <h2 id="preview-title">{{ t('mapPage.preview.title') }}</h2>
      <div class="actions">
        <label class="field">
          {{ t('mapPage.preview.version') }}
          <select v-model="previewSource" name="preview-source">
            <option value="published" :disabled="!map.published">
              {{
                map.published
                  ? t('mapPage.preview.published', { version: map.published.number })
                  : t('mapPage.preview.notPublished')
              }}
            </option>
            <option v-if="canWrite" value="draft" :disabled="!draft">
              {{ t('mapPage.preview.draft') }}
            </option>
          </select>
        </label>
        <label class="field">
          {{ t('mapPage.preview.floor') }}
          <select v-model="previewFloor" name="preview-floor">
            <option v-for="f in previewFloors" :key="f" :value="f">{{ floorName(f) }}</option>
          </select>
        </label>
      </div>
      <ScenePreview v-if="scene" :scene="scene" />
      <p v-else class="muted">
        {{
          map.published || report
            ? t('mapPage.preview.noScene')
            : canWrite
              ? t('mapPage.preview.nothing')
              : t('mapPage.preview.nothingYet')
        }}
      </p>
    </section>

    <section class="card" aria-labelledby="settings-title">
      <h2 id="settings-title">{{ t('mapPage.settings.title') }}</h2>
      <form class="settings" @submit.prevent="saveDetails">
        <label>
          {{ t('mapPage.settings.mapTitle') }}
          <input v-model="title" name="title" :disabled="!canWrite" />
        </label>
        <fieldset :disabled="!canAdmin">
          <legend>{{ t('mapPage.settings.visibility') }}</legend>
          <label v-for="choice of VISIBILITIES" :key="choice" class="choice">
            <input v-model="visibility" type="radio" name="visibility" :value="choice" />
            <span>
              <span class="name">{{ t(`mapPage.settings.visibilities.${choice}.name`) }}</span>
              <span class="about">{{ t(`mapPage.settings.visibilities.${choice}.about`) }}</span>
            </span>
          </label>
          <p v-if="!canAdmin" class="about">{{ t('mapPage.settings.visibilityAdmin') }}</p>
        </fieldset>
        <p class="muted">{{ t(`access.${map.access}`) }}</p>
        <div class="actions">
          <button v-if="canWrite" type="submit" :disabled="busy">
            {{ t('mapPage.settings.save') }}
          </button>
          <button v-if="canAdmin" class="danger" type="button" :disabled="busy" @click="remove">
            {{ t('mapPage.settings.delete') }}
          </button>
        </div>
      </form>
    </section>

    <section v-if="canWrite && versions.length" class="card" aria-labelledby="versions-title">
      <div class="section-head">
        <h2 id="versions-title">{{ t('mapPage.versions.title') }}</h2>
        <HelpLink guide="views" section="map-lifecycle" :topic="t('mapPage.versions.title')" />
      </div>
      <div class="scroll" tabindex="0">
        <table class="list-table">
          <thead>
            <tr>
              <th>{{ t('mapPage.versions.version') }}</th>
              <th>{{ t('mapPage.versions.status') }}</th>
              <th>{{ t('mapPage.versions.floors') }}</th>
              <th>{{ t('mapPage.versions.publishedAt') }}</th>
              <th>
                <span class="visually-hidden">{{ t('mapPage.floors.actions') }}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="v in versions" :key="v.number">
              <td>{{ `v${v.number}` }}</td>
              <td>{{ t(`mapPage.versions.statuses.${v.status}`) }}</td>
              <td>{{ v.floors.map(floorName).join(', ') || '—' }}</td>
              <td>{{ v.published_at ? formatDateTime(v.published_at) : '—' }}</td>
              <td>
                <button
                  v-if="v.status === 'archived'"
                  type="button"
                  :disabled="busy"
                  @click="rollback(v.number)"
                >
                  {{ t('mapPage.versions.publishAgain') }}
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <details v-if="canWrite && draft" class="card advanced">
      <summary>{{ t('mapPage.advanced.title') }}</summary>
      <p class="muted">{{ t('mapPage.advanced.about') }}</p>

      <div class="section-head">
        <h3>{{ t('mapPage.advanced.manifest') }}</h3>
        <HelpLink guide="maps" section="site-manifest" :topic="t('mapPage.advanced.manifest')" />
      </div>
      <div v-if="!manifestText" class="fields starter">
        <label>
          {{ t('mapPage.advanced.starterFloor') }}
          <input v-model="starter.floor" name="floor" placeholder="B1" />
        </label>
        <label>
          {{ t('mapPage.advanced.starterName') }}
          <input
            v-model="starter.floorName"
            name="floor-name"
            :placeholder="t('mapNew.groundFloor')"
          />
        </label>
        <label>
          {{ t('mapPage.advanced.units') }}
          <select v-model="starter.units" name="units">
            <option v-for="u in UNITS" :key="u" :value="u">{{ u }}</option>
          </select>
        </label>
        <div class="actions">
          <button
            type="button"
            :disabled="!starter.floor || !draft.files.length"
            @click="generateManifest"
          >
            {{ t('mapPage.advanced.startFromFiles') }}
          </button>
        </div>
      </div>
      <label class="visually-hidden" for="manifest-yaml">{{
        t('mapPage.advanced.manifest')
      }}</label>
      <textarea
        id="manifest-yaml"
        v-model="manifestText"
        class="code"
        name="manifest"
        spellcheck="false"
      />
      <ul v-if="manifestProblems.length" class="problems">
        <li v-for="p in manifestProblems" :key="p.path + p.message">
          <code>{{ p.path || 'manifest' }}</code
          >{{ `: ${p.message}` }}
        </li>
      </ul>
      <details
        v-if="manifestValue"
        class="more"
        :open="rulesOpen"
        @toggle="rulesOpen = ($event.target as HTMLDetailsElement).open"
      >
        <summary>{{ t('mapPage.advanced.rules', { n: rules.length }) }}</summary>
        <LayerRulesEditor
          v-if="rulesOpen"
          :rules="rules"
          :generators="generators"
          :layers="floorLayers"
          @update:rules="setRules"
        />
        <div class="actions">
          <button type="button" :disabled="busy || !draft.manifest" @click="loadLayers">
            {{ t('mapPage.advanced.loadLayers') }}
          </button>
        </div>
      </details>
      <div class="actions">
        <button
          type="button"
          :disabled="busy || !manifestText || manifestProblems.length > 0"
          @click="storeManifest"
        >
          {{ t('mapPage.advanced.saveManifest') }}
        </button>
        <button type="button" :disabled="busy || !draft.manifest" @click="build">
          {{ t('mapPage.advanced.build') }}
        </button>
      </div>
      <div v-if="report" class="scroll" tabindex="0">
        <table class="list-table report">
          <thead>
            <tr>
              <th>{{ t('mapPage.report.floor') }}</th>
              <th>{{ t('mapPage.report.primitives') }}</th>
              <th>{{ t('mapPage.report.zones') }}</th>
              <th>{{ t('mapPage.report.leftOut') }}</th>
              <th>{{ t('mapPage.report.warnings') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="f in report.floors" :key="f.floor">
              <td>{{ floorName(f.floor) }}</td>
              <td>
                {{
                  Object.entries(f.primitives)
                    .map(([k, n]) => `${n} ${k}`)
                    .join(', ')
                }}
              </td>
              <td>{{ f.zones.join(', ') || '—' }}</td>
              <td class="left-out">{{ leftOut(f.skipped) }}</td>
              <td :class="{ error: f.warnings.length }">
                {{ phrasesText(f.warnings, f.warning_phrases).join('; ') || '—' }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </details>
  </main>
  <main v-else class="page">
    <p v-if="error" class="error" role="alert">{{ error }}</p>
  </main>
</template>

<style scoped>
.heading {
  margin-bottom: 12px;
}

.heading h1 {
  margin-bottom: 4px;
}

.state {
  margin: 0 0 4px;
  font-size: 15px;
}

.heading p {
  margin: 0 0 8px;
}

.heading .actions + p {
  margin-top: 8px;
}

h3 {
  margin: 1rem 0 0.5rem;
  font-size: 0.95rem;
}

.starter {
  margin-bottom: 0.5rem;
}

.report {
  margin-top: 0.75rem;
}

.more {
  margin: 0.75rem 0;
}

.more summary,
.advanced > summary {
  cursor: pointer;
  font-weight: 600;
}

.advanced > summary {
  font-size: 17px;
}

.issues {
  margin: 0.75rem 0;
  padding-left: 1rem;
}

.issues .error strong {
  color: var(--fm-error);
}

.row-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 14px;
  align-items: center;
}

.row-actions button {
  min-width: 32px;
  min-height: 28px;
}

.upload label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-width: 100%;
}

.map-page input {
  max-width: 100%;
}

.settings {
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-width: 40rem;
}

.settings > label {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

fieldset {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  border: 0;
}

legend {
  margin-bottom: 4px;
  padding: 0;
}

.choice {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  padding: 8px 10px;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
}

.choice:has(input:checked) {
  border-color: var(--fm-accent);
}

.choice > span {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.name {
  font-weight: 600;
}

.about {
  margin: 0;
  color: var(--fm-muted);
  font-size: 13px;
}

.scroll {
  position: relative; /* what only screen readers hear stays in it */
  overflow-x: auto;
}

.map-agent {
  display: grid;
  grid-template-columns: minmax(0, 1fr); /* a long conversation's title does not widen it */
  height: 32rem;
  max-width: 44rem;
  margin: 0.5rem 0 1rem;
  border: 1px solid var(--fm-border);
}
</style>
