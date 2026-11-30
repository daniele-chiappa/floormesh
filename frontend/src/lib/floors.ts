/**
 * A draft's floors as the map's page and the editor show them, and a floor added to it:
 * its id made from the map's, its elevation above the top floor, and a first sketch, a
 * floor as large as the lowest one's.
 */
import type { DraftInfo } from '@floormesh/contracts'

import { editFloors, fetchMapScene, saveSketch } from '@/api/maps'
import { floorSketch } from '@/lib/documents'

/** Metres a storey takes when the floor under says no height (as the server does). */
export const STOREY = 3
/** A first floor's size when there is no floor under to take it from. */
const SIZE = { width: 50, depth: 30 }

export interface FloorRow {
  id: string
  name: string | null
  elevation: number
  /** Its own storey height, if it says. */
  height: number | null
  /** Its sources' files, its sketch among them. */
  sources: string[]
}

const number = (value: unknown, fallback: number) =>
  typeof value === 'number' && Number.isFinite(value) ? value : fallback

/** The manifest's floors, from the lowest. */
export function floorsOf(manifest: unknown): FloorRow[] {
  const floors = (manifest as { floors?: unknown } | null)?.floors
  if (!Array.isArray(floors)) return []
  return floors
    .filter((f): f is Record<string, unknown> => !!f && typeof f === 'object' && 'id' in f)
    .map((f) => ({
      id: String(f.id),
      name: typeof f.name === 'string' && f.name ? f.name : null,
      elevation: number(f.elevation, 0),
      height: typeof f.height === 'number' ? f.height : null,
      sources: Array.isArray(f.sources)
        ? f.sources.flatMap((s) =>
            s && typeof s === 'object' && typeof (s as { file?: unknown }).file === 'string'
              ? [(s as { file: string }).file]
              : [],
          )
        : [],
    }))
    .sort((a, b) => a.elevation - b.elevation)
}

/** A floor's sketch in the draft's files. */
export const sketchOf = (floor: string) => `sketch/${floor}.geojson`

/** `slug-1`, `slug-2`…: the first that is not a floor of the map. */
export function nextFloorId(slug: string, taken: readonly string[]): string {
  const base = slug.slice(0, 120)
  for (let n = 1; ; n++) if (!taken.includes(`${base}-${n}`)) return `${base}-${n}`
}

/** Right above the top floor: its elevation and its storey's height. */
export function proposedElevation(floors: readonly FloorRow[]): number {
  const top = floors[floors.length - 1]
  return top ? Math.round((top.elevation + (top.height ?? STOREY)) * 100) / 100 : 0
}

/**
 * A floor added to the draft, then its first sketch: a floor covering what the lowest floor
 * covers (its draft's scene), or 50 × 30 m. Two revisions of the draft; the answer is the
 * second.
 */
export async function addFloor(
  slug: string,
  floors: readonly FloorRow[],
  fields: { name: string; elevation: number },
  etag: string | null,
): Promise<{ floor: string; draft: DraftInfo }> {
  const id = nextFloorId(
    slug,
    floors.map((f) => f.id),
  )
  const changed = await editFloors(slug, { add: [{ id, ...fields }] }, etag)
  const lowest = floors[0]
  const bounds = lowest
    ? ((await fetchMapScene(slug, lowest.id, true).catch(() => null))?.bounds ?? null)
    : null
  const [x, y] = bounds?.min ?? [0, 0]
  const width = bounds ? bounds.max[0] - x : SIZE.width
  const depth = bounds ? bounds.max[1] - y : SIZE.depth
  const sketch = floorSketch({
    id,
    elevation: fields.elevation,
    x,
    y,
    width: width > 0 ? width : SIZE.width,
    depth: depth > 0 ? depth : SIZE.depth,
  })
  const draft = await saveSketch(slug, id, sketch, changed.draft.etag)
  return { floor: id, draft }
}
