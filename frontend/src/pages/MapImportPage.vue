<script setup lang="ts">
/**
 * The import assistant (ADR-0057): from a DXF or DWG file of the draft to a floor of the
 * map without writing YAML, in four steps: the drawing read; where it stands; what to keep
 * of it (what CAD hides, layers, blocks, a crop); the draft written and built. Then the
 * floor is opened in the editor, or the map published, from here. How far to lighten the
 * drawing and an estimate against what the editor draws fluidly are other choices, open by
 * themselves when the drawing is heavy. What each action did, or why it failed, is said
 * under its button.
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { phraseText } from '@/lib/phrases'
import { useRoute } from 'vue-router'

import { ApiError } from '@/api/http'
import {
  analyseFile,
  buildDraft,
  checkDraft,
  estimateSource,
  fetchMap,
  fetchMapScene,
  openDraft,
  publishMap,
  saveManifest,
} from '@/api/maps'
import DrawingOverview from '@/components/DrawingOverview.vue'
import HelpLink from '@/components/HelpLink.vue'
import ScenePreview from '@/components/ScenePreview.vue'
import type {
  BuildReport,
  DraftInfo,
  DrawingAnalysis,
  DrawingBox,
  DrawingEstimate,
  FloorScene,
  Issue,
  LayerFacts,
  MapInfo,
} from '@floormesh/contracts'
import { toYaml, validate } from '@/lib/documents'
import {
  BUDGET,
  UNIT_METERS,
  aciColor,
  choicesFrom,
  defaultChoices,
  drawsEveryLayer,
  keptLayers,
  northFromPoints,
  siteNorth,
  sourceFrom,
  sourceOf,
  weight,
  withSource,
  type BlockAction,
  type ImportChoices,
  type LengthUnit,
} from '@/lib/drawing-import'
import { floorsOf } from '@/lib/floors'
import { formatNumber } from '@/lib/format'
import { usePageSubject } from '@/lib/page-title'

/** The actions whose outcome is said under their button; `open`, at the top. */
type At = 'open' | 'read' | 'estimate' | 'write' | 'publish'
interface Outcome {
  at: At
  kind: 'working' | 'ok' | 'error'
  text: string
  /** For a build's error, the step that likely fixes it. */
  fix?: 'where' | 'keep' | null
}

const { t } = useI18n()
const route = useRoute()
const slug = computed(() => String(route.params.slug))

const map = ref<MapInfo | null>(null)
usePageSubject(() => map.value?.title)
const draft = ref<DraftInfo | null>(null)
/** From a link, a new map's above all: the drawing, the floor it makes, its name. */
const asked = (key: string) => (typeof route.query[key] === 'string' ? route.query[key] : '')
const file = ref(asked('file'))
const floor = ref(asked('floor'))
const floorName = ref(asked('name'))
const analysis = ref<DrawingAnalysis | null>(null)
const choices = ref<ImportChoices | null>(null)
const unknown = ref<string[]>([])
const estimate = ref<DrawingEstimate | null>(null)
const estimatedFor = ref('')
const drawEvery = ref(true)
const layerQuery = ref('')
const arrow = ref({ tail: [0, 0] as [number, number], head: [0, 1000] as [number, number] })
const report = ref<BuildReport | null>(null)
const scene = ref<FloorScene | null>(null)
const outcome = ref<Outcome | null>(null)
const issues = ref<Issue[] | null>(null)
const published = ref(false)
const othersOpen = ref(false)

const UNITS: LengthUnit[] = ['mm', 'cm', 'm', 'in', 'ft']
const CORNERS = ['min', 'max'] as const
const ACTIONS: BlockAction[] = ['explode', 'footprint', 'point', 'drop']
const LEFT_OUT = [
  'layer_off',
  'layer_frozen',
  'invisible',
  'layer_excluded',
  'block_dropped',
  'outside_crop',
  'under_min_size',
] as const

const working = computed(() => outcome.value?.kind === 'working')
const said = (at: At) => (outcome.value?.at === at ? outcome.value : null)

const drawings = computed(
  () => draft.value?.files.filter((f) => /\.(dxf|dwg)$/i.test(f.path)).map((f) => f.path) ?? [],
)
const draftFloors = computed(() => floorsOf(draft.value?.manifest))
const floors = computed(() => draft.value?.version.floors ?? [])
const newFloor = computed(() => !!floor.value && !floors.value.includes(floor.value))
const manifest = computed(() => (draft.value?.manifest ?? null) as Record<string, unknown> | null)
const manifestNorth = computed(() =>
  typeof manifest.value?.north === 'number' ? manifest.value.north : null,
)
const metres = computed(() => UNIT_METERS[choices.value?.units ?? 'm'])

const source = computed(() =>
  choices.value && analysis.value ? sourceFrom(choices.value, analysis.value) : null,
)
const sourceKey = computed(() => JSON.stringify(source.value))
const nextManifest = computed(() =>
  source.value && floor.value
    ? withSource(
        manifest.value,
        { id: slug.value, title: map.value?.title ?? slug.value },
        { id: floor.value, name: floorName.value || undefined },
        source.value,
        drawEvery.value,
        siteNorth(choices.value!),
      )
    : null,
)
const problems = computed(() =>
  nextManifest.value ? validate('SiteManifest', nextManifest.value) : [],
)
const stale = computed(() => !!estimate.value && estimatedFor.value !== sourceKey.value)
const verdict = computed(() => (estimate.value ? weight(estimate.value) : null))

const total = (layer: LayerFacts) =>
  Object.values(layer.entities).reduce<number>((a, n) => a + (n ?? 0), 0)
const kept = computed(() => {
  const names = new Set(
    analysis.value && choices.value
      ? keptLayers(analysis.value.layers, choices.value).map((l) => l.name)
      : [],
  )
  return (name: string) => names.has(name)
})
/** The layers, the heaviest first: those a plant's drawing is too heavy with. */
const layers = computed(() => {
  const query = layerQuery.value.trim().toLowerCase()
  return [...(analysis.value?.layers ?? [])]
    .filter((l) => !query || l.name.toLowerCase().includes(query))
    .sort((a, b) => total(b) - total(a) || a.name.localeCompare(b.name))
})
const overview = computed(() =>
  (analysis.value?.layers ?? []).map((l) => ({
    name: l.name,
    color: l.color,
    extents: l.extents ?? null,
    kept: kept.value(l.name),
  })),
)
/** A drawing with more entities than the editor draws primitives: worth lightening. */
const heavy = computed(
  () => (analysis.value?.layers ?? []).reduce((sum, l) => sum + total(l), 0) > BUDGET.primitives,
)

function size(box: DrawingBox | null | undefined): string {
  if (!box) return '—'
  const w = (box.max[0] - box.min[0]) * metres.value
  const h = (box.max[1] - box.min[1]) * metres.value
  return t('import.size', {
    width: formatNumber(w, { maximumFractionDigits: 1 }),
    depth: formatNumber(h, { maximumFractionDigits: 1 }),
  })
}
const breakdown = (layer: LayerFacts) =>
  Object.entries(layer.entities)
    .map(([kind, n]) => `${n} ${kind}`)
    .join(', ')
const megabytes = (bytes: number) =>
  t('import.megabytes', { n: formatNumber(bytes / 1024 / 1024, { maximumFractionDigits: 1 }) })
const leftOut = (skipped: Record<string, number | undefined>) =>
  Object.entries(skipped)
    .map(([why, n]) =>
      (LEFT_OUT as readonly string[]).includes(why)
        ? t(`mapPage.leftOut.${why as (typeof LEFT_OUT)[number]}`, { n })
        : `${n} ${why}`,
    )
    .join(', ') || t('import.nothing')
const primitivesOf = (primitives: Record<string, number | undefined>) =>
  Object.values(primitives).reduce<number>((a, n) => a + (n ?? 0), 0)

/** The step a build's error is likely about, to link it. */
function fixOf(text: string): Outcome['fix'] {
  if (/unit|scale|offset|rotation|north/i.test(text)) return 'where'
  if (/layer|block|crop|rule/i.test(text)) return 'keep'
  return null
}

async function run(
  at: At,
  doing: string,
  action: () => Promise<void>,
  done?: () => string,
): Promise<void> {
  outcome.value = { at, kind: 'working', text: doing }
  try {
    await action()
    outcome.value = done ? { at, kind: 'ok', text: done() } : null
  } catch (failure) {
    const text = failure instanceof ApiError ? failure.message : String(failure)
    outcome.value = { at, kind: 'error', text, fix: at === 'write' ? fixOf(text) : null }
  }
}

const read = () =>
  run('read', t('import.drawing.reading'), async () => {
    analysis.value = await analyseFile(slug.value, file.value)
    const existing = floor.value ? sourceOf(manifest.value, floor.value, file.value) : null
    if (existing) {
      const back = choicesFrom(existing, analysis.value, manifestNorth.value)
      choices.value = back.choices
      unknown.value = back.unknown
    } else {
      choices.value = { ...defaultChoices(analysis.value), north: manifestNorth.value }
      unknown.value = []
    }
    drawEvery.value = true
    estimate.value = null
    report.value = null
    published.value = false
    othersOpen.value = heavy.value
  })

function setNorth(value: string): void {
  if (choices.value) choices.value.north = value.trim() === '' ? null : Number(value)
}
function northFromArrow(): void {
  if (choices.value) choices.value.north = northFromPoints(arrow.value.tail, arrow.value.head)
}

function keep(name: string, yes: boolean): void {
  if (!choices.value) return
  const out = choices.value.leftOut.filter((n) => n !== name)
  choices.value.leftOut = yes ? out : [...out, name]
}
function keepAll(): void {
  if (choices.value) choices.value.leftOut = []
}
function leaveOutListed(): void {
  if (!choices.value) return
  const listed = layers.value.filter((l) => l.state === 'shown').map((l) => l.name)
  choices.value.leftOut = [...new Set([...choices.value.leftOut, ...listed])]
}
function setAction(name: string, action: BlockAction): void {
  if (choices.value) choices.value.blocks = { ...choices.value.blocks, [name]: action }
}
function setCrop(crop: DrawingBox | null): void {
  if (choices.value) choices.value.crop = crop
}
function setCropAt(corner: 'min' | 'max', axis: 0 | 1, value: number): void {
  const crop = choices.value?.crop
  if (!crop || !Number.isFinite(value)) return
  const next: DrawingBox = { min: [...crop.min], max: [...crop.max] }
  next[corner][axis] = value
  setCrop(next)
}

const estimateNow = () =>
  run('estimate', t('import.estimate.working'), async () => {
    const asked = sourceKey.value
    estimate.value = await estimateSource(slug.value, source.value!)
    estimatedFor.value = asked
  })

const write = () =>
  run(
    'write',
    t('import.write.working'),
    async () => {
      draft.value = await saveManifest(slug.value, toYaml(nextManifest.value), draft.value?.etag)
      report.value = await buildDraft(slug.value)
      scene.value = await fetchMapScene(slug.value, floor.value, true).catch(() => null)
      issues.value = null
      published.value = false
    },
    () => t('import.write.done'),
  )

/** Published from here, after the checks, as from the map's page. */
const publish = () =>
  window.confirm(t('mapPage.publish.ask')) &&
  run(
    'publish',
    t('import.publish.working'),
    async () => {
      const check = await checkDraft(slug.value)
      issues.value = check.issues
      const warnings = check.issues.filter((i) => i.severity === 'warning').length
      if (!check.ok) throw new Error(t('import.publish.errors'))
      if (warnings && !window.confirm(t('mapPage.publish.warnings', { n: warnings }, warnings)))
        throw new Error(t('import.publish.notYet'))
      map.value = await publishMap(slug.value)
      issues.value = null
      published.value = true
    },
    () => t('mapPage.publish.done'),
  )

/** A floor's name, from the draft when it has one. */
const nameOf = (id: string) => draftFloors.value.find((f) => f.id === id)?.name ?? id

onMounted(async () => {
  await run('open', t('import.opening'), async () => {
    map.value = await fetchMap(slug.value)
    draft.value = await openDraft(slug.value)
    if (!file.value) file.value = drawings.value[0] ?? ''
    if (!floor.value) floor.value = floors.value[0] ?? ''
  })
  // A new map's drawing, just uploaded: read at once, nothing else to choose before.
  if (route.query.read === '1' && draft.value && drawings.value.includes(file.value)) await read()
})
</script>

<template>
  <main class="page import">
    <div class="section-head">
      <h1>
        {{ t('import.title') }}
        <span v-if="map" class="muted"
          >{{ ' · '
          }}<RouterLink :to="{ name: 'map', params: { slug } }">{{ map.title }}</RouterLink></span
        >
      </h1>
      <HelpLink
        guide="cad-plans"
        section="2-tell-the-drawing-what-to-keep-the-import-assistant"
        :topic="t('import.title')"
      />
    </div>
    <p class="muted">{{ t('import.intro') }}</p>
    <p
      v-if="said('open')"
      :class="said('open')!.kind"
      :role="said('open')!.kind === 'error' ? 'alert' : 'status'"
    >
      {{ said('open')!.text }}
    </p>

    <section class="card step" aria-labelledby="import-drawing">
      <div class="section-head">
        <h2 id="import-drawing">
          <span class="number" aria-hidden="true">1</span>{{ t('import.drawing.title') }}
        </h2>
        <HelpLink
          guide="cad-plans"
          section="1-upload-the-drawing"
          :topic="t('import.drawing.title')"
        />
      </div>
      <p v-if="draft && !drawings.length" class="muted">{{ t('import.drawing.none') }}</p>
      <div class="fields">
        <label>
          {{ t('import.drawing.file') }}
          <select v-model="file" name="drawing">
            <option v-for="path in drawings" :key="path" :value="path">{{ path }}</option>
          </select>
        </label>
        <label>
          {{ t('import.drawing.floor') }}
          <input
            v-model.trim="floor"
            name="floor"
            list="import-floors"
            :placeholder="`${slug}-g`"
            aria-describedby="import-floor-help"
          />
          <datalist id="import-floors">
            <option v-for="f in floors" :key="f" :value="f">{{ nameOf(f) }}</option>
          </datalist>
          <span id="import-floor-help" class="help">{{
            newFloor ? t('import.drawing.newFloor') : t('import.drawing.floorHelp')
          }}</span>
        </label>
        <label v-if="newFloor">
          {{ t('import.drawing.floorName') }}
          <input v-model="floorName" name="floor-name" :placeholder="t('mapNew.groundFloor')" />
        </label>
      </div>
      <div class="actions">
        <button class="primary" type="button" :disabled="working || !file" @click="read">
          {{ t('import.drawing.read') }}
        </button>
      </div>
      <p
        v-if="said('read')"
        :class="said('read')!.kind"
        :role="said('read')!.kind === 'error' ? 'alert' : 'status'"
      >
        {{ said('read')!.text }}
      </p>
      <p v-if="analysis" class="muted summary">
        {{
          t('import.drawing.summary', {
            version: analysis.version,
            layers: analysis.layers.length,
            blocks: analysis.blocks.length,
            size: size(analysis.extents),
          })
        }}
        {{
          analysis.units
            ? t('import.drawing.units', { units: analysis.units })
            : t('import.drawing.noUnits')
        }}
      </p>
      <ul v-if="analysis?.warnings.length" class="problems">
        <li v-for="w in analysis.warnings" :key="w">{{ w }}</li>
      </ul>
      <p v-if="unknown.length" class="warning">
        {{ t('import.drawing.unknown', { rules: unknown.join('; ') }) }}
      </p>
    </section>

    <template v-if="analysis && choices">
      <section id="import-where" class="card step" aria-labelledby="import-where-title">
        <div class="section-head">
          <h2 id="import-where-title">
            <span class="number" aria-hidden="true">2</span>{{ t('import.where.title') }}
          </h2>
          <HelpLink
            guide="maps"
            section="placing-a-drawing-on-the-site"
            :topic="t('import.where.title')"
          />
        </div>
        <div class="fields">
          <label>
            {{ t('import.where.units') }}
            <select v-model="choices.units" name="units">
              <option v-for="u in UNITS" :key="u" :value="u">{{ u }}</option>
            </select>
          </label>
          <label>
            {{ t('import.where.originX') }}
            <input v-model.number="choices.offset[0]" name="offset-x" type="number" />
          </label>
          <label>
            {{ t('import.where.originY') }}
            <input v-model.number="choices.offset[1]" name="offset-y" type="number" />
          </label>
          <label>
            {{ t('import.where.rotation') }}
            <input v-model.number="choices.rotation" name="rotation" type="number" step="0.01" />
          </label>
          <label>
            {{ t('import.where.north') }}
            <input
              :value="choices.north ?? ''"
              name="north"
              type="number"
              step="0.01"
              :placeholder="t('import.where.northUnknown')"
              @change="setNorth(($event.target as HTMLInputElement).value)"
            />
          </label>
        </div>
        <details class="arrow">
          <summary>{{ t('import.where.arrow') }}</summary>
          <div class="fields">
            <label>
              {{ t('import.where.tailX') }}
              <input v-model.number="arrow.tail[0]" name="arrow-tail-x" type="number" />
            </label>
            <label>
              {{ t('import.where.tailY') }}
              <input v-model.number="arrow.tail[1]" name="arrow-tail-y" type="number" />
            </label>
            <label>
              {{ t('import.where.headX') }}
              <input v-model.number="arrow.head[0]" name="arrow-head-x" type="number" />
            </label>
            <label>
              {{ t('import.where.headY') }}
              <input v-model.number="arrow.head[1]" name="arrow-head-y" type="number" />
            </label>
          </div>
          <div class="actions">
            <button type="button" name="north-from-arrow" @click="northFromArrow">
              {{ t('import.where.fromArrow') }}
            </button>
            <span class="muted">{{ t('import.where.arrowUnits', { units: choices.units }) }}</span>
          </div>
        </details>
        <p class="muted">
          {{
            siteNorth(choices) === null
              ? t('import.where.noCompass')
              : t('import.where.compass', { angle: siteNorth(choices) })
          }}
        </p>
      </section>

      <section id="import-keep" class="card step" aria-labelledby="import-keep-title">
        <div class="section-head">
          <h2 id="import-keep-title">
            <span class="number" aria-hidden="true">3</span>{{ t('import.keep.title') }}
          </h2>
          <HelpLink
            guide="maps"
            section="what-a-drawing-leaves-out"
            :topic="t('import.keep.title')"
          />
        </div>

        <h3>{{ t('import.keep.layers') }}</h3>
        <label class="check">
          <input v-model="choices.skipHidden" name="skip-hidden" type="checkbox" />
          {{ t('import.keep.skipHidden') }}
        </label>
        <div class="actions">
          <input
            v-model="layerQuery"
            name="layer-query"
            :placeholder="t('import.keep.find')"
            :aria-label="t('import.keep.find')"
          />
          <button type="button" @click="keepAll">{{ t('import.keep.keepAll') }}</button>
          <button type="button" @click="leaveOutListed">{{ t('import.keep.leaveListed') }}</button>
        </div>
        <div class="scroll">
          <table class="list-table layers">
            <thead>
              <tr>
                <th>{{ t('import.keep.keep') }}</th>
                <th>{{ t('import.keep.layer') }}</th>
                <th>{{ t('import.keep.inCad') }}</th>
                <th>{{ t('import.keep.entities') }}</th>
                <th>{{ t('import.keep.blocks') }}</th>
                <th>{{ t('import.keep.extent') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="l in layers"
                :key="l.name"
                :data-layer="l.name"
                :class="{ out: !kept(l.name) }"
              >
                <td>
                  <input
                    type="checkbox"
                    :checked="kept(l.name)"
                    :disabled="choices.skipHidden && l.state !== 'shown'"
                    :aria-label="t('import.keep.keepLayer', { layer: l.name })"
                    @change="keep(l.name, ($event.target as HTMLInputElement).checked)"
                  />
                </td>
                <td>
                  <span class="swatch" :style="{ background: aciColor(l.color) }" />
                  {{ l.name }}
                </td>
                <td :class="{ muted: l.state === 'shown' }">
                  {{ t(`import.keep.states.${l.state}`) }}
                </td>
                <td :title="breakdown(l)">{{ formatNumber(total(l)) }}</td>
                <td>{{ l.references || '—' }}</td>
                <td class="muted">{{ size(l.extents) }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <template v-if="analysis.blocks.length">
          <h3>{{ t('import.keep.blocksTitle') }}</h3>
          <p class="muted">{{ t('import.keep.blocksAbout') }}</p>
          <div class="scroll">
            <table class="list-table blocks">
              <thead>
                <tr>
                  <th>{{ t('import.keep.block') }}</th>
                  <th>{{ t('import.keep.placed') }}</th>
                  <th>{{ t('import.keep.entitiesEach') }}</th>
                  <th>{{ t('import.keep.blockSize') }}</th>
                  <th>{{ t('import.keep.becomes') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="b in analysis.blocks" :key="b.name" :data-block="b.name">
                  <td>{{ b.name }}</td>
                  <td>{{ formatNumber(b.references) }}</td>
                  <td>{{ formatNumber(b.entities) }}</td>
                  <td class="muted">
                    {{
                      b.size
                        ? t('import.size', {
                            width: formatNumber(b.size[0] * metres, { maximumFractionDigits: 2 }),
                            depth: formatNumber(b.size[1] * metres, { maximumFractionDigits: 2 }),
                          })
                        : '—'
                    }}
                  </td>
                  <td>
                    <select
                      :value="choices.blocks[b.name] ?? 'explode'"
                      :aria-label="t('import.keep.becomesLabel', { block: b.name })"
                      @change="
                        setAction(b.name, ($event.target as HTMLSelectElement).value as BlockAction)
                      "
                    >
                      <option v-for="a in ACTIONS" :key="a" :value="a">
                        {{ t(`import.keep.actions.${a}`) }}
                      </option>
                    </select>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>

        <h3>{{ t('import.keep.cropTitle') }}</h3>
        <p class="muted">{{ t('import.keep.cropAbout', { units: choices.units }) }}</p>
        <DrawingOverview
          :extents="analysis.extents ?? null"
          :layers="overview"
          :crop="choices.crop"
          @update:crop="setCrop"
        />
        <div v-if="choices.crop" class="fields crop">
          <label v-for="c in CORNERS" :key="c + 'x'">
            {{ t(`import.keep.corner.${c}`, { axis: 'x' }) }}
            <input
              :value="choices.crop[c][0]"
              :name="`crop-${c}-x`"
              type="number"
              @change="setCropAt(c, 0, Number(($event.target as HTMLInputElement).value))"
            />
          </label>
          <label v-for="c in CORNERS" :key="c + 'y'">
            {{ t(`import.keep.corner.${c}`, { axis: 'y' }) }}
            <input
              :value="choices.crop[c][1]"
              :name="`crop-${c}-y`"
              type="number"
              @change="setCropAt(c, 1, Number(($event.target as HTMLInputElement).value))"
            />
          </label>
        </div>
        <div class="actions">
          <span class="muted">{{
            choices.crop
              ? t('import.keep.keeping', { size: size(choices.crop) })
              : t('import.keep.allOfIt')
          }}</span>
          <button v-if="choices.crop" type="button" @click="setCrop(null)">
            {{ t('import.keep.keepAllOfIt') }}
          </button>
        </div>
      </section>

      <details
        class="card others"
        :open="othersOpen"
        @toggle="othersOpen = ($event.target as HTMLDetailsElement).open"
      >
        <summary>
          {{ t('import.others.title') }}
          <span v-if="heavy" class="warning">{{ t('import.others.heavy') }}</span>
        </summary>
        <h3>{{ t('import.others.lighten') }}</h3>
        <div class="fields">
          <label class="check">
            <input v-model="choices.merge" name="merge" type="checkbox" />
            {{ t('import.others.merge') }}
          </label>
          <label>
            {{ t('import.others.simplify') }}
            <input v-model.number="choices.simplifyMm" name="simplify" type="number" min="0" />
          </label>
          <label>
            {{ t('import.others.minSize') }}
            <input v-model.number="choices.minSizeCm" name="min-size" type="number" min="0" />
          </label>
        </div>

        <div class="section-head">
          <h3>{{ t('import.estimate.title') }}</h3>
          <HelpLink guide="cad-plans" section="large-plans" :topic="t('import.estimate.title')" />
        </div>
        <p class="muted">
          {{
            t('import.estimate.about', {
              primitives: formatNumber(BUDGET.primitives),
              size: megabytes(BUDGET.sceneBytes),
            })
          }}
        </p>
        <div class="actions">
          <button type="button" name="estimate" :disabled="working || !source" @click="estimateNow">
            {{ t('import.estimate.button') }}
          </button>
          <span v-if="stale" class="warning">{{ t('import.estimate.stale') }}</span>
        </div>
        <p
          v-if="said('estimate')"
          :class="said('estimate')!.kind"
          :role="said('estimate')!.kind === 'error' ? 'alert' : 'status'"
        >
          {{ said('estimate')!.text }}
        </p>
        <dl v-if="estimate" class="estimate" :class="verdict ?? ''">
          <dt>{{ t('import.estimate.primitives') }}</dt>
          <dd>{{ formatNumber(estimate.primitives) }}</dd>
          <dt>{{ t('import.estimate.scene') }}</dt>
          <dd>
            {{
              t('import.estimate.sceneSize', {
                size: megabytes(estimate.scene_bytes),
                vertices: formatNumber(estimate.vertices),
              })
            }}
          </dd>
          <dt>{{ t('import.estimate.leftOut') }}</dt>
          <dd>{{ leftOut(estimate.skipped) }}</dd>
          <dt>{{ t('import.estimate.weight') }}</dt>
          <dd class="verdict">{{ t(`import.estimate.verdict.${verdict ?? 'light'}`) }}</dd>
        </dl>
      </details>

      <section class="card step" aria-labelledby="import-write-title">
        <h2 id="import-write-title">
          <span class="number" aria-hidden="true">4</span>{{ t('import.write.title') }}
        </h2>
        <label v-if="!drawsEveryLayer(manifest)" class="check">
          <input v-model="drawEvery" name="draw-every-layer" type="checkbox" />
          {{ t('import.write.drawEvery') }}
        </label>
        <ul v-if="problems.length" class="problems">
          <li v-for="p in problems" :key="p.path + p.message">
            <code>{{ p.path || 'manifest' }}</code
            >{{ `: ${p.message}` }}
          </li>
        </ul>
        <div class="actions">
          <button
            class="primary"
            type="button"
            :disabled="working || !nextManifest || problems.length > 0"
            @click="write"
          >
            {{ t('import.write.button') }}
          </button>
          <span v-if="!floor" class="muted">{{ t('import.write.nameFloor') }}</span>
        </div>
        <p
          v-if="said('write')"
          :class="said('write')!.kind"
          :role="said('write')!.kind === 'error' ? 'alert' : 'status'"
        >
          {{ said('write')!.text }}
          <a v-if="said('write')!.fix" :href="`#import-${said('write')!.fix}`">{{
            t(`import.write.fix.${said('write')!.fix}`)
          }}</a>
        </p>
        <template v-if="report">
          <p
            v-for="f in report.floors.filter((f) => f.floor === floor)"
            :key="f.floor"
            class="muted"
          >
            {{
              t('import.write.built', {
                primitives: primitivesOf(f.primitives),
                left: leftOut(f.skipped),
              })
            }}
          </p>
          <ScenePreview v-if="scene" :scene="scene" />
          <div class="actions">
            <RouterLink
              class="button primary"
              :to="{ name: 'map-edit', params: { slug, floor } }"
              >{{ t('import.after.editor') }}</RouterLink
            >
            <button
              v-if="!published"
              type="button"
              name="publish"
              :disabled="working"
              @click="publish"
            >
              {{ t('import.after.publish') }}
            </button>
            <RouterLink class="button" :to="{ name: 'map', params: { slug } }">{{
              t('import.after.map')
            }}</RouterLink>
          </div>
          <p
            v-if="said('publish')"
            :class="said('publish')!.kind"
            :role="said('publish')!.kind === 'error' ? 'alert' : 'status'"
          >
            {{ said('publish')!.text }}
          </p>
          <ul v-if="issues?.length" class="issues" :aria-label="t('mapPage.issues.label')">
            <li v-for="(issue, i) in issues" :key="i" :class="issue.severity">
              <strong>{{ t(`mapPage.issues.${issue.severity}`) }}</strong>
              <span v-if="issue.floor" class="muted">{{ ` [${nameOf(issue.floor)}]` }}</span>
              {{ phraseText(issue.phrase, issue.message) }}
              <RouterLink
                v-if="issue.floor && floors.includes(issue.floor)"
                :to="{ name: 'map-edit', params: { slug, floor: issue.floor } }"
                >{{ t('mapPage.issues.open') }}</RouterLink
              >
            </li>
          </ul>
        </template>
      </section>
    </template>
  </main>
</template>

<style scoped>
.summary {
  margin: 0.75rem 0 0;
}

.warning {
  color: var(--fm-warning);
}

.working {
  color: var(--fm-muted);
}

.step h2 {
  display: flex;
  align-items: center;
  gap: 10px;
}

.number {
  display: inline-grid;
  place-items: center;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: var(--fm-accent);
  color: var(--fm-on-accent);
  font-size: 13px;
  font-weight: 600;
}

h3 {
  margin: 1rem 0 0.5rem;
  font-size: 0.95rem;
}

.help {
  color: var(--fm-muted);
  font-size: 0.8rem;
}

.others > summary {
  cursor: pointer;
  font-weight: 600;
}

.others > summary .warning {
  margin-left: 0.5rem;
  font-weight: 400;
}

label.check {
  display: flex;
  flex-direction: row;
  gap: 0.5rem;
  align-items: center;
  font-size: 0.9rem;
  color: var(--fm-fg);
}

.layers tr.out td:not(:first-child) {
  opacity: 0.45;
}

.swatch {
  display: inline-block;
  width: 0.75rem;
  height: 0.75rem;
  margin-right: 0.35rem;
  border: 1px solid var(--fm-border);
  border-radius: 2px;
  vertical-align: -0.1rem;
}

.scroll {
  position: relative;
  overflow-x: auto;
}

.crop {
  margin-top: 0.75rem;
}

.arrow {
  margin-top: 0.75rem;
}

.arrow summary {
  cursor: pointer;
  font-size: 0.9rem;
}

.estimate {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 0.25rem 1rem;
  margin: 0.75rem 0 0;
}

.estimate dt {
  color: var(--fm-muted);
}

.estimate dd {
  margin: 0;
}

.estimate.light .verdict {
  color: var(--fm-ok);
}

.estimate.heavy .verdict {
  color: var(--fm-warning);
}

.estimate.too-heavy .verdict {
  color: var(--fm-error);
}

.issues {
  margin: 0.75rem 0;
  padding-left: 1rem;
}

.issues .error strong {
  color: var(--fm-error);
}

.import input {
  max-width: 100%;
}
</style>
