/**
 * Energy (ADR-0048): how the Energy panel and the Places panel say what meters used, in
 * the interface's language.
 */
import type { EnergyQuery, Grouping } from '@/api/energy'
import type { FitInfo } from '@floormesh/contracts'
import { i18n } from '@/i18n'
import { formatNumber } from '@/lib/format'

/** The units of a rate: kWh an hour is kW. */
export const RATES: Record<string, string> = { kWh: 'kW', Wh: 'W', MWh: 'MW' }

/** A carrier as the language names it: `compressed air`, `aria compressa`; a new one by its id. */
export function carrierName(carrier: string): string {
  const { t, te } = i18n.global
  const key = `energy.carriers.${carrier}`
  return te(key) ? t(key) : carrier.replace(/_/g, ' ')
}

export function rateUnit(unit: string): string {
  return RATES[unit] ?? `${unit}/h`
}

export type RangeId = 'today' | 'week' | 'month' | 'year' | 'shifts'

const GROUPINGS: readonly [RangeId, Grouping][] = [
  ['today', 'hour'],
  ['shifts', 'shift'],
  ['week', 'day'],
  ['month', 'day'],
  ['year', 'month'],
]

/** The ranges, each with its name in the language spoken when it is read. */
export const RANGES: readonly { id: RangeId; readonly label: string; by: Grouping }[] =
  GROUPINGS.map(([id, by]) => ({
    id,
    by,
    get label() {
      return i18n.global.t(`energy.ranges.${id}`)
    },
  }))

/** What to ask for a range, until `now` (in the browser's time; the server groups in the site's). */
export function rangeQuery(id: RangeId, now: Date = new Date()): EnergyQuery {
  const range = RANGES.find((r) => r.id === id) ?? RANGES[3]!
  const since = new Date(now)
  if (id === 'today') since.setHours(0, 0, 0, 0)
  else if (id === 'shifts') since.setDate(since.getDate() - 3)
  else if (id === 'week') since.setDate(since.getDate() - 6)
  else if (id === 'month') since.setDate(since.getDate() - 29)
  else {
    since.setMonth(since.getMonth() - 11, 1)
  }
  if (id !== 'today' && id !== 'shifts') since.setHours(0, 0, 0, 0)
  return { since, until: null, by: range.by }
}

/** Added up, the values known; `null` when none is. */
export function total(values: readonly (number | null)[]): number | null {
  const known = values.filter((v): v is number => typeof v === 'number')
  return known.length ? known.reduce((a, b) => a + b, 0) : null
}

/** The last value known before `end` (all of them by default), and its index. */
export function latest(
  values: readonly (number | null)[],
  end = values.length,
): { value: number; index: number } | null {
  for (let i = Math.min(end, values.length) - 1; i >= 0; i--) {
    const value = values[i]
    if (typeof value === 'number') return { value, index: i }
  }
  return null
}

/** The change of the last known value (before `end`) against the one before it, a fraction. */
export function change(values: readonly (number | null)[], end = values.length): number | null {
  const last = latest(values, end)
  if (!last) return null
  const before = latest(values.slice(0, last.index))
  if (!before || before.value === 0) return null
  return (last.value - before.value) / before.value
}

/** The least measured share over the periods, `null` when nothing was measured. */
export function leastMeasured(measured: readonly (number | null)[]): number | null {
  const known = measured.filter((v): v is number => typeof v === 'number')
  return known.length ? Math.min(...known) : null
}

/** Three significant digits as the language writes them, ungrouped: `12.9`, `12,9`. */
function digits3(value: number): string {
  return formatNumber(Number(value.toPrecision(3)), {
    maximumFractionDigits: 20,
    useGrouping: false,
  })
}

/** 1,284 · 12.9K · 4.2M, to three significant digits (1.284 · 12,9K · 4,2M in Italian). */
export function amount(value: number | null): string {
  if (value === null) return '–'
  const abs = Math.abs(value)
  if (abs >= 1e6) return `${digits3(value / 1e6)}M`
  if (abs >= 1e4) return `${digits3(value / 1e3)}K`
  if (abs >= 100) return formatNumber(Math.round(value))
  return digits3(value)
}

/** A baseline's model as people read it: "206.8 kWh a day + 0.025 kWh a piece". */
export function formula(fit: FitInfo, unit: string | null, production: string): string {
  const { t } = i18n.global
  const tidy = (text: string) => text.replace(/\s+/g, ' ').replace(/ \//g, '/').trim()
  const u = unit ?? ''
  const piece = production.replace(/s$/, '')
  const each = tidy(t('energy.perPiece', { amount: amount(fit.slope), unit: u, piece }))
  if (fit.model === 'ratio') return each
  return tidy(t('energy.perDay', { amount: amount(fit.intercept), unit: u, each }))
}

/** How well the model fits: "R² 0.85 · CV(RMSE) 4.8 %". */
export function quality(fit: FitInfo): string {
  const fixed = (value: number, digits: number) =>
    formatNumber(value, { minimumFractionDigits: digits, maximumFractionDigits: digits })
  const parts = []
  if (fit.r2 !== null) parts.push(`R² ${fixed(fit.r2, 2)}`)
  if (fit.cv_rmse !== null) parts.push(`CV(RMSE) ${fixed(fit.cv_rmse * 100, 1)} %`)
  return parts.join(' · ')
}

/** A baseline is told by day, week or month: the panel's range as one of them. */
export function baselineBy(range: RangeId): Grouping {
  return range === 'year' ? 'month' : 'day'
}
