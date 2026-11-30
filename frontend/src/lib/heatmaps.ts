/**
 * Heatmaps as people read them (ADR-0023): what each metric is called, its
 * values with their unit, its legend, in the interface's language.
 */

import type { Heatmap, HeatmapMetric } from '@floormesh/contracts'
import { COLOUR_MAPS, scaleOf, valueAt } from '@floormesh/engine'
import { i18n } from '@/i18n'
import { formatDateTime, formatNumber, formatTime } from '@/lib/format'

const METRICS: readonly HeatmapMetric[] = [
  'occupancy',
  'rssi',
  'dead_zones',
  'roaming',
  'energy',
  'power',
  'oee',
]

/** The metrics, each with its name in the language spoken when it is read. */
export const HEATMAP_METRICS: readonly { metric: HeatmapMetric; readonly label: string }[] =
  METRICS.map((metric) => ({
    metric,
    get label() {
      return metricLabel(metric)
    },
  }))

export function metricLabel(metric: HeatmapMetric): string {
  const { t, te } = i18n.global
  const key = `heatmaps.metrics.${metric}` as const
  return te(key) ? t(key) : metric // a metric newer than this client: its own name
}

/** A number as the language writes it, ungrouped as a scale's labels are; never `-0`. */
function number(value: number, options: Intl.NumberFormatOptions = {}): string {
  return formatNumber(value === 0 ? 0 : value, { useGrouping: false, ...options })
}

/** A value with its unit: `45 s`, `12 min`, `-67 dBm`, `40 %`, `3 roams`. */
export function formatValue(value: number, metric: HeatmapMetric): string {
  switch (metric) {
    case 'occupancy':
      if (value < 90) return `${number(Math.round(value))} s`
      if (value < 90 * 60) return `${number(Math.round(value / 60))} min`
      return `${number(value / 3600, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} h`
    case 'rssi':
      return `${number(Math.round(value))} dBm`
    case 'dead_zones':
      return `${number(Math.round(value * 100))} %`
    case 'roaming': {
      const roams = Math.round(value)
      return i18n.global.t('heatmaps.roams', { n: number(roams) }, roams)
    }
    case 'energy':
      return `${number(value, { maximumSignificantDigits: 2 })} kWh/m²`
    case 'power':
      return `${number(value, { maximumSignificantDigits: 2 })} W/m²`
    case 'oee':
      return `${number(Math.round(value * 100))} %`
  }
}

/** The range a heatmap covers: clock times today, with the day otherwise. */
export function rangeLabel(since: number, until: number, now = Date.now()): string {
  const today = new Date(now).toDateString()
  const time = (at: number) =>
    new Date(at).toDateString() === today
      ? formatTime(at, { hour12: false })
      : formatDateTime(at, {
          month: 'short',
          day: 'numeric',
          hour: '2-digit',
          minute: '2-digit',
          hour12: false,
        })
  return `${time(since)}–${time(until)}`
}

export interface Legend {
  title: string
  /** CSS gradient of the colour map, low to high. */
  gradient: string
  /** Labels at the start, middle and end of the gradient. */
  ticks: [string, string, string]
  note: string | null
}

/** What the legend says when no value says it all. */
function noteOf(heatmap: Heatmap): string | null {
  const { t } = i18n.global
  if (heatmap.metric === 'dead_zones' && heatmap.threshold !== null)
    return t('heatmaps.notes.deadZones', { threshold: number(heatmap.threshold) })
  if (heatmap.values.every((v) => v === null))
    return heatmap.metric === 'energy' || heatmap.metric === 'power'
      ? t('heatmaps.notes.noMeter')
      : heatmap.metric === 'oee'
        ? t('heatmaps.notes.noPlan')
        : t('heatmaps.notes.nothing')
  if (heatmap.metric === 'energy') return t('heatmaps.notes.energy')
  if (heatmap.metric === 'power') return t('heatmaps.notes.power')
  if (heatmap.metric === 'oee') return t('heatmaps.notes.oee')
  return null
}

export function legendOf(heatmap: Heatmap): Legend {
  const scale = scaleOf(heatmap)
  const stops = COLOUR_MAPS[heatmap.metric]
  const ticks = [0, 0.5, 1].map((f) => formatValue(valueAt(f, scale), heatmap.metric))
  return {
    title: metricLabel(heatmap.metric),
    gradient: `linear-gradient(to right, ${stops.join(', ')})`,
    ticks: ticks as [string, string, string],
    note: noteOf(heatmap),
  }
}
