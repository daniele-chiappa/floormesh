<script setup lang="ts">
/**
 * One field of a form made from a JSON Schema (a connector type's config): objects,
 * strings, choices, numbers, switches, lists of values or of objects, and fields that
 * may be left unset. What it cannot draw (unions, free maps, any JSON) is edited as
 * YAML in place. The value holds what was set only: defaults show as placeholders.
 * Secrets (`format: password`) hold references, never the secret (ADR 0032).
 *
 * A field is named from the dictionary of connectors' fields with its key beside it
 * (`lib/config-problems.ts`), marked when its object requires it, and shows beside it what
 * the server's check found there (`CONFIG_PROBLEMS`, iteration 27).
 */
import { dump, load } from 'js-yaml'
import { computed, inject, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { CONFIG_PROBLEMS, fieldLabel, pathKey } from '@/lib/config-problems'

defineOptions({ name: 'SchemaField' })

type Schema = Record<string, unknown>

const props = withDefaults(
  defineProps<{
    schema: Schema
    root: Schema
    modelValue: unknown
    name: string
    readonly?: boolean
    /** Where the field is in the definition: `config`, `subscriptions`, `0`. */
    path?: readonly (string | number)[]
    /** Its key in its object (an item of a list: the list's), which names it. */
    fieldKey?: string
    /** An item of a list: its place in it. */
    index?: number
    required?: boolean
    /** Sections right under the root open, for a new definition. */
    openFirst?: boolean
    depth?: number
  }>(),
  { readonly: false, path: undefined, fieldKey: undefined, index: undefined, depth: 0 },
)
const emit = defineEmits<{ 'update:modelValue': [value: unknown] }>()
const { t } = useI18n()

function resolve(node: Schema): Schema {
  const ref = node.$ref
  if (typeof ref === 'string' && ref.startsWith('#/$defs/')) {
    const defs = (props.root.$defs ?? {}) as Record<string, Schema>
    const target = defs[ref.slice('#/$defs/'.length)] ?? {}
    return { ...target, ...Object.fromEntries(Object.entries(node).filter(([k]) => k !== '$ref')) }
  }
  return node
}

/** The schema with an optional (`anyOf` with `null`) unwrapped. */
const shape = computed(() => {
  const node = resolve(props.schema)
  const options = node.anyOf as Schema[] | undefined
  if (Array.isArray(options)) {
    const others = options.filter((o) => o.type !== 'null')
    if (others.length === 1 && others.length < options.length) {
      return {
        node: { ...resolve(others[0]!), default: node.default, title: node.title },
        optional: true,
      }
    }
  }
  return { node, optional: false }
})
const node = computed(() => shape.value.node)
const here = computed(() => props.path ?? [props.name])
const where = computed(() => pathKey(here.value))
const key = computed(() => props.fieldKey ?? props.name)
/** Named from the dictionary, an item by its place (the schema's titles are class names). */
const title = computed(() => {
  if (props.name === 'config') return t('schemaField.configuration')
  const label = fieldLabel(key.value)
  return props.index === undefined ? label : `${label} ${props.index + 1}`
})
/** The key beside the name, for who writes the YAML; not for an item or the root. */
const shownKey = computed(() =>
  props.index === undefined && props.name !== 'config' ? key.value : null,
)
const requiredKeys = computed(() => (node.value.required ?? []) as string[])

const problems = inject(CONFIG_PROBLEMS, null)
/** What the check found here; a field edited as YAML takes what is under it too. */
const found = computed(() => {
  if (!problems) return []
  const own = problems.at(where.value)
  return kind.value === 'yaml' && problems.under(where.value) && !own.length
    ? [t('schemaField.problemInside')]
    : own
})
const problemId = computed(() =>
  found.value.length ? `problem-${where.value.replace(/[^\w-]/g, '-')}` : undefined,
)
const invalid = computed(() => (found.value.length ? 'true' : undefined))
const opened = computed(
  () =>
    props.modelValue !== undefined ||
    props.name === 'config' ||
    props.required ||
    (problems?.under(where.value) ?? false) ||
    (props.openFirst && props.depth === 1),
)
const description = computed(() => node.value.description as string | undefined)
const fallback = computed(() => node.value.default)

const kind = computed(() => {
  const n = node.value
  if (Array.isArray(n.enum)) return 'enum'
  if (n.type === 'object' && n.properties) {
    // Written as a string where the schema has an object: the model takes that
    // shorthand (a mapping's `"$.x"` for `{path: "$.x"}`), so it is edited as written.
    return typeof props.modelValue === 'string' ? 'string' : 'object'
  }
  if (n.type === 'boolean') return 'boolean'
  if (n.type === 'integer' || n.type === 'number') return 'number'
  if (n.type === 'string') return n.format === 'password' ? 'secret' : 'string'
  if (n.type === 'array') {
    const items = resolve((n.items ?? {}) as Schema)
    if (items.type === 'object' && items.properties) return 'objects'
    if (['string', 'integer', 'number'].includes(items.type as string) || items.enum)
      return 'values'
  }
  return 'yaml'
})

function set(value: unknown): void {
  emit('update:modelValue', value)
}

// --- objects -------------------------------------------------------------------------
const properties = computed(() => (node.value.properties ?? {}) as Record<string, Schema>)
const objectValue = computed(() => (props.modelValue ?? {}) as Record<string, unknown>)
function setProperty(key: string, value: unknown): void {
  const next = { ...objectValue.value }
  if (value === undefined) delete next[key]
  else next[key] = value
  set(Object.keys(next).length || !shape.value.optional ? next : undefined)
}

// --- scalars -------------------------------------------------------------------------
const placeholder = computed(() =>
  fallback.value === undefined || fallback.value === null ? '' : String(fallback.value),
)
function setText(text: string): void {
  if (text === '') return set(undefined)
  if (kind.value === 'number') {
    const number = Number(text)
    return set(Number.isNaN(number) ? text : number)
  }
  set(text)
}
/** The choice of leaving a field unset: its default, if it has one. */
const unset = computed(() =>
  placeholder.value ? t('schemaField.default', { value: placeholder.value }) : '—',
)
/** A choice as the schema has it (QoS `1` is a number, not the text of the option). */
function setChoice(text: string): void {
  const choices = (node.value.enum ?? []) as unknown[]
  set(text === '' ? undefined : choices.find((choice) => String(choice) === text))
}
const checked = computed(() => (props.modelValue ?? fallback.value ?? false) as boolean)

// --- lists ---------------------------------------------------------------------------
const itemSchema = computed(() => resolve((node.value.items ?? {}) as Schema))
const listValue = computed(
  () => (Array.isArray(props.modelValue) ? props.modelValue : []) as unknown[],
)
const listText = computed(() => listValue.value.join(', '))
function setList(text: string): void {
  const numeric = itemSchema.value.type === 'integer' || itemSchema.value.type === 'number'
  const items = text
    .split(',')
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part) => (numeric && !Number.isNaN(Number(part)) ? Number(part) : part))
  set(items.length ? items : undefined)
}
function setItem(index: number, value: unknown): void {
  const next = [...listValue.value]
  next[index] = value ?? {}
  set(next)
}
function addItem(): void {
  set([...listValue.value, {}])
}
function removeItem(index: number): void {
  const next = listValue.value.filter((_, i) => i !== index)
  set(next.length ? next : undefined)
}

// --- YAML, for what the form cannot draw --------------------------------------------
const yamlText = ref('')
const yamlProblem = ref<string | null>(null)
watch(
  () => props.modelValue,
  (value) => {
    if (kind.value !== 'yaml') return
    yamlText.value = value === undefined ? '' : dump(value, { lineWidth: 100 }).trimEnd()
  },
  { immediate: true },
)
function setYaml(): void {
  yamlProblem.value = null
  if (!yamlText.value.trim()) return set(undefined)
  try {
    set(load(yamlText.value))
  } catch (failure) {
    yamlProblem.value =
      failure instanceof Error ? failure.message.split('\n')[0]! : t('schemaField.notYaml')
  }
}
</script>

<template>
  <details v-if="kind === 'object'" class="object" :open="opened" :data-path="where">
    <summary>
      {{ title }}<span v-if="required" class="required" aria-hidden="true">*</span>
      <code v-if="shownKey" class="key">{{ shownKey }}</code>
      <span v-if="shape.optional" class="muted">{{ t('schemaField.optional') }}</span>
    </summary>
    <p v-if="found.length" :id="problemId" class="error hint">{{ found.join(' ') }}</p>
    <!-- The server's own words, in English until it says them in other languages. -->
    <p v-if="description" class="muted hint" lang="en">{{ description }}</p>
    <SchemaField
      v-for="(child, childKey) in properties"
      :key="childKey"
      :schema="child"
      :root="root"
      :name="String(childKey)"
      :path="[...here, String(childKey)]"
      :field-key="String(childKey)"
      :required="requiredKeys.includes(String(childKey))"
      :open-first="openFirst"
      :depth="depth + 1"
      :model-value="objectValue[childKey]"
      :readonly="readonly"
      @update:model-value="setProperty(String(childKey), $event)"
    />
  </details>

  <label v-else-if="kind === 'boolean'" class="switch" :data-path="where">
    <input
      type="checkbox"
      :name="name"
      :checked="checked"
      :disabled="readonly"
      :aria-invalid="invalid"
      :aria-describedby="problemId"
      @change="set(($event.target as HTMLInputElement).checked)"
    />
    {{ title }} <code v-if="shownKey" class="key">{{ shownKey }}</code>
    <span v-if="found.length" :id="problemId" class="error hint">{{ found.join(' ') }}</span>
  </label>

  <label v-else-if="kind === 'enum'" class="field" :data-path="where">
    <span
      >{{ title }}<span v-if="required" class="required" aria-hidden="true">*</span>
      <code v-if="shownKey" class="key">{{ shownKey }}</code></span
    >
    <select
      :name="name"
      :value="modelValue ?? ''"
      :disabled="readonly"
      :required="required"
      :aria-invalid="invalid"
      :aria-describedby="problemId"
      @change="setChoice(($event.target as HTMLSelectElement).value)"
    >
      <option value="">{{ unset }}</option>
      <option v-for="choice of node.enum as unknown[]" :key="String(choice)" :value="choice">
        {{ choice }}
      </option>
    </select>
    <span v-if="found.length" :id="problemId" class="error hint">{{ found.join(' ') }}</span>
  </label>

  <label
    v-else-if="kind === 'string' || kind === 'number' || kind === 'secret'"
    class="field"
    :data-path="where"
  >
    <span
      >{{ title }}<span v-if="required" class="required" aria-hidden="true">*</span>
      <code v-if="shownKey" class="key">{{ shownKey }}</code></span
    >
    <input
      :name="name"
      :type="kind === 'number' ? 'number' : 'text'"
      :value="modelValue ?? ''"
      :placeholder="kind === 'secret' ? t('schemaField.secret') : placeholder"
      :readonly="readonly"
      :required="required"
      :aria-invalid="invalid"
      :aria-describedby="problemId"
      autocomplete="off"
      @change="setText(($event.target as HTMLInputElement).value)"
    />
    <span v-if="found.length" :id="problemId" class="error hint">{{ found.join(' ') }}</span>
    <span v-if="kind === 'secret'" class="muted hint">{{ t('schemaField.secretHelp') }}</span>
    <span v-else-if="description" class="muted hint" lang="en">{{ description }}</span>
  </label>

  <label v-else-if="kind === 'values'" class="field" :data-path="where">
    <span
      >{{ title }}<span v-if="required" class="required" aria-hidden="true">*</span>
      <code v-if="shownKey" class="key">{{ shownKey }}</code>
      <span class="muted">{{ t('schemaField.commas') }}</span></span
    >
    <input
      :name="name"
      :value="listText"
      :placeholder="Array.isArray(fallback) ? fallback.join(', ') : ''"
      :readonly="readonly"
      :required="required"
      :aria-invalid="invalid"
      :aria-describedby="problemId"
      @change="setList(($event.target as HTMLInputElement).value)"
    />
    <span v-if="found.length" :id="problemId" class="error hint">{{ found.join(' ') }}</span>
  </label>

  <fieldset
    v-else-if="kind === 'objects'"
    class="objects"
    :data-path="where"
    :aria-invalid="invalid"
    :aria-describedby="problemId"
  >
    <legend>
      {{ title }}<span v-if="required" class="required" aria-hidden="true">*</span>
      <code v-if="shownKey" class="key">{{ shownKey }}</code>
    </legend>
    <p v-if="found.length" :id="problemId" class="error hint">{{ found.join(' ') }}</p>
    <div v-for="(item, index) of listValue" :key="index" class="item">
      <SchemaField
        :schema="itemSchema"
        :root="root"
        :name="`${name}-${index + 1}`"
        :path="[...here, index]"
        :field-key="key"
        :index="index"
        :open-first="openFirst"
        :depth="depth + 1"
        :model-value="item"
        :readonly="readonly"
        @update:model-value="setItem(index, $event)"
      />
      <button v-if="!readonly" type="button" class="danger" @click="removeItem(index)">
        {{ t('schemaField.remove') }}
      </button>
    </div>
    <button v-if="!readonly" type="button" @click="addItem">{{ t('schemaField.add') }}</button>
  </fieldset>

  <label v-else class="field" :data-path="where">
    <span
      >{{ title }}<span v-if="required" class="required" aria-hidden="true">*</span>
      <code v-if="shownKey" class="key">{{ shownKey }}</code>
      <span class="muted">{{ t('schemaField.yaml') }}</span></span
    >
    <textarea
      v-model="yamlText"
      class="code small"
      :name="name"
      :readonly="readonly"
      :aria-invalid="invalid"
      :aria-describedby="problemId"
      rows="3"
      @change="setYaml"
    />
    <span v-if="found.length" :id="problemId" class="error hint">{{ found.join(' ') }}</span>
    <span v-if="yamlProblem" class="error hint">{{ yamlProblem }}</span>
  </label>
</template>

<style scoped>
.object,
.objects {
  margin: 0.5rem 0;
  padding: 0.4rem 0.75rem 0.6rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
}

summary {
  cursor: pointer;
  font-size: 0.9rem;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  margin: 0.4rem 0;
  font-size: 0.85rem;
  color: var(--fm-muted);
}

/* The box beside its words, a target of 24 px at least (WCAG 2.5.8). */
.switch {
  display: flex;
  gap: 0.4rem;
  align-items: center;
  min-height: 24px;
  margin: 0.4rem 0;
  font-size: 0.85rem;
}

.hint {
  font-size: 0.78rem;
}

.error.hint {
  color: var(--fm-error);
}

/* A required field's mark; the form says what it means. */
.required {
  margin-left: 0.15rem;
  color: var(--fm-error);
}

/* The key the YAML writes, beside the field's name. */
.key {
  margin-left: 0.35rem;
  font-size: 0.75rem;
  color: var(--fm-muted);
}

legend,
summary {
  overflow-wrap: anywhere;
}

.item {
  display: flex;
  gap: 0.5rem;
  align-items: flex-start;
}

.item > :first-child {
  flex: 1;
}

/* Remove and Add: targets of 24 px at least (WCAG 2.5.8). */
.objects button {
  min-width: 24px;
  min-height: 24px;
}

textarea.code.small {
  min-height: 4rem;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.8rem;
}
</style>
