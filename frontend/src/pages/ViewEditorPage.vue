<script setup lang="ts">
/**
 * Create or edit a view. First what matters: its title (its id is made of it), its maps, who
 * sees it and how it shows people; the rest in sections to open: floors, entities, layers,
 * how it opens, walls in 3D, search, the agent. Kinds of entity, zones and layers are picked
 * from the widget library and the maps' scenes; their syntax waits under «Advanced». A form
 * and its YAML, kept in sync; checked against the published JSON Schema as you type and by
 * the server (maps, floors, access). A problem is said next to its field once the person has
 * written there, or tried to save.
 */
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'

import { ApiError } from '@/api/http'
import { fetchMapScene, listMaps } from '@/api/maps'
import {
  checkView,
  createView,
  deleteView,
  fetchView,
  fetchViewTeams,
  listViews,
  updateView,
} from '@/api/views'
import { fetchCatalog } from '@/api/widgets'
import HelpLink from '@/components/HelpLink.vue'
import ScenePreview from '@/components/ScenePreview.vue'
import ShareLinks from '@/components/ShareLinks.vue'
import type {
  FloorScene,
  MapInfo,
  TeamGrant,
  ViewInfo,
  ViewSpec,
  WidgetEntry,
} from '@floormesh/contracts'
import { parseYaml, toYaml, validate, type Problem } from '@/lib/documents'
import { formatNumber } from '@/lib/format'
import { usePageSubject } from '@/lib/page-title'
import { freeSlug, slugOf } from '@/lib/slug'
import {
  fieldOf,
  kindChoices,
  layerState,
  listOf,
  sceneChoices,
  tickLayer,
  type LayerChoice,
  type ViewField,
} from '@/lib/view-editor'
import { useSession } from '@/stores/session'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const session = useSession()
const editing = computed(() => (route.params.slug ? String(route.params.slug) : null))

const VISIBILITIES = ['private', 'workspace', 'public'] as const
const PERSONS = ['hidden', 'anonymized', 'aggregated', 'full'] as const
const WALLS = ['high', 'cut', 'low'] as const

function blank(): ViewSpec {
  return {
    id: '',
    title: '',
    maps: [] as unknown as ViewSpec['maps'],
    floors: [],
    mode: '2d',
    camera: null,
    walls: { mode: 'cut', locked: false, plinth: 0.3 },
    layers: { show: [], hide: [] },
    filters: { kinds: [], tags_any: [], where: null, zones: [] },
    widget_overrides: {},
    links: { show: [], hide: [] },
    privacy: { persons: 'anonymized', min_count: 3 },
    locations: false,
    search: { entities: true, locations: false, articles: null },
    replay: false,
    agent: true,
    agent_actions: true,
    layout: null,
    visibility: 'private',
  }
}

const spec = ref<ViewSpec>(blank())
const info = ref<ViewInfo | null>(null)
usePageSubject(() => info.value?.title)
const maps = ref<MapInfo[]>([])
const widgets = ref<WidgetEntry[]>([])
const tab = ref<'form' | 'yaml'>('form')
const yamlText = ref('')
const yamlError = ref<string | null>(null)
const serverProblems = ref<string[]>([])
const confirmPublic = ref(false)
const message = ref<string | null>(null)
const error = ref<string | null>(null)
const busy = ref(false)
const form = ref<HTMLFormElement | null>(null)

// The id, made of the title until the person writes one (as a new map's address); `new`
// is the page's own (`/views/new`).
const RESERVED = ['new']
const taken = ref<ReadonlySet<string>>(new Set(RESERVED))
const changingId = ref(false)
const idWritten = ref(false)
const madeId = computed(() => freeSlug(slugOf(spec.value.title, 'view'), taken.value))
watch(madeId, (id) => {
  if (!editing.value && !idWritten.value) spec.value.id = id
})

function writeId(event: Event): void {
  spec.value.id = (event.target as HTMLInputElement).value.trim()
  idWritten.value = true
  wrote('id')
}

/** Where its viewers' articles are looked for (ADR-0040). */
const articleSource = computed(() => {
  const articles = spec.value.search.articles
  if (!articles) return 'none'
  return articles.integration !== null ? 'integration' : 'state'
})

function setArticleSource(source: string): void {
  const search = spec.value.search
  if (source === 'none') search.articles = null
  else
    search.articles = {
      integration: source === 'integration' ? (search.articles?.integration ?? '') : null,
      param: search.articles?.param ?? 'q',
      result: search.articles?.result ?? 'codes',
    }
}

// What there is to pick: kinds from the widget library, layers and zones from the scenes.
const kinds = computed(() => kindChoices(widgets.value))
const knownKinds = computed(() => new Set(kinds.value.map((k) => k.kind)))
const mapFloors = computed(() =>
  maps.value
    .filter((m) => (spec.value.maps as string[]).includes(m.slug))
    .flatMap((m) => (m.published?.floors ?? []).map((floor) => ({ map: m.slug, floor }))),
)
const viewFloors = computed(() =>
  mapFloors.value.filter((f) => !spec.value.floors.length || spec.value.floors.includes(f.floor)),
)
const scenes = ref<ReadonlyMap<string, FloorScene>>(new Map())
const reading = ref(0)
const sceneKey = (f: { map: string; floor: string }) => `${f.map}\u0000${f.floor}`
watch(
  () => mapFloors.value.map(sceneKey).join(),
  () => {
    for (const f of mapFloors.value) {
      const key = sceneKey(f)
      if (scenes.value.has(key)) continue
      reading.value++
      fetchMapScene(f.map, f.floor)
        .then((scene) => (scenes.value = new Map(scenes.value).set(key, scene)))
        .catch(() => undefined)
        .finally(() => reading.value--)
    }
  },
)
const choices = computed(() =>
  sceneChoices(
    viewFloors.value.map((f) => scenes.value.get(sceneKey(f))).filter((s): s is FloorScene => !!s),
  ),
)
const knownZones = computed(() => new Set(choices.value.zones.map((z) => z.id)))
/** Maps to pick: the published ones, and any the view has; the others only listed. */
const pickable = computed(() =>
  maps.value.filter((m) => m.published || (spec.value.maps as string[]).includes(m.slug)),
)
const unpublished = computed(() => maps.value.filter((m) => !pickable.value.includes(m)))

function floorName(f: { map: string; floor: string }): string {
  return scenes.value.get(sceneKey(f))?.floor.name || f.floor
}

function toggle(list: readonly string[], value: string): string[] {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value]
}

/** Text for the values of a list the choices above do not offer. */
function others(get: () => string[], known: () => ReadonlySet<string>, set: (v: string[]) => void) {
  return computed({
    get: () =>
      get()
        .filter((v) => !known().has(v))
        .join(', '),
    set: (text: string) => set([...get().filter((v) => known().has(v)), ...listOf(text)]),
  })
}
const otherKinds = others(
  () => spec.value.filters.kinds,
  () => knownKinds.value,
  (v) => (spec.value.filters.kinds = v),
)
const otherZones = others(
  () => spec.value.filters.zones,
  () => knownZones.value,
  (v) => (spec.value.filters.zones = v),
)
const noKnown: ReadonlySet<string> = new Set()
const tags = others(
  () => spec.value.filters.tags_any,
  () => noKnown,
  (v) => (spec.value.filters.tags_any = v),
)
const shownPatterns = others(
  () => spec.value.layers.show,
  () => noKnown,
  (v) => (spec.value.layers = { ...spec.value.layers, show: v }),
)
const hiddenPatterns = others(
  () => spec.value.layers.hide,
  () => noKnown,
  (v) => (spec.value.layers = { ...spec.value.layers, hide: v }),
)
const where = computed({
  get: () => spec.value.filters.where ?? '',
  set: (text: string) => (spec.value.filters.where = text.trim() ? text : null),
})

function setLayer(choice: LayerChoice, shown: boolean): void {
  spec.value.layers = tickLayer(spec.value.layers, choice, shown)
  wrote('layers')
}

// Short words on each closed section, for what it holds now.
const said = computed(() => {
  const s = spec.value
  const hidden = choices.value.layers.filter((l) => layerState(s.layers, l) !== 'shown').length
  const kindNames = s.filters.kinds.map((k) => kinds.value.find((c) => c.kind === k)?.names[0] ?? k)
  return {
    floors: s.floors.length
      ? t('viewEditor.floors.some', { n: s.floors.length, of: mapFloors.value.length })
      : t('viewEditor.floors.all'),
    entities: [
      kindNames.length ? kindNames.join(', ') : t('viewEditor.entities.allKinds'),
      ...(s.filters.zones.length
        ? [t('viewEditor.entities.inZones', { n: s.filters.zones.length }, s.filters.zones.length)]
        : []),
      ...(s.filters.tags_any.length || s.filters.where ? [t('viewEditor.entities.more')] : []),
    ].join(' · '),
    layers: hidden
      ? t('viewEditor.layers.hiddenCount', { n: hidden }, hidden)
      : t('viewEditor.layers.all'),
    opening: [
      s.mode === '3d' ? t('viewEditor.opening.in3d') : t('viewEditor.opening.in2d'),
      s.camera ? t('viewEditor.opening.cameraPicked') : t('viewEditor.opening.fits'),
    ].join(' · '),
    walls: t(`viewEditor.walls.modes.${s.walls.mode}`),
    search:
      [
        ...(s.search.entities ? [t('viewEditor.search.saidEntities')] : []),
        ...(s.search.locations ? [t('viewEditor.search.saidLocations')] : []),
        ...(s.search.articles ? [t('viewEditor.search.saidArticles')] : []),
      ].join(', ') || t('viewEditor.search.saidNone'),
    agent: !s.agent
      ? t('viewEditor.agent.saidOff')
      : s.agent_actions
        ? t('viewEditor.agent.saidActions')
        : t('viewEditor.agent.saidAsk'),
  }
})

/** What is sent: empty `where` left out, like people write it. */
const document = computed(() => {
  const copy = JSON.parse(JSON.stringify(spec.value)) as Record<string, unknown>
  const filters = copy.filters as Record<string, unknown>
  if (filters.where === null) delete filters.where
  if (copy.camera === null) delete copy.camera
  else if (copy.camera && typeof copy.camera === 'object') {
    const camera = copy.camera as Record<string, unknown>
    for (const key of ['position', 'target', 'fov']) if (camera[key] === null) delete camera[key]
  }
  return copy
})
const schemaProblems = computed(() => validate('ViewSpec', document.value))
const needsConfirm = computed(
  () =>
    spec.value.visibility === 'public' &&
    !['hidden', 'aggregated'].includes(spec.value.privacy.persons),
)
const canDelete = computed(() => info.value?.access === 'admin')

// Problems: next to their field once the person wrote there or tried to save.
const touched = reactive(new Set<ViewField>())
const tried = ref(false)
function wrote(field: ViewField): void {
  touched.add(field)
}

function sentence(problem: Problem, field: ViewField | null): string {
  switch (field) {
    case 'id':
      return t('viewEditor.problems.id')
    case 'title':
      return t('viewEditor.problems.title')
    case 'maps':
      return t('viewEditor.problems.maps')
    case 'minCount':
      return t('viewEditor.problems.minCount')
    case 'plinth':
      return t('viewEditor.problems.plinth', {
        from: formatNumber(0.05),
        to: formatNumber(2),
      })
    default:
      return `${problem.path || 'view'}: ${problem.message}`
  }
}

const problems = computed(() => {
  const at = new Map<ViewField | null, string[]>()
  for (const problem of schemaProblems.value) {
    const field = fieldOf(problem.path)
    const text = sentence(problem, field)
    const list = at.get(field) ?? []
    if (!list.includes(text)) at.set(field, [...list, text])
  }
  return at
})
/** A field's problems, once it is time to say them. */
function problemsOf(field: ViewField): string[] {
  return tried.value || touched.has(field) ? (problems.value.get(field) ?? []) : []
}
/** The rest: of fields the form does not show (written in YAML), and the server's. */
const general = computed(() => {
  if (!tried.value && !touched.size && !editing.value) return []
  const fields = new Set<ViewField | null>(['id', 'title', 'maps', 'minCount', 'plinth'])
  const shown = tab.value === 'form' ? fields : new Set<ViewField | null>()
  return [
    ...[...problems.value].filter(([field]) => !shown.has(field)).flatMap(([, list]) => list),
    ...serverProblems.value,
  ]
})

function showYaml(): void {
  yamlText.value = toYaml(document.value)
  yamlError.value = null
  tab.value = 'yaml'
}

function showForm(): void {
  if (tab.value === 'yaml') fromYaml()
  tab.value = 'form'
}

function fromYaml(): void {
  const parsed = parseYaml(yamlText.value)
  if (parsed.error) {
    yamlError.value = parsed.error
    return
  }
  yamlError.value = null
  if (parsed.value && typeof parsed.value === 'object' && !Array.isArray(parsed.value)) {
    const base = blank()
    const value = parsed.value as Partial<ViewSpec>
    if (!editing.value && typeof value.id === 'string' && value.id !== madeId.value)
      idWritten.value = true
    spec.value = {
      ...base,
      ...value,
      layers: { ...base.layers, ...value.layers },
      filters: { ...base.filters, ...value.filters },
      privacy: { ...base.privacy, ...value.privacy },
      search: { ...base.search, ...value.search },
      walls: { ...base.walls, ...value.walls },
    } as ViewSpec
  }
}

const checking = ref(false)
const checked = computed(
  () => !schemaProblems.value.length && !serverProblems.value.length && !checking.value,
)
let pending: ReturnType<typeof setTimeout> | undefined
watch(
  [document, confirmPublic],
  () => {
    if (pending) clearTimeout(pending)
    checking.value = true
    pending = setTimeout(async () => {
      if (schemaProblems.value.length) {
        serverProblems.value = []
        checking.value = false
        return
      }
      const result = await checkView(document.value, confirmPublic.value).catch(() => null)
      serverProblems.value = result?.problems ? [...result.problems] : []
      checking.value = false
    }, 600)
  },
  { deep: true },
)

// How it opens: a preview of one of its floors, to pick the camera.
const opening = ref(false)
const previewFloor = ref<string | null>(null)
const previewScene = computed(() => {
  const choice = viewFloors.value.find((f) => f.floor === previewFloor.value) ?? viewFloors.value[0]
  return choice ? (scenes.value.get(sceneKey(choice)) ?? null) : null
})
watch(
  () => viewFloors.value.map((f) => f.floor).join(),
  () => {
    if (!viewFloors.value.some((f) => f.floor === previewFloor.value))
      previewFloor.value = viewFloors.value[0]?.floor ?? null
  },
  { immediate: true },
)
const preview = ref<InstanceType<typeof ScenePreview> | null>(null)
const cameraSaid = computed(() => {
  const camera = spec.value.camera
  if (camera?.position)
    return t('viewEditor.opening.camera3d', {
      from: camera.position.map((v) => formatNumber(v)).join(' · '),
      to: (camera.target ?? []).map((v) => formatNumber(v)).join(' · '),
    })
  if (camera)
    return t('viewEditor.opening.camera2d', {
      centre: camera.center.map((v) => formatNumber(v)).join(' · '),
      zoom: formatNumber(camera.zoom),
    })
  return t('viewEditor.opening.fitsFloor')
})

function useCamera(): void {
  const camera = preview.value?.currentCamera()
  if (camera) spec.value.camera = camera
}

function sectionToggled(event: Event): void {
  opening.value = (event.target as HTMLDetailsElement).open
}

/** The first field with a problem, its section opened, gets the focus. */
async function showFirstProblem(): Promise<void> {
  await nextTick()
  const field = form.value?.querySelector<HTMLElement>('[aria-invalid="true"], [data-invalid]')
  const section = field?.closest('details')
  if (section) section.open = true
  ;(field ?? form.value?.querySelector<HTMLElement>('.general'))?.focus()
}

async function save(): Promise<void> {
  tried.value = true
  if (tab.value === 'yaml') fromYaml()
  if (schemaProblems.value.length || yamlError.value) {
    await showFirstProblem()
    return
  }
  busy.value = true
  error.value = null
  message.value = null
  try {
    if (editing.value && info.value) {
      info.value = await updateView(
        editing.value,
        document.value,
        info.value.revision,
        confirmPublic.value,
      )
      message.value = t('viewEditor.saved', { revision: info.value.revision })
    } else {
      const created = await createView(document.value, confirmPublic.value)
      await router.replace({ name: 'view-edit', params: { slug: created.slug } })
      info.value = created
      message.value = t('viewEditor.created')
    }
  } catch (failure) {
    error.value =
      failure instanceof ApiError && failure.status === 412
        ? t('viewEditor.conflict')
        : failure instanceof ApiError
          ? failure.message
          : String(failure)
  } finally {
    busy.value = false
  }
}

async function remove(): Promise<void> {
  if (!editing.value || !window.confirm(t('viewEditor.deleteConfirm', { title: spec.value.title })))
    return
  await deleteView(editing.value)
  await router.push({ name: 'views' })
}

/** The teams that see the view being changed: by name, or having every view. */
const teams = ref<TeamGrant[] | null>(null)

/** How many a team is, and whether it has every view. */
function teamNote(team: TeamGrant): string {
  const members = t('viewEditor.visibility.members', { n: team.members }, team.members)
  return team.every ? `${t('viewEditor.visibility.every')}, ${members}` : members
}

onMounted(async () => {
  const [found, catalog] = await Promise.all([
    listMaps(),
    fetchCatalog().catch(() => ({ can_manage: false, widgets: [] })),
  ])
  maps.value = found
  widgets.value = catalog.widgets
  if (editing.value) {
    info.value = await fetchView(editing.value)
    spec.value = JSON.parse(JSON.stringify(info.value.spec)) as ViewSpec
    // Who sees it, for whoever may change it (giving access from here is for later).
    if (info.value.access !== 'read') {
      teams.value = (await fetchViewTeams(editing.value).catch(() => null))?.teams ?? null
    }
  } else {
    const views = await listViews().catch(() => [])
    taken.value = new Set([...RESERVED, ...views.map((v) => v.slug)])
    spec.value.id = madeId.value
  }
})
</script>

<template>
  <main class="page view-editor">
    <div class="section-head">
      <h1>
        {{
          editing
            ? t('viewEditor.editTitle', { title: spec.title || editing })
            : t('viewEditor.newTitle')
        }}
      </h1>
      <HelpLink guide="views" section="in-the-web-client" :topic="t('titles.viewEdit')" />
    </div>
    <p v-if="message" class="ok" role="status">{{ message }}</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>

    <section class="card">
      <div class="actions tabs" role="group" :aria-label="t('viewEditor.tabs.label')">
        <button
          type="button"
          :aria-pressed="tab === 'form'"
          :class="{ primary: tab === 'form' }"
          @click="showForm"
        >
          {{ t('viewEditor.tabs.form') }}
        </button>
        <button
          type="button"
          :aria-pressed="tab === 'yaml'"
          :class="{ primary: tab === 'yaml' }"
          @click="showYaml"
        >
          {{ t('viewEditor.tabs.yaml') }}
        </button>
      </div>

      <form v-if="tab === 'form'" ref="form" class="view-form" novalidate @submit.prevent="save">
        <!-- What matters first. -->
        <div class="essentials">
          <label class="field">
            {{ t('viewEditor.title.label') }}
            <input
              v-model="spec.title"
              name="title"
              maxlength="200"
              autocomplete="off"
              :placeholder="t('viewEditor.title.placeholder')"
              :aria-invalid="problemsOf('title').length ? 'true' : undefined"
              aria-describedby="title-problems"
              @input="wrote('title')"
            />
          </label>
          <p v-if="problemsOf('title').length" id="title-problems" class="problems-at">
            <span v-for="p in problemsOf('title')" :key="p">{{ p }}</span>
          </p>

          <p v-if="editing || (!changingId && (spec.title.trim() || idWritten))" class="address">
            {{ t('viewEditor.address.label') }}
            <code>{{ `/v/${spec.id || '…'}` }}</code>
            <button
              v-if="!editing"
              type="button"
              class="link"
              name="change-id"
              @click="changingId = true"
            >
              {{ t('viewEditor.address.change') }}
            </button>
          </p>
          <label v-else-if="changingId" class="field">
            {{ t('viewEditor.address.label') }}
            <input
              name="id"
              :value="spec.id"
              maxlength="128"
              autocomplete="off"
              :aria-invalid="problemsOf('id').length ? 'true' : undefined"
              aria-describedby="id-help id-problems"
              @input="writeId"
            />
            <span id="id-help" class="help">{{ t('viewEditor.address.help') }}</span>
          </label>
          <p v-if="problemsOf('id').length" id="id-problems" class="problems-at">
            <span v-for="p in problemsOf('id')" :key="p">{{ p }}</span>
          </p>

          <fieldset
            class="maps"
            :data-invalid="problemsOf('maps').length ? 'true' : undefined"
            aria-describedby="maps-problems"
            tabindex="-1"
          >
            <legend>{{ t('viewEditor.maps.label') }}</legend>
            <p v-if="!maps.length" class="muted">
              {{ t('viewEditor.maps.none') }}
              <RouterLink :to="{ name: 'map-new' }">{{ t('viewEditor.maps.make') }}</RouterLink>
            </p>
            <div class="checks">
              <label v-for="m in pickable" :key="m.slug" class="check">
                <input
                  type="checkbox"
                  :name="`map-${m.slug}`"
                  :checked="(spec.maps as string[]).includes(m.slug)"
                  @change="
                    ((spec.maps = toggle(spec.maps as string[], m.slug) as ViewSpec['maps']),
                    wrote('maps'))
                  "
                />
                <span>
                  {{ m.title }}
                  <span class="muted">{{
                    m.published
                      ? t(
                          'viewEditor.maps.floors',
                          { n: m.published.floors.length },
                          m.published.floors.length,
                        )
                      : t('viewEditor.maps.unpublished')
                  }}</span>
                </span>
              </label>
            </div>
            <details v-if="unpublished.length" class="advanced unpublished">
              <summary>
                {{
                  t(
                    'viewEditor.maps.unpublishedCount',
                    { n: unpublished.length },
                    unpublished.length,
                  )
                }}
              </summary>
              <p class="help">{{ t('viewEditor.maps.unpublishedHelp') }}</p>
              <ul>
                <li v-for="m in unpublished" :key="m.slug">{{ m.title }}</li>
              </ul>
            </details>
            <p v-if="problemsOf('maps').length" id="maps-problems" class="problems-at">
              <span v-for="p in problemsOf('maps')" :key="p">{{ p }}</span>
            </p>
          </fieldset>

          <fieldset>
            <legend>{{ t('viewEditor.visibility.label') }}</legend>
            <HelpLink
              class="legend-help"
              guide="views"
              section="who-sees-a-view"
              :topic="t('viewEditor.visibility.label')"
            />
            <label v-for="choice of VISIBILITIES" :key="choice" class="choice">
              <input v-model="spec.visibility" type="radio" name="visibility" :value="choice" />
              <span>
                <span class="name">{{ t(`viewEditor.visibility.${choice}.name`) }}</span>
                <span class="about">{{ t(`viewEditor.visibility.${choice}.about`) }}</span>
              </span>
            </label>
            <label class="check" :title="t('viewEditor.visibility.replayAbout')">
              <input v-model="spec.replay" type="checkbox" name="replay" />
              <span>{{ t('viewEditor.visibility.replay') }}</span>
            </label>
            <div v-if="teams" class="who" data-who>
              <p v-if="!teams.length">{{ t('viewEditor.visibility.noTeam') }}</p>
              <template v-else>
                <p>{{ t('viewEditor.visibility.teams', { n: teams.length }, teams.length) }}</p>
                <ul>
                  <li v-for="team of teams" :key="team.name" :data-team="team.name">
                    <strong>{{ team.name }}</strong>
                    {{ t(`viewEditor.visibility.levels.${team.access}`) }}
                    <span class="muted">({{ teamNote(team) }})</span>
                  </li>
                </ul>
              </template>
              <RouterLink v-if="session.user?.is_admin" :to="{ name: 'users' }">{{
                t('viewEditor.visibility.giveAccess')
              }}</RouterLink>
              <p v-else class="muted">{{ t('viewEditor.visibility.askAdmin') }}</p>
            </div>
          </fieldset>

          <fieldset>
            <legend>{{ t('viewEditor.persons.label') }}</legend>
            <HelpLink
              class="legend-help"
              guide="views"
              section="people-and-privacy"
              :topic="t('viewEditor.persons.label')"
            />
            <label v-for="choice of PERSONS" :key="choice" class="choice">
              <input v-model="spec.privacy.persons" type="radio" name="persons" :value="choice" />
              <span>
                <span class="name">{{ t(`viewEditor.persons.${choice}.name`) }}</span>
                <span class="about">{{ t(`viewEditor.persons.${choice}.about`) }}</span>
              </span>
            </label>
            <label v-if="spec.privacy.persons !== 'hidden'" class="count">
              <span>{{ t('viewEditor.persons.minCount') }}</span>
              <input
                v-model.number="spec.privacy.min_count"
                type="number"
                name="min-count"
                min="1"
                max="100"
                step="1"
                :aria-invalid="problemsOf('minCount').length ? 'true' : undefined"
                aria-describedby="min-count-help"
                @input="wrote('minCount')"
              />
              <span>{{ t('viewEditor.persons.people', {}, spec.privacy.min_count || 0) }}</span>
            </label>
            <p v-if="spec.privacy.persons !== 'hidden'" id="min-count-help" class="help">
              {{ t('viewEditor.persons.minCountHelp') }}
              <span v-for="p in problemsOf('minCount')" :key="p" class="problem">{{ p }}</span>
            </p>
            <label v-if="needsConfirm && session.user?.is_admin" class="check confirm">
              <input v-model="confirmPublic" type="checkbox" name="confirm-public" />
              <span>{{
                t('viewEditor.persons.confirmPublic', {
                  persons: t(`viewEditor.persons.${spec.privacy.persons}.name`),
                })
              }}</span>
            </label>
            <p v-else-if="needsConfirm" class="help">{{ t('viewEditor.persons.publicOnly') }}</p>
          </fieldset>
        </div>

        <!-- The rest, in sections to open. -->
        <details v-if="mapFloors.length" class="section" data-section="floors">
          <summary>
            <span class="name">{{ t('viewEditor.floors.label') }}</span>
            <span class="said">{{ said.floors }}</span>
          </summary>
          <p class="help">{{ t('viewEditor.floors.help') }}</p>
          <div class="checks">
            <label v-for="f in mapFloors" :key="`${f.map}/${f.floor}`" class="check">
              <input
                type="checkbox"
                :name="`floor-${f.floor}`"
                :checked="spec.floors.includes(f.floor)"
                @change="spec.floors = toggle(spec.floors, f.floor)"
              />
              <span>
                {{ floorName(f) }}
                <span class="muted">{{ maps.find((m) => m.slug === f.map)?.title ?? f.map }}</span>
              </span>
            </label>
          </div>
        </details>

        <details class="section" data-section="entities">
          <summary>
            <span class="name">{{ t('viewEditor.entities.label') }}</span>
            <span class="said">{{ said.entities }}</span>
          </summary>
          <HelpLink
            class="section-help"
            guide="views"
            section="view-definition"
            :topic="t('viewEditor.entities.label')"
          />
          <fieldset>
            <legend>{{ t('viewEditor.entities.kinds') }}</legend>
            <p class="help">{{ t('viewEditor.entities.kindsHelp') }}</p>
            <div class="checks">
              <label v-for="k in kinds" :key="k.kind" class="check">
                <input
                  type="checkbox"
                  name="kind"
                  :value="k.kind"
                  :checked="spec.filters.kinds.includes(k.kind)"
                  @change="spec.filters.kinds = toggle(spec.filters.kinds, k.kind)"
                />
                <span>
                  {{ k.names.join(' / ') }} <code class="muted">{{ k.kind }}</code>
                </span>
              </label>
            </div>
          </fieldset>
          <fieldset v-if="choices.zones.length">
            <legend>{{ t('viewEditor.entities.zones') }}</legend>
            <p class="help">{{ t('viewEditor.entities.zonesHelp') }}</p>
            <div class="checks">
              <label v-for="z in choices.zones" :key="z.id" class="check">
                <input
                  type="checkbox"
                  name="zone"
                  :value="z.id"
                  :checked="spec.filters.zones.includes(z.id)"
                  @change="spec.filters.zones = toggle(spec.filters.zones, z.id)"
                />
                <span>
                  {{ z.name ?? z.id }}
                  <code v-if="z.name" class="muted">{{ z.id }}</code>
                </span>
              </label>
            </div>
          </fieldset>
          <p v-else-if="reading" class="help">{{ t('viewEditor.reading') }}</p>
          <details class="advanced" :open="!!(otherKinds || otherZones || tags || where)">
            <summary>{{ t('viewEditor.advanced') }}</summary>
            <div class="fields">
              <label>
                {{ t('viewEditor.entities.otherKinds') }}
                <input v-model.lazy="otherKinds" name="kinds" placeholder="agv, forklift" />
              </label>
              <label>
                {{ t('viewEditor.entities.tags') }}
                <input v-model.lazy="tags" name="tags" placeholder="line-3" />
              </label>
              <label>
                {{ t('viewEditor.entities.otherZones') }}
                <input v-model.lazy="otherZones" name="zones" placeholder="picking-area" />
              </label>
              <label class="wide">
                {{ t('viewEditor.entities.where') }}
                <input
                  v-model.lazy="where"
                  name="where"
                  placeholder="status != 'offline'"
                  :aria-invalid="problemsOf('where').length ? 'true' : undefined"
                  @change="wrote('where')"
                />
                <span class="help">{{ t('viewEditor.entities.whereHelp') }}</span>
              </label>
            </div>
            <p class="help">{{ t('viewEditor.entities.listHelp') }}</p>
          </details>
        </details>

        <details class="section" data-section="layers">
          <summary>
            <span class="name">{{ t('viewEditor.layers.label') }}</span>
            <span class="said">{{ said.layers }}</span>
          </summary>
          <p v-if="!spec.maps.length" class="help">{{ t('viewEditor.layers.noMap') }}</p>
          <p v-else-if="reading && !choices.layers.length" class="help">
            {{ t('viewEditor.reading') }}
          </p>
          <template v-else>
            <p class="help">{{ t('viewEditor.layers.help') }}</p>
            <div class="checks">
              <label
                v-for="l in choices.layers"
                :key="l.layer"
                class="check"
                :title="
                  layerState(spec.layers, l) === 'locked'
                    ? t('viewEditor.layers.locked')
                    : undefined
                "
              >
                <input
                  type="checkbox"
                  name="layer"
                  :value="l.layer"
                  :checked="layerState(spec.layers, l) === 'shown'"
                  :disabled="layerState(spec.layers, l) === 'locked'"
                  @change="setLayer(l, ($event.target as HTMLInputElement).checked)"
                />
                <code>{{ l.layer }}</code>
              </label>
            </div>
          </template>
          <details
            class="advanced"
            :open="!!spec.layers.show.length || spec.layers.hide.some((p) => /[*?[]/.test(p))"
          >
            <summary>{{ t('viewEditor.layers.patterns') }}</summary>
            <div class="fields">
              <label>
                {{ t('viewEditor.layers.show') }}
                <input
                  v-model.lazy="shownPatterns"
                  name="show"
                  :placeholder="t('viewEditor.layers.showPlaceholder')"
                />
              </label>
              <label>
                {{ t('viewEditor.layers.hide') }}
                <input v-model.lazy="hiddenPatterns" name="hide" placeholder="anchors" />
              </label>
            </div>
            <p class="help">{{ t('viewEditor.layers.patternsHelp') }}</p>
          </details>
        </details>

        <details class="section" data-section="opening" @toggle="sectionToggled">
          <summary>
            <span class="name">{{ t('viewEditor.opening.label') }}</span>
            <span class="said">{{ said.opening }}</span>
          </summary>
          <HelpLink
            class="section-help"
            guide="views"
            section="view-definition"
            :topic="t('viewEditor.opening.label')"
          />
          <fieldset class="row">
            <legend>{{ t('viewEditor.opening.mode') }}</legend>
            <label class="check">
              <input v-model="spec.mode" type="radio" name="mode" value="2d" />
              <span>{{ t('viewEditor.opening.in2d') }}</span>
            </label>
            <label class="check">
              <input v-model="spec.mode" type="radio" name="mode" value="3d" />
              <span>{{ t('viewEditor.opening.in3d') }}</span>
            </label>
          </fieldset>
          <p v-if="spec.layout" class="layout-note">
            {{
              t(
                'viewEditor.opening.layout',
                { n: spec.layout.windows.length },
                spec.layout.windows.length,
              )
            }}
            <button type="button" name="clear-layout" @click="spec.layout = null">
              {{ t('viewEditor.opening.clearLayout') }}
            </button>
          </p>
          <div class="actions">
            <label class="field">
              {{ t('viewEditor.opening.floor') }}
              <select v-model="previewFloor" name="preview-floor">
                <option v-for="f in viewFloors" :key="`${f.map}/${f.floor}`" :value="f.floor">
                  {{ floorName(f) }}
                </option>
              </select>
            </label>
            <button type="button" :disabled="!previewScene" @click="useCamera">
              {{ t('viewEditor.opening.useCamera') }}
            </button>
            <button type="button" :disabled="!spec.camera" @click="spec.camera = null">
              {{ t('viewEditor.opening.fit') }}
            </button>
            <span class="muted">{{ cameraSaid }}</span>
          </div>
          <ScenePreview
            v-if="opening && previewScene"
            ref="preview"
            :scene="previewScene"
            :layers="spec.layers"
            :camera="spec.camera"
            :mode="spec.mode"
            :walls="spec.walls"
          />
          <p v-else-if="!previewScene" class="help">{{ t('viewEditor.opening.noPreview') }}</p>
        </details>

        <details class="section" data-section="walls">
          <summary>
            <span class="name">{{ t('viewEditor.walls.label') }}</span>
            <span class="said">{{ said.walls }}</span>
          </summary>
          <HelpLink
            class="section-help"
            guide="engine-3d"
            section="in-the-web-client"
            :topic="t('viewEditor.walls.label')"
          />
          <fieldset>
            <legend class="visually-hidden">{{ t('viewEditor.walls.label') }}</legend>
            <label v-for="mode of WALLS" :key="mode" class="check">
              <input v-model="spec.walls.mode" type="radio" name="walls-mode" :value="mode" />
              <span>{{ t(`viewEditor.walls.modes.${mode}`) }}</span>
            </label>
          </fieldset>
          <label class="check">
            <input v-model="spec.walls.locked" type="checkbox" name="walls-locked" />
            <span>{{ t('viewEditor.walls.locked') }}</span>
          </label>
          <label class="count">
            <span>{{ t('viewEditor.walls.plinth') }}</span>
            <input
              v-model.number="spec.walls.plinth"
              type="number"
              name="walls-plinth"
              min="0.05"
              max="2"
              step="0.05"
              :aria-invalid="problemsOf('plinth').length ? 'true' : undefined"
              @input="wrote('plinth')"
            />
            <span>m</span>
          </label>
          <p class="help">
            {{ t('viewEditor.walls.plinthHelp') }}
            <span v-for="p in problemsOf('plinth')" :key="p" class="problem">{{ p }}</span>
          </p>
        </details>

        <details class="section" data-section="search">
          <summary>
            <span class="name">{{ t('viewEditor.search.label') }}</span>
            <span class="said">{{ said.search }}</span>
          </summary>
          <HelpLink
            class="section-help"
            guide="views"
            section="search"
            :topic="t('viewEditor.search.label')"
          />
          <label class="check">
            <input v-model="spec.search.entities" type="checkbox" name="search-entities" />
            <span>{{ t('viewEditor.search.entities') }}</span>
          </label>
          <label class="check">
            <input v-model="spec.search.locations" type="checkbox" name="search-locations" />
            <span>{{ t('viewEditor.search.locations') }}</span>
          </label>
          <label class="field articles">
            {{ t('viewEditor.search.articles') }}
            <select
              name="search-articles"
              :value="articleSource"
              @change="setArticleSource(($event.target as HTMLSelectElement).value)"
            >
              <option value="none">{{ t('viewEditor.search.articlesNone') }}</option>
              <option value="state">{{ t('viewEditor.search.articlesState') }}</option>
              <option value="integration">{{ t('viewEditor.search.articlesIntegration') }}</option>
            </select>
          </label>
          <div v-if="spec.search.articles && articleSource === 'integration'" class="fields">
            <label>
              {{ t('viewEditor.search.integration') }}
              <input
                v-model.trim="spec.search.articles.integration"
                name="search-integration"
                placeholder="wms-find"
              />
              <span class="help">{{ t('viewEditor.search.integrationHelp') }}</span>
            </label>
            <label>
              {{ t('viewEditor.search.param') }}
              <input v-model.trim="spec.search.articles.param" name="search-param" />
              <span class="help">{{ t('viewEditor.search.paramHelp') }}</span>
            </label>
            <label>
              {{ t('viewEditor.search.result') }}
              <input v-model.trim="spec.search.articles.result" name="search-result" />
              <span class="help">{{ t('viewEditor.search.resultHelp') }}</span>
            </label>
          </div>
          <label class="check">
            <input v-model="spec.locations" type="checkbox" name="locations" />
            <span>{{ t('viewEditor.search.showLocations') }}</span>
          </label>
        </details>

        <details class="section" data-section="agent">
          <summary>
            <span class="name">{{ t('viewEditor.agent.label') }}</span>
            <span class="said">{{ said.agent }}</span>
          </summary>
          <HelpLink
            class="section-help"
            guide="agent"
            section="asking-about-a-live-view"
            :topic="t('viewEditor.agent.label')"
          />
          <label class="check">
            <input v-model="spec.agent" type="checkbox" name="agent" />
            <span>
              {{ t('viewEditor.agent.ask') }}
              <span class="about">{{ t('viewEditor.agent.askAbout') }}</span>
            </span>
          </label>
          <label class="check nested">
            <input
              v-model="spec.agent_actions"
              type="checkbox"
              name="agent-actions"
              :disabled="!spec.agent"
            />
            <span>
              {{ t('viewEditor.agent.actions') }}
              <span class="about">{{ t('viewEditor.agent.actionsAbout') }}</span>
            </span>
          </label>
        </details>
      </form>

      <div v-else>
        <textarea
          v-model="yamlText"
          class="code"
          name="yaml"
          spellcheck="false"
          :aria-label="t('viewEditor.tabs.yaml')"
          @input="fromYaml"
        />
        <p v-if="yamlError" class="error">{{ yamlError }}</p>
      </div>

      <ul
        v-if="general.length"
        class="problems general"
        tabindex="-1"
        :aria-label="t('viewEditor.problems.label')"
      >
        <li v-for="p in general" :key="p">{{ p }}</li>
      </ul>
      <p v-else-if="checked && (touched.size || editing)" class="ok check-ok" role="status">
        {{ t('viewEditor.valid') }}
      </p>

      <div class="actions">
        <button class="primary" type="button" name="save" :disabled="busy" @click="save">
          {{ editing ? t('viewEditor.save') : t('viewEditor.create') }}
        </button>
        <RouterLink v-if="editing" :to="{ name: 'view', params: { viewId: editing } }">{{
          t('viewEditor.open')
        }}</RouterLink>
        <span class="spacer" />
        <button v-if="canDelete" class="danger" type="button" @click="remove">
          {{ t('viewEditor.delete') }}
        </button>
      </div>
    </section>

    <ShareLinks
      v-if="editing && info?.access === 'admin'"
      :slug="editing"
      :public="info.visibility === 'public'"
    />
  </main>
</template>

<style scoped>
.essentials {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}

fieldset {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  margin: 0;
  padding: 0;
  border: 0;
}

/* A fieldset's «?», under its legend; a section's, at the right of what it opens on. */
.legend-help {
  align-self: flex-start;
}

.section > .section-help {
  float: right;
}

fieldset.row {
  flex-direction: row;
  flex-wrap: wrap;
  gap: 0.25rem 1rem;
}

legend {
  margin-bottom: 0.25rem;
  padding: 0;
  font-weight: 600;
  font-size: 0.95rem;
}

.field {
  max-width: 32rem;
}

/* A box and its words side by side, a target of 24 px at least (WCAG 2.5.8). */
.check {
  display: flex;
  gap: 0.5rem;
  align-items: flex-start;
  min-height: 24px;
  font-size: 0.9rem;
  cursor: pointer;
}

.check input,
.choice input {
  flex: none;
  width: 18px;
  height: 18px;
  margin: 2px 0 0;
}

.check:has(input:disabled) {
  color: var(--fm-muted);
  cursor: default;
}

.check.nested {
  margin-left: 1.6rem;
}

.checks {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(14rem, 1fr));
  gap: 0.25rem 1rem;
}

/* Who sees the view: its teams, under the choice. */
.who {
  margin-top: 0.5rem;
  padding: 0.4rem 0.6rem;
  border-left: 3px solid var(--fm-border);
  font-size: 0.85rem;
}

.who p {
  margin: 0.2rem 0;
}

.who ul {
  margin: 0.2rem 0 0.4rem;
  padding-left: 1.1rem;
}

.who a {
  display: inline-block;
  min-height: 24px;
  line-height: 24px;
}

.choice {
  display: flex;
  gap: 0.6rem;
  align-items: flex-start;
  max-width: 40rem;
  padding: 0.5rem 0.75rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  cursor: pointer;
}

.choice:has(input:checked) {
  border-color: var(--fm-accent);
}

.choice > span,
.check > span {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.name {
  font-weight: 600;
}

.about,
.help,
.address,
.said {
  color: var(--fm-muted);
  font-size: 0.85rem;
  font-weight: normal;
}

.help,
.address {
  margin: 0;
}

.address code {
  margin: 0 0.25rem;
  color: var(--fm-fg);
}

.count {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: center;
  font-size: 0.9rem;
}

.count input {
  width: 5rem;
}

.problems-at,
.problem {
  display: block;
  margin: 0;
  color: var(--fm-error);
  font-size: 0.85rem;
}

.section {
  margin-top: 0.75rem;
  padding: 0 0.75rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
}

.section[open] {
  padding-bottom: 0.75rem;
}

.section > summary {
  display: flex;
  flex-wrap: wrap;
  gap: 0.25rem 0.75rem;
  align-items: baseline;
  min-height: 24px;
  padding: 0.6rem 0;
  cursor: pointer;
}

.section[open] > summary {
  margin-bottom: 0.25rem;
}

.section > * + :not(summary) {
  margin-top: 0.6rem;
}

.advanced {
  margin-top: 0.75rem;
}

.advanced > summary {
  min-height: 24px;
  color: var(--fm-accent);
  font-size: 0.9rem;
  cursor: pointer;
}

.advanced > .fields {
  margin-top: 0.5rem;
}

.wide {
  grid-column: 1 / -1;
}

.link {
  min-height: 24px;
  padding: 0;
  border: 0;
  background: none;
  color: var(--fm-accent);
  text-decoration: underline;
  cursor: pointer;
}

.tabs {
  margin: 0 0 0.75rem;
}

.check-ok {
  margin: 0.75rem 0 0;
  font-size: 0.85rem;
}

.spacer {
  flex: 1;
}

.actions a {
  display: inline-flex;
  align-items: center;
  min-height: 24px;
}

.unpublished ul {
  margin: 0.25rem 0 0;
  padding-left: 1.2rem;
  color: var(--fm-muted);
  font-size: 0.85rem;
}
</style>
