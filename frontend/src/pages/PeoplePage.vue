<script setup lang="ts">
/**
 * `/people`: the registry of people (ADR-0041), for people with `people:manage`. People
 * are found by name, badge, department or external id, written one at a time, or
 * imported from a CSV file after a check that tells, line by line, what would not be.
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import {
  EXPORT_URL,
  createPerson,
  deletePerson,
  fetchPerson,
  importPeople,
  listPeople,
  updatePerson,
} from '@/api/people'
import HelpLink from '@/components/HelpLink.vue'
import { formatNumber } from '@/lib/format'
import { useSession } from '@/stores/session'
import type { PeopleImport, Person, PersonWrite } from '@floormesh/contracts'

const PAGE = 100

/** The columns of a CSV file, as the file writes them, by their places in the import's hint. */
const CSV_COLUMNS = {
  externalId: 'external_id',
  displayName: 'display_name',
  badge: 'badge',
  department: 'department',
  active: 'active',
  attributes: 'attributes.<name>',
}

const { t } = useI18n()
const session = useSession()
/**
 * The registry is read and written with `people:manage` only; administrators do not have
 * it by themselves (ADR-0041). Without it nothing is asked of `/api/people`, which would
 * refuse: the page says who reads the registry instead.
 */
const canManage = computed(() => session.user?.can_manage_people ?? false)

const people = ref<Person[]>([])
const total = ref(0)
const offset = ref(0)
const query = ref('')
const inactive = ref(false)

/** The person being written: an id, `new`, or none; `importing` for the CSV import. */
const selected = ref<string | null>(null)
const importing = ref(false)
const etag = ref<string | null>(null)
const draft = ref(blank())
const problems = ref<string[]>([])
const note = ref<string | null>(null)
const busy = ref(false)

const file = ref<File | null>(null)
const deactivateMissing = ref(false)
const report = ref<PeopleImport | null>(null)

interface Draft {
  display_name: string
  external_id: string
  badge: string
  department: string
  active: boolean
  attributes: string
}

function blank(): Draft {
  return {
    display_name: '',
    external_id: '',
    badge: '',
    department: '',
    active: true,
    attributes: '',
  }
}

const shown = computed(() =>
  total.value === 0
    ? t('peoplePage.noOne')
    : t('peoplePage.range', {
        from: formatNumber(offset.value + 1),
        to: formatNumber(offset.value + people.value.length),
        total: formatNumber(total.value),
      }),
)

async function refresh(): Promise<void> {
  if (!canManage.value) return
  const page = await listPeople({
    q: query.value.trim(),
    active: inactive.value ? null : true,
    limit: PAGE,
    offset: offset.value,
  })
  people.value = page.people
  total.value = page.total
}

let typing: ReturnType<typeof setTimeout> | undefined
watch([query, inactive], () => {
  clearTimeout(typing)
  typing = setTimeout(() => {
    offset.value = 0
    void refresh()
  }, 250)
})

async function page(step: number): Promise<void> {
  offset.value = Math.max(0, offset.value + step * PAGE)
  await refresh()
}

function reset(): void {
  problems.value = []
  note.value = null
  report.value = null
}

async function open(id: string | null): Promise<void> {
  importing.value = false
  reset()
  selected.value = id ?? 'new'
  if (id === null) {
    etag.value = null
    draft.value = blank()
    return
  }
  const { data, etag: tag } = await fetchPerson(id)
  etag.value = tag
  draft.value = {
    display_name: data.display_name,
    external_id: data.external_id ?? '',
    badge: data.badge ?? '',
    department: data.department ?? '',
    active: data.active,
    attributes: Object.entries(data.attributes)
      .map(([name, value]) => `${name}=${String(value)}`)
      .join('\n'),
  }
}

function openImport(): void {
  selected.value = null
  importing.value = true
  file.value = null
  reset()
}

/** `name=value` lines; `true`, `false` and numbers as such, the rest as text. */
function attributes(text: string): PersonWrite['attributes'] {
  const parsed: PersonWrite['attributes'] = {}
  for (const line of text.split('\n')) {
    if (!line.trim()) continue
    const at = line.indexOf('=')
    if (at < 1) throw new Error(t('peoplePage.attributeLine', { line: line.trim() }))
    const value = line.slice(at + 1).trim()
    const typed: unknown = /^(true|false|-?\d+(\.\d+)?)$/.test(value) ? JSON.parse(value) : value
    parsed[line.slice(0, at).trim()] = typed as string | boolean | number
  }
  return parsed
}

function written(): PersonWrite {
  const d = draft.value
  return {
    display_name: d.display_name.trim(),
    external_id: d.external_id.trim() || null,
    badge: d.badge.trim() || null,
    department: d.department.trim() || null,
    active: d.active,
    attributes: attributes(d.attributes),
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

const save = () =>
  run(async () => {
    const id = selected.value
    const saved =
      id && id !== 'new'
        ? await updatePerson(id, written(), etag.value)
        : await createPerson(written())
    await refresh()
    await open(saved.id)
    note.value = t('peoplePage.saved', { revision: saved.revision })
  })

const remove = () =>
  run(async () => {
    const id = selected.value
    if (!id || id === 'new') return
    const name = draft.value.display_name
    if (!window.confirm(t('peoplePage.confirmRemove', { name }))) return
    await deletePerson(id, etag.value)
    selected.value = null
    await refresh()
  })

watch(deactivateMissing, () => (report.value = null)) // checked again before importing

function choose(event: Event): void {
  file.value = (event.target as HTMLInputElement).files?.[0] ?? null
  report.value = null
}

const check = () =>
  run(async () => {
    if (!file.value) return
    report.value = await importPeople(file.value, {
      dryRun: true,
      deactivateMissing: deactivateMissing.value,
    })
  })

const apply = () =>
  run(async () => {
    if (!file.value) return
    report.value = await importPeople(file.value, {
      dryRun: false,
      deactivateMissing: deactivateMissing.value,
    })
    await refresh()
  })

/** Why the registry could not be read. */
const loadError = ref<string | null>(null)
onMounted(async () => {
  try {
    await refresh()
  } catch (failure) {
    loadError.value = failure instanceof Error ? failure.message : String(failure)
  }
})
</script>

<template>
  <main class="people">
    <section class="registry">
      <div class="section-head">
        <h1>{{ t('peoplePage.title') }}</h1>
        <HelpLink guide="people" section="who-reads-and-writes-it" :topic="t('peoplePage.title')" />
      </div>
      <p class="hint">{{ t('peoplePage.hint') }}</p>
      <p v-if="!canManage" class="card muted forbidden">{{ t('peoplePage.forbidden') }}</p>
      <template v-else>
        <p v-if="loadError" class="error" role="alert">{{ loadError }}</p>
        <div class="toolbar">
          <input
            v-model="query"
            name="query"
            type="search"
            :placeholder="t('peoplePage.query')"
            :aria-label="t('peoplePage.find')"
          />
          <label>
            <input v-model="inactive" type="checkbox" name="inactive" />
            {{ t('peoplePage.inactiveToo') }}
          </label>
          <span class="spacer" />
          <button type="button" name="new" @click="open(null)">{{ t('peoplePage.new') }}</button>
          <button type="button" name="import" @click="openImport">
            {{ t('peoplePage.import') }}
          </button>
          <a :href="EXPORT_URL" download="people.csv">{{ t('peoplePage.export') }}</a>
        </div>
        <table class="list">
          <thead>
            <tr>
              <th>{{ t('peoplePage.columns.name') }}</th>
              <th>{{ t('peoplePage.columns.badge') }}</th>
              <th>{{ t('peoplePage.columns.department') }}</th>
              <th>{{ t('peoplePage.columns.externalId') }}</th>
              <th>{{ t('peoplePage.columns.tracked') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="p in people"
              :key="p.id"
              :class="{ current: p.id === selected, inactive: !p.active }"
              @click="open(p.id)"
            >
              <!-- The name opens the person from the keyboard too; its click is the row's. -->
              <td :data-label="t('peoplePage.columns.name')">
                <button type="button" class="open">{{ p.display_name }}</button
                ><span v-if="!p.active" class="tag">{{ t('peoplePage.inactive') }}</span>
              </td>
              <td :data-label="t('peoplePage.columns.badge')">{{ p.badge ?? '—' }}</td>
              <td :data-label="t('peoplePage.columns.department')">{{ p.department ?? '—' }}</td>
              <td :data-label="t('peoplePage.columns.externalId')">{{ p.external_id ?? '—' }}</td>
              <td
                :data-label="t('peoplePage.columns.tracked')"
                :title="
                  p.entity
                    ? t('peoplePage.onTheMaps', { entity: p.entity })
                    : t('peoplePage.notOnTheMaps')
                "
              >
                {{ p.entity ?? '—' }}
              </td>
            </tr>
          </tbody>
        </table>
        <div class="pager">
          <span>{{ shown }}</span>
          <button type="button" name="previous" :disabled="offset === 0" @click="page(-1)">
            {{ t('peoplePage.previous') }}
          </button>
          <button
            type="button"
            name="next"
            :disabled="offset + people.length >= total"
            @click="page(1)"
          >
            {{ t('peoplePage.next') }}
          </button>
        </div>
      </template>
    </section>

    <section v-if="selected" class="editor">
      <h2>{{ selected === 'new' ? t('peoplePage.newPerson') : draft.display_name }}</h2>
      <form @submit.prevent="save">
        <label>
          {{ t('peoplePage.columns.name') }}
          <input v-model="draft.display_name" name="display_name" required maxlength="200" />
        </label>
        <label>
          {{ t('peoplePage.columns.externalId') }}
          <input
            v-model="draft.external_id"
            name="external_id"
            maxlength="128"
            :placeholder="t('peoplePage.externalIdPlaceholder')"
          />
        </label>
        <label>
          {{ t('peoplePage.columns.badge') }}
          <input v-model="draft.badge" name="badge" maxlength="64" />
        </label>
        <label>
          {{ t('peoplePage.columns.department') }}
          <input v-model="draft.department" name="department" maxlength="100" />
        </label>
        <label class="check">
          <input v-model="draft.active" type="checkbox" name="active" />
          {{ t('peoplePage.active') }}
        </label>
        <label>
          {{ t('peoplePage.attributes') }}
          <textarea
            v-model="draft.attributes"
            name="attributes"
            rows="3"
            :placeholder="t('peoplePage.attributesPlaceholder')"
            spellcheck="false"
          />
        </label>
        <div class="actions">
          <button type="submit" name="save" class="primary" :disabled="busy">
            {{ t('peoplePage.save') }}
          </button>
          <button
            v-if="selected !== 'new'"
            type="button"
            name="delete"
            :disabled="busy"
            @click="remove"
          >
            {{ t('peoplePage.remove') }}
          </button>
          <span v-if="note" class="note" role="status">{{ note }}</span>
        </div>
      </form>
      <ul v-if="problems.length" class="problems" role="alert">
        <li v-for="p in problems" :key="p">{{ p }}</li>
      </ul>
    </section>

    <section v-else-if="importing" class="editor">
      <h2>{{ t('peoplePage.importTitle') }}</h2>
      <i18n-t keypath="peoplePage.importHint" tag="p" class="hint" scope="global">
        <template v-for="(column, slot) in CSV_COLUMNS" :key="slot" #[slot]>
          <code>{{ column }}</code>
        </template>
      </i18n-t>
      <input type="file" name="file" accept=".csv,text/csv" @change="choose" />
      <label class="check">
        <input v-model="deactivateMissing" type="checkbox" name="deactivate_missing" />
        {{ t('peoplePage.deactivateMissing') }}
      </label>
      <div class="actions">
        <button type="button" name="check" :disabled="busy || !file" @click="check">
          {{ t('peoplePage.check') }}
        </button>
        <button
          type="button"
          name="apply"
          class="primary"
          :disabled="busy || !report?.dry_run"
          @click="apply"
        >
          {{ t('peoplePage.apply') }}
        </button>
      </div>
      <div v-if="report" class="report" role="status">
        <i18n-t
          :keypath="report.dry_run ? 'peoplePage.report.would' : 'peoplePage.report.done'"
          tag="p"
          scope="global"
        >
          <template #lead>
            <strong>{{
              report.dry_run ? t('peoplePage.report.wouldLead') : t('peoplePage.report.doneLead')
            }}</strong>
          </template>
          <template #created>{{ formatNumber(report.created) }}</template>
          <template #updated>{{ formatNumber(report.updated) }}</template>
          <template #deactivated>{{ formatNumber(report.deactivated) }}</template>
          <template #unchanged>{{ formatNumber(report.unchanged) }}</template>
          <template #rejected>{{ formatNumber(report.rejected) }}</template>
        </i18n-t>
        <p v-if="report.ignored_columns.length" class="hint">
          {{ t('peoplePage.report.ignored', { columns: report.ignored_columns.join(', ') }) }}
        </p>
        <table v-if="report.problems.length" class="problems">
          <tr v-for="p in report.problems" :key="p.line">
            <td>{{ t('peoplePage.report.line', { line: p.line }) }}</td>
            <td>{{ p.external_id ?? '' }}</td>
            <td>{{ p.message }}</td>
          </tr>
        </table>
      </div>
      <ul v-if="problems.length" class="problems" role="alert">
        <li v-for="p in problems" :key="p">{{ p }}</li>
      </ul>
    </section>
  </main>
</template>

<style scoped>
.people {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 360px;
  gap: 24px;
  padding: 16px 24px;
  /* Ids, badges and a file's problems break rather than widen the page. */
  overflow-wrap: anywhere;
}

h1 {
  margin: 0;
  font-size: 18px;
}

h2 {
  margin-top: 0;
  font-size: 16px;
}

.hint {
  color: var(--fm-muted);
  font-size: 13px;
}

.toolbar,
.pager,
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  margin: 8px 0;
}

.toolbar input[type='search'] {
  min-width: 260px;
}

.spacer {
  flex: 1;
}

/* Targets of 24 px at least (WCAG 2.5.8). */
button {
  min-height: 24px;
}

.toolbar label,
label.check {
  display: flex;
  gap: 6px;
  align-items: center;
  min-height: 24px;
}

.toolbar a {
  display: inline-block;
  min-height: 24px;
  line-height: 24px;
}

input[type='file'] {
  max-width: 100%;
  min-height: 24px;
}

.list {
  width: 100%;
  font-size: 13px;
  border-collapse: collapse;
}

.list th {
  text-align: left;
  color: var(--fm-muted);
  font-weight: 600;
}

.list th,
.list td {
  padding: 4px 8px;
  border-bottom: 1px solid var(--fm-border);
}

.list tbody tr {
  cursor: pointer;
}

.list tr.current {
  background: var(--fm-surface);
}

.list tr.inactive td {
  color: var(--fm-muted);
}

.list button.open {
  padding: 0;
  border: 0;
  background: none;
  color: inherit;
  text-align: left;
}

.tag {
  margin-left: 6px;
  padding: 0 6px;
  font-size: 11px;
  border: 1px solid var(--fm-border);
  border-radius: 8px;
}

form {
  display: grid;
  gap: 8px;
}

form label {
  display: grid;
  gap: 2px;
  font-size: 13px;
}

label.check {
  font-size: 13px;
}

textarea {
  font:
    13px/1.5 ui-monospace,
    monospace;
}

.problems {
  color: var(--fm-danger, #cf222e);
  font-size: 13px;
}

.report {
  margin-top: 12px;
  padding: 8px 12px;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  font-size: 13px;
}

.report td {
  padding: 2px 8px 2px 0;
  vertical-align: top;
}

/* On a narrower screen, the person or the import under the registry. */
@media (max-width: 860px) {
  .people {
    grid-template-columns: minmax(0, 1fr);
    padding: 12px 16px;
  }
}

/* 320 px wide, nothing scrolls sideways (WCAG 1.4.10): the search as wide as the page, a
   person's cells one under the other, each named, and a line's problem after its number. */
@media (max-width: 480px) {
  .toolbar input[type='search'] {
    box-sizing: border-box;
    width: 100%;
    min-width: 0;
  }

  .list thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }

  .list tr,
  .list td {
    display: block;
  }

  .list tr {
    padding: 4px 0;
    border-bottom: 1px solid var(--fm-border);
  }

  .list td {
    padding: 2px 0;
    border: 0;
  }

  .list td[data-label]::before {
    content: attr(data-label) ': ';
    color: var(--fm-muted);
  }

  .report table {
    display: block;
  }

  .report tr {
    display: flex;
    flex-wrap: wrap;
    gap: 0 8px;
  }

  .report td {
    padding: 0;
  }
}
</style>
