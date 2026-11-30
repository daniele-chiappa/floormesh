<script setup lang="ts">
/**
 * The Analysis panel (ADR-0023): over a range of the view's past, a heatmap on
 * the map, stays in zones (with a CSV of every stay), access points entities
 * roam back and forth between, and how doors and gates were used.
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import type { LiveTarget } from '@/api/live'
import { fetchAnalysis } from '@/api/replay'
import HelpLink from '@/components/HelpLink.vue'
import type { Analysis, HeatmapMetric } from '@floormesh/contracts'
import { csvHref, duration, fromLocalInput, staysCsv, toLocalInput } from '@/lib/analysis'
import { HEATMAP_METRICS } from '@/lib/heatmaps'
import { SPANS } from '@/lib/timeline'

const { t, te } = useI18n()

const props = defineProps<{ target: LiveTarget }>()
const emit = defineEmits<{
  /** Lay this heatmap on the map, over the range. */
  heatmap: [metric: HeatmapMetric, since: number, until: number]
}>()

const now = Date.now()
const since = ref(toLocalInput(now - SPANS[1].ms))
const until = ref(toLocalInput(now))
const metric = ref<HeatmapMetric>('occupancy')
const analysis = ref<Analysis | null>(null)
const loading = ref(false)
const failure = ref<string | null>(null)

const range = computed(() => {
  const from = fromLocalInput(since.value)
  const to = fromLocalInput(until.value)
  return from !== null && to !== null && from < to ? { since: from, until: to } : null
})
const csv = computed(() => (analysis.value ? csvHref(staysCsv(analysis.value)) : null))
const names = computed(
  () => new Map(analysis.value?.zones.map((z) => [z.zone, z.name ?? z.zone]) ?? []),
)

function last(ms: number): void {
  // Up to the next minute (the inputs have minutes): the last seconds count too.
  const end = Math.ceil(Date.now() / 60_000) * 60_000
  since.value = toLocalInput(end - ms)
  until.value = toLocalInput(end)
  void analyse()
}

async function analyse(): Promise<void> {
  const chosen = range.value
  if (!chosen) {
    failure.value = t('analysisPanel.badRange')
    return
  }
  loading.value = true
  failure.value = null
  try {
    analysis.value = await fetchAnalysis(
      props.target,
      new Date(chosen.since),
      new Date(chosen.until),
    )
  } catch (error) {
    failure.value = error instanceof Error ? error.message : String(error)
  } finally {
    loading.value = false
  }
}

/** An alarm's priority as the interface names it; one newer than this client, as it is. */
function priorityName(priority: string): string {
  const key = `alarmBar.priorities.${priority}`
  return te(key) ? t(key) : priority
}

function showHeatmap(): void {
  if (range.value) emit('heatmap', metric.value, range.value.since, range.value.until)
}

onMounted(() => void analyse())
</script>

<template>
  <section class="analysis" :aria-label="t('analysisPanel.label')" :data-loading="loading">
    <form class="range" @submit.prevent="analyse">
      <label
        >{{ t('analysisPanel.from') }}
        <input v-model="since" type="datetime-local" name="analysis-from"
      /></label>
      <label
        >{{ t('analysisPanel.to') }}
        <input v-model="until" type="datetime-local" name="analysis-to"
      /></label>
      <span class="quick">
        {{ t('analysisPanel.last') }}
        <button v-for="s in SPANS" :key="s.ms" type="button" @click="last(s.ms)">
          {{ s.label }}
        </button>
      </span>
      <button type="submit" name="analyse" :disabled="loading">
        {{ loading ? t('analysisPanel.analysing') : t('analysisPanel.analyse') }}
      </button>
      <!-- The guides need a session: none in a share link. -->
      <HelpLink
        v-if="'view' in target"
        guide="views"
        section="analyses"
        :topic="t('analysisPanel.label')"
      />
    </form>
    <p v-if="failure" class="error" role="alert">{{ failure }}</p>

    <div class="heatmap">
      <select v-model="metric" name="analysis-metric" :aria-label="t('analysisPanel.heatmap')">
        <option v-for="m in HEATMAP_METRICS" :key="m.metric" :value="m.metric">
          {{ m.label }}
        </option>
      </select>
      <button type="button" name="analysis-heatmap" :disabled="!range" @click="showHeatmap">
        {{ t('analysisPanel.heatmapOnMap') }}
      </button>
    </div>

    <template v-if="analysis">
      <p v-if="analysis.truncated" class="warning" role="status">
        {{ t('analysisPanel.truncated') }}
      </p>

      <h3>
        {{ t('analysisPanel.stays') }}
        <a v-if="csv && analysis.stays.length" :href="csv" download="stays.csv" name="stays-csv">{{
          t('analysisPanel.csv')
        }}</a>
      </h3>
      <table v-if="analysis.zones.length" class="zones">
        <thead>
          <tr>
            <th>{{ t('analysisPanel.zones.zone') }}</th>
            <th>{{ t('analysisPanel.zones.stays') }}</th>
            <th>{{ t('analysisPanel.zones.mean') }}</th>
            <th>{{ t('analysisPanel.zones.longest') }}</th>
            <th>{{ t('analysisPanel.zones.total') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="z in analysis.zones" :key="z.zone" :data-zone="z.zone" :data-type="z.type">
            <td :title="t('analysisPanel.entities', { n: z.entities }, z.entities)">
              {{ names.get(z.zone) }}
            </td>
            <td>{{ z.stays }}</td>
            <td>{{ duration(z.mean) }}</td>
            <td>{{ duration(z.longest) }}</td>
            <td>{{ duration(z.total) }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="empty">{{ t('analysisPanel.noStays') }}</p>

      <h3>{{ t('analysisPanel.roaming') }}</h3>
      <table v-if="analysis.roaming.length" class="roaming">
        <thead>
          <tr>
            <th>{{ t('analysisPanel.roams.pair') }}</th>
            <th :title="t('analysisPanel.roams.back', { seconds: analysis.ping_pong })">
              {{ t('analysisPanel.roams.pingPong') }}
            </th>
            <th>{{ t('analysisPanel.roams.roams') }}</th>
            <th>{{ t('analysisPanel.roams.entities') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="p in analysis.roaming.slice(0, 10)"
            :key="`${p.a}/${p.b}`"
            :data-pair="`${p.a}/${p.b}`"
            :data-ping-pong="p.ping_pongs > 0 || undefined"
          >
            <td>{{ t('analysisPanel.roams.between', { a: p.a, b: p.b }) }}</td>
            <td>{{ p.ping_pongs }}</td>
            <td>{{ p.roams }}</td>
            <td>{{ p.entities }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="empty">{{ t('analysisPanel.noRoaming') }}</p>

      <h3>{{ t('analysisPanel.openings') }}</h3>
      <table v-if="analysis.openings.length" class="openings">
        <thead>
          <tr>
            <th>{{ t('analysisPanel.doors.opening') }}</th>
            <th>{{ t('analysisPanel.doors.opened') }}</th>
            <th>{{ t('analysisPanel.doors.forced') }}</th>
            <th>{{ t('analysisPanel.doors.stuck') }}</th>
            <th>{{ t('analysisPanel.doors.open') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="o in analysis.openings" :key="o.opening" :data-opening="o.opening">
            <td>{{ o.opening }}</td>
            <td>{{ o.opened }}</td>
            <td :data-forced="o.forced > 0 || undefined">{{ o.forced }}</td>
            <td>{{ o.faults }}</td>
            <td :title="t('analysisPanel.longest', { duration: duration(o.longest_open) })">
              {{ duration(o.mean_open) }}
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else class="empty">{{ t('analysisPanel.noOpenings') }}</p>

      <h3>{{ t('analysisPanel.alarms') }}</h3>
      <table v-if="analysis.alarms.length" class="alarms">
        <thead>
          <tr>
            <th>{{ t('analysisPanel.rules.rule') }}</th>
            <th>{{ t('analysisPanel.rules.raised') }}</th>
            <th>{{ t('analysisPanel.rules.taken') }}</th>
            <th>{{ t('analysisPanel.rules.toTake') }}</th>
            <th>{{ t('analysisPanel.rules.active') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="a in analysis.alarms" :key="a.rule" :data-rule="a.rule">
            <td
              :title="
                t(
                  'analysisPanel.about',
                  { priority: priorityName(a.priority), n: a.subjects },
                  a.subjects,
                )
              "
            >
              {{ a.title ?? a.rule }}
            </td>
            <td
              :title="t('analysisPanel.escalated', { escalated: a.escalated, shelved: a.shelved })"
            >
              {{ a.raised }}
            </td>
            <td :data-untaken="a.acknowledged < a.raised || undefined">{{ a.acknowledged }}</td>
            <td
              :title="t('analysisPanel.longest', { duration: duration(a.longest_to_acknowledge) })"
            >
              {{ duration(a.mean_to_acknowledge) }}
            </td>
            <td>{{ duration(a.active) }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="empty">{{ t('analysisPanel.noAlarms') }}</p>
      <p v-if="analysis.siren_faults" class="siren-faults">
        {{ t('analysisPanel.sirenFaults', { n: analysis.siren_faults }, analysis.siren_faults) }}
      </p>
    </template>
  </section>
</template>

<style scoped>
.analysis {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 12px;
  overflow: auto;
}

.range {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 8px;
  align-items: center;
}

.range label {
  display: flex;
  gap: 4px;
  align-items: center;
}

.range input {
  font-size: 12px;
}

.quick {
  display: flex;
  gap: 2px;
  align-items: center;
  color: var(--fm-muted);
}

.quick button {
  padding: 0 4px;
  font-size: 11px;
}

.heatmap {
  display: flex;
  gap: 6px;
}

h3 {
  display: flex;
  justify-content: space-between;
  margin: 8px 0 2px;
  font-size: 13px;
}

h3 a {
  font-weight: normal;
  font-size: 12px;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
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

[data-ping-pong] td:nth-child(2),
[data-forced] {
  color: #b3261e;
  font-weight: 600;
}

.empty {
  margin: 0;
  color: var(--fm-muted);
}

.error {
  margin: 0;
  color: #b3261e;
}

.warning {
  margin: 0;
  color: #9a6700;
}
</style>
