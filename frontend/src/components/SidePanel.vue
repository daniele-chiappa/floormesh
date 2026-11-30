<script setup lang="ts">
/**
 * Entities of the view (filterable), people counts, recent zone events, connector
 * health, the cables it shows with their lengths (ADR-0021), analyses of its past
 * (ADR-0023), and the agent, when the page puts it in the `agent` slot (ADR-0072).
 */
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { cableReport, reportUrls } from '@/api/links'
import type { LiveTarget } from '@/api/live'
import type {
  CableReport,
  ConnectorHealth,
  HeatmapMetric,
  LiveEntity,
  LiveEvent,
  PersonCount,
} from '@floormesh/contracts'
import AnalysisPanel from './AnalysisPanel.vue'
import { formatNumber, formatTime } from '@/lib/format'

const props = defineProps<{
  entities: readonly LiveEntity[]
  selected: string | null
  counts: readonly PersonCount[] | null
  events: readonly LiveEvent[]
  connectors: readonly ConnectorHealth[] | null
  /** The view's slug when it has cables to report (signed-in views only). */
  cablesOf?: string | null
  /** Where its past is analysed, when it may be (as for replays). */
  history?: LiveTarget | null
}>()
defineEmits<{
  select: [id: string]
  heatmap: [metric: HeatmapMetric, since: number, until: number]
}>()

const { t, te } = useI18n()

type Tab = 'entities' | 'events' | 'connectors' | 'cables' | 'analysis' | 'agent'
const tab = ref<Tab>('entities')

/** Bring a tab up (the view's Agent button). */
function open(wanted: Tab): void {
  tab.value = wanted
}

defineExpose({ open })
const report = ref<CableReport | null>(null)
const reportError = ref<string | null>(null)
const downloads = computed(() => (props.cablesOf ? reportUrls(props.cablesOf) : null))

async function loadReport(): Promise<void> {
  if (!props.cablesOf) return
  try {
    report.value = await cableReport(props.cablesOf)
    reportError.value = null
  } catch (failure) {
    reportError.value = failure instanceof Error ? failure.message : String(failure)
  }
}
watch(tab, (now) => now === 'cables' && void loadReport())
const query = ref('')
const kind = ref('')

const kinds = computed(() => [...new Set(props.entities.map((e) => e.kind))].sort())
const shown = computed(() => {
  const text = query.value.trim().toLowerCase()
  return props.entities
    .filter((e) => !kind.value || e.kind === kind.value)
    .filter(
      (e) =>
        !text ||
        e.id.toLowerCase().includes(text) ||
        (e.status ?? '').toLowerCase().includes(text) ||
        e.widget.states.some((s) => s.includes(text)),
    )
    .slice()
    .sort((a, b) => a.id.localeCompare(b.id))
})
const floorCounts = computed(() => props.counts?.filter((c) => c.zone === null) ?? [])
const zoneCounts = computed(() => props.counts?.filter((c) => c.zone !== null) ?? [])

function time(ts: string): string {
  return formatTime(ts)
}

/** To one decimal, as the language writes it: metres to the decimetre, a rate. */
function decimal(value: number): string {
  return formatNumber(value, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
    useGrouping: false,
  })
}

/** A connector's state and rate: `connected · 12.5/s`; a state newer than this client, as it is. */
function connectorStatus(c: ConnectorHealth): string {
  const key = `sidePanel.connectorStates.${c.state}` as const
  const state = te(key) ? t(key) : c.state
  return t('sidePanel.connectorStatus', { state, rate: decimal(c.messages_per_second) })
}
</script>

<template>
  <aside class="side-panel">
    <nav class="tabs" role="tablist">
      <button role="tab" :aria-selected="tab === 'entities'" @click="tab = 'entities'">
        {{ t('sidePanel.tabs.entities') }}
        <span class="badge">{{ formatNumber(entities.length) }}</span>
      </button>
      <button role="tab" :aria-selected="tab === 'events'" @click="tab = 'events'">
        {{ t('sidePanel.tabs.events') }}
      </button>
      <button
        v-if="connectors"
        role="tab"
        :aria-selected="tab === 'connectors'"
        @click="tab = 'connectors'"
      >
        {{ t('sidePanel.tabs.connectors') }}
      </button>
      <button v-if="cablesOf" role="tab" :aria-selected="tab === 'cables'" @click="tab = 'cables'">
        {{ t('sidePanel.tabs.cables') }}
      </button>
      <button
        v-if="history"
        role="tab"
        name="tab-analysis"
        :aria-selected="tab === 'analysis'"
        @click="tab = 'analysis'"
      >
        {{ t('sidePanel.tabs.analysis') }}
      </button>
      <button
        v-if="$slots.agent"
        role="tab"
        name="tab-agent"
        :aria-selected="tab === 'agent'"
        @click="tab = 'agent'"
      >
        {{ t('sidePanel.tabs.agent') }}
      </button>
    </nav>

    <section v-if="counts" class="people" :aria-label="t('sidePanel.people')">
      <strong>{{ t('sidePanel.people') }}</strong>
      <span v-for="c in floorCounts" :key="c.floor">{{
        t('sidePanel.onFloor', { n: formatNumber(c.count), floor: c.floor })
      }}</span>
      <ul>
        <li v-for="c in zoneCounts" :key="`${c.floor}/${c.zone}`">
          {{ c.zone }}: {{ formatNumber(c.count) }}
        </li>
      </ul>
    </section>

    <section v-if="tab === 'entities'" class="entities">
      <div class="filters">
        <input v-model="query" type="search" :placeholder="t('sidePanel.filter')" />
        <select v-model="kind" :aria-label="t('sidePanel.kind')">
          <option value="">{{ t('sidePanel.allKinds') }}</option>
          <option v-for="k in kinds" :key="k" :value="k">{{ k }}</option>
        </select>
      </div>
      <ul class="list" tabindex="0" :aria-label="t('sidePanel.tabs.entities')">
        <li
          v-for="e in shown"
          :key="e.id"
          :class="{ selected: e.id === selected }"
          @click="$emit('select', e.id)"
        >
          <span class="id">{{ e.id }}</span>
          <span class="kind">{{ e.kind }}</span>
          <span class="status">{{ e.status ?? '—' }}</span>
          <span v-for="s in e.widget.states" :key="s" class="state">{{ s }}</span>
        </li>
        <li v-if="!shown.length" class="empty">{{ t('sidePanel.noEntities') }}</li>
      </ul>
    </section>

    <section v-else-if="tab === 'events'" class="events">
      <ul class="list" tabindex="0" :aria-label="t('sidePanel.zoneEvents')">
        <li v-for="(e, i) in events" :key="i" @click="$emit('select', e.entity_id)">
          <span class="time">{{ time(e.ts) }}</span>
          <!-- The sentence's words and its two names, each a flex item as before. -->
          <i18n-t
            :keypath="e.name === 'zone.entered' ? 'timeline.entered' : 'timeline.left'"
            tag="span"
            class="sentence"
            scope="global"
          >
            <template #who>
              <span class="id">{{ e.entity_id }}</span>
            </template>
            <template #zone>
              <span class="zone" :data-type="e.zone.type">{{ e.zone.name ?? e.zone.id }}</span>
            </template>
          </i18n-t>
        </li>
        <li v-if="!events.length" class="empty">{{ t('sidePanel.noEvents') }}</li>
      </ul>
    </section>

    <section v-else-if="tab === 'connectors' && connectors" class="connectors">
      <ul class="list" tabindex="0" :aria-label="t('sidePanel.tabs.connectors')">
        <li v-for="c in connectors" :key="c.id">
          <span class="dot" :data-state="c.state" />
          <span class="id">{{ c.id }}</span>
          <span class="kind">{{ c.type }}</span>
          <span class="status">{{ connectorStatus(c) }}</span>
          <span v-if="c.last_error" class="error">{{ c.last_error }}</span>
        </li>
      </ul>
    </section>

    <AnalysisPanel
      v-else-if="tab === 'analysis' && history"
      :target="history"
      @heatmap="(metric, since, until) => $emit('heatmap', metric, since, until)"
    />

    <section v-else-if="tab === 'cables'" class="cables" :aria-label="t('sidePanel.tabs.cables')">
      <p v-if="reportError" class="error" role="alert">{{ reportError }}</p>
      <template v-if="report">
        <table class="materials">
          <thead>
            <tr>
              <th>{{ t('sidePanel.kind') }}</th>
              <th>{{ t('sidePanel.tabs.cables') }}</th>
              <th>{{ t('sidePanel.cables.route') }}</th>
              <th>+{{ Math.round(report.slack * 100) }}%</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="line in report.materials" :key="line.kind" :data-kind="line.kind">
              <td>{{ line.kind }}</td>
              <td>{{ formatNumber(line.cables) }}</td>
              <td>{{ decimal(line.length) }} m</td>
              <td>{{ decimal(line.with_slack) }} m</td>
            </tr>
          </tbody>
        </table>
        <ul class="list" tabindex="0" :aria-label="t('sidePanel.cables.list')">
          <li
            v-for="row in report.cables"
            :key="row.id"
            :data-cable="row.id"
            :data-too-long="row.too_long || undefined"
          >
            <strong>{{ row.name ?? row.id }}</strong>
            <span class="muted">{{
              t('sidePanel.cables.ends', { a: row.a, b: row.b, length: decimal(row.length) })
            }}</span>
            <span v-if="row.too_long" class="state">{{ t('sidePanel.cables.tooLong') }}</span>
            <span v-if="row.problem" class="state">{{ row.problem }}</span>
          </li>
        </ul>
        <p v-if="downloads" class="downloads">
          <a :href="downloads.csv" download>{{ t('sidePanel.cables.csv') }}</a> ·
          <a :href="downloads.materials" download>{{ t('sidePanel.cables.materials') }}</a> ·
          <a :href="downloads.geojson" download>{{ t('sidePanel.cables.geojson') }}</a>
        </p>
      </template>
    </section>
    <!-- Kept when another tab is up: the conversation stays open. -->
    <div v-if="$slots.agent" v-show="tab === 'agent'" class="agent-tab">
      <slot name="agent" />
    </div>
  </aside>
</template>

<style scoped>
.side-panel {
  display: flex;
  flex-direction: column;
  width: 320px;
  height: 100%;
  background: var(--fm-surface);
  border-left: 1px solid var(--fm-border);
  font-size: 13px;
}

.tabs {
  display: flex;
  flex-wrap: wrap; /* every tab in sight, on two rows if need be */
  border-bottom: 1px solid var(--fm-border);
}

.agent-tab {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
}

.agent-tab > :deep(*) {
  flex: 1;
  min-height: 0;
}

.tabs button {
  flex: 1 0 auto;
  padding: 8px;
  border: 0;
  background: none;
  color: var(--fm-muted);
  cursor: pointer;
}

.tabs button[aria-selected='true'] {
  color: var(--fm-fg);
  box-shadow: inset 0 -2px 0 var(--fm-accent, #1f6feb);
}

.badge {
  font-size: 11px;
  color: var(--fm-muted);
}

.people {
  padding: 8px 12px;
  border-bottom: 1px solid var(--fm-border);
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
}

.people ul {
  width: 100%;
  margin: 0;
  padding: 0;
  list-style: none;
  color: var(--fm-muted);
}

.filters {
  display: flex;
  gap: 6px;
  padding: 8px 12px;
}

.filters input {
  flex: 1;
  min-width: 0;
}

.entities,
.events,
.connectors {
  display: flex;
  flex-direction: column;
  min-height: 0;
  flex: 1;
}

.list {
  flex: 1;
  overflow-y: auto;
  margin: 0;
  padding: 0;
  list-style: none;
}

/* The lists scroll: each is reached by the keyboard, with an outline (WCAG 2.1.1, 2.4.7). */
.list:focus-visible {
  outline: 2px solid var(--fm-accent, #1f6feb);
  outline-offset: -2px;
}

/* The sentence's parts lay out as the line's other items. */
.sentence {
  display: contents;
}

.list li {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 2px 8px;
  padding: 6px 12px;
  border-bottom: 1px solid var(--fm-border);
  cursor: pointer;
}

.list li.selected {
  background: color-mix(in srgb, var(--fm-accent, #1f6feb) 12%, transparent);
}

.list li.empty {
  color: var(--fm-muted);
  cursor: default;
}

.id {
  font-weight: 600;
}

.kind,
.time,
.status {
  color: var(--fm-muted);
}

/* Opaque, so that a selected row's tint does not take its contrast below 4.5:1. */
.state {
  padding: 0 6px;
  border-radius: 8px;
  background: color-mix(in srgb, var(--fm-error) 14%, var(--fm-surface));
  color: var(--fm-error);
  font-size: 11px;
}

.zone[data-type='danger'] {
  color: var(--fm-error);
  font-weight: 600;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--fm-muted);
}

.dot[data-state='connected'] {
  background: var(--fm-ok);
}

.dot[data-state='error'],
.dot[data-state='stale'] {
  background: var(--fm-error);
}

.error {
  width: 100%;
  color: var(--fm-error);
  font-size: 11px;
}
</style>
