/**
 * The Analysis panel's helpers (ADR-0023): durations as people read them, a
 * range from the form, stays as CSV.
 */

import type { Analysis } from '@floormesh/contracts'

/** `45 s`, `1 min 40 s`, `12 min`, `2 h 05 min`; `—` when unknown. */
export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return '—'
  const s = Math.round(seconds)
  if (s < 60) return `${s} s`
  if (s < 600) return `${Math.floor(s / 60)} min ${s % 60} s`
  if (s < 3600) return `${Math.round(s / 60)} min`
  const minutes = Math.round(s / 60)
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')} min`
}

/** An instant as a `datetime-local` input shows it (the browser's time zone, to the minute). */
export function toLocalInput(at: number): string {
  const local = new Date(at - new Date(at).getTimezoneOffset() * 60_000)
  return local.toISOString().slice(0, 16)
}

/** An instant from a `datetime-local` input, when it holds one. */
export function fromLocalInput(value: string): number | null {
  if (!value) return null
  const at = new Date(value).getTime()
  return Number.isNaN(at) ? null : at
}

function cell(value: string | number | null | undefined): string {
  const text = value === null || value === undefined ? '' : String(value)
  return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
}

/** RFC 4180: a header, then the rows. */
export function toCsv(rows: readonly (readonly (string | number | null | undefined)[])[]): string {
  return rows.map((row) => row.map(cell).join(',')).join('\r\n') + '\r\n'
}

/** Every stay of the analysis, one a row. */
export function staysCsv(analysis: Analysis): string {
  const names = new Map(analysis.zones.map((z) => [z.zone, z.name ?? '']))
  return toCsv([
    ['zone', 'zone_name', 'entity', 'entered', 'left', 'seconds'],
    ...analysis.stays.map((s) => [
      s.zone,
      names.get(s.zone) ?? '',
      s.entity_id,
      s.entered,
      s.left,
      s.seconds,
    ]),
  ])
}

/** A link's `href` that downloads this text as a CSV file. */
export function csvHref(text: string): string {
  return `data:text/csv;charset=utf-8,${encodeURIComponent(text)}`
}
