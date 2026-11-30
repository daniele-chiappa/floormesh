<script setup lang="ts">
/**
 * The connectors page (DC3): every instance with its health, a form made from its type's
 * schema or its YAML, checking, trying the connection and saving it, starting and
 * stopping it, and what happened to it. Read-only without `connectors:manage`, and for
 * the instances of the connectors file until they are taken over (ADR 0032).
 *
 * A new connector starts from what it connects (iteration 27): its type said in words, its
 * required fields marked and open, a message to try before its mapping (and an example to
 * start from, for the types that map messages), and what the check finds beside each
 * field, in the person's language, the first one focused.
 */
import { dump, load } from 'js-yaml'
import { computed, nextTick, onMounted, onUnmounted, provide, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'

import {
  checkInstance,
  createInstance,
  deleteInstance,
  fetchInstance,
  fetchDeliveries,
  fetchLog,
  listHealth,
  listInstances,
  listTypes,
  restartInstance,
  takeOver,
  testInstance,
  tryMapping,
  updateInstance,
} from '@/api/connectors'
import { ApiError } from '@/api/http'
import OpcUaTools from '@/components/OpcUaTools.vue'
import SchemaField from '@/components/SchemaField.vue'
import type {
  ConfigProblem,
  ConnectorDeliveries,
  ConnectorHealth,
  ConnectorInstance,
  ConnectorInstanceInfo,
  ConnectorLogEntry,
  ConnectorProbe,
  ConnectorTypeInfo,
  MappingTrial,
} from '@floormesh/contracts'
import HelpLink from '@/components/HelpLink.vue'
import { useSession } from '@/stores/session'
import { formatNumber, formatTime } from '@/lib/format'
import {
  CONFIG_PROBLEMS,
  configProblems,
  pathKey,
  problemText,
  whereText,
} from '@/lib/config-problems'
import { exampleOf } from '@/lib/connector-examples'

const REFRESH_MS = 2000

const { t, te } = useI18n()
const session = useSession()
const instances = ref<ConnectorInstanceInfo[]>([])
const health = ref<ConnectorHealth[]>([])
const types = ref<ConnectorTypeInfo[]>([])
const error = ref<string | null>(null)
const notice = ref<string | null>(null)
const busy = ref(false)

const selected = ref<string | null>(null)
const isNew = ref(false)
const definition = ref<ConnectorInstance | null>(null)
const etag = ref<string | null>(null)
const managedBy = ref<'file' | 'database'>('database')
const mode = ref<'form' | 'yaml'>('form')
const yamlText = ref('')
/** What the check found: in English (`problems`), and where (`issues`) when it says. */
const problems = ref<string[]>([])
const issues = ref<ConfigProblem[]>([])
const probe = ref<ConnectorProbe | null>(null)
const log = ref<ConnectorLogEntry[]>([])
/** An outbound instance's deliveries through its outbox, when it has any (ADR-0042). */
const deliveries = ref<ConnectorDeliveries | null>(null)
const sampleTopic = ref('')
const samplePayload = ref('{\n  \n}')
const trial = ref<MappingTrial | null>(null)
const editor = ref<HTMLElement | null>(null)
const summary = ref<HTMLElement | null>(null)
let timer: ReturnType<typeof setInterval> | undefined

const route = useRoute()
const canManage = computed(() => session.user?.can_manage_connectors ?? false)
const readonly = computed(() => !canManage.value || (!isNew.value && managedBy.value === 'file'))
const healthOf = computed(() => new Map(health.value.map((h) => [h.id, h])))
/** The type being edited: the form's, or the one the YAML names as it is typed. */
const editedType = computed(() => {
  if (mode.value === 'form') return definition.value?.type
  try {
    const parsed = load(yamlText.value) as { type?: unknown } | null
    return typeof parsed?.type === 'string' ? parsed.type : definition.value?.type
  } catch {
    return definition.value?.type
  }
})
const typeInfo = computed(() => types.value.find((t) => t.type === editedType.value))
/** Types that map messages: MQTT's (`subscriptions`), or pushes (`routes`, webhook-in). */
const mapsMessages = computed(() => {
  const properties = (typeInfo.value?.config_schema.properties ?? {}) as Record<string, unknown>
  return (
    typeInfo.value?.direction === 'inbound' &&
    ('subscriptions' in properties || 'routes' in properties)
  )
})
/** A push's path stands for the topic (webhook-in). */
const pushes = computed(
  () => 'routes' in ((typeInfo.value?.config_schema.properties ?? {}) as object),
)
const configSchema = computed(
  () => (typeInfo.value?.config_schema ?? {}) as Record<string, unknown>,
)
/** Where a new connector of this type may start from. */
const example = computed(() => (isNew.value ? exampleOf(definition.value?.type) : null))
/** What the check found, beside each field of the form. */
const found = computed(() => configProblems(issues.value))
provide(CONFIG_PROBLEMS, {
  at: (path) => found.value.at(path),
  under: (path) => found.value.under(path),
})
/** The top fields' problems, beside them. */
const idProblem = computed(() => found.value.at('id').join(' '))
const typeProblem = computed(() => found.value.at('type').join(' '))
const lostProblem = computed(() => found.value.at('lost_after').join(' '))
/** What to fix, listed above the form: each where it is, or as the server said it. */
const toFix = computed(() =>
  issues.value.length
    ? issues.value.map((issue) => ({
        path: issue.path,
        where: whereText(issue.path),
        text: problemText(issue),
      }))
    : problems.value.map((text) => ({ path: null, where: '', text })),
)

function typeName(type: string): string {
  return te(`connectorTypes.${type}.name`) ? t(`connectorTypes.${type}.name`) : type
}

function typeWhat(type: string): string {
  return te(`connectorTypes.${type}.what`) ? t(`connectorTypes.${type}.what`) : ''
}

function stateName(state: string): string {
  return te(`connectorsPage.states.${state}`) ? t(`connectorsPage.states.${state}`) : state
}

function deliveryState(state: string): string {
  const key = `connectorsPage.deliveries.states.${state}`
  return te(key) ? t(key) : state
}

function message(failure: unknown): string {
  if (failure instanceof ApiError && failure.status === 412) {
    return t('connectorsPage.changedMeanwhile')
  }
  return failure instanceof ApiError || failure instanceof Error ? failure.message : String(failure)
}

function stateOf(info: ConnectorInstanceInfo): string {
  if (!info.definition.enabled) return 'disabled'
  return healthOf.value.get(info.definition.id)?.state ?? 'stopped'
}

async function refresh(): Promise<void> {
  const [listed, now] = await Promise.all([listInstances(), listHealth()])
  instances.value = listed
  health.value = now
  if (selected.value && !isNew.value) {
    log.value = await fetchLog(selected.value)
    deliveries.value =
      typeInfo.value?.direction === 'outbound' ? await fetchDeliveries(selected.value) : null
  }
}

async function act(action: () => Promise<unknown>, done?: string): Promise<boolean> {
  busy.value = true
  error.value = null
  notice.value = null
  try {
    await action()
    await refresh()
    if (done) notice.value = done
    return true
  } catch (failure) {
    error.value = message(failure)
    return false
  } finally {
    busy.value = false
  }
}

function clearProblems(): void {
  problems.value = []
  issues.value = []
}

async function open(id: string): Promise<void> {
  await act(async () => {
    const { data, etag: tag } = await fetchInstance(id)
    selected.value = id
    isNew.value = false
    definition.value = structuredClone(data.definition)
    etag.value = tag
    managedBy.value = data.managed_by
    mode.value = 'form'
    clearProblems()
    probe.value = null
  })
}

function create(): void {
  selected.value = null
  isNew.value = true
  managedBy.value = 'database'
  etag.value = null
  mode.value = 'form'
  clearProblems()
  probe.value = null
  log.value = []
  deliveries.value = null
  trial.value = null
  definition.value = {
    id: '',
    type: types.value[0]?.type ?? 'mqtt-generic',
    enabled: true,
    lost_after: null,
    manual_positions: false,
    config: {},
  }
}

// A new connector's type chosen again: its config starts over, its problems with it.
watch(
  () => definition.value?.type,
  (type, before) => {
    if (!isNew.value || !definition.value || before === undefined || type === before) return
    definition.value.config = {}
    clearProblems()
    trial.value = null
  },
)

/** The example of the type: its definition in the form, its message in the trial. */
function startFromExample(): void {
  const found = example.value
  if (!found || !definition.value) return
  definition.value = {
    ...definition.value,
    id: definition.value.id || found.id,
    config: found.config,
  }
  sampleTopic.value = found.topic
  samplePayload.value = found.payload
  clearProblems()
}

/** The definition as the editor has it now, from the form or from the YAML. */
function current(): ConnectorInstance | null {
  if (mode.value === 'form') return definition.value
  try {
    const parsed = load(yamlText.value) as ConnectorInstance
    if (!parsed || typeof parsed !== 'object') throw new Error(t('connectorsPage.notMapping'))
    return parsed
  } catch (failure) {
    const problem = failure instanceof Error ? failure.message.split('\n')[0] : String(failure)
    error.value = t('connectorsPage.yamlProblem', { problem })
    return null
  }
}

function switchMode(next: 'form' | 'yaml'): void {
  if (next === mode.value || !definition.value) return
  if (next === 'yaml') {
    yamlText.value = dump(definition.value, { lineWidth: 100 })
    mode.value = 'yaml'
    return
  }
  const parsed = current()
  if (parsed) {
    definition.value = parsed
    mode.value = 'form'
  }
}

/** The tabs Form and YAML: the arrows move between them (WAI-ARIA tabs). */
function tabKey(event: KeyboardEvent): void {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  const next = mode.value === 'form' ? 'yaml' : 'form'
  switchMode(event.key === 'Home' ? 'form' : event.key === 'End' ? 'yaml' : next)
  void nextTick(() =>
    editor.value?.querySelector<HTMLElement>('[role=tab][aria-selected=true]')?.focus(),
  )
}

/** The field a problem is about: its section opened, it focused. */
function focusField(path: readonly (string | number)[] | null): void {
  const root = editor.value
  if (!root || !path) return
  const target = root.querySelector<HTMLElement>(`[data-path="${CSS.escape(pathKey(path))}"]`)
  if (!target) return
  for (let at: HTMLElement | null = target; at && at !== root; at = at.parentElement) {
    if (at instanceof HTMLDetailsElement) at.open = true
  }
  const control = target.matches('input, select, textarea')
    ? target
    : target.querySelector<HTMLElement>('input, select, textarea, summary, button')
  ;(control ?? target).focus()
}

/** After a check that found something: the first field to fix, else the list. */
async function focusFirst(): Promise<void> {
  await nextTick()
  const first = editor.value?.querySelector<HTMLElement>('[aria-invalid="true"]')
  if (first) {
    if (first.matches('input, select, textarea')) first.focus()
    else focusField(issues.value[0]?.path ?? null)
  } else summary.value?.focus()
}

/** The check's answer, kept; true when it could be saved. */
async function checked(value: ConnectorInstance): Promise<boolean> {
  const result = await checkInstance(value)
  problems.value = [...result.problems]
  issues.value = [...(result.issues ?? [])]
  return result.valid
}

async function check(): Promise<void> {
  const value = current()
  if (!value) return
  let valid = false
  await act(async () => {
    valid = await checked(value)
    if (valid) notice.value = t('connectorsPage.couldSave')
  })
  if (!valid && (issues.value.length || problems.value.length)) await focusFirst()
}

async function test(): Promise<void> {
  const value = current()
  if (!value) return
  await act(async () => {
    probe.value = await testInstance(value)
  })
}

/** Change the definition being edited, in the form or in its YAML. */
function edit(change: (config: Record<string, unknown>) => void): void {
  const value = current()
  if (!value) return
  const config = (value.config ?? {}) as Record<string, unknown>
  change(config)
  const changed = { ...value, config }
  if (mode.value === 'yaml') yamlText.value = dump(changed, { lineWidth: 100 })
  else definition.value = changed
}

/** An OPC UA server's certificate accepted (ADR-0054): trusted, then tried again. */
async function accept(sha256: string): Promise<void> {
  edit((config) => {
    const trusted = Array.isArray(config.trusted) ? (config.trusted as string[]) : []
    if (!trusted.includes(sha256)) config.trusted = [...trusted, sha256]
  })
  await test()
}

/** A variable found browsing an OPC UA server, added to a device (a new one if need be). */
function addNode(device: string, node: { attribute: string; node: string }): void {
  edit((config) => {
    type Device = { id: string; nodes?: { attribute: string; node?: string }[] }
    const devices = Array.isArray(config.devices) ? [...(config.devices as Device[])] : []
    const at = devices.findIndex((d) => d.id === device)
    const target: Device = at >= 0 ? { ...devices[at]! } : { id: device, nodes: [] }
    const nodes = [...(target.nodes ?? [])]
    let attribute = node.attribute
    for (let n = 2; nodes.some((each) => each.attribute === attribute); n += 1) {
      attribute = `${node.attribute}_${n}`
    }
    target.nodes = [...nodes, { attribute, node: node.node }]
    if (at >= 0) devices[at] = target
    else devices.push(target)
    config.devices = devices
  })
  notice.value = t('connectorsPage.nodeAdded', { node: node.node, device })
}

async function tryIt(): Promise<void> {
  const value = current()
  if (!value) return
  await act(async () => {
    trial.value = await tryMapping(value, sampleTopic.value, samplePayload.value)
  })
}

function patchText(patch: unknown): string {
  return dump(patch, { lineWidth: 100, skipInvalid: true }).trimEnd()
}

async function save(): Promise<void> {
  const value = current()
  if (!value) return
  clearProblems()
  const saved = await act(async () => {
    const info = isNew.value ? await createInstance(value) : await updateInstance(value, etag.value)
    selected.value = info.definition.id
    isNew.value = false
    definition.value = structuredClone(info.definition)
    etag.value = String(info.revision)
    managedBy.value = info.managed_by
  }, t('connectorsPage.saved'))
  if (saved || !(error.value?.includes('\n') || error.value?.includes(':'))) return
  // Refused as invalid: what to fix, each beside its field.
  try {
    if (!(await checked(value))) {
      error.value = null
      await focusFirst()
    }
  } catch {
    if (error.value?.includes('\n')) problems.value = error.value.split('\n')
  }
}

async function toggle(info: ConnectorInstanceInfo): Promise<void> {
  const enabled = !info.definition.enabled
  const id = info.definition.id
  await act(
    () => updateInstance({ ...info.definition, enabled }, String(info.revision)),
    enabled ? t('connectorsPage.started', { id }) : t('connectorsPage.stopped', { id }),
  )
  if (selected.value === id) await open(id)
}

async function restart(): Promise<void> {
  const id = selected.value
  if (id) await act(() => restartInstance(id), t('connectorsPage.restarted', { id }))
}

async function takeOverSelected(): Promise<void> {
  const id = selected.value
  if (!id) return
  if (await act(() => takeOver(id), t('connectorsPage.takenOver', { id }))) await open(id)
}

async function remove(): Promise<void> {
  const id = selected.value
  if (!id) return
  if (!window.confirm(t('connectorsPage.removeConfirm', { id }))) return
  if (await act(() => deleteInstance(id, etag.value), t('connectorsPage.removed', { id }))) {
    selected.value = null
    definition.value = null
  }
}

function time(iso: string): string {
  return formatTime(iso)
}

onMounted(async () => {
  try {
    types.value = await listTypes()
    await refresh()
    if (route.query.new === '1' && canManage.value) create() // from the home's action
  } catch (failure) {
    error.value = message(failure)
  }
  timer = setInterval(() => void refresh().catch(() => undefined), REFRESH_MS)
})
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <main class="page">
    <div class="section-head">
      <h1>{{ t('connectorsPage.title') }}</h1>
      <HelpLink guide="connectors" section="in-the-web-client" :topic="t('connectorsPage.title')" />
    </div>
    <p class="muted intro">
      {{ t('connectorsPage.intro') }}
      <template v-if="!canManage">{{ t('connectorsPage.askAdmin') }}</template>
    </p>
    <div v-if="canManage" class="actions top">
      <button type="button" class="primary" @click="create">{{ t('connectorsPage.new') }}</button>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="notice" class="ok" role="status">{{ notice }}</p>

    <section class="card">
      <table class="list-table connectors">
        <thead>
          <tr>
            <th>{{ t('connectorsPage.columns.connector') }}</th>
            <th>{{ t('connectorsPage.columns.type') }}</th>
            <th>{{ t('connectorsPage.columns.state') }}</th>
            <th>{{ t('connectorsPage.columns.messages') }}</th>
            <th>{{ t('connectorsPage.columns.lastError') }}</th>
            <th>
              <span class="visually-hidden">{{ t('connectorsPage.columns.actions') }}</span>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="info in instances"
            :key="info.definition.id"
            :class="{ selected: selected === info.definition.id }"
            :data-connector="info.definition.id"
          >
            <td :data-label="t('connectorsPage.columns.connector')">
              <a href="#" @click.prevent="open(info.definition.id)">{{ info.definition.id }}</a>
              <span v-if="info.managed_by === 'file'" class="muted">
                {{ t('connectorsPage.fromFile') }}</span
              >
            </td>
            <td :data-label="t('connectorsPage.columns.type')">
              {{ typeName(info.definition.type) }}
              <code v-if="typeName(info.definition.type) !== info.definition.type" class="key">{{
                info.definition.type
              }}</code>
            </td>
            <td :data-label="t('connectorsPage.columns.state')">
              <span class="state" :class="stateOf(info)">{{ stateName(stateOf(info)) }}</span>
            </td>
            <td :data-label="t('connectorsPage.columns.messages')">
              <template v-if="healthOf.get(info.definition.id)">
                {{ formatNumber(healthOf.get(info.definition.id)!.messages_total) }}
                <span class="muted">{{
                  t('connectorsPage.perSecond', {
                    rate: formatNumber(healthOf.get(info.definition.id)!.messages_per_second),
                  })
                }}</span>
              </template>
            </td>
            <td class="muted last-error" :data-label="t('connectorsPage.columns.lastError')">
              {{ healthOf.get(info.definition.id)?.last_error }}
            </td>
            <td>
              <button
                v-if="canManage && info.managed_by === 'database'"
                type="button"
                :disabled="busy"
                @click="toggle(info)"
              >
                {{ info.definition.enabled ? t('connectorsPage.stop') : t('connectorsPage.start') }}
              </button>
            </td>
          </tr>
          <tr v-if="!instances.length">
            <td colspan="6" class="muted">{{ t('connectorsPage.none') }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section v-if="definition" ref="editor" class="card editor">
      <h2>{{ isNew ? t('connectorsPage.new') : definition.id }}</h2>
      <p v-if="!isNew && managedBy === 'file'" class="notice">
        {{ t('connectorsPage.managedByFile') }}
        <button v-if="canManage" type="button" :disabled="busy" @click="takeOverSelected">
          {{ t('connectorsPage.takeOver') }}
        </button>
      </p>
      <div class="modes" role="tablist" :aria-label="t('connectorsPage.modes.label')">
        <button
          id="connector-tab-form"
          type="button"
          role="tab"
          :aria-selected="mode === 'form'"
          aria-controls="connector-panel"
          :tabindex="mode === 'form' ? 0 : -1"
          :class="{ active: mode === 'form' }"
          @click="switchMode('form')"
          @keydown="tabKey"
        >
          {{ t('connectorsPage.modes.form') }}
        </button>
        <button
          id="connector-tab-yaml"
          type="button"
          role="tab"
          :aria-selected="mode === 'yaml'"
          aria-controls="connector-panel"
          :tabindex="mode === 'yaml' ? 0 : -1"
          :class="{ active: mode === 'yaml' }"
          @click="switchMode('yaml')"
          @keydown="tabKey"
        >
          {{ t('connectorsPage.modes.yaml') }}
        </button>
      </div>

      <div
        id="connector-panel"
        role="tabpanel"
        :aria-labelledby="mode === 'form' ? 'connector-tab-form' : 'connector-tab-yaml'"
      >
        <div
          v-if="toFix.length"
          ref="summary"
          class="problems"
          tabindex="-1"
          role="group"
          aria-labelledby="connector-problems"
        >
          <h3 id="connector-problems">
            {{ t('connectorsPage.problems', { n: toFix.length }, toFix.length) }}
          </h3>
          <ul>
            <li v-for="(problem, index) of toFix" :key="index">
              <template v-if="problem.path && mode === 'form'">
                <button type="button" class="link" @click="focusField(problem.path)">
                  {{ problem.where }}</button
                >: {{ problem.text }}
              </template>
              <template v-else-if="problem.where">{{ problem.where }}: {{ problem.text }}</template>
              <template v-else>{{ problem.text }}</template>
            </li>
          </ul>
        </div>

        <template v-if="mode === 'form'">
          <p v-if="!readonly" class="muted hint">{{ t('connectorsPage.requiredNote') }}</p>
          <fieldset v-if="isNew" class="types" data-path="type">
            <legend>
              {{ t('connectorsPage.typeChoice') }}<span class="required" aria-hidden="true">*</span>
            </legend>
            <label v-for="each of types" :key="each.type" class="type">
              <input
                v-model="definition.type"
                type="radio"
                name="connector-type"
                :value="each.type"
                :disabled="readonly"
              />
              <span>
                <strong>{{ typeName(each.type) }}</strong>
                <code class="key">{{ each.type }}</code>
                <span v-if="typeWhat(each.type)" class="muted what">{{ typeWhat(each.type) }}</span>
              </span>
            </label>
            <p v-if="typeProblem" class="error hint">{{ typeProblem }}</p>
          </fieldset>
          <p v-else class="type-shown">
            {{ t('connectorsPage.type') }}: <strong>{{ typeName(definition.type) }}</strong>
            <code class="key">{{ definition.type }}</code>
            <span v-if="typeWhat(definition.type)" class="muted">
              · {{ typeWhat(definition.type) }}</span
            >
          </p>
          <div class="fields">
            <label class="field" data-path="id">
              <span
                >{{ t('connectorsPage.id')
                }}<span v-if="isNew" class="required" aria-hidden="true">*</span></span
              >
              <input
                v-model="definition.id"
                name="connector-id"
                :readonly="readonly || !isNew"
                required
                :aria-invalid="idProblem ? 'true' : undefined"
                :aria-describedby="idProblem ? 'problem-id' : undefined"
              />
              <span v-if="idProblem" id="problem-id" class="error hint">{{ idProblem }}</span>
            </label>
            <label class="field" data-path="lost_after">
              {{ t('connectorsPage.lostAfter') }}
              <input
                v-model="definition.lost_after"
                name="connector-lost-after"
                :placeholder="t('connectorsPage.lostAfterExample')"
                :readonly="readonly"
                :aria-invalid="lostProblem ? 'true' : undefined"
                :aria-describedby="lostProblem ? 'problem-lost-after' : undefined"
              />
              <span v-if="lostProblem" id="problem-lost-after" class="error hint">{{
                lostProblem
              }}</span>
            </label>
          </div>
          <label class="switch"
            ><input
              v-model="definition.enabled"
              type="checkbox"
              name="connector-enabled"
              :disabled="readonly"
            />
            {{ t('connectorsPage.enabled') }}</label
          >
          <label class="switch"
            ><input
              v-model="definition.manual_positions"
              type="checkbox"
              name="connector-manual-positions"
              :disabled="readonly"
            />
            {{ t('connectorsPage.manualPositions') }}</label
          >
          <p v-if="example && !readonly" class="example">
            <button type="button" @click="startFromExample">
              {{ t('connectorsPage.example') }}
            </button>
            <span class="muted hint">{{ t('connectorsPage.exampleHint') }}</span>
          </p>
        </template>
        <textarea
          v-else
          v-model="yamlText"
          class="code"
          name="connector-yaml"
          :readonly="readonly"
          spellcheck="false"
          :aria-label="t('connectorsPage.modes.yaml')"
        />

        <div v-if="mapsMessages" class="trial">
          <h3>{{ t('connectorsPage.trial.title') }}</h3>
          <p class="muted">
            {{ pushes ? t('connectorsPage.trial.push') : t('connectorsPage.trial.message') }}
          </p>
          <label class="field"
            >{{ pushes ? t('connectorsPage.trial.path') : t('connectorsPage.trial.topic') }}
            <input
              v-model="sampleTopic"
              name="sample-topic"
              :placeholder="pushes ? 'assignments' : 'site/north/badge/B7'"
          /></label>
          <label class="field"
            >{{ t('connectorsPage.trial.payload') }}
            <textarea v-model="samplePayload" class="code small" name="sample-payload" rows="5" />
          </label>
          <div class="actions">
            <button type="button" :disabled="busy || !sampleTopic" @click="tryIt">
              {{ t('connectorsPage.trial.try') }}
            </button>
          </div>
          <template v-if="trial">
            <p v-if="trial.subscription !== null" data-trial-match>
              {{
                pushes
                  ? t('connectorsPage.trial.route', { n: trial.subscription + 1 })
                  : t('connectorsPage.trial.subscription', { n: trial.subscription + 1 })
              }}
              <span v-if="Object.keys(trial.captures).length" class="muted">
                ·
                {{
                  Object.entries(trial.captures)
                    .map(([k, v]) => `${k} = ${v}`)
                    .join(', ')
                }}</span
              >
            </p>
            <ul v-if="trial.problems.length" class="problems" data-trial-problems>
              <li v-for="problem of trial.problems" :key="problem">{{ problem }}</li>
            </ul>
            <p v-if="trial.removes" data-trial-removes>
              {{ t('connectorsPage.trial.removes', { id: trial.removes }) }}
            </p>
            <pre
              v-for="(patch, index) of trial.patches"
              :key="index"
              class="patch"
              data-trial-patch
              >{{ patchText(patch) }}</pre>
            <p v-if="trial.clears" data-trial-clears>
              {{
                t('connectorsPage.trial.clears', { code: trial.clears.code, map: trial.clears.map })
              }}
            </p>
            <template v-if="trial.locations.length">
              <p class="muted">
                {{
                  t(
                    'connectorsPage.trial.locations',
                    { n: trial.locations.length },
                    trial.locations.length,
                  )
                }}
              </p>
              <pre
                v-for="(state, index) of trial.locations"
                :key="`location-${index}`"
                class="patch"
                data-trial-location
                >{{ patchText(state) }}</pre>
            </template>
            <template v-if="trial.assignments.length">
              <p class="muted">{{ t('connectorsPage.trial.assignments') }}</p>
              <pre
                v-for="(assignment, index) of trial.assignments"
                :key="`assignment-${index}`"
                class="patch"
                data-trial-assignment
                >{{ patchText(assignment) }}</pre>
            </template>
            <p v-for="note of trial.notes" :key="note" class="muted">{{ note }}</p>
          </template>
        </div>

        <SchemaField
          v-if="mode === 'form' && typeInfo"
          :key="definition.type"
          v-model="definition.config"
          :schema="configSchema"
          :root="configSchema"
          name="config"
          :path="['config']"
          :open-first="isNew"
          :readonly="readonly"
        />
      </div>

      <p v-if="probe" :class="probe.ok ? 'ok' : 'error'" data-probe>
        {{ probe.ok ? t('connectorsPage.connection') : t('connectorsPage.noConnection') }}
        {{ probe.message }}
      </p>
      <OpcUaTools
        v-if="editedType === 'opcua' && canManage"
        :source="current"
        :probe="probe"
        :readonly="readonly"
        @accept="accept"
        @add="addNode"
      />
      <div class="actions">
        <button v-if="!readonly" type="button" :disabled="busy" @click="check">
          {{ t('connectorsPage.check') }}
        </button>
        <button v-if="canManage" type="button" :disabled="busy" @click="test">
          {{ t('connectorsPage.test') }}
        </button>
        <button v-if="!readonly" type="button" class="primary" :disabled="busy" @click="save">
          {{ isNew ? t('connectorsPage.create') : t('connectorsPage.save') }}
        </button>
        <button
          v-if="canManage && !isNew && definition.enabled"
          type="button"
          :disabled="busy"
          @click="restart"
        >
          {{ t('connectorsPage.restart') }}
        </button>
        <button v-if="!readonly && !isNew" type="button" class="danger" @click="remove">
          {{ t('connectorsPage.remove') }}
        </button>
      </div>
    </section>

    <section v-if="selected && !isNew" class="card">
      <h2>{{ t('connectorsPage.log.title') }}</h2>
      <ol class="log">
        <li v-for="(entry, index) of log" :key="index" :class="entry.level">
          <time>{{ time(entry.at) }}</time> {{ entry.message }}
          <span v-if="entry.count > 1" class="muted">× {{ formatNumber(entry.count) }}</span>
        </li>
        <li v-if="!log.length" class="muted">{{ t('connectorsPage.log.nothing') }}</li>
      </ol>
    </section>

    <section v-if="selected && !isNew && deliveries?.deliveries.length" class="card">
      <h2>{{ t('connectorsPage.deliveries.title') }}</h2>
      <p class="muted">
        {{
          t('connectorsPage.deliveries.intro', {
            pending: formatNumber(deliveries.pending),
            failed: formatNumber(deliveries.failed),
          })
        }}
      </p>
      <div class="scroll">
        <table class="deliveries">
          <tr v-for="d of deliveries.deliveries" :key="d.id" :class="d.state" :data-delivery="d.id">
            <td>
              <time>{{ time(d.created_at) }}</time>
            </td>
            <td>{{ d.event }}</td>
            <td class="summary">{{ d.summary }}</td>
            <td>
              {{
                d.attempts > 1
                  ? t('connectorsPage.deliveries.after', {
                      state: deliveryState(d.state),
                      n: formatNumber(d.attempts),
                    })
                  : deliveryState(d.state)
              }}
              <span v-if="d.state === 'pending' && d.next_attempt_at" class="muted">
                {{ t('connectorsPage.deliveries.next', { time: time(d.next_attempt_at) }) }}</span
              >
            </td>
            <td class="error">{{ d.last_error ?? '' }}</td>
          </tr>
        </table>
      </div>
    </section>
  </main>
</template>

<style scoped>
.actions.top {
  margin: 0 0 1rem;
}

.problems {
  margin: 0 0 1rem;
  padding: 0.5rem 0.75rem;
  border: 2px solid var(--fm-error);
  border-radius: 6px;
}

.problems h3 {
  margin: 0 0 0.25rem;
  font-size: 0.95rem;
}

.problems ul {
  margin: 0;
  padding-left: 1.1rem;
}

.problems button.link {
  min-height: 24px;
  padding: 0;
  border: 0;
  background: none;
  color: var(--fm-accent);
  text-decoration: underline;
  cursor: pointer;
}

.hint {
  font-size: 0.8rem;
}

.error.hint {
  color: var(--fm-error);
}

.required {
  margin-left: 0.15rem;
  color: var(--fm-error);
}

.key {
  margin-left: 0.35rem;
  font-size: 0.75rem;
  color: var(--fm-muted);
}

.types {
  display: grid;
  gap: 0.35rem;
  margin: 0 0 0.75rem;
  padding: 0.5rem 0.75rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
}

.types .type {
  display: flex;
  gap: 0.5rem;
  align-items: flex-start;
  min-height: 24px;
  font-size: 0.9rem;
}

.types .type input {
  margin-top: 0.2rem;
}

.types .what {
  display: block;
  font-size: 0.8rem;
}

.type-shown {
  margin: 0 0 0.75rem;
}

.example {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: center;
}

.trial {
  margin: 0.75rem 0;
  padding: 0.5rem 0.75rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
}

.trial h3 {
  margin: 0 0 0.25rem;
  font-size: 0.95rem;
}

.fields {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(16rem, 100%), 1fr));
  gap: 0.5rem 1rem;
}

.modes button {
  min-height: 24px;
}

.scroll {
  overflow-x: auto;
}

/* At 320 px the table of connectors stacks: one row a block, each cell named (WCAG 1.4.10). */
@media (max-width: 40rem) {
  .connectors thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip: rect(0 0 0 0);
  }

  .connectors tr,
  .connectors td {
    display: block;
  }

  .connectors tr {
    padding: 0.4rem 0;
    border-bottom: 1px solid var(--fm-border);
  }

  .connectors td {
    border: 0;
    padding: 0.1rem 0;
  }

  .connectors td[data-label]::before {
    content: attr(data-label) ': ';
    color: var(--fm-muted);
    font-size: 0.8rem;
  }

  .last-error {
    max-width: none;
  }
}

.intro {
  margin: 0 0 1rem;
}

tr.selected td {
  background: var(--fm-bg);
}

/* A connector's id opens it: a target of 24 px at least (WCAG 2.5.8). */
.connectors td > a {
  display: inline-block;
  min-width: 24px;
  min-height: 24px;
  line-height: 24px;
}

.state {
  font-size: 0.8rem;
  padding: 0.05rem 0.4rem;
  border-radius: 4px;
  border: 1px solid var(--fm-border);
}

.state.connected {
  color: var(--fm-ok);
}

.state.error,
.state.stale {
  color: var(--fm-error);
}

.state.disabled,
.state.stopped {
  color: var(--fm-muted);
}

.last-error {
  max-width: 22rem;
  font-size: 0.8rem;
  overflow-wrap: anywhere;
}

.notice {
  padding: 0.5rem 0.75rem;
  border: 1px solid var(--fm-accent);
  border-radius: 6px;
  font-size: 0.9rem;
}

.modes {
  display: flex;
  gap: 0.25rem;
  margin: 0 0 0.75rem;
}

.modes button.active {
  border-color: var(--fm-accent);
}

.switch {
  display: flex;
  gap: 0.4rem;
  align-items: center;
  margin: 0.4rem 0;
  font-size: 0.9rem;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  font-size: 0.85rem;
  color: var(--fm-muted);
}

textarea.code.small {
  min-height: 6rem;
}

.patch {
  margin: 0.5rem 0;
  padding: 0.5rem 0.75rem;
  border-radius: 6px;
  background: var(--fm-bg);
  font-size: 0.8rem;
  overflow-x: auto;
}

.log {
  margin: 0;
  padding: 0;
  list-style: none;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.8rem;
}

.log li {
  padding: 0.1rem 0;
}

.log li.warning {
  color: #b7791f;
}

.log li.error {
  color: var(--fm-error);
}

.deliveries {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.8rem;
}

.deliveries td {
  padding: 0.15rem 0.4rem;
  border-bottom: 1px solid var(--fm-border);
  vertical-align: top;
}

.deliveries .summary {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  word-break: break-all;
}

.deliveries tr.failed td,
.deliveries td.error {
  color: var(--fm-error);
}

.deliveries tr.pending td:nth-child(4) {
  color: #b7791f;
}

.log time {
  color: var(--fm-muted);
}
</style>
