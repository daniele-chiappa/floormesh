<script setup lang="ts">
/**
 * The widget simulator: a sample entity drawn by the saved draft, with the
 * status, attributes and tags you give it, and events fired by hand. The
 * server resolves the look (`POST /api/widgets/{id}/preview`, nothing reaches
 * the runtime) and the scene engine draws it as clients will, blinking and
 * pulsing; fired events end after their duration.
 */
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { previewWidget } from '@/api/widgets'
import { Engine, WidgetLibrary } from '@floormesh/engine'
import type { FloorScene, LiveEntity, WidgetDraft, WidgetPreview } from '@floormesh/contracts'
import { type EditableSpec, eventIds, type SampleEntity, sampleEntity } from '@/lib/widget-spec'

const props = defineProps<{
  widgetId: string
  draft: WidgetDraft
  spec: EditableSpec
  /** Shared with the template previews. */
  sample: SampleEntity
}>()
const emit = defineEmits<{ 'update:sample': [sample: SampleEntity] }>()

const FLOOR = 'preview'

const { t } = useI18n()

const fired = ref<{ rule: string; at: number }[]>([])
const preview = shallowRef<WidgetPreview | null>(null)
const error = ref<string | null>(null)
const stage = shallowRef<HTMLDivElement>()
const engine = shallowRef<Engine>()
let libraryTag: string | null = null
let timer: ReturnType<typeof setInterval> | undefined
let pending: ReturnType<typeof setTimeout> | undefined

const rules = computed(() => eventIds(props.spec))
const statuses = computed(() => [
  ...new Set(
    props.spec.states.flatMap((s) =>
      [...s.when.matchAll(/status\s*==\s*['"]([^'"]+)['"]/g)].map((m) => m[1]!),
    ),
  ),
])
const resolved = computed(() => preview.value?.resolved ?? null)
/** Look at the sample in 2D or in 3D (its model, with the sample's own parameters). */
const mode = ref<'2d' | '3d'>('2d')

function switchMode(next: '2d' | '3d'): void {
  mode.value = next
  engine.value?.setMode(next, false)
  if (preview.value) draw(preview.value)
}

function request() {
  const now = Date.now()
  return {
    entity: sampleEntity(props.sample, props.spec),
    events: fired.value.map((f) => ({ rule: f.rule, age: (now - f.at) / 1000 })),
  }
}

function update(change: Partial<SampleEntity>): void {
  emit('update:sample', { ...props.sample, ...change })
}

function setAttribute(name: string, value: string | boolean): void {
  update({ attributes: { ...props.sample.attributes, [name]: value } })
}

async function refresh(): Promise<void> {
  try {
    const result = await previewWidget(props.widgetId, request())
    error.value = null
    if (result.ended.length) fired.value = fired.value.filter((f) => !result.ended.includes(f.rule))
    if (libraryTag !== props.draft.etag) {
      libraryTag = props.draft.etag
      engine.value?.setWidgets(await WidgetLibrary.loadInfos([result.info]))
    }
    preview.value = result
    draw(result)
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : String(failure)
  }
}

function soon(): void {
  if (pending) clearTimeout(pending)
  pending = setTimeout(() => void refresh(), 200)
}

function scene(size: number[]): FloorScene {
  const half = Math.max(size[0] ?? 1, size[1] ?? 1) * 0.7
  return {
    schema_version: 1,
    north: null,
    site: FLOOR,
    floor: { id: FLOOR, name: null, elevation: 0, height: null, slab: 0.25, ceiling: null },
    bounds: { min: [-half, -half], max: [half, half] },
    primitives: [],
  }
}

function draw(result: WidgetPreview): void {
  const current = engine.value
  if (!current) return
  const size = result.resolved.view2d.size
  current.loadScene(scene(size))
  current.fit()
  const now = new Date().toISOString()
  const entity: LiveEntity = {
    id: 'preview',
    kind: props.spec.match.kind ?? 'thing',
    position: {
      x: 0,
      y: 0,
      z: 0,
      theta: 0,
      orientation: null,
      floor: FLOOR,
      ts_source: now,
      ts_received: now,
    },
    ...(request().entity as Pick<LiveEntity, 'status' | 'attributes' | 'tags'>),
    widget: result.resolved,
    manual: false,
    metrics: {},
    alarm: null,
    presence: null,
    values: {},
    parent: null,
  }
  current.applySnapshot({ entities: [entity] })
}

function fire(rule: string): void {
  fired.value = [...fired.value.filter((f) => f.rule !== rule), { rule, at: Date.now() }]
  void refresh()
}

function clearEvents(): void {
  fired.value = []
  void refresh()
}

watch(() => props.sample, soon, { deep: true })
watch(
  () => props.draft.etag,
  () => void refresh(),
)

onMounted(async () => {
  engine.value = await Engine.create(stage.value!, {
    widgets: WidgetLibrary.from([], {}),
    labels: false,
    interpolationDelay: 0,
  })
  // Development builds hand the engine to acceptance tests and the console.
  if (import.meta.env.DEV) Object.assign(stage.value!, { engine: engine.value })
  await refresh()
  // Fired events end with time: ask again while some are under way.
  timer = setInterval(() => {
    if (fired.value.length) void refresh()
  }, 1000)
})

onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
  if (pending) clearTimeout(pending)
  engine.value?.dispose()
})
</script>

<template>
  <section class="card simulator" :aria-label="t('widgetSimulator.label')">
    <h3>{{ t('widgetSimulator.label') }}</h3>
    <div class="modes" role="group" :aria-label="t('widgetSimulator.view')">
      <button
        v-for="m in ['2d', '3d'] as const"
        :key="m"
        type="button"
        :name="`sim-${m}`"
        :aria-pressed="mode === m"
        @click="switchMode(m)"
      >
        {{ m.toUpperCase() }}
      </button>
    </div>
    <div ref="stage" class="stage" />
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <dl v-if="resolved" class="outcome">
      <dt>{{ t('widgetSimulator.states') }}</dt>
      <dd data-outcome="states">{{ resolved.states.join(', ') || '—' }}</dd>
      <dt>{{ t('widgetSimulator.events') }}</dt>
      <dd data-outcome="events">{{ resolved.events.join(', ') || '—' }}</dd>
      <dt>{{ t('widgetSimulator.popup') }}</dt>
      <dd data-outcome="popup">
        {{ resolved.templates.popup ?? '—' }}
        <template v-if="resolved.auto_open"> {{ t('widgetSimulator.opensByItself') }}</template>
      </dd>
      <dt>{{ t('widgetSimulator.movingByHand') }}</dt>
      <dd>{{ resolved.interaction ? t('widgetSimulator.allowed') : t('widgetSimulator.no') }}</dd>
    </dl>

    <label
      >{{ t('widgetSimulator.status') }}
      <input
        :value="sample.status"
        name="sim-status"
        list="sim-statuses"
        :placeholder="t('widgetSimulator.statusExample')"
        @input="update({ status: ($event.target as HTMLInputElement).value })"
      />
      <datalist id="sim-statuses">
        <option v-for="s in statuses" :key="s" :value="s" />
      </datalist>
    </label>
    <label
      v-for="(type, name) in spec.attributes_schema"
      :key="name"
      :class="{ check: type === 'boolean' }"
      ><template v-if="type === 'boolean'"
        ><input
          type="checkbox"
          :name="`sim-${name}`"
          :checked="sample.attributes[name] === true"
          @change="setAttribute(String(name), ($event.target as HTMLInputElement).checked)"
        />
        {{ name }}</template
      ><template v-else
        >{{ name }} <small>({{ type }})</small>
        <input
          :name="`sim-${name}`"
          :type="type === 'number' ? 'number' : 'text'"
          :value="sample.attributes[name] ?? ''"
          @input="setAttribute(String(name), ($event.target as HTMLInputElement).value)"
      /></template>
    </label>
    <label
      >{{ t('widgetSimulator.tags') }}
      <input
        :value="sample.tags"
        name="sim-tags"
        placeholder="locked, …"
        @input="update({ tags: ($event.target as HTMLInputElement).value })"
    /></label>

    <div v-if="rules.length" class="events">
      <span>{{ t('widgetSimulator.fire') }}</span>
      <button v-for="rule in rules" :key="rule" type="button" :data-fire="rule" @click="fire(rule)">
        {{ rule }}
      </button>
      <button v-if="fired.length" type="button" @click="clearEvents">
        {{ t('widgetSimulator.clear') }}
      </button>
    </div>
    <p class="hint">{{ t('widgetSimulator.hint') }}</p>
  </section>
</template>

<style scoped>
.modes {
  display: flex;
  gap: 0.25rem;
  margin-bottom: 0.4rem;
}

.modes button[aria-pressed='true'] {
  border-color: var(--fm-accent, #1f6feb);
  color: var(--fm-accent, #1f6feb);
}

.simulator {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

h3 {
  margin: 0;
  font-size: 0.95rem;
}

.stage {
  position: relative;
  height: 14rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  overflow: hidden;
  isolation: isolate;
}

.outcome {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 2px 10px;
  margin: 0;
  font-size: 13px;
}

.outcome dt {
  color: var(--fm-muted);
}

.outcome dd {
  margin: 0;
}

label {
  display: flex;
  flex-direction: column;
  font-size: 13px;
}

label.check {
  flex-direction: row;
  gap: 4px;
  align-items: center;
}

.events {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  align-items: center;
  font-size: 13px;
}

/* A target of 24 px at least (WCAG 2.5.8). */
.modes button,
.events button {
  min-width: 24px;
  min-height: 24px;
}

.hint {
  margin: 0;
  color: var(--fm-muted);
  font-size: 12px;
}
</style>
