/**
 * Replays over REST (ADR-0023): a view as it was, a chunk at a time, the
 * events of a range for a timeline, heatmaps and analyses. Share links reach
 * them when their view says `replay`.
 */

import type {
  Analysis,
  Heatmap,
  HeatmapMetric,
  ReplayChunk,
  ReplayEvents,
  ViewPlaces,
} from '@floormesh/contracts'
import type { LiveTarget } from './live'
import { http } from './http'

export function targetBase(target: LiveTarget): { url: string; headers: Record<string, string> } {
  if ('view' in target) return { url: `/api/views/${encodeURIComponent(target.view)}`, headers: {} }
  return {
    url: `/api/share/${encodeURIComponent(target.share)}`,
    headers: target.password ? { 'X-Share-Password': target.password } : {},
  }
}

/** The view at `since`, and what changed until `until` (at most 15 minutes later). */
export function fetchReplay(
  target: LiveTarget,
  since: Date,
  until?: Date | null,
): Promise<ReplayChunk> {
  const { url, headers } = targetBase(target)
  const query = new URLSearchParams({ from: since.toISOString() })
  if (until) query.set('to', until.toISOString())
  return http.get<ReplayChunk>(`${url}/replay?${query}`, headers)
}

/** Events of `[since, until]` (at most a day) of the entities the view showed then. */
export function fetchReplayEvents(
  target: LiveTarget,
  since: Date,
  until?: Date | null,
  types: readonly string[] = [],
): Promise<ReplayEvents> {
  const { url, headers } = targetBase(target)
  const query = new URLSearchParams({ from: since.toISOString() })
  if (until) query.set('to', until.toISOString())
  for (const type of types) query.append('type', type)
  return http.get<ReplayEvents>(`${url}/events?${query}`, headers)
}

export interface HeatmapQuery {
  floor: string
  metric: HeatmapMetric
  since: Date
  until?: Date | null
  /** Side of a cell, in metres (1 by default). */
  cell?: number
}

/** A heatmap of one of the view's floors over `[since, until]` (at most a day). */
export function fetchHeatmap(target: LiveTarget, query: HeatmapQuery): Promise<Heatmap> {
  const { url, headers } = targetBase(target)
  const params = new URLSearchParams({
    floor: query.floor,
    metric: query.metric,
    from: query.since.toISOString(),
  })
  if (query.until) params.set('to', query.until.toISOString())
  if (query.cell) params.set('cell', String(query.cell))
  return http.get<Heatmap>(`${url}/heatmap?${params}`, headers)
}

/** Stays in zones, roaming and doors over `[since, until]` (at most a day), through the view. */
export function fetchAnalysis(
  target: LiveTarget,
  since: Date,
  until?: Date | null,
): Promise<Analysis> {
  const { url, headers } = targetBase(target)
  const query = new URLSearchParams({ from: since.toISOString() })
  if (until) query.set('to', until.toISOString())
  return http.get<Analysis>(`${url}/analysis?${query}`, headers)
}

/** The tree of the places the view shows, with what it shows in each now (ADR-0025). */
export function fetchPlaces(target: LiveTarget): Promise<ViewPlaces> {
  const { url, headers } = targetBase(target)
  return http.get<ViewPlaces>(`${url}/places`, headers)
}
