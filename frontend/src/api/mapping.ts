import type {
  FloorPoint,
  GeneratorInfo,
  Journey,
  NavigationInfo,
  RuleTestResult,
} from '@floormesh/contracts'
import { ApiError, http } from './http'

/** A layer rule as written in the manifest, maybe not valid yet. */
export interface RuleDraft {
  match: string
  generator: string
  params?: Record<string, unknown>
}

/** Generators layer rules can name, with the JSON Schema of their parameters. */
export const listGenerators = () => http.get<GeneratorInfo[]>('/api/mapping/generators')

/** Which rule each layer matches (Python regular expressions decide, as in builds). */
export const testLayerRules = (rules: Record<string, unknown>[], layers: string[]) =>
  http.post<RuleTestResult>('/api/mapping/layer-rules/test', { rules, layers })

/** What a journey may leave out: stairs (and ramps too steep for a wheelchair), elevators. */
export type Avoid = 'stairs' | 'elevators'

const at = (point: FloorPoint) => `${point.floor}:${point.x},${point.y}`

/**
 * The quickest way between two points of a map's draft's floors, as last saved (the
 * editor's trial, ADR-0065); `null` when there is none.
 */
export async function draftJourney(
  slug: string,
  start: FloorPoint,
  goal: FloorPoint,
  avoid: readonly Avoid[] = [],
  profile: string | null = null,
): Promise<Journey | null> {
  const query = new URLSearchParams({ from: at(start), to: at(goal), version: 'draft' })
  for (const what of avoid) query.append('avoid', what)
  if (profile !== null && profile !== 'person') query.set('profile', profile)
  try {
    return await http.get<Journey>(`/api/maps/${encodeURIComponent(slug)}/route?${query}`)
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null
    throw error
  }
}

/** A draft floor's walkable area in short: its walkways, amenities and islands (ADR-0028). */
export const draftNavigation = (slug: string, floor: string) =>
  http.get<NavigationInfo>(
    `/api/maps/${encodeURIComponent(slug)}/floors/${encodeURIComponent(floor)}/navigation?version=draft`,
  )
