<script setup lang="ts">
/**
 * An OEE report (ADR-0055) on a page of its own, to print or to keep: the OEE of a view,
 * a place or an entity over a range, with its availability, performance and quality,
 * period by period, where the time went (the losses, from the hours planned to those of
 * the good pieces), why it stopped, and how it was worked out.
 * `?from=…&to=…&by=hour|shift|day|week|month&subject=…`; the OEE panel links here.
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'

import type { Grouping } from '@/api/energy'
import { fetchOee, oeeCsvUrl, type OeeQuery } from '@/api/oee'
import HelpLink from '@/components/HelpLink.vue'
import type { OeeReport } from '@floormesh/contracts'
import { formatNumber, formatPeriod, formatSpan } from '@/lib/format'
import { GOOD, band, duration, paretoRows, percent, waterfall } from '@/lib/oee'

const BY: readonly Grouping[] = ['hour', 'shift', 'day', 'week', 'month']

const { t, te } = useI18n()
const route = useRoute()
const view = computed(() => String(route.params.viewId))
const report = ref<OeeReport | null>(null)
const failure = ref<string | null>(null)

function asked(): OeeQuery {
  const text = (name: string) => (typeof route.query[name] === 'string' ? route.query[name] : null)
  const since = text('from') ? new Date(text('from')!) : new Date(Date.now() - 7 * 86_400_000)
  const until = text('to') ? new Date(text('to')!) : null
  const by = BY.find((b) => b === text('by')) ?? 'day'
  return { since, until, by, subject: text('subject') }
}

const csv = computed(() => oeeCsvUrl({ view: view.value }, asked()))

onMounted(async () => {
  try {
    report.value = await fetchOee({ view: view.value }, asked())
  } catch (error) {
    failure.value = error instanceof Error ? error.message : String(error)
  }
})

const title = computed(() => report.value?.subject ?? t('oeeReportPage.wholeView'))
const kind = computed(() => {
  const subject = report.value?.subject
  if (!subject || !report.value) return null
  if (report.value.places.some((p) => p.id === subject)) return t('oeeReportPage.place')
  return report.value.entities.find((e) => e.id === subject)?.kind ?? null
})

/** Its periods as the person's language writes them. */
const periodNames = computed(() => {
  const told = report.value
  return told ? told.periods.map((p) => formatPeriod(p, told.by, told.timezone)) : []
})

/** What the report is of, over what: `place · view production · from … to …, by day (…)`. */
const subtitle = computed(() => {
  const told = report.value
  if (!told) return ''
  const by = `oeeReportPage.by.${told.by}`
  const span = t('oeeReportPage.span', {
    ...formatSpan(told.periods, told.by, told.timezone),
    by: te(by) ? t(by) : told.by,
    timezone: told.timezone,
  })
  return [kind.value, t('oeeReportPage.view', { view: view.value }), span]
    .filter(Boolean)
    .join(' · ')
})

/** A category of loss as the report names it; one newer than this client, as it is. */
function lostTo(category: string): string {
  const key = `oeeReportPage.categories.${category}`
  return te(key) ? t(key) : category
}

/** The OEE as columns in a 600 × 160 box, with the line at 85 %. */
const chart = computed(() => {
  const values = report.value?.overall.oee ?? []
  const top = Math.max(1, ...values.filter((v): v is number => typeof v === 'number'))
  const width = 600
  const height = 160
  const step = (width - 16) / Math.max(1, values.length)
  const bar = Math.max(1, Math.min(step - 2, 28))
  const y = (v: number) => height - 10 - (v / top) * (height - 20)
  const columns = values.flatMap((v, i) =>
    typeof v === 'number'
      ? [{ i, x: 8 + i * step + (step - bar) / 2, y: y(v), width: bar, value: v, band: band(v) }]
      : [],
  )
  return { width, height, bottom: height - 10, good: y(GOOD), columns }
})

const steps = computed(() => waterfall(report.value?.losses ?? []))
const reasons = computed(() => paretoRows(report.value?.pareto ?? []))
const planned = computed(() => report.value?.overall.whole.planned ?? 0)

function share(hours: number): string {
  return planned.value > 0 ? percent(hours / planned.value) : '–'
}

function hours(value: number | null | undefined): string {
  if (value === null || value === undefined) return '–'
  const rounded = Math.round(value * 10) / 10
  return formatNumber(rounded === 0 ? 0 : rounded, { maximumFractionDigits: 1, useGrouping: false })
}

function print(): void {
  window.print()
}
</script>

<template>
  <main>
    <article class="oee-report">
      <p v-if="failure" class="error" role="alert">{{ failure }}</p>
      <p v-else-if="!report" class="muted">{{ t('oeeReportPage.loading') }}</p>
      <template v-else>
        <header>
          <div>
            <div class="section-head">
              <h1>{{ t('oeeReportPage.title', { subject: title }) }}</h1>
              <HelpLink guide="oee" section="the-oee-report" :topic="t('titles.oeeReport')" />
            </div>
            <p class="muted">{{ subtitle }}</p>
          </div>
          <div class="actions">
            <a v-if="csv" :href="csv" download>{{ t('oeeReportPage.csv') }}</a>
            <button type="button" name="print" @click="print">
              {{ t('oeeReportPage.print') }}
            </button>
          </div>
        </header>

        <section class="summary" :aria-label="t('oeeReportPage.summary')">
          <div class="figure" :data-band="band(report.overall.whole.oee)">
            <span class="label">{{ t('oeeReportPage.oee') }}</span>
            <span class="value oee">{{ percent(report.overall.whole.oee, 1) }}</span>
          </div>
          <div class="figure">
            <span class="label">{{ t('oeeReportPage.availability') }}</span>
            <span class="value">{{ percent(report.overall.whole.availability, 1) }}</span>
          </div>
          <div class="figure">
            <span class="label">{{ t('oeeReportPage.performance') }}</span>
            <span class="value">{{ percent(report.overall.whole.performance, 1) }}</span>
          </div>
          <div class="figure">
            <span class="label">{{ t('oeeReportPage.quality') }}</span>
            <span class="value">{{ percent(report.overall.whole.quality, 1) }}</span>
          </div>
          <div class="figure">
            <span class="label">{{ t('oeeReportPage.planned') }}</span>
            <span class="value">{{ duration(report.overall.whole.planned) }}</span>
          </div>
        </section>

        <figure class="chart">
          <svg
            :viewBox="`0 0 ${chart.width} ${chart.height}`"
            role="img"
            :aria-label="t('oeeReportPage.chart')"
          >
            <line x1="0" :x2="chart.width" :y1="chart.bottom" :y2="chart.bottom" class="base" />
            <line x1="0" :x2="chart.width" :y1="chart.good" :y2="chart.good" class="good" />
            <rect
              v-for="c in chart.columns"
              :key="c.i"
              :x="c.x"
              :y="c.y"
              :width="c.width"
              :height="chart.bottom - c.y"
              :data-band="c.band"
            >
              <title>{{ periodNames[c.i] }}: {{ percent(c.value, 1) }}</title>
            </rect>
          </svg>
          <figcaption>{{ t('oeeReportPage.caption') }}</figcaption>
        </figure>

        <section v-if="steps.length" :aria-label="t('oeeReportPage.losses')">
          <h2>{{ t('oeeReportPage.timeWent') }}</h2>
          <table class="losses">
            <tbody>
              <tr
                v-for="(step, i) in steps"
                :key="i"
                :class="{ level: step.level }"
                :data-loss="step.loss.kind"
              >
                <td>{{ step.label }}</td>
                <td class="bar">
                  <span
                    :style="{
                      left: `${step.from * 100}%`,
                      width: `${(step.to - step.from) * 100}%`,
                    }"
                  />
                </td>
                <td class="n">{{ t('oeeReportPage.hours', { n: hours(step.loss.hours) }) }}</td>
                <td class="n muted">{{ share(step.loss.hours) }}</td>
              </tr>
            </tbody>
          </table>
        </section>

        <section v-if="reasons.length" :aria-label="t('oeeReportPage.reasons')">
          <h2>{{ t('oeeReportPage.whyStopped') }}</h2>
          <table>
            <thead>
              <tr>
                <th>{{ t('oeeReportPage.columns.reason') }}</th>
                <th>{{ t('oeeReportPage.columns.lostTo') }}</th>
                <th class="n">{{ t('oeeReportPage.columns.hours') }}</th>
                <th class="n">{{ t('oeeReportPage.columns.stops') }}</th>
                <th class="n">{{ t('oeeReportPage.columns.share') }}</th>
                <th class="n">{{ t('oeeReportPage.columns.addedUp') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in reasons" :key="r.reason ?? ''" :data-reason="r.reason ?? undefined">
                <td>{{ r.label }}</td>
                <td>{{ lostTo(r.category) }}</td>
                <td class="n">{{ hours(r.hours) }}</td>
                <td class="n">{{ r.stops }}</td>
                <td class="n">{{ percent(r.share) }}</td>
                <td class="n">{{ percent(r.running) }}</td>
              </tr>
            </tbody>
          </table>
        </section>

        <section :aria-label="t('oeeReportPage.periods')">
          <h2>{{ t('oeeReportPage.byPeriod') }}</h2>
          <table>
            <thead>
              <tr>
                <th>{{ t('oeeReportPage.period') }}</th>
                <th class="n">{{ t('oeeReportPage.plannedHours') }}</th>
                <th class="n">{{ t('oeeReportPage.availability') }}</th>
                <th class="n">{{ t('oeeReportPage.performance') }}</th>
                <th class="n">{{ t('oeeReportPage.quality') }}</th>
                <th class="n">{{ t('oeeReportPage.oee') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(period, i) in report.periods"
                :key="period.label"
                :data-period="period.label"
              >
                <td>{{ periodNames[i] }}</td>
                <td class="n">{{ hours(report.overall.planned[i]) }}</td>
                <td class="n">{{ percent(report.overall.availability[i], 1) }}</td>
                <td class="n">{{ percent(report.overall.performance[i], 1) }}</td>
                <td class="n">{{ percent(report.overall.quality[i], 1) }}</td>
                <td class="n" :data-band="band(report.overall.oee[i])">
                  {{ percent(report.overall.oee[i], 1) }}
                </td>
              </tr>
            </tbody>
          </table>
        </section>

        <section
          v-if="!report.subject && report.entities.length"
          :aria-label="t('oeeReportPage.entities')"
        >
          <h2>{{ t('oeeReportPage.entities') }}</h2>
          <table>
            <thead>
              <tr>
                <th>{{ t('oeeReportPage.entity') }}</th>
                <th>{{ t('oeeReportPage.kind') }}</th>
                <th class="n">{{ t('oeeReportPage.plannedHours') }}</th>
                <th class="n">{{ t('oeeReportPage.availability') }}</th>
                <th class="n">{{ t('oeeReportPage.performance') }}</th>
                <th class="n">{{ t('oeeReportPage.quality') }}</th>
                <th class="n">{{ t('oeeReportPage.oee') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="e in report.entities" :key="e.id" :data-entity="e.id">
                <td>{{ e.id }}</td>
                <td>{{ e.kind }}</td>
                <td class="n">{{ hours(e.whole.planned) }}</td>
                <td class="n">{{ percent(e.whole.availability, 1) }}</td>
                <td class="n">{{ percent(e.whole.performance, 1) }}</td>
                <td class="n">{{ percent(e.whole.quality, 1) }}</td>
                <td class="n" :data-band="band(e.whole.oee)">{{ percent(e.whole.oee, 1) }}</td>
              </tr>
            </tbody>
          </table>
        </section>

        <section class="method" :aria-label="t('oeeReportPage.method')">
          <h2>{{ t('oeeReportPage.method') }}</h2>
          <p>{{ t('oeeReportPage.methodOee') }}</p>
          <p>{{ t('oeeReportPage.methodPlaces') }}</p>
        </section>
      </template>
    </article>
  </main>
</template>

<style scoped>
.oee-report {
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
  font-variant-numeric: tabular-nums;
}

[data-band='good'] .oee,
td[data-band='good'] {
  color: var(--fm-ok);
}

[data-band='fair'] .oee,
td[data-band='fair'] {
  color: var(--fm-warning);
}

[data-band='poor'] .oee,
td[data-band='poor'] {
  color: var(--fm-error);
}

.chart {
  margin: 24px 0 8px;
}

.chart svg {
  width: 100%;
  height: auto;
}

.chart line.base {
  stroke: var(--fm-border);
  stroke-width: 1;
}

.chart line.good {
  stroke: var(--fm-muted);
  stroke-width: 1;
  stroke-dasharray: 4 4;
}

.chart rect {
  fill: var(--fm-muted);
}

.chart rect[data-band='good'] {
  fill: var(--fm-ok);
}

.chart rect[data-band='fair'] {
  fill: var(--fm-warning);
}

.chart rect[data-band='poor'] {
  fill: var(--fm-error);
}

figcaption {
  color: var(--fm-muted);
  font-size: 12px;
}

table {
  width: 100%;
  margin-top: 8px;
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

.losses td:first-child {
  width: 12em;
}

.losses .level td:first-child {
  font-weight: 600;
}

.losses .bar {
  position: relative;
  width: 50%;
}

.losses .bar span {
  position: absolute;
  top: 6px;
  bottom: 6px;
  border-radius: 2px;
  background: var(--fm-error);
  print-color-adjust: exact;
}

.losses .level .bar span {
  background: var(--fm-accent);
}

.losses [data-loss='good'] .bar span {
  background: var(--fm-ok);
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

  .oee-report {
    padding: 0;
  }

  .chart rect {
    print-color-adjust: exact;
  }
}
</style>
