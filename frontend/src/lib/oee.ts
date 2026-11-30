/**
 * OEE (ADR-0055): how the OEE panel says a report — bands, the losses as a waterfall, the
 * stop reasons with their running share.
 */
import type { Loss, ReasonTotal } from '@floormesh/contracts'
import { i18n } from '@/i18n'
import { formatNumber } from '@/lib/format'

export type Band = 'good' | 'fair' | 'poor'

/** 85 %: the usual "world class" OEE; under 60 % is common, and poor. */
export const GOOD = 0.85
export const FAIR = 0.6

export function band(value: number | null | undefined): Band | null {
  if (value === null || value === undefined) return null
  return value >= GOOD ? 'good' : value >= FAIR ? 'fair' : 'poor'
}

/** A share as the language writes it, to `digits` decimals: `63.3%`, `63,3%`. */
export function percent(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined) return '–'
  const scale = 10 ** digits
  const rounded = Math.round(value * 100 * scale) / scale
  return formatNumber(rounded / 100, {
    style: 'percent',
    maximumFractionDigits: digits,
    useGrouping: false,
  })
}

/** Hours as people say them: `45 min`, `3 h 20 min`, `128 h`. */
export function duration(hours: number): string {
  const minutes = Math.round(hours * 60)
  if (minutes < 60) return `${minutes} min`
  const whole = Math.floor(minutes / 60)
  const rest = minutes % 60
  return rest && whole < 24 ? `${whole} h ${rest} min` : `${Math.round(hours)} h`
}

/** A loss's name, with the category of its stops: `Stops: breakdowns`, `Fermi: guasti`. */
export function lossLabel(loss: Pick<Loss, 'kind' | 'category'>): string {
  const { t, te } = i18n.global
  const named = (key: string, fallback: string) => (te(key) ? t(key) : fallback)
  const name = named(`oee.losses.${loss.kind}`, loss.kind)
  if (!loss.category) return name
  return `${name}: ${named(`oee.categories.${loss.category}`, loss.category)}`
}

/** What each level is down to, after the losses above it. */
const LEVELS: ReadonlySet<Loss['kind']> = new Set(['planned', 'run', 'ideal', 'good'])

export interface Step {
  loss: Loss
  label: string
  level: boolean
  /** Where its bar starts and ends, as a share of the longest level. */
  from: number
  to: number
}

/**
 * The cascade as a waterfall: a level's bar from nothing to its hours, a loss's taken off
 * the end of what is left above it.
 */
export function waterfall(losses: readonly Loss[]): Step[] {
  const scale = Math.max(0, ...losses.filter((l) => LEVELS.has(l.kind)).map((l) => l.hours))
  if (scale <= 0) return []
  let left = 0
  return losses.map((loss) => {
    const level = LEVELS.has(loss.kind)
    let from: number
    let to: number
    if (level) {
      left = loss.hours
      from = 0
      to = loss.hours
    } else {
      to = left
      left = Math.max(0, left - loss.hours)
      from = left
    }
    return { loss, label: lossLabel(loss), level, from: from / scale, to: to / scale }
  })
}

export interface ParetoRow extends ReasonTotal {
  /** Its share of the stops' time, and that of the reasons up to it. */
  share: number
  running: number
}

/**
 * The reasons with their shares; each named by its widget's label, the stops without a
 * reason in the interface's language (the server calls them `No reason`).
 */
export function paretoRows(reasons: readonly ReasonTotal[]): ParetoRow[] {
  const all = reasons.reduce((sum, r) => sum + r.hours, 0)
  let running = 0
  return reasons.map((reason) => {
    running += reason.hours
    return {
      ...reason,
      label: reason.reason === null ? i18n.global.t('oee.noReason') : reason.label,
      share: all > 0 ? reason.hours / all : 0,
      running: all > 0 ? running / all : 0,
    }
  })
}
