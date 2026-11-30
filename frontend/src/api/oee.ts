/**
 * The OEE of a view's entities and places over periods (ADR-0055): `GET …/oee`, by hour,
 * day, week, month or shift in the site's time zone, with the losses and the stop reasons
 * of a subject.
 */
import type { EnergyQuery } from '@/api/energy'
import { http } from '@/api/http'
import type { LiveTarget } from '@/api/live'
import { targetBase } from '@/api/replay'
import type { OeeReport } from '@floormesh/contracts'

export interface OeeQuery extends EnergyQuery {
  /** An entity or a place; the whole view when left out. */
  subject?: string | null
}

function query(asked: OeeQuery, format?: 'csv'): string {
  const params = new URLSearchParams({ from: asked.since.toISOString(), by: asked.by })
  if (asked.until) params.set('to', asked.until.toISOString())
  if (asked.subject) params.set('subject', asked.subject)
  if (format) params.set('format', format)
  return params.toString()
}

export function fetchOee(target: LiveTarget, asked: OeeQuery): Promise<OeeReport> {
  const { url, headers } = targetBase(target)
  return http.get<OeeReport>(`${url}/oee?${query(asked)}`, headers)
}

/** The same as a spreadsheet; `null` for a share link that needs a password (a header). */
export function oeeCsvUrl(target: LiveTarget, asked: OeeQuery): string | null {
  if ('share' in target && target.password) return null
  return `${targetBase(target).url}/oee?${query(asked, 'csv')}`
}
