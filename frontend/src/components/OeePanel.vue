<script setup lang="ts">
/**
 * The OEE tool panel (ADR-0055): the OEE of what the view shows that produces over a
 * range, from the hours kept, grouped by hour, shift, day or month in the site's time
 * zone. For a subject (the whole view, a place or an entity): its OEE and its factors,
 * its OEE period by period, where its time went (the losses, from the hours planned to
 * those of the good pieces) and why it stopped (the reasons, the longest first). Each
 * place and entity with its own, to pick as the subject. A CSV of the same.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import type { LiveTarget } from '@/api/live'
import { fetchOee, oeeCsvUrl } from '@/api/oee'
import type { OeeReport, OeeSeries } from '@floormesh/contracts'
import { RANGES, type RangeId, rangeQuery } from '@/lib/energy'
import { formatPeriod, formatSpan } from '@/lib/format'
import { GOOD, band, duration, paretoRows, percent, waterfall } from '@/lib/oee'

const { t } = useI18n()

const props = defineProps<{ target: LiveTarget; every?: number }>()
const emit = defineEmits<{ locate: [place: string]; open: [entity: string] }>()

const range = ref<RangeId>('week')
const subject = ref<string | null>(null)
const report = ref<OeeReport | null>(null)
const failure = ref<string | null>(null)
let timer: ReturnType<typeof setInterval> | undefined

const asked = computed(() => ({ ...rangeQuery(range.value), subject: subject.value }))
const csv = computed(() => oeeCsvUrl(props.target, asked.value))

/** The printable report of the same, in a page of its own (views only). */
const reportHref = computed(() => {
  if (!('view' in props.target)) return null
  const { since, by, subject: of } = asked.value
  const query = new URLSearchParams({ from: since.toISOString(), by })
  if (of) query.set('subject', of)
  return `/v/${encodeURIComponent(props.target.view)}/oee?${query}`
})

/** The places and entities to pick as the subject, kept while a report loads. */
const choices = ref<{ places: string[]; entities: string[] }>({ places: [], entities: [] })

async function load(): Promise<void> {
  try {
    const told = await fetchOee(props.target, asked.value)
    report.value = told
    choices.value = {
      places: told.places.map((p) => p.id),
      entities: told.entities.map((e) => e.id),
    }
    failure.value = null
  } catch (error) {
    failure.value = error instanceof Error ? error.message : String(error)
  }
}

watch([range, subject], () => {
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
const produces = computed(() => !!report.value?.entities.length)

/** How many periods are over: the one under way says less than it will. */
const done = computed(() => {
  const now = Date.now()
  return (report.value?.periods ?? []).filter((p) => Date.parse(p.end) <= now).length
})

const subjectName = computed(() => subject.value ?? t('oeePanel.wholeView'))

/** The subject's OEE as columns in a 100 × 40 box, with the line at 85 %. */
const columns = computed(() => {
  const values = report.value?.overall.oee ?? []
  const top = Math.max(1, ...values.filter((v): v is number => typeof v === 'number'))
  const width = 100 / Math.max(1, values.length)
  const bar = Math.min(width - 0.6, 6)
  return values.flatMap((value, index) => {
    if (typeof value !== 'number') return []
    const height = Math.max(1, (value / top) * 38)
    return [
      {
        index,
        x: index * width + (width - bar) / 2,
        y: 40 - height,
        width: bar,
        height,
        value,
        band: band(value),
        partial: index >= done.value,
      },
    ]
  })
})
const goodLine = computed(() => {
  const values = report.value?.overall.oee ?? []
  const top = Math.max(1, ...values.filter((v): v is number => typeof v === 'number'))
  return 40 - (GOOD / top) * 38
})

const steps = computed(() => waterfall(report.value?.losses ?? []))
const reasons = computed(() => paretoRows(report.value?.pareto ?? []))
const longest = computed(() => Math.max(0, ...reasons.value.map((r) => r.hours)))

/** The places and entities, the worst first. */
function worstFirst(series: readonly OeeSeries[]): OeeSeries[] {
  return [...series].sort(
    (a, b) => (a.whole.oee ?? Infinity) - (b.whole.oee ?? Infinity) || a.id.localeCompare(b.id),
  )
}
const places = computed(() => report.value?.places ?? [])
const entities = computed(() => worstFirst(report.value?.entities ?? []))
</script>

<template>
  <div class="oee-panel">
    <div class="controls">
      <select v-model="range" name="oee-range" :aria-label="t('oeePanel.range')">
        <option v-for="r in RANGES" :key="r.id" :value="r.id">{{ r.label }}</option>
      </select>
      <select
        v-if="choices.entities.length"
        v-model="subject"
        name="oee-subject"
        :aria-label="t('oeePanel.of')"
        class="subject"
      >
        <option :value="null">{{ t('oeePanel.wholeView') }}</option>
        <optgroup v-if="choices.places.length" :label="t('oeePanel.places')">
          <option v-for="id in choices.places" :key="id" :value="id">{{ id }}</option>
        </optgroup>
        <optgroup :label="t('oeePanel.entities')">
          <option v-for="id in choices.entities" :key="id" :value="id">{{ id }}</option>
        </optgroup>
      </select>
      <a v-if="csv" class="csv" :href="csv" download>{{ t('oeePanel.csv') }}</a>
      <a v-if="reportHref" class="report" :href="reportHref" target="_blank">{{
        t('oeePanel.report')
      }}</a>
    </div>
    <p v-if="failure" class="error" role="alert">{{ failure }}</p>
    <p v-else-if="report === null" class="muted">{{ t('oeePanel.loading') }}</p>
    <p v-else-if="!produces" class="muted">{{ t('oeePanel.nothing') }}</p>
    <template v-else>
      <section
        class="headline"
        :aria-label="t('oeePanel.oee')"
        :data-band="band(report.overall.whole.oee)"
      >
        <div class="figure">
          <span class="label">{{ subjectName }}</span>
          <span class="value oee">{{ percent(report.overall.whole.oee, 1) }}</span>
          <span class="muted">{{
            t('oeePanel.planned', { duration: duration(report.overall.whole.planned) })
          }}</span>
        </div>
        <dl class="factors">
          <div>
            <dt>{{ t('oeePanel.availability') }}</dt>
            <dd>{{ percent(report.overall.whole.availability) }}</dd>
          </div>
          <div>
            <dt>{{ t('oeePanel.performance') }}</dt>
            <dd>{{ percent(report.overall.whole.performance) }}</dd>
          </div>
          <div>
            <dt>{{ t('oeePanel.quality') }}</dt>
            <dd>{{ percent(report.overall.whole.quality) }}</dd>
          </div>
        </dl>
      </section>
      <svg
        class="trend"
        viewBox="0 0 100 40"
        preserveAspectRatio="none"
        role="img"
        :aria-label="t('oeePanel.trend', { subject: subjectName })"
      >
        <line class="good" x1="0" x2="100" :y1="goodLine" :y2="goodLine" />
        <rect
          v-for="c in columns"
          :key="c.index"
          :x="c.x"
          :y="c.y"
          :width="c.width"
          :height="c.height"
          :data-band="c.band"
          :class="{ partial: c.partial }"
        >
          <title>
            {{
              t(c.partial ? 'oeePanel.periodSoFar' : 'oeePanel.period', {
                period: labels[c.index],
                value: percent(c.value, 1),
              })
            }}
          </title>
        </rect>
      </svg>

      <section v-if="steps.length" :aria-label="t('oeePanel.losses')">
        <h4>{{ t('oeePanel.timeWent') }}</h4>
        <ul class="steps">
          <li
            v-for="(step, i) in steps"
            :key="i"
            :class="{ level: step.level }"
            :data-loss="step.loss.kind"
            :data-category="step.loss.category ?? undefined"
          >
            <span class="name">{{ step.label }}</span>
            <span class="bar">
              <span
                :style="{ left: `${step.from * 100}%`, width: `${(step.to - step.from) * 100}%` }"
              />
            </span>
            <span class="n">{{ duration(step.loss.hours) }}</span>
          </li>
        </ul>
      </section>

      <section v-if="reasons.length" :aria-label="t('oeePanel.reasons')">
        <h4>{{ t('oeePanel.whyStopped') }}</h4>
        <ul class="reasons">
          <li
            v-for="r in reasons"
            :key="r.reason ?? ''"
            :data-reason="r.reason ?? undefined"
            :class="{ unspecified: r.reason === null }"
          >
            <span class="name">{{ r.label }}</span>
            <span class="bar">
              <span :style="{ width: `${longest ? (r.hours / longest) * 100 : 0}%` }" />
            </span>
            <span class="n">{{ duration(r.hours) }}</span>
            <span class="n muted" :title="t('oeePanel.running', { share: percent(r.running) })">{{
              t('oeePanel.stops', { n: r.stops }, r.stops)
            }}</span>
          </li>
        </ul>
      </section>

      <section
        v-for="group in ['places', 'entities'] as const"
        :key="group"
        :aria-label="t(`oeePanel.groups.${group}`)"
      >
        <template v-if="(group === 'places' ? places : entities).length">
          <h4>{{ group === 'places' ? t('oeePanel.places') : t('oeePanel.entities') }}</h4>
          <table>
            <thead>
              <tr>
                <th>{{ group === 'places' ? t('oeePanel.place') : t('oeePanel.entity') }}</th>
                <th class="n">{{ t('oeePanel.oee') }}</th>
                <th class="n" :title="t('oeePanel.availability')">
                  {{ t('oeePanel.short.availability') }}
                </th>
                <th class="n" :title="t('oeePanel.performance')">
                  {{ t('oeePanel.short.performance') }}
                </th>
                <th class="n" :title="t('oeePanel.quality')">{{ t('oeePanel.short.quality') }}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="s in group === 'places' ? places : entities"
                :key="s.id"
                :data-subject="s.id"
                :class="{ chosen: s.id === subject }"
              >
                <td>
                  <button type="button" class="link" @click="subject = s.id">{{ s.id }}</button>
                </td>
                <td class="n" :data-band="band(s.whole.oee)">{{ percent(s.whole.oee) }}</td>
                <td class="n">{{ percent(s.whole.availability) }}</td>
                <td class="n">{{ percent(s.whole.performance) }}</td>
                <td class="n">{{ percent(s.whole.quality) }}</td>
                <td class="n">
                  <button
                    type="button"
                    class="link show"
                    :title="group === 'places' ? t('oeePanel.locate') : t('oeePanel.openWindow')"
                    @click="group === 'places' ? emit('locate', s.id) : emit('open', s.id)"
                  >
                    {{ group === 'places' ? t('oeePanel.show') : t('oeePanel.open') }}
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </template>
      </section>
      <p class="muted note">
        {{
          t('oeePanel.span', {
            timezone: report.timezone,
            ...formatSpan(report.periods, report.by, report.timezone),
          })
        }}
      </p>
    </template>
  </div>
</template>

<style scoped>
.oee-panel {
  font-size: 12px;
}

/* On two lines when a narrow window, or a longer language, has no room for one. */
.controls {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 8px;
  align-items: center;
  margin-bottom: 6px;
}

.subject {
  min-width: 8em;
  max-width: 100%;
}

.csv {
  margin-left: auto;
}

.csv,
.report {
  color: var(--fm-accent);
  white-space: nowrap;
}

h4 {
  margin: 10px 0 4px;
  font-size: 11px;
  font-weight: 600;
  color: var(--fm-muted);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

.headline {
  display: flex;
  gap: 12px;
  align-items: flex-end;
  padding: 4px 0 6px;
}

.figure {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
}

.label,
.muted {
  color: var(--fm-muted);
}

.value {
  color: var(--fm-fg);
  font-size: 22px;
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

.factors {
  display: flex;
  gap: 10px;
  margin: 0;
}

.factors div {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
}

.factors dt {
  color: var(--fm-muted);
  font-size: 11px;
}

.factors dd {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.trend {
  display: block;
  width: 100%;
  height: 48px;
}

.trend rect {
  fill: var(--fm-muted);
  opacity: 0.6;
}

.trend rect[data-band='good'] {
  fill: var(--fm-ok);
}

.trend rect[data-band='fair'] {
  fill: var(--fm-warning);
}

.trend rect[data-band='poor'] {
  fill: var(--fm-error);
}

.trend rect.partial {
  opacity: 0.3;
}

.trend rect:hover {
  opacity: 1;
}

.trend .good {
  stroke: var(--fm-border);
  stroke-width: 1;
  stroke-dasharray: 3 3;
  vector-effect: non-scaling-stroke;
}

.steps,
.reasons {
  margin: 0;
  padding: 0;
  list-style: none;
}

.steps li,
.reasons li {
  display: grid;
  grid-template-columns: minmax(0, 9em) 1fr auto;
  gap: 6px;
  align-items: center;
  padding: 2px 0;
}

.reasons li {
  grid-template-columns: minmax(0, 9em) 1fr auto 4.5em;
}

.name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.level .name {
  font-weight: 600;
}

.bar {
  position: relative;
  height: 10px;
}

.bar span {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  border-radius: 2px;
  background: var(--fm-error);
  opacity: 0.7;
}

.level .bar span {
  background: var(--fm-accent);
  opacity: 0.8;
}

.steps [data-loss='good'] .bar span {
  background: var(--fm-ok);
}

.reasons .bar span {
  background: var(--fm-warning);
}

.reasons .unspecified .name {
  font-style: italic;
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

tr.chosen td {
  background: var(--fm-surface);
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

.show {
  color: var(--fm-muted);
  font-size: 11px;
}

.note {
  margin-top: 8px;
}

.error {
  color: var(--fm-error);
}
</style>
