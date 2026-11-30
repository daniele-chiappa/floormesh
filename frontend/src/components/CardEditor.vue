<script setup lang="ts">
/**
 * A card's editor (ADR-0038), for those who write its view: its title, its template
 * (Mustache over `{title, values}`), its sources and its buttons, with a preview. The
 * preview works the values out here, from what this view shows (an integration's from
 * its last answer, while that source stays as it was); once saved, the server checks
 * the card and works its values out for everyone.
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { changeEntity } from '@/api/entities'
import { ApiError } from '@/api/http'
import type { Engine, WidgetLibrary } from '@floormesh/engine'
import { currentLocale } from '@/i18n'
import { cardOf, entityValue, renderCard } from '@/lib/cards'

const props = defineProps<{
  engine: Engine
  entityId: string
  /** Bumped by the map whenever entities change. */
  version: number
  /** The view the card is written in (write access to it). */
  view: string
  widgets?: WidgetLibrary
}>()
const emit = defineEmits<{ saved: [message: string]; close: [] }>()
const { t } = useI18n()

const MAX_SOURCES = 16
const MAX_BUTTONS = 8

type Kind = 'entity' | 'integration' | 'value'

interface SourceRow {
  name: string
  kind: Kind
  entity: string
  path: string
  integration: string
  args: string
  result: string
  every: string
  value: string
}

interface ButtonRow {
  entity: string
  action: string
  label: string
}

const EMPTY: SourceRow = {
  name: '',
  kind: 'entity',
  entity: '',
  path: '',
  integration: '',
  args: '',
  result: '',
  every: '',
  value: '',
}

type Saved = Record<string, unknown>

const opened = props.engine.entity(props.entityId)
const savedSources = (opened?.attributes.sources ?? {}) as Record<string, Saved>

function rowOf(name: string, source: Saved): SourceRow {
  const row = { ...EMPTY, name }
  if (typeof source.entity === 'string') {
    return { ...row, entity: source.entity, path: String(source.path ?? '') }
  }
  if (typeof source.integration === 'string') {
    const args = source.args as Saved | undefined
    return {
      ...row,
      kind: 'integration',
      integration: source.integration,
      args: args && Object.keys(args).length ? JSON.stringify(args) : '',
      result: String(source.result ?? ''),
      every: source.every === undefined || source.every === null ? '' : String(source.every),
    }
  }
  return { ...row, kind: 'value', value: JSON.stringify(source.value ?? null) }
}

const title = ref(opened ? cardOf(opened).title : '')
const template = ref(
  typeof opened?.attributes.template === 'string' ? opened.attributes.template : '',
)
const sources = ref<SourceRow[]>(
  Object.entries(savedSources).map(([name, source]) => rowOf(name, source ?? {})),
)
const buttons = ref<ButtonRow[]>(
  (opened ? cardOf(opened).buttons : []).map((b) => ({
    entity: b.entity,
    action: b.action,
    label: b.label ?? '',
  })),
)
const busy = ref(false)
const error = ref<string | null>(null)

const NOT_JSON = Symbol('not JSON')

function json(text: string): unknown {
  try {
    return JSON.parse(text)
  } catch {
    return NOT_JSON
  }
}

/** The card's content as the rows say it, and what is wrong with it. */
const draft = computed(() => {
  const problems: string[] = []
  const content: Record<string, unknown> = {}
  for (const row of sources.value) {
    const name = row.name.trim()
    if (!name) {
      problems.push(t('cardEditor.problems.noName'))
      continue
    }
    if (name in content) problems.push(t('cardEditor.problems.twice', { name }))
    if (row.kind === 'entity') {
      content[name] = { entity: row.entity.trim(), path: row.path.trim() }
    } else if (row.kind === 'integration') {
      const args = row.args.trim() ? json(row.args) : {}
      if (args === NOT_JSON || typeof args !== 'object' || Array.isArray(args) || !args) {
        problems.push(t('cardEditor.problems.args', { name }))
      }
      content[name] = {
        integration: row.integration.trim(),
        result: row.result.trim(),
        ...(args && typeof args === 'object' && Object.keys(args).length ? { args } : {}),
        ...(row.every.trim() ? { every: row.every.trim() } : {}),
      }
    } else {
      const value = json(row.value)
      if (value === NOT_JSON) problems.push(t('cardEditor.problems.value', { name }))
      content[name] = { value: value === NOT_JSON ? null : value }
    }
  }
  const chosen = buttons.value
    .filter((b) => b.entity.trim() && b.action)
    .map((b) => ({
      entity: b.entity.trim(),
      action: b.action,
      ...(b.label.trim() ? { label: b.label.trim() } : {}),
    }))
  return {
    attributes: { title: title.value, template: template.value, sources: content, buttons: chosen },
    problems,
  }
})

const sameIntegration = (row: SourceRow): boolean => {
  const saved = savedSources[row.name.trim()]
  return (
    !!saved &&
    saved.integration === row.integration.trim() &&
    saved.result === row.result.trim() &&
    JSON.stringify(saved.args ?? {}) === JSON.stringify(row.args.trim() ? json(row.args) : {})
  )
}

/** The values as they would be: worked out here from the view, for the preview. */
const preview = computed(() => {
  void props.version
  const live = props.engine.entity(props.entityId)
  const values: Record<string, unknown> = {}
  const pending: string[] = []
  for (const row of sources.value) {
    const name = row.name.trim()
    if (!name) continue
    if (row.kind === 'entity') {
      values[name] = entityValue(props.engine.entity(row.entity.trim()), row.path.trim())
    } else if (row.kind === 'integration') {
      const known = sameIntegration(row) ? (live?.values?.[name] ?? null) : null
      if (known === null) pending.push(name)
      values[name] = known
    } else {
      const value = json(row.value)
      values[name] = value === NOT_JSON ? null : value
    }
  }
  return { html: renderCard(template.value, title.value, values, currentLocale()), pending }
})

/** What the view shows, for the sources' and buttons' entities: never people, nor the card. */
const entityIds = computed(() => {
  void props.version
  return [...props.engine.model.entities.values()]
    .map((tracked) => tracked.entity)
    .filter((e) => e.kind !== 'person' && e.id !== props.entityId)
    .map((e) => e.id)
    .sort()
})

/** The actions an entity's widget declares, for a button. */
function actionsOf(id: string): { id: string; label: string }[] {
  const entity = props.engine.entity(id.trim())
  const spec = entity ? props.widgets?.info(entity.widget.widget)?.spec : undefined
  return (spec?.actions ?? []).map((a) => ({ id: a.id, label: a.label }))
}

function buttonLabel(button: ButtonRow): string {
  return (
    button.label.trim() ||
    actionsOf(button.entity).find((a) => a.id === button.action)?.label ||
    button.action
  )
}

const listId = `card-entities-${props.entityId}`

/** What a template reads, by the names it writes: code, not words. */
const CONTEXT = { title: 'title', values: 'values.…' }

/** An example of a template: Mustache's braces are not the texts' own placeholders. */
const templateExample = computed(
  () => `<p>{{values.queue}} ${t('cardEditor.boxes')}</p> (${t('cardEditor.templateEmpty')})`,
)

async function save(): Promise<void> {
  if (draft.value.problems.length) return
  busy.value = true
  error.value = null
  try {
    await changeEntity(props.view, props.entityId, { attributes: draft.value.attributes as never })
    emit('saved', t('cardEditor.saved'))
  } catch (failure) {
    error.value =
      failure instanceof ApiError || failure instanceof Error ? failure.message : String(failure)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <form class="card-editor" @submit.prevent="save">
    <label>
      {{ t('cardEditor.title') }}
      <input v-model="title" name="card-title" maxlength="120" />
    </label>
    <label>
      {{ t('cardEditor.template') }}
      <i18n-t keypath="cardEditor.templateAbout" tag="small" scope="global">
        <template #title
          ><code>{{ CONTEXT.title }}</code></template
        >
        <template #values
          ><code>{{ CONTEXT.values }}</code></template
        >
      </i18n-t>
      <textarea
        v-model="template"
        name="card-template"
        rows="5"
        spellcheck="false"
        :placeholder="templateExample"
      />
    </label>

    <fieldset>
      <legend>{{ t('cardEditor.sources') }}</legend>
      <div v-for="(row, i) in sources" :key="i" class="row source" :data-source="row.name">
        <input
          v-model="row.name"
          name="source-name"
          :placeholder="t('cardEditor.namePlaceholder')"
          :aria-label="t('cardEditor.name')"
        />
        <select v-model="row.kind" name="source-kind" :aria-label="t('cardEditor.from')">
          <option value="entity">{{ t('cardEditor.kinds.entity') }}</option>
          <option value="integration">{{ t('cardEditor.kinds.integration') }}</option>
          <option value="value">{{ t('cardEditor.kinds.value') }}</option>
        </select>
        <template v-if="row.kind === 'entity'">
          <input
            v-model="row.entity"
            name="source-entity"
            :list="listId"
            :placeholder="t('cardEditor.entityPlaceholder')"
            :aria-label="t('cardEditor.entity')"
          />
          <!-- The placeholder names a field's paths: words of the data, not of the interface. -->
          <input
            v-model="row.path"
            name="source-path"
            placeholder="status, attributes.…, metrics.…"
            :aria-label="t('cardEditor.field')"
          />
        </template>
        <template v-else-if="row.kind === 'integration'">
          <input
            v-model="row.integration"
            name="source-integration"
            :placeholder="t('cardEditor.integrationPlaceholder')"
            :aria-label="t('cardEditor.integration')"
          />
          <input
            v-model="row.result"
            name="source-result"
            :placeholder="t('cardEditor.resultPlaceholder')"
            :aria-label="t('cardEditor.result')"
          />
          <input
            v-model="row.args"
            name="source-args"
            placeholder='{"line": "{attributes.line}"}'
            :aria-label="t('cardEditor.args')"
          />
          <input
            v-model="row.every"
            name="source-every"
            :placeholder="t('cardEditor.everyPlaceholder')"
            :aria-label="t('cardEditor.every')"
          />
        </template>
        <input
          v-else
          v-model="row.value"
          name="source-value"
          :placeholder="t('cardEditor.valuePlaceholder')"
          :aria-label="t('cardEditor.value')"
        />
        <button
          type="button"
          name="source-remove"
          :title="t('cardEditor.removeSource')"
          @click="sources.splice(i, 1)"
        >
          ×
        </button>
      </div>
      <button
        type="button"
        name="source-add"
        :disabled="sources.length >= MAX_SOURCES"
        @click="sources.push({ ...EMPTY })"
      >
        {{ t('cardEditor.addSource') }}
      </button>
    </fieldset>

    <fieldset>
      <legend>{{ t('cardEditor.buttons') }}</legend>
      <div v-for="(button, i) in buttons" :key="i" class="row">
        <input
          v-model="button.entity"
          name="button-entity"
          :list="listId"
          :placeholder="t('cardEditor.entityPlaceholder')"
          :aria-label="t('cardEditor.entity')"
        />
        <select v-model="button.action" name="button-action" :aria-label="t('cardEditor.action')">
          <option value="">…</option>
          <option v-for="a in actionsOf(button.entity)" :key="a.id" :value="a.id">
            {{ a.label }}
          </option>
        </select>
        <input
          v-model="button.label"
          name="button-label"
          maxlength="64"
          :placeholder="t('cardEditor.labelPlaceholder')"
          :aria-label="t('cardEditor.label')"
        />
        <button
          type="button"
          name="button-remove"
          :title="t('cardEditor.removeButton')"
          @click="buttons.splice(i, 1)"
        >
          ×
        </button>
      </div>
      <button
        type="button"
        name="button-add"
        :disabled="buttons.length >= MAX_BUTTONS"
        @click="buttons.push({ entity: '', action: '', label: '' })"
      >
        {{ t('cardEditor.addButton') }}
      </button>
    </fieldset>

    <section class="preview" :aria-label="t('cardEditor.preview')">
      <strong>{{ title || entityId }}</strong>
      <div class="content" v-html="preview.html" />
      <div v-if="draft.attributes.buttons.length" class="buttons">
        <button v-for="(b, i) in buttons.filter((b) => b.entity && b.action)" :key="i" disabled>
          {{ buttonLabel(b) }}
        </button>
      </div>
      <p v-if="preview.pending.length" class="muted">
        {{ t('cardEditor.pending', { names: preview.pending.join(', ') }) }}
      </p>
    </section>

    <ul v-if="draft.problems.length" class="problems" role="alert">
      <li v-for="problem in draft.problems" :key="problem">{{ problem }}</li>
    </ul>
    <p v-if="error" class="problems" role="alert">{{ error }}</p>
    <div class="actions">
      <button type="submit" name="card-save" :disabled="busy || draft.problems.length > 0">
        {{ t('cardEditor.save') }}
      </button>
      <button type="button" name="card-cancel" @click="emit('close')">
        {{ t('cardEditor.cancel') }}
      </button>
    </div>
    <datalist :id="listId">
      <option v-for="id in entityIds" :key="id" :value="id" />
    </datalist>
  </form>
</template>

<style scoped>
.card-editor {
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 12px;
}

label {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

small {
  color: var(--fm-muted);
}

textarea {
  font-family: ui-monospace, monospace;
  font-size: 12px;
  resize: vertical;
}

fieldset {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 0;
  padding: 6px 8px;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
}

.row {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.row input {
  flex: 1 1 90px;
  min-width: 0;
}

fieldset > button,
.actions button {
  align-self: flex-start;
}

.preview {
  padding: 6px 8px;
  background: var(--fm-bg);
  border: 1px dashed var(--fm-border);
  border-radius: 6px;
}

.preview .content :deep(dl) {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 2px 10px;
  margin: 0;
}

.preview .content :deep(dt),
.muted {
  color: var(--fm-muted);
}

.preview .content :deep(dd) {
  margin: 0;
}

.buttons,
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.problems {
  margin: 0;
  padding-left: 16px;
  color: var(--fm-error);
}
</style>
