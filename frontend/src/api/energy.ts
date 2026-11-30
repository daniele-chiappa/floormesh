/**
 * What a view's meters used over periods (ADR-0048): `GET …/energy`, by hour, day,
 * week, month or shift in the site's time zone.
 */
import { http } from '@/api/http'
import type { LiveTarget } from '@/api/live'
import { targetBase } from '@/api/replay'
import type { BaselineInfo, BaselineReport, EnergyReport } from '@floormesh/contracts'

export type Grouping = EnergyReport['by']

export interface EnergyQuery {
  since: Date
  until?: Date | null
  by: Grouping
}

function query(asked: EnergyQuery, format?: 'csv'): string {
  const params = new URLSearchParams({ from: asked.since.toISOString(), by: asked.by })
  if (asked.until) params.set('to', asked.until.toISOString())
  if (format) params.set('format', format)
  return params.toString()
}

export function fetchEnergy(target: LiveTarget, asked: EnergyQuery): Promise<EnergyReport> {
  const { url, headers } = targetBase(target)
  return http.get<EnergyReport>(`${url}/energy?${query(asked)}`, headers)
}

/** The same as a spreadsheet; `null` for a share link that needs a password (a header). */
export function energyCsvUrl(target: LiveTarget, asked: EnergyQuery): string | null {
  if ('share' in target && target.password) return null
  return `${targetBase(target).url}/energy?${query(asked, 'csv')}`
}

/** The view's baselines, each fitted on its reference period (ADR-0048). */
export function fetchBaselines(target: LiveTarget): Promise<BaselineInfo[]> {
  const { url, headers } = targetBase(target)
  return http.get<BaselineInfo[]>(`${url}/energy/baselines`, headers)
}

/** What a baseline expects over a range for what was made, and what was measured. */
export function fetchBaselineReport(
  target: LiveTarget,
  baseline: string,
  asked: EnergyQuery,
): Promise<BaselineReport> {
  const { url, headers } = targetBase(target)
  const path = `${url}/energy/baselines/${encodeURIComponent(baseline)}?${query(asked)}`
  return http.get<BaselineReport>(path, headers)
}

export function baselineCsvUrl(
  target: LiveTarget,
  baseline: string,
  asked: EnergyQuery,
): string | null {
  if ('share' in target && target.password) return null
  const { url } = targetBase(target)
  return `${url}/energy/baselines/${encodeURIComponent(baseline)}?${query(asked, 'csv')}`
}
