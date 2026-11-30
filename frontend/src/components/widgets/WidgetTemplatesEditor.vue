<script setup lang="ts">
/**
 * The templates and files of a widget draft. A template is edited next to its
 * preview: Mustache over the simulator's sample entity, sanitized exactly as
 * clients do it. Other files (badges, extra icons) are uploaded, listed and
 * deleted here. New and changed files stay in the page until it saves them.
 */
import { computed, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { draftFileUrl, previewWidget } from '@/api/widgets'
import type { LiveEntity, ResolvedWidget, WidgetDraft } from '@floormesh/contracts'
import { formatNumber } from '@/lib/format'
import { currentLocale } from '@/i18n'
import { renderTemplate } from '@/lib/templates'
import { type EditableSpec, type SampleEntity, sampleEntity } from '@/lib/widget-spec'

const props = defineProps<{
  widgetId: string
  draft: WidgetDraft
  spec: EditableSpec
  sample: SampleEntity
  /** Files changed here, not saved yet. */
  pending: Record<string, Blob>
}>()
const emit = defineEmits<{ file: [name: string, data: Blob]; delete: [name: string] }>()

const TEMPLATE = /\.(html?|mustache|txt)$/i
const STARTER = '<h3>{{id}}</h3>\n<dl>\n  <dt>Status</dt><dd>{{status}}</dd>\n</dl>\n'
/** Mustache, as the hint shows it: code, whose braces are not the texts' own placeholders. */
const MUSTACHE = {
  value: '{{id}}',
  attribute: '{{attributes.battery}}',
  section: '{{#attributes.load}}…{{/attributes.load}}',
}

const { t } = useI18n()

const texts = ref<Record<string, string>>({})
const selected = ref<string | null>(null)
const newName = ref('')
const resolved = shallowRef<ResolvedWidget | null>(null)
const error = ref<string | null>(null)

const names = computed(() =>
  [...new Set([...props.draft.files.map((f) => f.name), ...Object.keys(props.pending)])].sort(),
)
const templates = computed(() => names.value.filter((n) => TEMPLATE.test(n)))
const others = computed(() => names.value.filter((n) => !TEMPLATE.test(n)))
const sizes = computed(() => new Map(props.draft.files.map((f) => [f.name, f.size])))

/** Where each template is used: the base, states and events, by template name. */
const uses = computed(() => {
  const found = new Map<string, string[]>()
  const add = (file: string | undefined, where: string) =>
    file && found.set(file, [...(found.get(file) ?? []), where])
  for (const [name, file] of Object.entries(props.spec.base.templates ?? {})) {
    add(file, name === 'popup' || name === 'tooltip' ? t(`widgetTemplates.slots.${name}`) : name)
  }
  for (const state of props.spec.states) {
    add(state.templates?.popup, t('widgetTemplates.usedByState', { id: state.id }))
  }
  props.spec.events.forEach((event, i) =>
    add(
      event.templates?.popup,
      t('widgetTemplates.usedByEvent', { id: event.id || `${event.on}#${i}` }),
    ),
  )
  add(props.spec.base.view2d.badge ?? undefined, t('widgetTemplates.usedAsBadge'))
  return found
})

/** A file's size once it is saved, and where it is used. */
function about(name: string): string {
  const size = sizes.value.get(name)
  const used = uses.value.get(name)
  const saved =
    size === undefined
      ? t('widgetTemplates.unsaved')
      : t('widgetTemplates.bytes', { n: formatNumber(size) })
  return used ? `${saved} · ${used.join(', ')}` : saved
}

const entity = computed<LiveEntity | null>(() => {
  if (!resolved.value) return null
  const now = new Date().toISOString()
  return {
    id: 'preview',
    kind: props.spec.match.kind ?? 'thing',
    position: {
      x: 0,
      y: 0,
      z: 0,
      theta: 0,
      orientation: null,
      floor: 'A1',
      ts_source: now,
      ts_received: now,
    },
    ...(sampleEntity(props.sample, props.spec) as Pick<
      LiveEntity,
      'status' | 'attributes' | 'tags'
    >),
    widget: resolved.value,
    manual: false,
    metrics: {},
    alarm: null,
    presence: null,
    values: {},
    parent: null,
  }
})
const rendered = computed(() => {
  const name = selected.value
  const text = name ? texts.value[name] : undefined
  if (!name || text === undefined || !entity.value) return null
  try {
    return { html: renderTemplate(text, entity.value, currentLocale()), error: null }
  } catch (failure) {
    return { html: '', error: failure instanceof Error ? failure.message : String(failure) }
  }
})

async function load(name: string): Promise<void> {
  if (name in texts.value) return
  const pendingFile = props.pending[name]
  const text = pendingFile
    ? await pendingFile.text()
    : await fetch(draftFileUrl(props.widgetId, name, props.draft.etag), {
        credentials: 'same-origin',
      }).then((r) => (r.ok ? r.text() : ''))
  texts.value = { ...texts.value, [name]: text }
}

function select(name: string): void {
  selected.value = name
  void load(name)
}

function edit(text: string): void {
  const name = selected.value
  if (!name) return
  texts.value = { ...texts.value, [name]: text }
  emit('file', name, new Blob([text], { type: 'text/plain' }))
}

function create(): void {
  let name = newName.value.trim()
  if (!name) return
  if (!TEMPLATE.test(name)) name = `${name}.html`
  texts.value = { ...texts.value, [name]: STARTER }
  emit('file', name, new Blob([STARTER], { type: 'text/plain' }))
  selected.value = name
  newName.value = ''
}

function upload(event: Event): void {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file) return
  emit('file', file.name.replace(/[^A-Za-z0-9._-]/g, '-'), file)
}

async function refresh(): Promise<void> {
  try {
    resolved.value = (
      await previewWidget(props.widgetId, { entity: sampleEntity(props.sample, props.spec) })
    ).resolved
    error.value = null
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : String(failure)
  }
}

watch(
  () => props.draft.etag,
  () => {
    // The saved files may have changed: read them again, except those being edited.
    texts.value = Object.fromEntries(
      Object.entries(texts.value).filter(([name]) => name in props.pending),
    )
    if (selected.value) void load(selected.value)
    void refresh()
  },
  { immediate: true },
)
watch(() => props.sample, refresh, { deep: true })
watch(
  templates,
  (list) => {
    if (!selected.value && list.length) select(list[0]!)
  },
  { immediate: true },
)
</script>

<template>
  <section class="templates">
    <div class="card list">
      <h3>{{ t('widgetTemplates.templates') }}</h3>
      <ul role="listbox" :aria-label="t('widgetTemplates.templates')">
        <li
          v-for="name in templates"
          :key="name"
          role="option"
          :aria-selected="name === selected"
          :data-template="name"
          @click="select(name)"
        >
          <code>{{ name }}</code>
          <span v-if="name in pending" class="badge">{{ t('widgetTemplates.unsaved') }}</span>
          <small class="muted">{{
            uses.get(name)?.join(', ') ?? t('widgetTemplates.notUsed')
          }}</small>
        </li>
      </ul>
      <form class="new" @submit.prevent="create">
        <input v-model="newName" name="new-template" placeholder="popup-full.html" />
        <button type="submit" :disabled="!newName.trim()">
          {{ t('widgetTemplates.newTemplate') }}
        </button>
      </form>

      <h3>{{ t('widgetTemplates.otherFiles') }}</h3>
      <ul class="files">
        <li v-for="name in others" :key="name" :data-file="name">
          <code>{{ name }}</code>
          <small class="muted">{{ about(name) }}</small>
          <button
            v-if="sizes.has(name) && name !== spec.base.view2d.icon"
            type="button"
            :aria-label="t('widgetTemplates.deleteFile', { name })"
            @click="emit('delete', name)"
          >
            ×
          </button>
        </li>
      </ul>
      <label class="upload"
        >{{ t('widgetTemplates.upload') }}
        <input type="file" name="any-file" accept=".svg,.html,.htm,.mustache,.txt" @change="upload"
      /></label>
    </div>

    <div v-if="selected" class="card editor">
      <header>
        <h3>
          <code>{{ selected }}</code>
        </h3>
        <button
          v-if="sizes.has(selected) && !uses.get(selected)"
          type="button"
          @click="emit('delete', selected)"
        >
          {{ t('widgetTemplates.delete') }}
        </button>
      </header>
      <textarea
        :value="texts[selected] ?? ''"
        name="template-text"
        spellcheck="false"
        :aria-label="t('widgetTemplates.textOf', { name: selected })"
        @input="edit(($event.target as HTMLTextAreaElement).value)"
      />
      <i18n-t keypath="widgetTemplates.mustache" tag="p" class="hint" scope="global">
        <template #value
          ><code>{{ MUSTACHE.value }}</code></template
        >
        <template #attribute
          ><code>{{ MUSTACHE.attribute }}</code></template
        >
        <template #section
          ><code>{{ MUSTACHE.section }}</code></template
        >
      </i18n-t>
      <h3>{{ t('widgetTemplates.preview') }}</h3>
      <p v-if="error" class="error">{{ error }}</p>
      <p v-else-if="rendered?.error" class="error" role="alert">{{ rendered.error }}</p>
      <!-- eslint-disable-next-line vue/no-v-html -- renderTemplate: Mustache-escaped, then DOMPurify -->
      <div v-else-if="rendered" class="popup rendered" v-html="rendered.html" />
    </div>
  </section>
</template>

<style scoped>
.templates {
  display: grid;
  grid-template-columns: minmax(14rem, 1fr) minmax(0, 2fr);
  gap: 1rem;
  align-items: start;
}

h3 {
  margin: 0.5rem 0;
  font-size: 0.95rem;
}

ul {
  margin: 0;
  padding: 0;
  list-style: none;
}

.list li {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 8px;
  align-items: center;
  padding: 4px 6px;
  border-radius: 4px;
}

.list li[role='option'] {
  min-height: 24px; /* a target of 24 px at least (WCAG 2.5.8) */
  cursor: pointer;
}

.files button {
  min-width: 24px;
  min-height: 24px;
}

.list li[aria-selected='true'] {
  background: var(--fm-bg);
  box-shadow: inset 2px 0 0 var(--fm-accent);
}

.new {
  display: flex;
  gap: 4px;
  margin: 0.5rem 0;
}

.new input {
  flex: 1;
  min-width: 0;
}

.upload {
  display: flex;
  flex-direction: column;
  font-size: 13px;
}

.editor header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

textarea {
  width: 100%;
  min-height: 14rem;
  font-family: ui-monospace, monospace;
  font-size: 13px;
}

.rendered {
  padding: 0.6rem 0.8rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  background: var(--fm-surface);
}

.badge {
  padding: 0 5px;
  border: 1px solid var(--fm-accent);
  border-radius: 999px;
  color: var(--fm-accent);
  font-size: 10px;
}

.hint,
.muted {
  color: var(--fm-muted);
  font-size: 12px;
}
</style>
