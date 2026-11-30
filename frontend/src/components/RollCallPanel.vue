<script setup lang="ts">
/**
 * The roll call (ADR-0028): during an evacuation, by place, who was present
 * (clocked in when it was called), who reached a muster point, who is
 * missing, and on which floor those missing were seen last (ADR-0065); names
 * only for those who see people as they are, with when they clocked in and
 * their floor. People with `evacuation:call` call an evacuation from here, end
 * it, and check out someone counted who is not inside.
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { callEvacuation, checkOut, endEvacuation } from '@/api/evacuation'
import { ApiError } from '@/api/http'
import type { Evacuation, RollCallPerson } from '@floormesh/contracts'
import { formatDateTime, formatTime } from '@/lib/format'

const props = defineProps<{ evacuation: Evacuation | null; view: string }>()
const emit = defineEmits<{ changed: [evacuation: Evacuation]; failed: [message: string] }>()
const { t } = useI18n()

const note = ref('')
const busy = ref(false)
const missing = computed(() => props.evacuation?.people?.filter((p) => !p.arrived) ?? [])

async function act(call: () => Promise<Evacuation>): Promise<void> {
  busy.value = true
  try {
    emit('changed', await call())
    note.value = ''
  } catch (error) {
    emit(
      'failed',
      error instanceof ApiError || error instanceof Error ? error.message : String(error),
    )
  } finally {
    busy.value = false
  }
}

function start(): void {
  if (!window.confirm(t('rollCallPanel.callConfirm'))) return
  void act(() => callEvacuation(props.view, note.value.trim()))
}

function end(): void {
  if (!window.confirm(t('rollCallPanel.endConfirm'))) return
  void act(() => endEvacuation(props.view))
}

function time(ts: string | null | undefined): string {
  return ts ? formatTime(ts) : ''
}

/** The evacuation under way: since when, who called it, and why. */
const underWay = computed(() => {
  const evacuation = props.evacuation
  if (!evacuation) return ''
  let what = t('rollCallPanel.since', { time: time(evacuation.started_at) })
  if (evacuation.started_by)
    what = t('rollCallPanel.calledBy', { what, who: evacuation.started_by })
  return evacuation.note ? t('rollCallPanel.noted', { what, note: evacuation.note }) : what
})

/** A clock-in this long ago is more likely a clock-out forgotten than someone inside. */
const OLD_MS = 12 * 3600 * 1000

function clockedIn(ts: string): string {
  const at = new Date(ts)
  const today = at.toDateString() === new Date().toDateString()
  return today ? formatTime(at) : formatDateTime(at)
}

function old(ts: string): boolean {
  return Date.now() - new Date(ts).getTime() > OLD_MS
}

function out(person: RollCallPerson): void {
  const who = person.name ?? person.badge
  if (!window.confirm(t('rollCallPanel.outConfirm', { who }))) return
  void act(() => checkOut(props.view, person.badge))
}
</script>

<template>
  <div class="roll-call" :data-active="evacuation?.active ? '' : undefined">
    <p v-if="!evacuation" class="muted">{{ t('rollCallPanel.loading') }}</p>
    <template v-else>
      <p v-if="evacuation.active" class="state active" role="alert">{{ underWay }}</p>
      <p v-else-if="evacuation.started_at" class="state">
        {{
          t('rollCallPanel.last', {
            from: time(evacuation.started_at),
            to: time(evacuation.ended_at),
          })
        }}
      </p>
      <p v-else class="muted">{{ t('rollCallPanel.none') }}</p>

      <table v-if="evacuation.roll_call.length" :aria-label="t('rollCallPanel.label')">
        <thead>
          <tr>
            <th>{{ t('rollCallPanel.columns.place') }}</th>
            <th>{{ t('rollCallPanel.columns.present') }}</th>
            <th>{{ t('rollCallPanel.columns.arrived') }}</th>
            <th>{{ t('rollCallPanel.columns.missing') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="line in evacuation.roll_call"
            :key="line.place"
            :data-place="line.place"
            :data-missing="line.missing > 0 ? '' : undefined"
          >
            <td>{{ line.place === 'all' ? t('rollCallPanel.all') : (line.name ?? line.place) }}</td>
            <td>{{ line.present }}</td>
            <td>{{ line.arrived }}</td>
            <td class="missing">{{ line.missing }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="evacuation.missing_on.length" class="where" :aria-label="t('rollCallPanel.byFloor')">
        {{ t('rollCallPanel.seenLast') }}
        <span
          v-for="w in evacuation.missing_on"
          :key="w.floor ?? ''"
          :data-floor="w.floor ?? undefined"
          >{{ w.floor ?? t('rollCallPanel.notSeen') }} <b>{{ w.missing }}</b></span
        >
      </p>
      <div v-if="missing.length" class="people">
        <p>{{ t('rollCallPanel.missingList') }}</p>
        <ul :aria-label="t('rollCallPanel.missing')">
          <li v-for="p in missing" :key="p.badge" :data-badge="p.badge">
            <span class="name">{{ p.name ?? p.badge }}</span>
            <span class="floor">{{
              p.floor ? t('rollCallPanel.onFloor', { floor: p.floor }) : t('rollCallPanel.notSeen')
            }}</span>
            <span
              v-if="p.clocked_in_at"
              class="since"
              :data-old="old(p.clocked_in_at) ? '' : undefined"
              >{{ t('rollCallPanel.inSince', { time: clockedIn(p.clocked_in_at) }) }}</span
            >
            <button
              v-if="evacuation.active && evacuation.can_call"
              type="button"
              name="check-out"
              :disabled="busy"
              :title="t('rollCallPanel.outAbout', { who: p.name ?? p.badge })"
              @click="out(p)"
            >
              {{ t('rollCallPanel.out') }}
            </button>
          </li>
        </ul>
      </div>

      <div v-if="evacuation.can_call" class="actions">
        <button
          v-if="evacuation.active"
          type="button"
          name="end-evacuation"
          :disabled="busy"
          @click="end"
        >
          {{ t('rollCallPanel.end') }}
        </button>
        <form v-else class="call" @submit.prevent="start">
          <input
            v-model="note"
            name="evacuation-note"
            :placeholder="t('rollCallPanel.whyPlaceholder')"
            :aria-label="t('rollCallPanel.why')"
          />
          <button type="submit" name="call-evacuation" class="danger" :disabled="busy">
            {{ t('rollCallPanel.evacuate') }}
          </button>
        </form>
      </div>
    </template>
  </div>
</template>

<style scoped>
.roll-call {
  font-size: 12px;
}

.state.active {
  color: var(--fm-error);
  font-weight: 600;
}

table {
  width: 100%;
  border-collapse: collapse;
}

th,
td {
  padding: 2px 4px;
  border-bottom: 1px solid var(--fm-border);
  text-align: right;
}

th:first-child,
td:first-child {
  text-align: left;
}

tr[data-missing] .missing {
  color: var(--fm-error);
  font-weight: 600;
}

.people p {
  margin: 6px 0 2px;
}

.where {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 8px;
  margin: 6px 0 0;
}

.where b {
  color: var(--fm-error);
}

.people .floor {
  color: var(--fm-muted);
}

.people ul {
  margin: 0;
  padding: 0;
  list-style: none;
}

.people li {
  display: flex;
  gap: 6px;
  align-items: baseline;
  padding: 1px 0;
}

.people .since {
  color: var(--fm-muted);
}

.people .since[data-old] {
  color: var(--fm-warning);
  font-weight: 600;
}

.people li button {
  margin-left: auto;
  padding: 0 6px;
}

.actions,
.call {
  display: flex;
  gap: 4px;
  margin-top: 6px;
}

.call input {
  flex: 1;
}

button.danger {
  border-color: var(--fm-error);
  background: var(--fm-error);
  color: var(--fm-on-error);
}

.muted {
  color: var(--fm-muted);
}
</style>
