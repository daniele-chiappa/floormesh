<script setup lang="ts">
/**
 * The icon and parts of a widget draft: the SVG as written, whose shapes are
 * tagged with parts by clicking them; the base colour of each part; the mesh
 * the server made of the saved icon (what clients draw); the 3D model and the
 * procedural model (ADR-0022). Changes stay in the page until it saves them.
 */
import { computed, onMounted, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { fetchGenerators, previewWidget } from '@/api/widgets'
import ProceduralModelForm from '@/components/widgets/ProceduralModelForm.vue'
import { iconUrl, WidgetLibrary } from '@floormesh/engine'
import type { Fallback, MeshGeneratorInfo, WidgetDraft } from '@floormesh/contracts'
import { formatNumber } from '@/lib/format'
import { clickableIcon, iconFrame, iconShapes, partProblems, setPart } from '@/lib/svg-parts'
import { type EditableSpec, validPart } from '@/lib/widget-spec'

const props = defineProps<{
  widgetId: string
  draft: WidgetDraft
  spec: EditableSpec
  /** The icon's text as edited (`null` while it loads or if there is none). */
  icon: string | null
  /** Unsaved changes: the server's mesh shows the saved icon. */
  dirty: boolean
}>()
const emit = defineEmits<{
  icon: [text: string]
  spec: [spec: EditableSpec]
  file: [name: string, data: Blob]
}>()

const { t } = useI18n()

/** The vertex attributes of a `.glb` model the hint names, as glTF writes them: code, not words. */
const ATTRIBUTES = { color: 'COLOR_0', part: '_PART' }

const selected = ref<number | null>(null)
const newPart = ref('')
const library = shallowRef<WidgetLibrary | null>(null)
const meshError = ref<string | null>(null)

const shapes = computed(() => (props.icon ? iconShapes(props.icon) : null))
const markup = computed(() => (props.icon ? clickableIcon(props.icon, selected.value) : null))
const shape = computed(() =>
  selected.value === null ? null : (shapes.value?.[selected.value] ?? null),
)
const problems = computed(() =>
  props.icon ? partProblems(props.spec.parts, props.icon) : { unused: [], undeclared: [] },
)
const colors = computed(() =>
  Object.fromEntries(props.spec.parts.map((p) => [p, props.spec.base.parts?.[p]?.color ?? null])),
)
const serverIcon = computed(() =>
  library.value ? iconUrl(library.value, props.widgetId, colors.value) : null,
)
/** The size that keeps the icon's proportions, when the widget's size stretches it. */
const proportional = computed<[number, number] | null>(() => {
  const frame = props.icon ? iconFrame(props.icon) : null
  const size = props.spec.base.view2d.size ?? [1, 1]
  if (!frame) return null
  const width = Math.round(((size[0] * frame[1]) / frame[0]) * 100) / 100
  return Math.abs(width - size[1]) > 0.02 * size[1] ? [size[0], width] : null
})
/** A size in metres, as the person's language writes its numbers. */
const sizeOf = (size: readonly number[]) => ({
  x: formatNumber(size[0] ?? 1),
  y: formatNumber(size[1] ?? 1),
})
const view3d = computed(() => (props.spec.base.view3d ?? {}) as Record<string, unknown>)
const fallback = computed(() => (view3d.value.fallback as Fallback | undefined) ?? null)
const generators = ref<MeshGeneratorInfo[]>([])
const modelProblems = computed(() => {
  const model = view3d.value.model as string | undefined
  return model ? props.draft.problems.filter((p) => p.includes(model)) : []
})

function keepProportions(): void {
  if (!proportional.value) return
  const next = copy()
  next.base.view2d.size = proportional.value
  emit('spec', next)
}

function copy(): EditableSpec {
  return JSON.parse(JSON.stringify(props.spec)) as EditableSpec
}

function pick(event: MouseEvent): void {
  const target = (event.target as Element).closest('[data-shape]')
  selected.value = target ? Number(target.getAttribute('data-shape')) : null
}

function assign(part: string | null): void {
  if (!props.icon || selected.value === null) return
  if (part && !props.spec.parts.includes(part)) {
    if (!validPart(part)) return
    const next = copy()
    next.parts = [...next.parts, part]
    emit('spec', next)
  }
  emit('icon', setPart(props.icon, selected.value, part))
  newPart.value = ''
}

function setColor(part: string, color: string | null): void {
  const next = copy()
  const parts = { ...next.base.parts }
  if (color) parts[part] = { ...parts[part], color }
  else if (parts[part]) {
    const rest = { ...parts[part] }
    delete rest.color
    parts[part] = rest
  }
  next.base.parts = parts
  emit('spec', next)
}

async function uploadIcon(event: Event): Promise<void> {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file) return
  selected.value = null
  emit('icon', await file.text())
}

function uploadModel(event: Event): void {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file) return
  const name = file.name.replace(/[^A-Za-z0-9._-]/g, '-')
  emit('file', name, file)
  const next = copy()
  next.base.view3d = { ...next.base.view3d, model: name }
  emit('spec', next)
}

function removeModel(): void {
  const next = copy()
  const rest = { ...next.base.view3d }
  delete rest.model
  next.base.view3d = rest
  emit('spec', next)
}

function setProcedural(value: Fallback | null): void {
  const next = copy()
  const current = { ...((next.base.view3d ?? {}) as Record<string, unknown>) }
  if (value) current.fallback = value
  else delete current.fallback
  next.base.view3d = current
  emit('spec', next)
}

/** The server's mesh of the saved draft, as clients will draw it. */
async function loadMesh(): Promise<void> {
  meshError.value = null
  try {
    const preview = await previewWidget(props.widgetId)
    library.value = await WidgetLibrary.loadInfos([preview.info])
  } catch (failure) {
    library.value = null
    meshError.value = failure instanceof Error ? failure.message : String(failure)
  }
}

watch(() => props.draft.etag, loadMesh, { immediate: true })
onMounted(async () => {
  try {
    generators.value = await fetchGenerators()
  } catch {
    generators.value = [] // the form offers none; the draft keeps what it has
  }
})
</script>

<template>
  <section class="icon-editor">
    <div class="card">
      <h3>{{ t('widgetIcon.asWritten') }}</h3>
      <!-- eslint-disable vue/no-v-html -- sanitized by clickableIcon (DOMPurify) -->
      <div
        v-if="markup"
        class="svg"
        role="img"
        :aria-label="t('widgetIcon.icon')"
        @click="pick"
        v-html="markup"
      />
      <p v-else-if="icon !== null" class="error">{{ t('widgetIcon.notSvg') }}</p>
      <p v-else class="muted">{{ t('widgetIcon.noIcon') }}</p>
      <!-- eslint-enable vue/no-v-html -->
      <label class="upload"
        >{{ t('widgetIcon.uploadSvg') }}
        <input type="file" name="icon-file" accept=".svg,image/svg+xml" @change="uploadIcon"
      /></label>
      <div v-if="shape" class="shape" :aria-label="t('widgetIcon.selectedShape')">
        <p>
          {{ t('widgetIcon.shape', { n: formatNumber(shape.index + 1), tag: shape.tag }) }}
          <strong>{{ shape.part ?? t('widgetIcon.noPart') }}</strong>
        </p>
        <div class="assign">
          <button
            v-for="part in spec.parts"
            :key="part"
            type="button"
            :aria-pressed="shape.part === part"
            @click="assign(part)"
          >
            {{ part }}
          </button>
          <button type="button" :aria-pressed="shape.part === null" @click="assign(null)">
            {{ t('widgetIcon.nonePart') }}
          </button>
          <input
            v-model="newPart"
            name="shape-new-part"
            :placeholder="t('widgetIcon.newPart')"
            @keydown.enter.prevent="assign(newPart.trim())"
          />
          <button
            type="button"
            :disabled="!validPart(newPart.trim())"
            @click="assign(newPart.trim())"
          >
            {{ t('widgetIcon.add') }}
          </button>
        </div>
      </div>
      <p v-else-if="markup" class="hint">{{ t('widgetIcon.clickShape') }}</p>
      <p v-if="proportional" class="warning">
        {{ t('widgetIcon.stretched', sizeOf(spec.base.view2d.size ?? [1, 1])) }}
        <button type="button" @click="keepProportions">
          {{ t('widgetIcon.keepProportions', sizeOf(proportional)) }}
        </button>
      </p>
    </div>

    <div class="card">
      <h3>{{ t('widgetIcon.parts') }}</h3>
      <p v-if="!spec.parts.length" class="muted">{{ t('widgetIcon.noParts') }}</p>
      <ul class="parts">
        <li v-for="part in spec.parts" :key="part" :data-part="part">
          <input
            type="color"
            :value="colors[part] ?? '#808080'"
            :aria-label="t('widgetIcon.baseColour', { part })"
            @input="setColor(part, ($event.target as HTMLInputElement).value)"
          />
          <span>{{ part }}</span>
          <button v-if="colors[part]" type="button" @click="setColor(part, null)">
            {{ t('widgetIcon.asDrawn') }}
          </button>
        </li>
      </ul>
      <p v-for="p in problems.unused" :key="`u-${p}`" class="warning">
        {{ t('widgetIcon.unused', { part: p }) }}
      </p>
      <p v-for="p in problems.undeclared" :key="`d-${p}`" class="warning">
        {{ t('widgetIcon.undeclared', { part: p }) }}
      </p>

      <h3>{{ t('widgetIcon.clientsDraw') }}</h3>
      <img v-if="serverIcon" :src="serverIcon" class="mesh" :alt="t('widgetIcon.mesh')" />
      <p v-else-if="meshError" class="muted">{{ meshError }}</p>
      <p v-if="dirty" class="hint">{{ t('widgetIcon.savedIcon') }}</p>
    </div>

    <div class="card">
      <h3>{{ t('widgetIcon.threeD') }}</h3>
      <p>
        {{ t('widgetIcon.model') }}
        <code v-if="view3d.model">{{ view3d.model }}</code
        ><span v-else class="muted">{{ t('widgetIcon.noModel') }}</span>
        <button v-if="view3d.model" type="button" @click="removeModel">
          {{ t('widgetIcon.remove') }}
        </button>
      </p>
      <label class="upload"
        >{{ t('widgetIcon.uploadModel') }}
        <input type="file" name="model-file" accept=".glb,model/gltf-binary" @change="uploadModel"
      /></label>
      <i18n-t keypath="widgetIcon.modelHint" tag="p" class="hint" scope="global">
        <template #color
          ><code>{{ ATTRIBUTES.color }}</code></template
        >
        <template #part
          ><code>{{ ATTRIBUTES.part }}</code></template
        >
      </i18n-t>
      <ul v-if="modelProblems.length" class="problems">
        <li v-for="p in modelProblems" :key="p">{{ p }}</li>
      </ul>
      <p v-else-if="view3d.model && !dirty" class="ok">{{ t('widgetIcon.hasEveryPart') }}</p>
      <ProceduralModelForm
        :fallback="fallback"
        :generators="generators"
        :parts="spec.parts"
        @change="setProcedural"
      />
    </div>
  </section>
</template>

<style scoped>
.icon-editor {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(18rem, 1fr));
  gap: 1rem;
  align-items: start;
}

h3 {
  margin: 0 0 0.5rem;
  font-size: 0.95rem;
}

.svg {
  display: flex;
  justify-content: center;
  padding: 1rem;
  border: 1px dashed var(--fm-border);
  border-radius: 6px;
  background: repeating-conic-gradient(#0000 0 25%, #8881 0 50%) 0 0 / 16px 16px;
}

.svg :deep(svg) {
  width: 100%;
  max-width: 16rem;
  height: auto;
}

.svg :deep([data-shape]) {
  cursor: pointer;
}

.svg :deep([data-shape]:hover) {
  opacity: 0.75;
}

.svg :deep([data-selected]) {
  stroke: var(--fm-accent);
  stroke-width: 2px;
  vector-effect: non-scaling-stroke;
}

.upload {
  display: flex;
  flex-direction: column;
  margin: 0.5rem 0;
  font-size: 13px;
}

.assign {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.assign button[aria-pressed='true'] {
  border-color: var(--fm-accent);
  color: var(--fm-accent);
}

.assign input {
  width: 7rem;
}

/* A target of 24 px at least (WCAG 2.5.8). */
.assign button,
.parts button,
.card > p > button {
  min-width: 24px;
  min-height: 24px;
}

.parts {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 0 0 0.5rem;
  padding: 0;
  list-style: none;
}

.parts li {
  display: flex;
  gap: 6px;
  align-items: center;
}

.mesh {
  width: 8rem;
  height: 8rem;
}

.size {
  display: flex;
  gap: 6px;
}

.size input {
  width: 5rem;
}

label {
  font-size: 13px;
}

.hint,
.muted {
  color: var(--fm-muted);
  font-size: 12px;
}

.warning {
  margin: 0.2rem 0;
  color: var(--fm-error);
  font-size: 13px;
}

.ok {
  color: var(--fm-ok);
  font-size: 13px;
}

.problems {
  color: var(--fm-error);
  font-size: 13px;
}
</style>
