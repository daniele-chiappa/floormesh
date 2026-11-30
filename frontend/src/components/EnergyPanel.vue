<script setup lang="ts">
/**
 * The Energy tool panel (ADR-0048): what the view's meters used over a range, from
 * their hourly totals, grouped by hour, day, shift or month in the site's time zone.
 * Each indicator as its latest value with its trend, each place's energy by carrier,
 * each meter with its branches and its unmetered share; how much was measured is said
 * where it falls short. A CSV of the same.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { energyCsvUrl, fetchBaselineReport, fetchBaselines, fetchEnergy } from '@/api/energy'
import type { LiveTarget } from '@/api/live'
import type { BaselineInfo, BaselineReport, EnergyReport, MeterSeries } from '@floormesh/contracts'
import {
  RANGES,
  type RangeId,
  amount,
  baselineBy,
  carrierName,
  change,
  formula,
  latest,
  leastMeasured,
  quality,
  rangeQuery,
  total,
} from '@/lib/energy'
import { formatNumber, formatPeriod, formatSpan } from '@/lib/format'

const { t } = useI18n()

const props = defineProps<{ target: LiveTarget; every?: number }>()
const emit = defineEmits<{ locate: [place: string] }>()

const range = ref<RangeId>('month')
const report = ref<EnergyReport | null>(null)
const failure = ref<string | null>(null)
let timer: ReturnType<typeof setInterval> | undefined

const asked = computed(() => rangeQuery(range.value))
const csv = computed(() => energyCsvUrl(props.target, asked.value))

/** The view's baselines, and what each one saved over the range. */
const baselines = ref<{ info: BaselineInfo; report: BaselineReport | null }[]>([])

async function load(): Promise<void> {
  try {
    report.value = await fetchEnergy(props.target, rangeQuery(range.value))
    failure.value = null
  } catch (error) {
    failure.value = error instanceof Error ? error.message : String(error)
  }
  await loadBaselines()
}

async function loadBaselines(): Promise<void> {
  try {
    const asked = { ...rangeQuery(range.value), by: baselineBy(range.value) }
    const infos = await fetchBaselines(props.target)
    baselines.value = await Promise.all(
      infos.map(async (info) => ({
        info,
        report: info.fit ? await fetchBaselineReport(props.target, info.id, asked) : null,
      })),
    )
  } catch {
    baselines.value = [] // the rest of the panel stands without them
  }
}

/** A baseline's printable report, in a page of its own (views only). */
function reportHref(baseline: string): string | null {
  if (!('view' in props.target)) return null
  const asked = rangeQuery(range.value)
  const query = new URLSearchParams({
    from: asked.since.toISOString(),
    by: baselineBy(range.value),
  })
  return `/v/${encodeURIComponent(props.target.view)}/baselines/${encodeURIComponent(baseline)}?${query}`
}

/** The running sum of savings as a line in a 100 × 32 box, with where zero is. */
function cusumLine(values: readonly (number | null)[]): { points: string; zero: number } {
  const known = values.filter((v): v is number => typeof v === 'number')
  const low = Math.min(0, ...known)
  const high = Math.max(0, ...known)
  const span = high - low || 1
  const step = 100 / Math.max(1, values.length - 1)
  const y = (v: number) => 30 - ((v - low) / span) * 28
  const points = values
    .flatMap((v, i) =>
      typeof v === 'number' ? [`${(i * step).toFixed(2)},${y(v).toFixed(2)}`] : [],
    )
    .join(' ')
  return { points, zero: y(0) }
}

watch(range, () => {
  report.value = null
  void load()
})
onMounted(() => {
  void load()
  timer = setInterval(() => void load(), props.every ?? 60_000)
})
onBeforeUnmount(() => clearInterval(timer))

/** Its periods as the person's language writes them. */
const labels = computed(() => {
  const told = report.value
  return told ? told.periods.map((p) => formatPeriod(p, told.by, told.timezone)) : []
})

/** Whether some place converts its carrier to CO2e or to primary energy (the site's factors). */
const converts = computed(() => ({
  co2e: (report.value?.places ?? []).some((p) => p.co2e),
  toe: (report.value?.places ?? []).some((p) => p.toe),
}))

/** How many periods are over: the one under way says less than it will. */
const done = computed(() => {
  const now = Date.now()
  return (report.value?.periods ?? []).filter((p) => Date.parse(p.end) <= now).length
})

/** Columns of a mini chart: x, y, height in a 100 × 32 box, for the known values. */
function columns(values: readonly (number | null)[]) {
  const top = Math.max(0, ...values.filter((v): v is number => typeof v === 'number'))
  const width = 100 / Math.max(1, values.length)
  const bar = Math.min(width - 0.6, 6)
  const last = latest(values, done.value)?.index ?? -1
  return values.flatMap((value, index) => {
    if (typeof value !== 'number' || top <= 0) return []
    const height = Math.max(1, (value / top) * 30)
    const x = index * width + (width - bar) / 2
    const r = Math.min(1, bar / 2) // rounded at its end, square on the baseline
    const d = `M${x},32 V${32 - height + r} q0,-${r} ${r},-${r} h${bar - 2 * r} q${r},0 ${r},${r} V32 Z`
    return [{ index, d, current: index === last, partial: index >= done.value, value }]
  })
}

/** Meters, each followed by its branches. */
const meters = computed(() => {
  const all = report.value?.meters ?? []
  const byParent = new Map<string | null, MeterSeries[]>()
  for (const meter of all) {
    const parent = meter.parent && all.some((m) => m.id === meter.parent) ? meter.parent : null
    byParent.set(parent, [...(byParent.get(parent) ?? []), meter])
  }
  const rows: { meter: MeterSeries; depth: number }[] = []
  const visit = (parent: string | null, depth: number) => {
    for (const meter of byParent.get(parent) ?? []) {
      rows.push({ meter, depth })
      visit(meter.id, depth + 1)
    }
  }
  visit(null, 0)
  return rows
})

function percent(value: number | null): string {
  if (value === null) return '–'
  return formatNumber(Math.round(value * 100) / 100, { style: 'percent', useGrouping: false })
}

/** A number to a decimal at most, as the language writes it: `10.8`, `10,8`; never `-0`. */
function decimal(value: number): string {
  return formatNumber(value === 0 ? 0 : value, { maximumFractionDigits: 1, useGrouping: false })
}

function trend(values: readonly (number | null)[]): string {
  const delta = change(values, done.value)
  if (delta === null) return ''
  const sign = delta > 0 ? '+' : delta < 0 ? '−' : '±'
  const size = decimal(Math.abs(Math.round(delta * 1000) / 10))
  return t('energyPanel.change', { change: `${sign}${size}%` })
}

/** What a baseline saved over the range, and its share of what was expected. */
function saved(info: BaselineInfo, told: BaselineReport): string {
  const values = { amount: amount(told.saving_total), unit: info.unit ?? '' }
  if (told.saving_share === null) return t('energyPanel.saved', values)
  const share = decimal(Math.round(told.saving_share * 1000) / 10)
  return t('energyPanel.savedShare', { ...values, share })
}
</script>

<template>
  <div class="energy-panel">
    <div class="controls">
      <select v-model="range" name="energy-range" :aria-label="t('energyPanel.range')">
        <option v-for="r in RANGES" :key="r.id" :value="r.id">{{ r.label }}</option>
      </select>
      <a v-if="csv" class="csv" :href="csv" download>{{ t('energyPanel.csv') }}</a>
    </div>
    <p v-if="failure" class="error" role="alert">{{ failure }}</p>
    <p v-else-if="report === null" class="muted">{{ t('energyPanel.loading') }}</p>
    <p v-else-if="!report.meters.length" class="muted">{{ t('energyPanel.noMeters') }}</p>
    <template v-else>
      <section v-if="report.indicators.length" :aria-label="t('energyPanel.indicators')">
        <h4>{{ t('energyPanel.indicators') }}</h4>
        <div
          v-for="indicator in report.indicators"
          :key="indicator.id"
          class="tile"
          :data-indicator="indicator.id"
        >
          <div class="figure">
            <span class="label">{{ indicator.name ?? indicator.id }} · {{ indicator.place }}</span>
            <span class="value"
              >{{ amount(latest(indicator.values, done)?.value ?? null) }}
              <small>{{ indicator.unit }}</small></span
            >
            <span class="delta">{{ trend(indicator.values) }}</span>
          </div>
          <svg
            class="trend"
            viewBox="0 0 100 32"
            preserveAspectRatio="none"
            role="img"
            :aria-label="t('energyPanel.trend', { name: indicator.name ?? indicator.id })"
          >
            <path
              v-for="c in columns(indicator.values)"
              :key="c.index"
              :class="{ current: c.current, partial: c.partial }"
              :d="c.d"
            >
              <title>
                {{
                  t(c.partial ? 'energyPanel.periodSoFar' : 'energyPanel.period', {
                    period: labels[c.index],
                    value: amount(c.value),
                    unit: indicator.unit ?? '',
                  })
                }}
              </title>
            </path>
          </svg>
        </div>
      </section>

      <section v-if="baselines.length" :aria-label="t('energyPanel.baselines')">
        <h4>{{ t('energyPanel.baselines') }}</h4>
        <div
          v-for="{ info, report: told } in baselines"
          :key="info.id"
          class="baseline"
          :data-baseline="info.id"
        >
          <div class="figure">
            <span class="label">{{ info.name ?? info.id }} · {{ info.place }}</span>
            <span class="muted">{{
              t(info.full_year ? 'energyPanel.reference' : 'energyPanel.referenceShort', {
                since: info.since,
                until: info.until,
              })
            }}</span>
            <template v-if="info.fit">
              <span class="muted model">{{ formula(info.fit, info.unit, info.production) }}</span>
              <span class="muted">{{ quality(info.fit) }}</span>
              <span v-if="told && told.saving_total !== null" class="saving">{{
                saved(info, told)
              }}</span>
              <span v-if="told && told.idle_total !== null" class="muted idle">{{
                t('energyPanel.idle', { amount: amount(told.idle_total), unit: info.unit ?? '' })
              }}</span>
              <a
                v-if="reportHref(info.id)"
                class="report"
                :href="reportHref(info.id)!"
                target="_blank"
                >{{ t('energyPanel.report') }}</a
              >
            </template>
            <span v-else class="short">{{ info.problem }}</span>
          </div>
          <svg
            v-if="told"
            class="trend cusum"
            viewBox="0 0 100 32"
            preserveAspectRatio="none"
            role="img"
            :aria-label="t('energyPanel.cusum', { name: info.name ?? info.id })"
          >
            <line
              x1="0"
              x2="100"
              :y1="cusumLine(told.cusum).zero"
              :y2="cusumLine(told.cusum).zero"
            />
            <polyline :points="cusumLine(told.cusum).points" />
            <title>
              {{
                t('energyPanel.cusumLast', {
                  amount: amount(told.cusum[told.cusum.length - 1] ?? null),
                  unit: info.unit ?? '',
                })
              }}
            </title>
          </svg>
        </div>
      </section>

      <section v-if="report.places.length" :aria-label="t('energyPanel.places')">
        <h4>{{ t('energyPanel.places') }}</h4>
        <table>
          <thead>
            <tr>
              <th>{{ t('energyPanel.columns.place') }}</th>
              <th>{{ t('energyPanel.columns.carrier') }}</th>
              <th class="n">{{ t('energyPanel.columns.used') }}</th>
              <th v-if="converts.co2e" class="n">{{ t('energyPanel.columns.co2e') }}</th>
              <th v-if="converts.toe" class="n">{{ t('energyPanel.columns.toe') }}</th>
              <th class="n">{{ t('energyPanel.columns.measured') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="p in report.places" :key="`${p.place}:${p.carrier}`" :data-place="p.place">
              <td>
                <button type="button" class="link" @click="emit('locate', p.place)">
                  {{ p.place }}
                </button>
              </td>
              <td>{{ carrierName(p.carrier) }}</td>
              <td class="n">{{ amount(total(p.values)) }} {{ p.unit }}</td>
              <td v-if="converts.co2e" class="n">
                {{ p.co2e ? `${amount(total(p.co2e))} kg` : '–' }}
              </td>
              <td v-if="converts.toe" class="n">{{ p.toe ? amount(total(p.toe)) : '–' }}</td>
              <td class="n" :data-short="(leastMeasured(p.measured) ?? 1) < 0.95 || undefined">
                {{ percent(leastMeasured(p.measured)) }}
              </td>
            </tr>
          </tbody>
        </table>
      </section>

      <p v-if="report.factors.length" class="muted note factors">
        <span v-for="f in report.factors" :key="f.carrier"
          >{{ carrierName(f.carrier) }}: {{ f.source }}.
        </span>
      </p>

      <section :aria-label="t('energyPanel.meters')">
        <h4>{{ t('energyPanel.meters') }}</h4>
        <ul class="meters">
          <li
            v-for="{ meter, depth } in meters"
            :key="meter.id"
            :data-meter="meter.id"
            :style="{ paddingLeft: `${depth * 14}px` }"
          >
            <strong>{{ meter.id }}</strong>
            <span class="muted">{{ carrierName(meter.carrier) }}</span>
            <span class="n">{{ amount(total(meter.values)) }} {{ meter.unit }}</span>
            <span
              v-if="meter.unmetered"
              class="unmetered"
              :title="t('energyPanel.unmeteredAbout')"
              >{{
                t('energyPanel.unmetered', {
                  amount: amount(total(meter.unmetered)),
                  unit: meter.unit,
                })
              }}</span
            >
            <span
              v-if="(leastMeasured(meter.measured) ?? 1) < 0.95"
              class="short"
              :title="t('energyPanel.shortAbout')"
              >{{
                t('energyPanel.measured', { share: percent(leastMeasured(meter.measured)) })
              }}</span
            >
          </li>
        </ul>
      </section>
      <p class="muted note">
        {{
          t('energyPanel.span', {
            timezone: report.timezone,
            ...formatSpan(report.periods, report.by, report.timezone),
          })
        }}
      </p>
    </template>
  </div>
</template>

<style scoped>
.energy-panel {
  font-size: 12px;
}

.controls {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 6px;
}

.csv {
  margin-left: auto;
  color: var(--fm-accent);
}

h4 {
  margin: 10px 0 4px;
  font-size: 11px;
  font-weight: 600;
  color: var(--fm-muted);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

.tile {
  display: flex;
  gap: 10px;
  align-items: flex-end;
  padding: 6px 0;
  border-bottom: 1px solid var(--fm-border);
}

.figure {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
}

.label,
.delta,
.muted {
  color: var(--fm-muted);
}

.value {
  color: var(--fm-fg);
  font-size: 18px;
  font-weight: 600;
}

.value small {
  font-size: 11px;
  font-weight: 400;
  color: var(--fm-muted);
}

.trend {
  flex: 0 0 120px;
  height: 36px;
}

.trend path {
  fill: var(--fm-muted);
  opacity: 0.45;
}

.baseline {
  display: flex;
  gap: 10px;
  align-items: flex-end;
  padding: 6px 0;
  border-bottom: 1px solid var(--fm-border);
}

.saving {
  color: var(--fm-fg);
  font-weight: 600;
}

.report {
  color: var(--fm-accent);
}

.cusum line {
  stroke: var(--fm-border);
  stroke-width: 1;
  vector-effect: non-scaling-stroke;
}

.cusum polyline {
  fill: none;
  stroke: var(--fm-accent);
  stroke-width: 2;
  stroke-linejoin: round;
  stroke-linecap: round;
  vector-effect: non-scaling-stroke;
}

.trend path.partial {
  opacity: 0.2;
}

.trend path.current,
.trend path:hover {
  fill: var(--fm-accent);
  opacity: 1;
}

table {
  width: 100%;
  border-collapse: collapse;
}

th,
td {
  padding: 3px 4px;
  border-bottom: 1px solid var(--fm-border);
  text-align: left;
}

th {
  color: var(--fm-muted);
  font-weight: 400;
}

.n {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

td[data-short],
.short {
  color: var(--fm-warning);
}

.link {
  padding: 0;
  border: 0;
  background: none;
  color: var(--fm-fg);
  font-size: 12px;
  cursor: pointer;
}

.link:hover {
  color: var(--fm-accent);
}

.meters {
  margin: 0;
  padding: 0;
  list-style: none;
}

.meters li {
  display: flex;
  flex-wrap: wrap;
  gap: 0 6px;
  align-items: baseline;
  padding: 3px 0;
  border-bottom: 1px solid var(--fm-border);
}

.meters .n {
  margin-left: auto;
}

.unmetered {
  flex-basis: 100%;
  color: var(--fm-muted);
}

.note {
  margin-top: 8px;
}

.error {
  color: var(--fm-error);
}
</style>
