/**
 * Several floors in 3D: stacked by elevation, and which are shown.
 *
 * `current` shows the selected floor only (as 2D always does); `below` the floors under it
 * too, where it does not cover them (iteration 19), and never those above; `all` stacks
 * every loaded floor at its elevation; `exploded` pulls them apart, to see each floor's
 * plan and the entities on it.
 */

export type FloorDisplay = 'current' | 'below' | 'all' | 'exploded'

/** Extra metres between floors when exploded. */
export const EXPLODE_GAP = 8

export interface FloorLevel {
  id: string
  elevation: number
}

/** Where each floor stands (world height of its level), by id. */
export function floorBases(
  floors: readonly FloorLevel[],
  display: FloorDisplay,
): Map<string, number> {
  const sorted = [...floors].sort((a, b) => a.elevation - b.elevation || a.id.localeCompare(b.id))
  return new Map(
    sorted.map((floor, index) => [
      floor.id,
      floor.elevation + (display === 'exploded' ? index * EXPLODE_GAP : 0),
    ]),
  )
}

/** Whether a floor is drawn (its plan and its entities); `elevations` by floor id. */
export function floorShown(
  floor: string,
  current: string | null,
  display: FloorDisplay,
  loaded: ReadonlySet<string>,
  elevations: ReadonlyMap<string, number> = new Map(),
): boolean {
  if (floor === current) return true
  if (display === 'current' || !loaded.has(floor)) return false
  if (display !== 'below') return true
  const [own, under] = [elevations.get(floor), current ? elevations.get(current) : undefined]
  return own !== undefined && under !== undefined && own < under
}
