<script setup lang="ts">
/**
 * A view's alarms (ADR-0027), most pressing first, as the WebSocket tells
 * them: what each is about, what it says, where it stands, and what people
 * with `alarms:ack` and `alarms:shelve` may do (acknowledge with a note,
 * silence its sirens, shelve it for a while). Each opens on its journal and
 * its notifications. `compact` lists one entity's alarms in its window.
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import {
  acknowledgeAlarm,
  fetchAlarm,
  shelveAlarm,
  silenceAlarm,
  unshelveAlarm,
} from '@/api/alarms'
import { ApiError } from '@/api/http'
import type {
  AlarmDetail,
  AlarmNotification,
  AlarmOccurrence,
  JournalEntry,
} from '@floormesh/contracts'
import {
  describeAlarm,
  isShelved,
  isWaiting,
  PRIORITY_COLORS,
  SHELVE_FOR,
  shelveLabel,
} from '@/lib/alarms'
import { formatTime } from '@/lib/format'

const props = defineProps<{
  alarms: readonly AlarmOccurrence[]
  /** The view's slug, for what people do (none: read only, as for share links). */
  view: string | null
  canAcknowledge: boolean
  canShelve: boolean
  compact?: boolean
}>()
const emit = defineEmits<{
  locate: [alarm: AlarmOccurrence]
  changed: [alarm: AlarmOccurrence]
  failed: [message: string]
}>()
const { t, te } = useI18n()

const noting = ref<string | null>(null)
const note = ref('')
const shelving = ref<string | null>(null)
const busy = ref<string | null>(null)
/** What the person's own last action did, for screen readers: the list changes silently. */
const said = ref('')
const details = ref<Record<string, AlarmDetail | 'loading'>>({})

const acting = computed(() => props.view !== null && (props.canAcknowledge || props.canShelve))

type Done = 'acknowledged' | 'silenced' | 'shelved' | 'unshelved'

async function act(
  alarm: AlarmOccurrence,
  done: Done,
  call: () => Promise<AlarmOccurrence>,
): Promise<void> {
  busy.value = alarm.id
  said.value = ''
  try {
    emit('changed', await call())
    said.value = t(`alarmsPanel.said.${done}`, { title: alarm.title })
    noting.value = shelving.value = null
    note.value = ''
    if (details.value[alarm.id]) void load(alarm)
  } catch (error) {
    emit(
      'failed',
      error instanceof ApiError || error instanceof Error ? error.message : String(error),
    )
  } finally {
    busy.value = null
  }
}

const acknowledge = (alarm: AlarmOccurrence) =>
  act(alarm, 'acknowledged', () => acknowledgeAlarm(props.view!, alarm.id, note.value.trim()))
const silence = (alarm: AlarmOccurrence) =>
  act(alarm, 'silenced', () => silenceAlarm(props.view!, alarm.id))
const shelve = (alarm: AlarmOccurrence, duration: string) =>
  act(alarm, 'shelved', () => shelveAlarm(props.view!, alarm.id, duration, note.value.trim()))
const unshelve = (alarm: AlarmOccurrence) =>
  act(alarm, 'unshelved', () => unshelveAlarm(props.view!, alarm.id))

async function load(alarm: AlarmOccurrence): Promise<void> {
  if (!props.view) return
  details.value = { ...details.value, [alarm.id]: 'loading' }
  try {
    details.value = { ...details.value, [alarm.id]: await fetchAlarm(props.view, alarm.id) }
  } catch (error) {
    details.value = without(details.value, alarm.id)
    emit('failed', error instanceof Error ? error.message : String(error))
  }
}

function without<T>(record: Record<string, T>, key: string): Record<string, T> {
  return Object.fromEntries(Object.entries(record).filter(([k]) => k !== key))
}

function toggle(alarm: AlarmOccurrence): void {
  if (details.value[alarm.id]) {
    details.value = without(details.value, alarm.id)
  } else {
    void load(alarm)
  }
}

function time(ts: string): string {
  return formatTime(ts)
}

/** A journal's line: what happened, on which channel, by whom, and its note. */
function journalLine(entry: JournalEntry): string {
  const action = `alarmsPanel.actions.${entry.action}`
  let what = te(action) ? t(action) : entry.action // a newer server's, as it says it
  const channel = entry.data.channel
  if (typeof channel === 'string') what = t('alarmsPanel.channel', { what, channel })
  if (entry.actor) what = t('alarmsPanel.by', { what, actor: entry.actor })
  return entry.note ? t('alarmsPanel.noted', { what, note: entry.note }) : what
}

/** Where a notification went, at which level, and how it went. */
function notification(n: AlarmNotification): string {
  const state = n.delivered_at ? 'delivered' : n.failed_at ? 'failed' : 'pending'
  return t('alarmsPanel.notification', {
    channel: n.channel,
    level: n.level ?? '',
    state: t(`alarmsPanel.delivery.${state}`),
  })
}
</script>

<template>
  <div class="alarms-panel" :data-compact="compact ? '' : undefined">
    <p class="visually-hidden" role="status" data-said>{{ said }}</p>
    <p v-if="!alarms.length && !compact" class="muted">{{ t('alarmsPanel.none') }}</p>
    <ul v-else :aria-label="t('alarmsPanel.label')">
      <li
        v-for="alarm in alarms"
        :key="alarm.id"
        :data-alarm="alarm.id"
        :data-priority="alarm.priority"
        :data-waiting="isWaiting(alarm) ? '' : undefined"
      >
        <div class="head">
          <span
            class="priority"
            :style="{ borderColor: PRIORITY_COLORS[alarm.priority] }"
            :title="
              t('alarmsPanel.priority', { priority: t(`alarmBar.priorities.${alarm.priority}`) })
            "
            >{{ t(`alarmBar.priorities.${alarm.priority}`) }}</span
          >
          <strong class="title">{{ alarm.title }}</strong>
          <button
            v-if="!compact"
            type="button"
            class="subject"
            :title="t('alarmsPanel.show', { subject: alarm.subject })"
            @click="emit('locate', alarm)"
          >
            {{ alarm.subject }}
          </button>
          <span class="since">{{ time(alarm.raised_at) }}</span>
        </div>
        <p v-if="alarm.message" class="message">{{ alarm.message }}</p>
        <p class="state">{{ describeAlarm(alarm) }}</p>
        <p v-if="alarm.note" class="note">{{ t('alarmsPanel.quoted', { note: alarm.note }) }}</p>
        <div v-if="acting" class="actions">
          <template v-if="canAcknowledge && !alarm.acknowledged">
            <button
              v-if="noting !== alarm.id"
              type="button"
              name="acknowledge"
              class="primary"
              :disabled="busy === alarm.id"
              @click="((noting = alarm.id), (shelving = null))"
            >
              {{ t('alarmsPanel.acknowledge') }}
            </button>
            <form v-else class="noting" @submit.prevent="acknowledge(alarm)">
              <input
                v-model="note"
                name="note"
                :placeholder="t('alarmsPanel.notePlaceholder')"
                :aria-label="t('alarmsPanel.note')"
                maxlength="1000"
              />
              <button
                type="submit"
                name="confirm-acknowledge"
                class="primary"
                :disabled="busy === alarm.id"
              >
                {{ t('alarmsPanel.acknowledge') }}
              </button>
              <button type="button" @click="noting = null">{{ t('alarmsPanel.cancel') }}</button>
            </form>
            <button
              v-if="isWaiting(alarm) && !alarm.silenced_at"
              type="button"
              name="silence"
              :title="t('alarmsPanel.silenceAbout')"
              :disabled="busy === alarm.id"
              @click="silence(alarm)"
            >
              {{ t('alarmsPanel.silence') }}
            </button>
          </template>
          <template v-if="canShelve">
            <button
              v-if="isShelved(alarm)"
              type="button"
              name="unshelve"
              :disabled="busy === alarm.id"
              @click="unshelve(alarm)"
            >
              {{ t('alarmsPanel.unshelve') }}
            </button>
            <label v-else-if="shelving === alarm.id" class="shelving">
              {{ t('alarmsPanel.shelveFor') }}
              <select
                name="shelve-for"
                :disabled="busy === alarm.id"
                @change="shelve(alarm, ($event.target as HTMLSelectElement).value)"
              >
                <option value="">…</option>
                <option v-for="s in SHELVE_FOR" :key="s.duration" :value="s.duration">
                  {{ shelveLabel(s.minutes) }}
                </option>
              </select>
              <button type="button" @click="shelving = null">{{ t('alarmsPanel.cancel') }}</button>
            </label>
            <button
              v-else
              type="button"
              name="shelve"
              :title="t('alarmsPanel.shelveAbout')"
              @click="((shelving = alarm.id), (noting = null))"
            >
              {{ t('alarmsPanel.shelve') }}
            </button>
          </template>
          <button
            v-if="view"
            type="button"
            name="details"
            class="link"
            :aria-expanded="!!details[alarm.id]"
            @click="toggle(alarm)"
          >
            {{ t('alarmsPanel.journal') }}
          </button>
        </div>
        <div v-if="details[alarm.id]" class="details">
          <p v-if="details[alarm.id] === 'loading'" class="muted">
            {{ t('alarmsPanel.loading') }}
          </p>
          <template v-else>
            <ol class="journal">
              <li
                v-for="(entry, n) in (details[alarm.id] as AlarmDetail).journal"
                :key="n"
                :data-action="entry.action"
              >
                <span class="when">{{ time(entry.ts) }}</span>
                {{ journalLine(entry) }}
              </li>
            </ol>
            <p v-if="(details[alarm.id] as AlarmDetail).notifications.length" class="notified">
              {{ t('alarmsPanel.told') }}
              <span
                v-for="(n, i) in (details[alarm.id] as AlarmDetail).notifications"
                :key="i"
                :data-delivered="n.delivered_at ? '' : undefined"
                >{{ notification(n) }}</span
              >
            </p>
          </template>
        </div>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.alarms-panel {
  font-size: 12px;
}

ul {
  margin: 0;
  padding: 0;
  list-style: none;
}

ul > li {
  padding: 5px 0;
  border-bottom: 1px solid var(--fm-border);
}

li[data-waiting] .title {
  color: var(--fm-error);
}

.head {
  display: flex;
  gap: 6px;
  align-items: baseline;
}

/* As the alarm bar's counts: the priority's colour on the edge, from the template, the
   theme's text on its surface (WCAG 1.4.3): white on the high and medium ones was too faint. */
.priority {
  padding: 0 5px 0 4px;
  border: 1px solid;
  border-left-width: 6px;
  border-radius: 3px;
  background: var(--fm-surface);
  color: var(--fm-fg);
  font-weight: 600;
  font-size: 10px;
  text-transform: uppercase;
}

.title {
  flex: 1;
}

.subject {
  padding: 0;
  border: 0;
  background: none;
  color: var(--fm-accent);
  font-size: 12px;
  cursor: pointer;
}

.since,
.state,
.muted,
.when {
  color: var(--fm-muted);
}

p {
  margin: 2px 0;
}

.note {
  font-style: italic;
}

.actions,
.noting,
.shelving {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  align-items: center;
  margin-top: 3px;
}

.noting input {
  flex: 1;
  min-width: 120px;
}

button {
  font-size: 11px;
}

button.primary {
  border-color: var(--fm-accent);
  background: var(--fm-accent);
  color: var(--fm-on-accent);
}

button.link {
  border: 0;
  background: none;
  color: var(--fm-accent);
  cursor: pointer;
}

.journal {
  margin: 4px 0;
  padding-left: 16px;
}

.notified span + span::before {
  content: ', ';
}
</style>
