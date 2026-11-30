<script setup lang="ts">
/**
 * The Assignments panel (ADR-0041): who is assigned to what the view shows, for a shift
 * on a day or the whole day, target by target, with the registry's names (planners see
 * them whatever the view's privacy). With `assignments:edit` on the view, people are
 * dragged from its list onto a bench on the map, or onto a row, and taken off with ×.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import {
  DRAGGED_ASSIGNMENT,
  assignablePeople,
  createAssignment,
  endAssignment,
  listAssignments,
  viewShifts,
  withTarget,
  type DraggedAssignment,
} from '@/api/assignments'
import type {
  AssignablePerson,
  Assignment,
  AssignmentTarget,
  ShiftOnDay,
} from '@floormesh/contracts'
import { formatNumber, formatTime } from '@/lib/format'

const props = defineProps<{
  view: string
  /** May write them (`assignments:edit`); else they are only read. */
  canEdit: boolean
  /** Bumped by the map when it assigned someone dropped on it. */
  version?: number
}>()
const emit = defineEmits<{
  done: [message: string]
  failed: [message: string]
  locate: [target: AssignmentTarget]
}>()

const { t } = useI18n()

const REFRESH_MS = 30_000

const day = ref(localDay(new Date()))
const shifts = ref<ShiftOnDay[]>([])
/** `calendar:shift`, or '' for the whole day. */
const shiftKey = ref('')
const assignments = ref<Assignment[]>([])
const people = ref<AssignablePerson[]>([])
const total = ref(0)
const query = ref('')
const failure = ref<string | null>(null)

const keyOf = (s: ShiftOnDay) => `${s.calendar}:${s.id}`
const shift = computed(() => shifts.value.find((s) => keyOf(s) === shiftKey.value) ?? null)

/** The range shown: the shift's, or the day's (local midnight to midnight). */
const range = computed<[string, string]>(() =>
  shift.value ? [shift.value.start, shift.value.end] : dayRange(day.value),
)

/** By target, in id order: each with who is assigned to it then. */
const rows = computed(() => {
  const byTarget = new Map<string, { target: AssignmentTarget; assignments: Assignment[] }>()
  for (const a of assignments.value) {
    const key = `${a.target.kind}:${a.target.id}`
    const row = byTarget.get(key) ?? { target: a.target, assignments: [] }
    row.assignments.push(a)
    byTarget.set(key, row)
  }
  return [...byTarget.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([key, row]) => ({ key, ...row }))
})

function localDay(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

function dayRange(value: string): [string, string] {
  const start = new Date(`${value}T00:00:00`)
  const end = new Date(start)
  end.setDate(end.getDate() + 1)
  return [start.toISOString(), end.toISOString()]
}

const hhmm = (iso: string) => formatTime(iso, { hour: '2-digit', minute: '2-digit' })

/** An assignment's times, unless they are the shift's shown. */
function times(a: Assignment): string {
  if (a.shift && shift.value && a.shift === shift.value.id) return ''
  if (a.shift) return t('assignmentsPanel.shiftName', { shift: a.shift })
  return a.end
    ? `${hhmm(a.start)}–${hhmm(a.end)}`
    : t('assignmentsPanel.from', { time: hhmm(a.start) })
}

async function attempt(action: () => Promise<void>): Promise<void> {
  failure.value = null
  try {
    await action()
  } catch (error) {
    failure.value = error instanceof Error ? error.message : String(error)
  }
}

const loadAssignments = () =>
  attempt(async () => {
    const [from, to] = range.value
    assignments.value = [...(await listAssignments(props.view, from, to)).assignments]
  })

const loadShifts = () =>
  attempt(async () => {
    shifts.value = [...(await viewShifts(props.view, day.value)).shifts]
    const now = Date.now()
    const running = shifts.value.find((s) => Date.parse(s.start) <= now && now < Date.parse(s.end))
    const chosen = running ?? shifts.value[0]
    shiftKey.value = chosen ? keyOf(chosen) : ''
  })

const loadPeople = () =>
  attempt(async () => {
    const found = await assignablePeople(props.view, query.value.trim())
    people.value = [...found.people]
    total.value = found.total
  })

/** What dragging a person carries: who, and when as chosen here. */
function dragged(person: AssignablePerson): DraggedAssignment {
  const chosen = shift.value
  const [start, end] = dayRange(day.value)
  return {
    write: {
      person: person.id,
      person_external_id: null,
      shift: chosen ? chosen.id : null,
      date: chosen ? day.value : null,
      start: chosen ? null : start,
      end: chosen ? null : end,
      source: 'manual',
      external_id: null,
    },
    name: person.display_name,
    when: chosen ? t('assignmentsPanel.shiftOn', { shift: chosen.id, day: day.value }) : day.value,
  }
}

function drag(person: AssignablePerson, event: DragEvent): void {
  event.dataTransfer?.setData(DRAGGED_ASSIGNMENT, JSON.stringify(dragged(person)))
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'copy'
}

function allow(event: DragEvent): void {
  if (props.canEdit && event.dataTransfer?.types.includes(DRAGGED_ASSIGNMENT)) {
    event.preventDefault()
    event.dataTransfer.dropEffect = 'copy'
  }
}

/** A person dropped on a row: assigned to its target, when chosen here. */
async function dropOn(target: AssignmentTarget, event: DragEvent): Promise<void> {
  const raw = event.dataTransfer?.getData(DRAGGED_ASSIGNMENT)
  if (!props.canEdit || !raw) return
  event.preventDefault()
  const what = JSON.parse(raw) as DraggedAssignment
  await attempt(async () => {
    await createAssignment(props.view, withTarget(what, target))
    emit('done', t('liveMap.assigned', { name: what.name, id: target.id, when: what.when }))
    await loadAssignments()
  })
}

const remove = (a: Assignment) =>
  attempt(async () => {
    await endAssignment(props.view, a)
    emit('done', t('assignmentsPanel.removed', { name: a.person_name, id: a.target.id }))
    await loadAssignments()
  })

watch(failure, (message) => {
  if (message) emit('failed', message)
})
watch(day, async () => {
  await loadShifts()
  await loadAssignments()
})
watch(shiftKey, loadAssignments)
watch(() => props.version, loadAssignments)
let typing: ReturnType<typeof setTimeout> | undefined
watch(query, () => {
  clearTimeout(typing)
  typing = setTimeout(() => void loadPeople(), 250)
})

let timer: ReturnType<typeof setInterval> | undefined
onMounted(async () => {
  await loadShifts()
  await loadAssignments()
  if (props.canEdit) await loadPeople()
  timer = setInterval(() => void loadAssignments(), REFRESH_MS)
})
onBeforeUnmount(() => {
  clearInterval(timer)
  clearTimeout(typing)
})
</script>

<template>
  <div class="assignments-panel">
    <div class="when">
      <input v-model="day" type="date" name="day" :aria-label="t('assignmentsPanel.day')" />
      <select v-model="shiftKey" name="shift" :aria-label="t('assignmentsPanel.shift')">
        <option v-for="s in shifts" :key="keyOf(s)" :value="keyOf(s)">
          {{ s.id.replace(/_/g, ' ') }} {{ hhmm(s.start) }}–{{ hhmm(s.end) }}
        </option>
        <option value="">{{ t('assignmentsPanel.wholeDay') }}</option>
      </select>
    </div>
    <p v-if="failure" class="error" role="alert">{{ failure }}</p>
    <table v-if="rows.length" class="by-target" :aria-label="t('assignmentsPanel.byTarget')">
      <tr
        v-for="row in rows"
        :key="row.key"
        :data-target="row.target.id"
        @dragover="allow"
        @drop="dropOn(row.target, $event)"
      >
        <th>
          <button type="button" class="link" @click="emit('locate', row.target)">
            {{ row.target.id }}
          </button>
        </th>
        <td>
          <span
            v-for="a in row.assignments"
            :key="a.id"
            class="chip"
            :data-assignment="a.id"
            :title="`${a.source}${a.updated_by ? ` · ${a.updated_by}` : ''}`"
          >
            {{ a.person_name }}<small v-if="times(a)"> {{ times(a) }}</small>
            <button
              v-if="canEdit"
              type="button"
              class="remove"
              :aria-label="t('assignmentsPanel.takeOff', { name: a.person_name, id: a.target.id })"
              @click="remove(a)"
            >
              ×
            </button>
          </span>
        </td>
      </tr>
    </table>
    <p v-else class="muted">{{ t('assignmentsPanel.nobody') }}</p>

    <template v-if="canEdit">
      <h4>{{ t('assignmentsPanel.people') }}</h4>
      <p class="muted">{{ t('assignmentsPanel.dragHint') }}</p>
      <input
        v-model="query"
        type="search"
        name="people-query"
        :placeholder="t('assignmentsPanel.query')"
        :aria-label="t('assignmentsPanel.find')"
      />
      <!-- It scrolls: reached by the keyboard (WCAG 2.1.1). -->
      <ul class="people" tabindex="0" :aria-label="t('assignmentsPanel.toAssign')">
        <li
          v-for="p in people"
          :key="p.id"
          draggable="true"
          :data-person="p.id"
          @dragstart="drag(p, $event)"
        >
          {{ p.display_name }}<span v-if="p.department" class="muted"> · {{ p.department }}</span>
        </li>
      </ul>
      <p v-if="total > people.length" class="muted">
        {{
          t('assignmentsPanel.narrow', {
            shown: formatNumber(people.length),
            total: formatNumber(total),
          })
        }}
      </p>
    </template>
  </div>
</template>

<style scoped>
.assignments-panel {
  display: grid;
  gap: 6px;
  font-size: 12px;
}

.when {
  display: flex;
  gap: 6px;
}

.by-target {
  width: 100%;
  border-collapse: collapse;
}

.by-target th,
.by-target td {
  padding: 3px 4px;
  text-align: left;
  vertical-align: top;
  border-bottom: 1px solid var(--fm-border);
}

.by-target th {
  width: 1%;
  white-space: nowrap;
}

.link {
  padding: 0;
  border: 0;
  background: none;
  color: var(--fm-accent, #0b6bcb);
  cursor: pointer;
}

.chip {
  display: inline-flex;
  gap: 4px;
  align-items: baseline;
  margin: 0 4px 3px 0;
  padding: 1px 6px;
  border: 1px solid var(--fm-border);
  border-radius: 10px;
  background: var(--fm-surface);
}

.chip small {
  color: var(--fm-muted);
}

.remove {
  padding: 0 2px;
  border: 0;
  background: none;
  cursor: pointer;
  line-height: 1;
}

h4 {
  margin: 6px 0 0;
  font-size: 12px;
}

.people {
  max-height: 220px;
  margin: 0;
  padding: 0;
  overflow: auto;
  list-style: none;
}

.people:focus-visible {
  outline: 2px solid var(--fm-accent, #0b6bcb);
  outline-offset: -2px;
}

.people li {
  padding: 3px 6px;
  border-bottom: 1px solid var(--fm-border);
  cursor: grab;
}

.error {
  color: var(--fm-danger, #cf222e);
}
</style>
