<script setup lang="ts">
/**
 * Layer rules as a table: order, pattern, generator and its parameters (a form
 * from the generator's JSON Schema). The server tries them on the floors'
 * layers while you type: which rule each layer gets, and what is wrong.
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { testLayerRules, type RuleDraft } from '@/api/mapping'
import type { GeneratorInfo, RuleTestResult } from '@floormesh/contracts'
import HelpLink from '@/components/HelpLink.vue'
import { formatNumber } from '@/lib/format'
import { fieldsOf, readField, type SchemaField } from '@/lib/schema-form'

const props = defineProps<{
  rules: RuleDraft[]
  /** The floors' layers and their shape counts, to try the rules on. */
  layers: { name: string; count: number }[]
  generators: GeneratorInfo[]
}>()
const emit = defineEmits<{ 'update:rules': [rules: RuleDraft[]] }>()
const { t } = useI18n()

/** A named group of a pattern, as the hint shows it. */
const GROUP_EXAMPLE = '(?P<type>\\w+)'

const open = ref<number | null>(null)
const result = ref<RuleTestResult | null>(null)
const failure = ref<string | null>(null)
let timer: ReturnType<typeof setTimeout> | undefined

const fields = computed(() => {
  const byName = new Map(props.generators.map((g) => [g.name, fieldsOf(g.params_schema)]))
  return (generator: string): SchemaField[] => byName.get(generator) ?? []
})
const problems = computed(() => {
  const map = new Map<number, string[]>()
  for (const p of result.value?.problems ?? [])
    map.set(p.rule, [...(map.get(p.rule) ?? []), p.problem])
  return map
})
const counts = computed(() => new Map(props.layers.map((l) => [l.name, l.count])))
const unmatched = computed(() => result.value?.layers.filter((l) => l.rule === null) ?? [])

function change(next: RuleDraft[]): void {
  emit('update:rules', next)
}

function update(index: number, patch: Partial<RuleDraft>): void {
  change(props.rules.map((rule, i) => (i === index ? { ...rule, ...patch } : rule)))
}

function setParam(index: number, field: SchemaField, raw: string | boolean): void {
  const params = { ...props.rules[index]!.params }
  const value = readField(field, raw)
  if (value === undefined) delete params[field.key]
  else params[field.key] = value
  update(index, { params })
}

function move(index: number, by: -1 | 1): void {
  const next = [...props.rules]
  const [rule] = next.splice(index, 1)
  next.splice(index + by, 0, rule!)
  change(next)
  if (open.value === index) open.value = index + by
}

function remove(index: number): void {
  change(props.rules.filter((_, i) => i !== index))
  open.value = null
}

function add(): void {
  change([...props.rules, { match: '^layer-name$', generator: 'passthrough', params: {} }])
  open.value = props.rules.length
}

function paramValue(rule: RuleDraft, field: SchemaField): string {
  const value = rule.params?.[field.key]
  return value === undefined || value === null ? '' : String(value)
}

/** How many shapes a layer has, as the interface's language writes numbers. */
function shapes(layer: string): string {
  const count = counts.value.get(layer)
  return count === undefined ? '' : formatNumber(count)
}

function paramText(params: Record<string, unknown>): string {
  return Object.entries(params)
    .map(([k, v]) => `${k}: ${String(v)}`)
    .join(', ')
}

async function run(): Promise<void> {
  try {
    result.value = await testLayerRules(
      props.rules.map((r) => ({ match: r.match, generator: r.generator, params: r.params ?? {} })),
      props.layers.map((l) => l.name),
    )
    failure.value = null
  } catch (error) {
    failure.value = error instanceof Error ? error.message : String(error)
  }
}

watch(
  () => [props.rules, props.layers],
  () => {
    clearTimeout(timer)
    timer = setTimeout(() => void run(), 300)
  },
  { deep: true, immediate: true },
)
onBeforeUnmount(() => clearTimeout(timer))
</script>

<template>
  <div class="rules-editor">
    <table class="list-table rules">
      <thead>
        <tr>
          <th>#</th>
          <th>{{ t('layerRules.pattern') }}</th>
          <th>{{ t('layerRules.generator') }}</th>
          <th>{{ t('layerRules.parameters') }}</th>
          <th />
        </tr>
      </thead>
      <tbody>
        <template v-for="(rule, index) in rules" :key="index">
          <tr :class="{ problem: problems.has(index + 1) }">
            <td>{{ index + 1 }}</td>
            <td>
              <input
                :name="`rule-${index + 1}-match`"
                class="code"
                :value="rule.match"
                spellcheck="false"
                @input="update(index, { match: ($event.target as HTMLInputElement).value })"
              />
              <p v-for="p in problems.get(index + 1)" :key="p" class="error">{{ p }}</p>
            </td>
            <td>
              <select
                :name="`rule-${index + 1}-generator`"
                :value="rule.generator"
                @change="
                  update(index, {
                    generator: ($event.target as HTMLSelectElement).value,
                    params: {},
                  })
                "
              >
                <option
                  v-if="!generators.some((g) => g.name === rule.generator)"
                  :value="rule.generator"
                >
                  {{ t('layerRules.unknown', { name: rule.generator }) }}
                </option>
                <option
                  v-for="g in generators"
                  :key="g.name"
                  :value="g.name"
                  :title="g.description ?? ''"
                >
                  {{ g.name }}
                </option>
              </select>
            </td>
            <td>
              <button type="button" class="link" @click="open = open === index ? null : index">
                {{ paramText(rule.params ?? {}) || t('layerRules.defaults') }}
              </button>
            </td>
            <td class="row-actions">
              <button
                type="button"
                :title="t('layerRules.up')"
                :aria-label="t('layerRules.up')"
                :disabled="index === 0"
                @click="move(index, -1)"
              >
                ↑
              </button>
              <button
                type="button"
                :title="t('layerRules.down')"
                :aria-label="t('layerRules.down')"
                :disabled="index === rules.length - 1"
                @click="move(index, 1)"
              >
                ↓
              </button>
              <button
                type="button"
                class="danger"
                :title="t('layerRules.remove')"
                :aria-label="t('layerRules.remove')"
                @click="remove(index)"
              >
                ×
              </button>
            </td>
          </tr>
          <tr v-if="open === index" class="params">
            <td />
            <td colspan="4">
              <div class="fields">
                <label
                  v-for="field in fields(rule.generator)"
                  :key="field.key"
                  :class="{ check: field.type === 'boolean' }"
                  :title="field.description ?? ''"
                >
                  {{ field.label }}
                  <select
                    v-if="field.type === 'choice'"
                    :name="`rule-${index + 1}-${field.key}`"
                    :value="paramValue(rule, field)"
                    @change="setParam(index, field, ($event.target as HTMLSelectElement).value)"
                  >
                    <option value="">
                      {{
                        t('layerRules.byDefault', {
                          value: field.fallback === null ? '' : String(field.fallback),
                        })
                      }}
                    </option>
                    <option v-for="o in field.options" :key="o" :value="o">{{ o }}</option>
                  </select>
                  <input
                    v-else-if="field.type === 'boolean'"
                    type="checkbox"
                    :name="`rule-${index + 1}-${field.key}`"
                    :checked="rule.params?.[field.key] === true"
                    @change="setParam(index, field, ($event.target as HTMLInputElement).checked)"
                  />
                  <input
                    v-else
                    :name="`rule-${index + 1}-${field.key}`"
                    :type="field.type === 'number' || field.type === 'integer' ? 'number' : 'text'"
                    :step="field.type === 'integer' ? 1 : 'any'"
                    :min="field.min ?? undefined"
                    :max="field.max ?? undefined"
                    :placeholder="field.fallback === null ? '' : String(field.fallback)"
                    :value="paramValue(rule, field)"
                    @change="setParam(index, field, ($event.target as HTMLInputElement).value)"
                  />
                </label>
              </div>
              <i18n-t keypath="layerRules.namedGroups" tag="p" class="muted" scope="global">
                <template #example
                  ><code>{{ GROUP_EXAMPLE }}</code></template
                >
              </i18n-t>
            </td>
          </tr>
        </template>
        <tr v-if="!rules.length">
          <td colspan="5" class="muted">{{ t('layerRules.none') }}</td>
        </tr>
      </tbody>
    </table>
    <div class="actions">
      <button type="button" @click="add">{{ t('layerRules.add') }}</button>
      <HelpLink guide="maps" section="layer-rules" :topic="t('helpTopics.layerRules')" />
    </div>

    <h4>{{ t('layerRules.layers') }}</h4>
    <p v-if="failure" class="error" role="alert">{{ failure }}</p>
    <p v-if="!layers.length" class="muted">{{ t('layerRules.noLayers') }}</p>
    <p v-else-if="unmatched.length" class="error" role="status">
      {{ t('layerRules.unmatched', { n: formatNumber(unmatched.length) }) }}
    </p>
    <table v-if="result && layers.length" class="list-table layers">
      <thead>
        <tr>
          <th>{{ t('layerRules.layer') }}</th>
          <th>{{ t('layerRules.shapes') }}</th>
          <th>{{ t('layerRules.rule') }}</th>
          <th>{{ t('layerRules.generatorAndParameters') }}</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="m in result.layers" :key="m.layer" :class="{ problem: !m.rule || m.problem }">
          <td>
            <code>{{ m.layer }}</code>
          </td>
          <td>{{ shapes(m.layer) }}</td>
          <td>{{ m.rule ?? t('layerRules.skipped') }}</td>
          <td>
            <template v-if="m.generator">
              {{ m.generator
              }}<span v-if="Object.keys(m.params).length" class="muted">
                · {{ paramText(m.params) }}</span
              >
            </template>
            <span v-if="m.problem" class="error"> {{ m.problem }}</span>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.rules input.code {
  width: 100%;
  font-family: ui-monospace, monospace;
}

.row-actions {
  white-space: nowrap;
}

.row-actions button {
  min-width: 24px; /* a target of 24 px at least (WCAG 2.5.8) */
  min-height: 24px;
  padding: 0 6px;
}

.params .fields {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
}

.params label {
  display: flex;
  flex-direction: column;
  font-size: 13px;
}

/* A box beside its words, a target of 24 px at least (WCAG 2.5.8). */
.params label.check {
  flex-direction: row;
  gap: 6px;
  align-items: center;
  min-height: 24px;
}

.params label.check input {
  order: -1;
}

button.link {
  min-height: 24px; /* a target of 24 px at least (WCAG 2.5.8) */
  border: none;
  background: none;
  padding: 0;
  color: var(--fm-accent);
  text-align: left;
  cursor: pointer;
}

tr.problem td:first-child {
  box-shadow: inset 3px 0 0 var(--fm-error);
}

p.error {
  margin: 2px 0 0;
  font-size: 12px;
}

h4 {
  margin: 1rem 0 0.4rem;
  font-size: 0.9rem;
}

.muted {
  color: var(--fm-muted);
}
</style>
