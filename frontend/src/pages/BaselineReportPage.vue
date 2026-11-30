<script setup lang="ts">
/**
 * A baseline's report (ADR-0048) on a page of its own, to print or to keep: what the
 * model of the reference period expects for what was made over a range, what was
 * measured, the saving and its running sum (CUSUM), with how the model was made and
 * what it is worth. `?from=…&to=…&by=day|week|month`; the Energy panel links here.
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'

import { baselineCsvUrl, fetchBaselineReport, type EnergyQuery } from '@/api/energy'
import HelpLink from '@/components/HelpLink.vue'
import type { BaselineReport } from '@floormesh/contracts'
import { amount, formula, quality } from '@/lib/energy'
import { formatNumber, formatPeriod, formatSpan } from '@/lib/format'

const { t } = useI18n()
const route = useRoute()
const view = computed(() => String(route.params.viewId))
const baseline = computed(() => String(route.params.baseline))
const report = ref<BaselineReport | null>(null)
const failure = ref<string | null>(null)
/** Its periods as the person's language writes them. */
const periodNames = computed(() => {
  const told = report.value
  return told ? told.periods.map((p) => formatPeriod(p, told.by, told.timezone)) : []
})

function asked(): EnergyQuery {
  const text = (name: string) => (typeof route.query[name] === 'string' ? route.query[name] : null)
  const since = text('from') ? new Date(text('from')!) : new Date(Date.now() - 30 * 86_400_000)
  const until = text('to') ? new Date(text('to')!) : null
  const by = text('by')
  return { since, until, by: by === 'day' || by === 'month' ? by : 'week' }
}

const csv = computed(() => baselineCsvUrl({ view: view.value }, baseline.value, asked()))

onMounted(async () => {
  try {
    report.value = await fetchBaselineReport({ view: view.value }, baseline.value, asked())
  } catch (error) {
    failure.value = error instanceof Error ? error.message : String(error)
  }
})

const unit = computed(() => report.value?.baseline.unit ?? '')

/** The CUSUM chart: a line over the periods, with zero and its last value. */
const chart = computed(() => {
  const values = report.value?.cusum ?? []
  const known = values.filter((v): v is number => typeof v === 'number')
  const low = Math.min(0, ...known)
  const high = Math.max(0, ...known)
  const span = high - low || 1
  const width = 600
  const height = 160
  const x = (i: number) => 8 + (i * (width - 16)) / Math.max(1, values.length - 1) // room for the end dots
  const y = (v: number) => 10 + (1 - (v - low) / span) * (height - 20)
  const points = values.flatMap((v, i) =>
    typeof v === 'number' ? [{ x: x(i), y: y(v), v, i }] : [],
  )
  return { width, height, zero: y(0), points, last: points[points.length - 1] ?? null }
})

function cell(value: number | null): string {
  return amount(value)
}

/** The share of what was expected that was saved, in hundredths to a decimal: `10.4`. */
const share = computed(() => {
  const saved = report.value?.saving_share
  if (saved === null || saved === undefined) return null
  const rounded = Math.round(saved * 1000) / 10
  return formatNumber(rounded === 0 ? 0 : rounded, { maximumFractionDigits: 1, useGrouping: false })
})

function print(): void {
  window.print()
}
</script>

<template>
  <main>
    <article class="baseline-report">
      <p v-if="failure" class="error" role="alert">{{ failure }}</p>
      <p v-else-if="!report" class="muted">{{ t('baselineReportPage.loading') }}</p>
      <template v-else>
        <header>
          <div>
            <div class="section-head">
              <h1>{{ report.baseline.name ?? report.baseline.id }}</h1>
              <HelpLink
                guide="energy"
                section="baselines-and-savings"
                :topic="t('titles.baselineReport')"
              />
            </div>
            <p class="muted">
              {{
                t('baselineReportPage.subtitle', {
                  place: report.baseline.place,
                  indicator: report.baseline.indicator,
                  ...formatSpan(report.periods, report.by, report.timezone),
                  timezone: report.timezone,
                })
              }}
            </p>
          </div>
          <div class="actions">
            <a v-if="csv" :href="csv" download>{{ t('baselineReportPage.csv') }}</a>
            <button type="button" name="print" @click="print">
              {{ t('baselineReportPage.print') }}
            </button>
          </div>
        </header>

        <section class="summary" :aria-label="t('baselineReportPage.summary')">
          <div class="figure">
            <span class="label">{{ t('baselineReportPage.expected') }}</span>
            <span class="value"
              >{{ cell(report.expected_total) }} <small>{{ unit }}</small></span
            >
          </div>
          <div class="figure">
            <span class="label">{{ t('baselineReportPage.measured') }}</span>
            <span class="value"
              >{{ cell(report.measured_total) }} <small>{{ unit }}</small></span
            >
          </div>
          <div class="figure">
            <span class="label">{{ t('baselineReportPage.saved') }}</span>
            <span class="value"
              >{{ cell(report.saving_total) }} <small>{{ unit }}</small></span
            >
            <span v-if="share !== null" class="muted">{{
              t('baselineReportPage.share', { share })
            }}</span>
          </div>
          <div v-if="report.idle_total !== null" class="figure idle">
            <span class="label">{{ t('baselineReportPage.idle') }}</span>
            <span class="value"
              >{{ cell(report.idle_total) }} <small>{{ unit }}</small></span
            >
            <span class="muted">{{ t('baselineReportPage.idleAbout') }}</span>
          </div>
        </section>

        <section class="model" :aria-label="t('baselineReportPage.model')">
          <h2>{{ t('baselineReportPage.baseline') }}</h2>
          <i18n-t
            :keypath="
              report.baseline.full_year
                ? 'baselineReportPage.reference'
                : 'baselineReportPage.referenceShort'
            "
            tag="p"
            scope="global"
          >
            <template #since>{{ report.baseline.since }}</template>
            <template #until>{{ report.baseline.until }}</template>
            <template #short
              ><strong>{{ t('baselineReportPage.notAYear') }}</strong></template
            >
          </i18n-t>
          <i18n-t
            v-if="report.baseline.fit"
            keypath="baselineReportPage.fit"
            tag="p"
            scope="global"
          >
            <template #model>{{
              report.baseline.fit.model === 'ratio'
                ? t('baselineReportPage.ratio')
                : t('baselineReportPage.regression')
            }}</template>
            <template #formula
              ><strong>{{
                formula(report.baseline.fit, report.baseline.unit, report.baseline.production)
              }}</strong></template
            >
            <template #days>{{ report.baseline.fit.days }}</template>
            <template #quality>{{ quality(report.baseline.fit) }}</template>
          </i18n-t>
        </section>

        <figure class="chart">
          <svg
            :viewBox="`0 0 ${chart.width} ${chart.height}`"
            role="img"
            :aria-label="t('baselineReportPage.chart')"
          >
            <line x1="0" :x2="chart.width" :y1="chart.zero" :y2="chart.zero" class="zero" />
            <polyline :points="chart.points.map((p) => `${p.x},${p.y}`).join(' ')" />
            <circle v-for="p in chart.points" :key="p.i" :cx="p.x" :cy="p.y" r="4">
              <title>{{ periodNames[p.i] }}: {{ cell(p.v) }} {{ unit }}</title>
            </circle>
          </svg>
          <figcaption>
            {{ t('baselineReportPage.caption', { last: cell(chart.last?.v ?? null), unit }) }}
          </figcaption>
        </figure>

        <table>
          <thead>
            <tr>
              <th>{{ t('baselineReportPage.columns.period') }}</th>
              <th class="n">
                {{
                  t('baselineReportPage.columns.made', { production: report.baseline.production })
                }}
              </th>
              <th class="n">{{ t('baselineReportPage.columns.expected', { unit }) }}</th>
              <th class="n">{{ t('baselineReportPage.columns.measured', { unit }) }}</th>
              <th class="n">{{ t('baselineReportPage.columns.saved', { unit }) }}</th>
              <th class="n">{{ t('baselineReportPage.columns.addedUp') }}</th>
              <th v-if="report.idle_total !== null" class="n">
                {{ t('baselineReportPage.columns.idle', { unit }) }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(period, i) in report.periods"
              :key="period.label"
              :data-period="period.label"
            >
              <td>{{ periodNames[i] }}</td>
              <td class="n">{{ cell(report.production[i] ?? null) }}</td>
              <td class="n">{{ cell(report.expected[i] ?? null) }}</td>
              <td class="n">{{ cell(report.measured[i] ?? null) }}</td>
              <td class="n">{{ cell(report.saving[i] ?? null) }}</td>
              <td class="n">{{ cell(report.cusum[i] ?? null) }}</td>
              <td v-if="report.idle_total !== null" class="n">
                {{ cell(report.idle[i] ?? null) }}
              </td>
            </tr>
          </tbody>
        </table>

        <section class="method" :aria-label="t('baselineReportPage.method')">
          <h2>{{ t('baselineReportPage.method') }}</h2>
          <p>{{ t('baselineReportPage.methodModel') }}</p>
          <p>
            <strong>{{ t('baselineReportPage.certify') }}</strong>
            {{ t('baselineReportPage.verify') }}
          </p>
        </section>
      </template>
    </article>
  </main>
</template>

<style scoped>
.baseline-report {
  max-width: 920px;
  margin: 0 auto;
  padding: 24px 16px 48px;
  color: var(--fm-fg);
  font-size: 14px;
}

header {
  display: flex;
  gap: 16px;
  justify-content: space-between;
  align-items: flex-start;
}

h1 {
  margin: 0 0 4px;
  font-size: 22px;
}

h2 {
  margin: 24px 0 8px;
  font-size: 15px;
}

.actions {
  display: flex;
  gap: 12px;
  align-items: center;
}

/* The accent darkened by the text colour on the light theme, lightened on the dark one: the
   light theme's accent alone is 4.3:1 on the page, short of WCAG 1.4.3's 4.5:1. */
.actions a {
  color: color-mix(in srgb, var(--fm-accent) 80%, var(--fm-fg));
}

.summary {
  display: flex;
  flex-wrap: wrap;
  gap: 32px;
  margin-top: 20px;
}

.figure {
  display: flex;
  flex-direction: column;
}

.label,
.muted {
  color: var(--fm-muted);
}

.value {
  font-size: 26px;
  font-weight: 600;
}

.value small {
  font-size: 13px;
  font-weight: 400;
  color: var(--fm-muted);
}

.chart {
  margin: 24px 0 8px;
}

.chart svg {
  width: 100%;
  height: auto;
}

.chart line.zero {
  stroke: var(--fm-border);
  stroke-width: 1;
}

.chart polyline {
  fill: none;
  stroke: var(--fm-accent);
  stroke-width: 2;
  stroke-linejoin: round;
  stroke-linecap: round;
}

.chart circle {
  fill: var(--fm-accent);
  stroke: var(--fm-surface);
  stroke-width: 2;
}

figcaption {
  color: var(--fm-muted);
  font-size: 12px;
}

table {
  width: 100%;
  margin-top: 16px;
  border-collapse: collapse;
}

th,
td {
  padding: 4px 6px;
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

.method p {
  max-width: 70ch;
  line-height: 1.5;
}

.error {
  color: var(--fm-error);
}

@media print {
  .actions,
  .help-link {
    display: none;
  }

  .baseline-report {
    padding: 0;
  }
}
</style>
