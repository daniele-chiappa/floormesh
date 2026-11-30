<script setup lang="ts">
/**
 * The actions an entity's widget offers now (ADR-0025), for people with
 * `entities:operate`: a button each, with a small form when the action takes
 * fields and a question when it asks to be confirmed. The server says which
 * are offered (their `when`), checks the fields again and audits the run. What an
 * integration answered (`call`, ADR-0036) stays in the window until the next run.
 * A card (ADR-0038) shows only the actions its author chose (`only`), with its labels:
 * one not possible now stays, disabled.
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { runAction } from '@/api/entities'
import { ApiError } from '@/api/http'
import type { ActionOutcome, LiveEntity, ResolvedAction } from '@floormesh/contracts'

const props = defineProps<{
  view: string
  entity: LiveEntity
  /** These actions only, in this order, with these labels (a card's buttons). */
  only?: { action: string; label?: string | null }[]
}>()
const emit = defineEmits<{ done: [message: string]; failed: [message: string] }>()

const { t } = useI18n()

const open = ref<ResolvedAction | null>(null)
const values = ref<Record<string, string | boolean>>({})
const busy = ref(false)
/** The last call's answer: its message and values. */
const answered = ref<{ label: string; outcome: ActionOutcome } | null>(null)

/** What an outcome is said as: a device's, or an integration's call's (`call`). */
function told(outcome: ActionOutcome): string {
  const call = outcome.effect === 'call' && ['refused', 'timed_out'].includes(outcome.outcome)
  return t(`widgetActions.${call ? 'calls' : 'outcomes'}.${outcome.outcome}`)
}

/** A button each; `action` null when it is not possible now. */
const buttons = computed(() => {
  const offered = props.entity.widget.actions
  if (!props.only) return offered.map((action) => ({ id: action.id, label: action.label, action }))
  return props.only.map(({ action: id, label }) => {
    const action = offered.find((a) => a.id === id)
    const text = label || action?.label || id
    return { id, label: text, action: action ? { ...action, label: text } : null }
  })
})

const shown = (value: unknown): string =>
  typeof value === 'string' ? value : value === null ? '—' : JSON.stringify(value)

/** A field's initial value (any JSON, in the contract). */
const initialOf = (field: ResolvedAction['fields'][number]): unknown => field.initial as unknown

function start(action: ResolvedAction): void {
  if (!action.fields.length) {
    void run(action, {})
    return
  }
  values.value = Object.fromEntries(
    action.fields.map((f) => [
      f.id,
      f.type === 'boolean' ? initialOf(f) === true : String(initialOf(f) ?? ''),
    ]),
  )
  open.value = action
}

function submit(): void {
  const action = open.value
  if (!action) return
  const fields: Record<string, unknown> = {}
  for (const field of action.fields) {
    const value = values.value[field.id]
    if (value === '' || value === undefined) continue
    fields[field.id] = field.type === 'integer' || field.type === 'number' ? Number(value) : value
  }
  void run(action, fields)
}

async function run(action: ResolvedAction, fields: Record<string, unknown>): Promise<void> {
  if (action.confirm && !window.confirm(action.confirm)) return
  busy.value = true
  answered.value = null
  try {
    const outcome = await runAction(props.view, props.entity.id, action.id, fields)
    open.value = null
    const said = outcome.message ? ` (${outcome.message})` : ''
    const message = `${action.label}: ${told(outcome)}${said}`
    if (outcome.effect === 'call') answered.value = { label: action.label, outcome }
    if (outcome.outcome === 'refused' || outcome.outcome === 'timed_out') emit('failed', message)
    else emit('done', message)
  } catch (error) {
    emit(
      'failed',
      `${action.label}: ${error instanceof ApiError || error instanceof Error ? error.message : String(error)}`,
    )
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="widget-actions">
    <form v-if="open" class="form" :data-action="open.id" @submit.prevent="submit">
      <label
        v-for="field in open.fields"
        :key="field.id"
        :class="{ check: field.type === 'boolean' }"
      >
        <template v-if="field.type === 'boolean'">
          <input v-model="values[field.id]" type="checkbox" :name="`action-${field.id}`" />
          {{ field.label ?? field.id }}
        </template>
        <template v-else>
          {{ field.label ?? field.id }}<span v-if="field.required" aria-hidden="true">*</span>
          <select
            v-if="field.type === 'choice'"
            v-model="values[field.id]"
            :name="`action-${field.id}`"
            :required="field.required"
          >
            <option v-if="!field.required" value="">—</option>
            <option v-for="option in field.options" :key="option" :value="option">
              {{ option }}
            </option>
          </select>
          <input
            v-else
            v-model="values[field.id]"
            :name="`action-${field.id}`"
            :type="field.type === 'string' ? 'text' : 'number'"
            :step="field.type === 'integer' ? 1 : 'any'"
            :min="field.min ?? undefined"
            :max="field.max ?? undefined"
            :required="field.required"
          />
        </template>
      </label>
      <div class="row">
        <button type="submit" name="action-run" :disabled="busy">{{ open.label }}</button>
        <button type="button" name="action-cancel" @click="open = null">
          {{ t('widgetActions.cancel') }}
        </button>
      </div>
    </form>
    <div v-else class="row">
      <button
        v-for="button in buttons"
        :key="button.id"
        type="button"
        :name="`action-${button.id}`"
        :data-style="button.action?.style"
        :disabled="busy || !button.action"
        :title="button.action ? undefined : t('widgetActions.notPossible')"
        @click="button.action && start(button.action)"
      >
        {{ button.label }}
      </button>
    </div>
    <div
      v-if="answered"
      class="answer"
      :class="answered.outcome.outcome"
      role="status"
      :data-action="answered.outcome.action"
    >
      <strong>{{ answered.label }}</strong>
      <p v-if="answered.outcome.message">{{ answered.outcome.message }}</p>
      <dl v-if="answered.outcome.values && Object.keys(answered.outcome.values).length">
        <template v-for="(v, name) in answered.outcome.values" :key="name">
          <dt>{{ name }}</dt>
          <dd>{{ shown(v) }}</dd>
        </template>
      </dl>
      <button
        type="button"
        name="answer-close"
        :title="t('widgetActions.hide')"
        @click="answered = null"
      >
        ×
      </button>
    </div>
  </div>
</template>

<style scoped>
.widget-actions {
  margin-top: 8px;
  padding-top: 6px;
  border-top: 1px solid var(--fm-border);
}

.row {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

button {
  font-size: 12px;
}

button[data-style='primary'] {
  border-color: var(--fm-accent);
  color: var(--fm-accent);
}

button[data-style='danger'] {
  border-color: var(--fm-error);
  color: var(--fm-error);
}

.form {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
}

.form label {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.form label.check {
  flex-direction: row;
  align-items: center;
}

.answer {
  position: relative;
  margin-top: 6px;
  padding: 4px 24px 4px 8px;
  font-size: 12px;
  border-left: 3px solid var(--fm-accent);
  background: var(--fm-surface);
}

.answer.refused,
.answer.timed_out {
  border-left-color: var(--fm-error);
}

.answer p {
  margin: 2px 0;
}

.answer dl {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 0 8px;
  margin: 2px 0 0;
}

.answer dt {
  color: var(--fm-muted);
}

.answer dd {
  margin: 0;
}

.answer button {
  position: absolute;
  top: 2px;
  right: 2px;
  padding: 0 4px;
  border: 0;
  background: none;
}
</style>
