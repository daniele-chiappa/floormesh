<script setup lang="ts">
/**
 * The widget catalog: every widget, system ones (packages on disk) and those
 * defined in the web client, with their parts, states, events, templates and
 * what people may do with them. Those with `widgets:manage` also create,
 * clone, publish, roll back and delete widgets, and see where they are used.
 */
import { computed, onMounted, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { ApiError } from '@/api/http'
import {
  createWidget,
  deleteWidget,
  fetchCatalog,
  fetchDraft,
  fetchUsage,
  fetchVersions,
  publishWidget,
  rollbackWidget,
} from '@/api/widgets'
import HelpLink from '@/components/HelpLink.vue'
import WidgetPalette from '@/components/WidgetPalette.vue'
import { iconUrl, WidgetLibrary } from '@floormesh/engine'
import type {
  EventRule,
  State,
  WidgetCatalog,
  WidgetDraft,
  WidgetUsage,
  WidgetVersionInfo,
} from '@floormesh/contracts'
import { formatDateTime, formatNumber } from '@/lib/format'

const { t } = useI18n()

const library = shallowRef<WidgetLibrary | null>(null)
const catalog = ref<WidgetCatalog | null>(null)
const selected = ref<string | null>(null)
const error = ref<string | null>(null)
const notice = ref<string | null>(null)
const busy = ref(false)

const usage = ref<WidgetUsage | null>(null)
const versions = ref<WidgetVersionInfo[]>([])
const draft = ref<WidgetDraft | null>(null)
const creating = ref(false)
const form = ref({ id: '', name: '', kind: '', type: 'entity' as 'entity' | 'link' })
const cloneId = ref('')

const canManage = computed(() => catalog.value?.can_manage ?? false)
const entry = computed(() => catalog.value?.widgets.find((w) => w.id === selected.value))
/** The widget as drawn now; `undefined` for a widget never published. */
const info = computed(() =>
  selected.value && library.value?.ids.includes(selected.value)
    ? library.value.info(selected.value)
    : undefined,
)
const icon = computed(() =>
  library.value && selected.value && info.value ? iconUrl(library.value, selected.value) : null,
)
const origin = computed(() => {
  const e = entry.value
  if (!e) return ''
  if (e.custom && e.system) return t('widgetsPage.origin.replaces')
  if (e.custom) return t('widgetsPage.origin.custom')
  return t('widgetsPage.origin.system')
})
/** After the widget's id: its version, the one published, the draft. */
const facts = computed(() => {
  const e = entry.value
  return [
    info.value ? t('widgetsPage.facts.version', { version: info.value.version }) : null,
    e?.published ? t('widgetsPage.facts.published', { n: e.published }) : null,
    e?.draft ? t('widgetsPage.facts.draft', { n: e.draft }) : null,
  ].filter((fact): fact is string => !!fact)
})

/** `a and b and c`, `a or b`: the words of the language between each two. */
function joined(items: string[], by: 'widgetsPage.draws.and' | 'widgetsPage.moving.or'): string {
  return items.reduce((a, b) => t(by, { a, b }))
}

const matchText = computed(() => {
  const match = info.value?.match
  if (!match) return ''
  const rules = [
    match.kind ? t('widgetsPage.draws.kind', { kind: match.kind }) : null,
    match.tags_any.length ? t('widgetsPage.draws.tags', { tags: match.tags_any.join(', ') }) : null,
    match.where ? t('widgetsPage.draws.where', { where: match.where }) : null,
  ].filter((rule): rule is string => !!rule)
  if (info.value?.spec.type === 'link') {
    // Link widgets draw lines between entities (ADR-0021): cables and relations.
    const links = match.kind
      ? t('widgetsPage.draws.linksOfKind', { kind: match.kind })
      : t('widgetsPage.draws.otherLinks')
    const others = rules.slice(match.kind ? 1 : 0)
    return others.length
      ? t('widgetsPage.draws.linksWhere', { links, rules: joined(others, 'widgetsPage.draws.and') })
      : links
  }
  return rules.length
    ? t('widgetsPage.draws.entities', { rules: joined(rules, 'widgetsPage.draws.and') })
    : t('widgetsPage.draws.fixture')
})
const interactionText = computed(() => {
  const i = info.value?.spec.interaction
  if (!i || (!i.draggable && !i.create)) return t('widgetsPage.moving.data')
  return [
    i.draggable ? t('widgetsPage.moving.drag') : null,
    i.rotatable ? t('widgetsPage.moving.turn') : null,
    i.create ? t('widgetsPage.moving.add') : null,
    i.within.length
      ? t('widgetsPage.moving.within', { types: joined(i.within, 'widgetsPage.moving.or') })
      : null,
    i.floors.length
      ? t('widgetsPage.moving.floors', { floors: i.floors.join(', ') }, i.floors.length)
      : null,
    i.snap ? t('widgetsPage.moving.snap', { snap: formatNumber(i.snap) }) : null,
  ]
    .filter(Boolean)
    .join(', ')
    .concat('.')
})

/** What a state changes: its parts' colours and effects, its icon, opacity or line. */
function changes(state: State): string {
  const line = state.line
    ? Object.entries(state.line)
        .filter(([, v]) => v !== null)
        .map(([k, v]) => `${k} ${Array.isArray(v) ? v.join('/') : v}`)
        .join(' ')
    : null
  return (
    [
      ...Object.entries(state.parts ?? {}).map(
        ([p, s]) => `${p}: ${[s?.color, s?.effect].filter(Boolean).join(' ')}`,
      ),
      state.view2d?.icon ? t('widgetsPage.states.icon', { icon: state.view2d.icon }) : null,
      state.view2d?.opacity != null
        ? t('widgetsPage.states.opacity', { opacity: formatNumber(state.view2d.opacity) })
        : null,
      line ? t('widgetsPage.states.line', { style: line }) : null,
    ]
      .filter(Boolean)
      .join(', ') || '—'
  )
}

const STATUSES = ['draft', 'published', 'archived'] as const
/** A version's status in the person's language; one this client does not know, as the server says it. */
function status(code: string): string {
  return (STATUSES as readonly string[]).includes(code)
    ? t(`widgetsPage.versions.statuses.${code as (typeof STATUSES)[number]}`)
    : code
}

/** How long an event lasts: until another event, or its duration as written. */
function lasts(event: EventRule): string {
  return event.until ? t('widgetsPage.events.until', { event: event.until }) : event.duration
}

function message(failure: unknown): string {
  return failure instanceof ApiError || failure instanceof Error ? failure.message : String(failure)
}

async function refresh(select?: string): Promise<void> {
  const [loaded, listed] = await Promise.all([WidgetLibrary.load(), fetchCatalog()])
  library.value = loaded
  catalog.value = listed
  if (select) selected.value = select
  else if (!selected.value || !listed.widgets.some((w) => w.id === selected.value)) {
    selected.value = listed.widgets[0]?.id ?? null
  }
}

async function act(action: () => Promise<unknown>, done: string, select?: string): Promise<void> {
  busy.value = true
  error.value = null
  notice.value = null
  try {
    await action()
    await refresh(select)
    await loadDetails()
    notice.value = done
  } catch (failure) {
    error.value = message(failure)
  } finally {
    busy.value = false
  }
}

async function loadDetails(): Promise<void> {
  usage.value = null
  versions.value = []
  draft.value = null
  const id = selected.value
  if (!id || !canManage.value) return
  cloneId.value = `${id}-copy`
  const current = entry.value
  const [used, listed, drafted] = await Promise.all([
    fetchUsage(id).catch(() => null),
    current?.custom ? fetchVersions(id).catch(() => []) : Promise.resolve([]),
    current?.custom && current.draft !== null ? fetchDraft(id).catch(() => null) : null,
  ])
  if (selected.value !== id) return
  usage.value = used
  versions.value = listed
  draft.value = drafted
}

function create(): Promise<void> {
  const { id, name, kind, type } = form.value
  return act(
    () =>
      createWidget({ id: id.trim(), name: name.trim() || null, kind: kind.trim() || null, type }),
    t('widgetsPage.notices.created', { id }),
    id.trim(),
  ).then(() => {
    if (!error.value) {
      creating.value = false
      form.value = { id: '', name: '', kind: '', type: 'entity' }
    }
  })
}

function clone(id: string, as: string): Promise<void> {
  return act(
    () => createWidget({ id: as, clone: id }),
    as === id
      ? t('widgetsPage.notices.replaced', { id })
      : t('widgetsPage.notices.cloned', { copy: as, id }),
    as,
  )
}

function remove(id: string): Promise<void> {
  const system = entry.value?.system
  const question = system
    ? t('widgetsPage.notices.deleteMine', { id })
    : t('widgetsPage.notices.delete', { id })
  if (!window.confirm(question)) return Promise.resolve()
  return act(() => deleteWidget(id), t('widgetsPage.notices.deleted', { id }))
}

function publish(id: string): Promise<void> {
  return act(() => publishWidget(id), t('widgetsPage.notices.published', { id }), id)
}

function rollback(id: string, version: number): Promise<void> {
  return act(
    () => rollbackWidget(id, version),
    t('widgetsPage.notices.rolledBack', { id, version }),
    id,
  )
}

watch(selected, () => void loadDetails())

onMounted(async () => {
  try {
    await refresh()
    await loadDetails()
  } catch (failure) {
    error.value = message(failure)
  }
})
</script>

<template>
  <main class="page widgets-page">
    <header class="title">
      <div class="section-head">
        <h1>{{ t('widgetsPage.title') }}</h1>
        <HelpLink guide="widgets" section="the-studio" :topic="t('widgetsPage.title')" />
      </div>
      <button v-if="canManage && !creating" type="button" @click="creating = true">
        {{ t('widgetsPage.newWidget') }}
      </button>
    </header>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <form v-if="creating" class="card new-widget" @submit.prevent="create">
      <label
        >{{ t('widgetsPage.form.id') }}
        <input v-model="form.id" name="new-id" required pattern="[a-z][a-z0-9_\-]*"
      /></label>
      <label>{{ t('widgetsPage.form.name') }} <input v-model="form.name" name="new-name" /></label>
      <label
        >{{ t('widgetsPage.form.draws') }}
        <select v-model="form.type" name="new-type">
          <option value="entity">{{ t('widgetsPage.form.entities') }}</option>
          <option value="link">{{ t('widgetsPage.form.links') }}</option>
        </select></label
      >
      <label
        >{{
          form.type === 'link' ? t('widgetsPage.form.linksKind') : t('widgetsPage.form.drawsKind')
        }}
        <input
          v-model="form.kind"
          name="new-kind"
          :placeholder="t('widgetsPage.form.kindPlaceholder')"
          pattern="[a-z][a-z0-9_\-]*"
      /></label>
      <button type="submit" :disabled="busy">{{ t('widgetsPage.form.create') }}</button>
      <button type="button" @click="creating = false">{{ t('widgetsPage.form.cancel') }}</button>
    </form>
    <div v-if="library" class="layout">
      <WidgetPalette
        :library="library"
        :selected="selected"
        :entries="catalog?.widgets"
        @select="(id) => (selected = id)"
      />
      <section
        v-if="selected && (info || entry)"
        class="card detail"
        :aria-label="t('widgetsPage.detail')"
      >
        <header>
          <img v-if="icon" :src="icon" alt="" />
          <div>
            <h2>{{ info?.name ?? entry?.name ?? selected }}</h2>
            <p class="muted">
              <code>{{ selected }}</code
              ><template v-for="fact in facts" :key="fact"> · {{ fact }}</template>
            </p>
            <p class="muted origin">{{ origin }}</p>
          </div>
        </header>

        <div v-if="canManage && entry" class="actions">
          <RouterLink v-if="entry.custom" class="button" :to="`/widgets/${entry.id}/edit`">{{
            t('widgetsPage.actions.edit')
          }}</RouterLink>
          <button
            v-if="entry.custom && entry.draft !== null"
            type="button"
            :disabled="busy || (draft?.problems.length ?? 0) > 0"
            :title="draft?.problems.join('\n') || t('widgetsPage.actions.publishTitle')"
            @click="publish(entry.id)"
          >
            {{ t('widgetsPage.actions.publish') }}
          </button>
          <button
            v-if="entry.system && !entry.custom"
            type="button"
            :disabled="busy"
            @click="clone(entry.id, entry.id)"
          >
            {{ t('widgetsPage.actions.replace') }}
          </button>
          <span class="clone">
            <input
              v-model="cloneId"
              name="clone-id"
              :aria-label="t('widgetsPage.actions.cloneId')"
            />
            <button type="button" :disabled="busy || !cloneId" @click="clone(entry.id, cloneId)">
              {{ t('widgetsPage.actions.clone') }}
            </button>
          </span>
          <button
            v-if="entry.custom"
            type="button"
            class="danger"
            :disabled="busy"
            @click="remove(entry.id)"
          >
            {{ t('widgetsPage.actions.delete') }}
          </button>
        </div>
        <p v-if="draft?.problems.length" class="error" role="alert">
          {{ t('widgetsPage.problems', { problems: draft.problems.join('; ') }) }}
        </p>

        <p v-if="!info" class="muted">{{ t('widgetsPage.unpublished') }}</p>
        <template v-else>
          <i18n-t keypath="widgetsPage.draws.line" tag="p" scope="global">
            <template #label>
              <strong>{{ t('widgetsPage.draws.label') }}</strong>
            </template>
            <template #what>{{ matchText }}</template>
          </i18n-t>
          <p v-if="info.spec.base.view2d?.size">
            <i18n-t keypath="widgetsPage.size.line" tag="span" scope="global">
              <template #label>
                <strong>{{ t('widgetsPage.size.label') }}</strong>
              </template>
              <template #width>{{ formatNumber(info.spec.base.view2d.size[0]) }}</template>
              <template #depth>{{ formatNumber(info.spec.base.view2d.size[1]) }}</template>
            </i18n-t>
            <template v-if="info.spec.base.view2d.rotate">
              · {{ t('widgetsPage.size.turns') }}</template
            >
          </p>

          <h3>{{ t('widgetsPage.parts.title') }}</h3>
          <p v-if="!info.parts.length" class="muted">{{ t('widgetsPage.parts.none') }}</p>
          <ul v-else class="chips">
            <li v-for="part in info.parts" :key="part">
              <span
                class="swatch"
                :style="{ background: info.spec.base.parts?.[part]?.color ?? 'transparent' }"
              />{{ part }}
            </li>
          </ul>

          <h3>{{ t('widgetsPage.states.title') }}</h3>
          <p v-if="!info.spec.states.length" class="muted">{{ t('widgetsPage.none') }}</p>
          <table v-else class="list-table">
            <thead>
              <tr>
                <th>{{ t('widgetsPage.states.state') }}</th>
                <th>{{ t('widgetsPage.states.priority') }}</th>
                <th>{{ t('widgetsPage.states.when') }}</th>
                <th>{{ t('widgetsPage.states.changes') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="state in info.spec.states" :key="state.id">
                <td>{{ state.id }}</td>
                <td>{{ state.priority }}</td>
                <td>
                  <code>{{ state.when }}</code>
                </td>
                <td>{{ changes(state) }}</td>
              </tr>
            </tbody>
          </table>

          <h3>{{ t('widgetsPage.events.title') }}</h3>
          <p v-if="!info.spec.events.length" class="muted">{{ t('widgetsPage.none') }}</p>
          <table v-else class="list-table">
            <thead>
              <tr>
                <th>{{ t('widgetsPage.events.on') }}</th>
                <th>{{ t('widgetsPage.events.when') }}</th>
                <th>{{ t('widgetsPage.events.lasts') }}</th>
                <th>{{ t('widgetsPage.events.opens') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(event, index) in info.spec.events" :key="index">
                <td>{{ event.on }}</td>
                <td>
                  <code v-if="event.when">{{ event.when }}</code
                  ><span v-else>—</span>
                </td>
                <td>{{ lasts(event) }}</td>
                <td>{{ event.auto_open ?? '—' }}</td>
              </tr>
            </tbody>
          </table>

          <h3>{{ t('widgetsPage.templates') }}</h3>
          <p class="muted">
            {{ Object.keys(info.spec.base.templates ?? {}).join(', ') || t('widgetsPage.none') }}
          </p>

          <h3>{{ t('widgetsPage.moving.title') }}</h3>
          <p class="muted interaction">{{ interactionText }}</p>
        </template>

        <template v-if="usage">
          <h3>{{ t('widgetsPage.usage.title') }}</h3>
          <ul class="usage">
            <i18n-t
              v-for="m in usage.maps"
              :key="m.map"
              keypath="widgetsPage.usage.map"
              tag="li"
              scope="global"
              :plural="m.fixtures"
            >
              <template #map>
                <RouterLink :to="`/maps/${m.map}`">{{ m.map }}</RouterLink>
              </template>
              <template #n>{{ formatNumber(m.fixtures) }}</template>
              <template #floors>{{ m.floors.join(', ') }}</template>
            </i18n-t>
            <i18n-t
              v-for="v in usage.views"
              :key="v"
              keypath="widgetsPage.usage.view"
              tag="li"
              scope="global"
            >
              <template #view>
                <RouterLink :to="`/v/${v}`">{{ v }}</RouterLink>
              </template>
            </i18n-t>
            <li>
              {{
                t('widgetsPage.usage.entities', { n: formatNumber(usage.entities) }, usage.entities)
              }}
            </li>
            <li v-if="usage.hidden" class="muted">
              {{ t('widgetsPage.usage.hidden', { n: formatNumber(usage.hidden) }, usage.hidden) }}
            </li>
          </ul>
        </template>

        <template v-if="versions.length">
          <h3>{{ t('widgetsPage.versions.title') }}</h3>
          <table class="list-table versions">
            <tbody>
              <tr v-for="v in versions" :key="v.number" :data-version="v.number">
                <td>{{ `v${v.number}` }}</td>
                <td>{{ status(v.status) }}</td>
                <td class="muted">
                  <template v-if="v.published_at">{{ formatDateTime(v.published_at) }}</template>
                </td>
                <td>
                  <button
                    v-if="v.status === 'archived'"
                    type="button"
                    :disabled="busy"
                    @click="rollback(selected!, v.number)"
                  >
                    {{ t('widgetsPage.versions.rollBack') }}
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </template>
      </section>
    </div>
  </main>
</template>

<style scoped>
.widgets-page {
  max-width: 72rem;
}

.layout {
  display: grid;
  grid-template-columns: minmax(16rem, 22rem) 1fr;
  gap: 1rem;
  align-items: start;
}

.title {
  display: flex;
  gap: 1rem;
  align-items: center;
  justify-content: space-between;
}

.new-widget {
  display: flex;
  flex-wrap: wrap;
  gap: 0.6rem;
  align-items: end;
  margin-bottom: 1rem;
}

.new-widget label {
  display: flex;
  flex-direction: column;
  font-size: 13px;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  margin: 0.6rem 0;
}

.clone {
  display: inline-flex;
  gap: 4px;
}

.clone input {
  width: 10rem;
}

.danger {
  color: var(--fm-error);
}

.notice {
  color: var(--fm-ok);
}

.origin {
  margin: 0;
  font-size: 13px;
}

.usage {
  margin: 0;
  padding-left: 1.2rem;
}

.detail header {
  display: flex;
  gap: 12px;
  align-items: center;
}

.detail header img {
  width: 64px;
  height: 64px;
}

.detail h2 {
  margin: 0;
}

h3 {
  margin: 1rem 0 0.4rem;
  font-size: 0.95rem;
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.chips li {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border: 1px solid var(--fm-border);
  border-radius: 999px;
  font-size: 13px;
}

.swatch {
  width: 12px;
  height: 12px;
  border: 1px solid var(--fm-border);
  border-radius: 3px;
}

.muted {
  color: var(--fm-muted);
}
</style>
