<script setup lang="ts">
/**
 * `/integrations`: the HTTP integrations (ADR-0036), for people with
 * `integrations:manage`. A definition is written in YAML; it can be tried before it
 * is saved, with sample values, and its calls are listed.
 */
import { dump, load } from 'js-yaml'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import {
  checkIntegration,
  createIntegration,
  deleteIntegration,
  fetchCalls,
  fetchIntegration,
  listIntegrations,
  tryIntegration,
  updateIntegration,
} from '@/api/integrations'
import type {
  Integration,
  IntegrationCall,
  IntegrationInfo,
  IntegrationResult,
  JsonValue,
} from '@floormesh/contracts'
import HelpLink from '@/components/HelpLink.vue'
import { formatNumber, formatTime } from '@/lib/format'

const EXAMPLE = `id: bench-status
title: A bench's status
method: GET
url: https://bench-api.example.com/benches/{bench}/status
headers:
  Authorization: Bearer {secrets.token}
secrets:
  token: env:BENCH_API_TOKEN
params:
  - id: bench
    example: B07
allowed_hosts: [bench-api.example.com]
results:
  state: $.state
`

const { t } = useI18n()

const integrations = ref<IntegrationInfo[]>([])
const selected = ref<string | null>(null)
const etag = ref<string | null>(null)
const text = ref(EXAMPLE)
const problems = ref<string[]>([])
const note = ref<string | null>(null)
const busy = ref(false)
const samples = ref<Record<string, string>>({})
const entity = ref('')
const result = ref<IntegrationResult | null>(null)
const calls = ref<IntegrationCall[]>([])

/** The definition being written, when it reads as YAML. */
const written = computed<Partial<Integration> | null>(() => {
  try {
    const parsed = load(text.value)
    return parsed && typeof parsed === 'object' ? (parsed as Partial<Integration>) : null
  } catch {
    return null
  }
})
const params = computed(() => (Array.isArray(written.value?.params) ? written.value.params : []))

async function refresh(): Promise<void> {
  integrations.value = await listIntegrations()
}

async function open(id: string | null): Promise<void> {
  selected.value = id
  problems.value = []
  note.value = null
  result.value = null
  calls.value = []
  if (id === null) {
    etag.value = null
    text.value = EXAMPLE
  } else {
    const { data, etag: tag } = await fetchIntegration(id)
    etag.value = tag
    text.value = dump(data.definition, { lineWidth: 100 })
    calls.value = await fetchCalls(id)
  }
  samples.value = Object.fromEntries(
    params.value.map((p) => [p.id, p.example == null ? '' : String(p.example)]),
  )
}

/** A sample as typed: JSON when it reads as JSON (`42`, `true`), else the text. */
function value(typed: string): JsonValue {
  if (typed === '') return null
  try {
    return JSON.parse(typed) as JsonValue
  } catch {
    return typed
  }
}

async function run(action: () => Promise<void>): Promise<void> {
  busy.value = true
  problems.value = []
  note.value = null
  try {
    await action()
  } catch (failure) {
    problems.value = (failure instanceof Error ? failure.message : String(failure)).split('\n')
  } finally {
    busy.value = false
  }
}

function definition(): Integration {
  if (!written.value) throw new Error(t('integrationsPage.notAnObject'))
  return written.value as Integration
}

const save = () =>
  run(async () => {
    const draft = definition()
    const check = await checkIntegration(draft)
    if (!check.valid) throw new Error(check.problems.join('\n'))
    const saved = selected.value
      ? await updateIntegration(draft, etag.value)
      : await createIntegration(draft)
    await refresh()
    await open(saved.definition.id)
    note.value = t('integrationsPage.saved', { revision: saved.revision })
  })

const remove = () =>
  run(async () => {
    if (!selected.value || !window.confirm(t('integrationsPage.removeAsk', { id: selected.value })))
      return
    await deleteIntegration(selected.value, etag.value)
    await refresh()
    await open(null)
  })

const attempt = () =>
  run(async () => {
    const values = Object.fromEntries(
      // The parameters the definition has now: samples of removed ones stay unsent.
      params.value
        .map((p) => [p.id, value(samples.value[p.id] ?? '')] as const)
        .filter(([, v]) => v !== null),
    )
    result.value = await tryIntegration(definition(), values, entity.value.trim() || null)
    if (selected.value) calls.value = await fetchCalls(selected.value)
  })

onMounted(async () => {
  await refresh()
  await open(null)
})
</script>

<template>
  <main class="integrations">
    <aside>
      <div class="section-head">
        <h1>{{ t('integrationsPage.title') }}</h1>
        <HelpLink guide="integrations" :topic="t('integrationsPage.title')" />
      </div>
      <p class="hint">{{ t('integrationsPage.about') }}</p>
      <button type="button" name="new" @click="open(null)">{{ t('integrationsPage.new') }}</button>
      <ul>
        <li v-for="i in integrations" :key="i.definition.id">
          <button
            type="button"
            :class="{ current: i.definition.id === selected }"
            @click="open(i.definition.id)"
          >
            <strong>{{ i.definition.title ?? i.definition.id }}</strong>
            <span>{{ i.definition.method }} {{ i.definition.allowed_hosts.join(', ') }}</span>
          </button>
        </li>
      </ul>
    </aside>

    <section class="editor">
      <h2>{{ selected ?? t('integrationsPage.newTitle') }}</h2>
      <textarea
        v-model="text"
        name="definition"
        spellcheck="false"
        :aria-label="t('integrationsPage.yaml')"
      />
      <div class="actions">
        <button type="button" name="save" class="primary" :disabled="busy" @click="save">
          {{ t('integrationsPage.save') }}
        </button>
        <button v-if="selected" type="button" name="delete" :disabled="busy" @click="remove">
          {{ t('integrationsPage.remove') }}
        </button>
        <span v-if="note" class="note" role="status">{{ note }}</span>
      </div>
      <ul v-if="problems.length" class="problems" role="alert">
        <li v-for="p in problems" :key="p">{{ p }}</li>
      </ul>

      <h3>{{ t('integrationsPage.tryIt') }}</h3>
      <p class="hint">{{ t('integrationsPage.tryAbout') }}</p>
      <div class="samples">
        <label v-for="p in params" :key="p.id">
          {{ p.label ?? p.id }}
          <input v-model="samples[p.id]" :name="`param-${p.id}`" />
        </label>
        <label :title="t('integrationsPage.entityAbout')">
          {{ t('integrationsPage.entity') }}
          <input v-model="entity" name="entity" :placeholder="t('integrationsPage.entityNone')" />
        </label>
      </div>
      <button type="button" name="try" :disabled="busy || !written" @click="attempt">
        {{ t('integrationsPage.try') }}
      </button>

      <div v-if="result" class="result" :class="result.outcome">
        <p>
          <strong>{{ t(`integrationsPage.outcomes.${result.outcome}`) }}</strong>
          <span v-if="result.status">
            · {{ t('integrationsPage.http', { status: String(result.status) }) }}</span
          >
          · {{ t('integrationsPage.ms', { ms: formatNumber(result.duration_ms) }) }}
          <span v-if="result.error"> · {{ result.error }}</span>
        </p>
        <dl v-if="Object.keys(result.values).length">
          <template v-for="(v, name) in result.values" :key="name">
            <dt>{{ name }}</dt>
            <dd>{{ JSON.stringify(v) }}</dd>
          </template>
        </dl>
        <pre
          v-if="result.answer !== null"
          role="region"
          tabindex="0"
          :aria-label="t('integrationsPage.answer')"
          >{{
            typeof result.answer === 'string'
              ? result.answer
              : JSON.stringify(result.answer, null, 2)
          }}</pre>
      </div>

      <template v-if="selected">
        <h3>{{ t('integrationsPage.calls') }}</h3>
        <p v-if="!calls.length" class="hint">{{ t('integrationsPage.noCalls') }}</p>
        <table v-else class="calls">
          <tr v-for="c in [...calls].reverse()" :key="c.at + c.target">
            <td>{{ formatTime(c.at) }}</td>
            <td>{{ c.by }}</td>
            <td>{{ c.method }} {{ c.target }}</td>
            <td :class="c.outcome">
              {{ t(`integrationsPage.outcomes.${c.outcome}`)
              }}<template v-if="c.status"> {{ c.status }}</template>
            </td>
            <td>{{ t('integrationsPage.ms', { ms: formatNumber(c.duration_ms) }) }}</td>
            <td>{{ c.error }}</td>
          </tr>
        </table>
      </template>
    </section>
  </main>
</template>

<style scoped>
.integrations {
  display: grid;
  grid-template-columns: 280px minmax(0, 1fr);
  gap: 24px;
  padding: 16px 24px;
  /* Ids, hosts and addresses break rather than widen the page. */
  overflow-wrap: anywhere;
}

/* Targets of 24 px at least (WCAG 2.5.8). */
button {
  min-height: 24px;
}

aside ul {
  margin: 12px 0 0;
  padding: 0;
  list-style: none;
}

aside li button {
  display: grid;
  box-sizing: border-box;
  width: 100%;
  margin-bottom: 4px;
  padding: 6px 8px;
  text-align: left;
  background: none;
  border: 1px solid transparent;
  border-radius: 6px;
}

aside li button.current {
  border-color: var(--fm-border);
  background: var(--fm-surface);
}

aside li span,
.hint {
  color: var(--fm-muted);
  font-size: 13px;
}

h1 {
  margin: 0;
  font-size: 18px;
}

textarea {
  box-sizing: border-box;
  width: 100%;
  min-height: 320px;
  font:
    13px/1.5 ui-monospace,
    monospace;
}

.actions,
.samples {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: end;
  margin: 8px 0;
}

.samples label {
  display: grid;
  gap: 2px;
  font-size: 13px;
}

.samples input {
  box-sizing: border-box;
  max-width: 100%;
}

.problems {
  color: var(--fm-danger, #cf222e);
}

.result {
  margin-top: 12px;
  padding: 8px 12px;
  border: 1px solid var(--fm-border);
  border-left-width: 4px;
  border-radius: 6px;
}

.result.ok,
.result.cached {
  border-left-color: #1a7f37;
}

.result.failed,
.result.refused {
  border-left-color: #cf222e;
}

.result dl {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 2px 12px;
}

.result dd {
  margin: 0;
  font-family: ui-monospace, monospace;
}

.result pre {
  max-height: 320px;
  overflow: auto;
  font-size: 12px;
}

.calls {
  width: 100%;
  font-size: 13px;
  border-collapse: collapse;
}

.calls td {
  padding: 3px 8px;
  border-bottom: 1px solid var(--fm-border);
}

td.failed,
td.refused {
  color: #cf222e;
}

/* On a narrow screen, the list above the editor. */
@media (max-width: 720px) {
  .integrations {
    grid-template-columns: minmax(0, 1fr);
    padding: 12px 16px;
  }
}

/* 320 px wide, nothing scrolls sideways (WCAG 1.4.10): the samples one per line, a call's
   cells one after the other. */
@media (max-width: 480px) {
  .samples {
    flex-direction: column;
    align-items: stretch;
  }

  .samples input {
    width: 100%;
  }

  .calls,
  .calls tbody {
    display: block;
  }

  .calls tr {
    display: flex;
    flex-wrap: wrap;
    gap: 0 8px;
    padding: 4px 0;
    border-bottom: 1px solid var(--fm-border);
  }

  .calls td {
    padding: 0;
    border: 0;
  }
}
</style>
