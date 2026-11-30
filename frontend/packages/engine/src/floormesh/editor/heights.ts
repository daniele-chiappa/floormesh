/**
 * A wall's segments of their own heights (iteration 19): `heights`, one a segment of its
 * line as its `bulges` (the closing one too), each `null` (the wall's height) or metres above
 * its base, as the build reads them. A run of the wall is as high as its segment, and the
 * taller turns the corners it meets (`walls.ts`).
 */

import type { EditorItem } from './document'

export type SegmentHeights = (number | null)[]

/** How many segments a wall's line has: its outline's, the closing one too. */
export function segmentCount(item: EditorItem): number | null {
  const g = item.geometry
  if (g.type === 'LineString') return g.coordinates.length - 1
  if (g.type === 'Polygon') return g.coordinates[0]!.length - 1
  return null
}

/** A wall's heights, one a segment; `null` for none said, or not one a segment of metres. */
export function heightsOf(item: EditorItem): SegmentHeights | null {
  const given = item.properties.heights
  if (!Array.isArray(given) || item.properties.generator !== 'wall') return null
  if (given.length !== segmentCount(item)) return null
  const metres = (h: unknown) => typeof h === 'number' && Number.isFinite(h) && h > 0
  if (!given.every((h) => h === null || metres(h))) return null
  return given.some((h) => h !== null) ? (given as SegmentHeights) : null
}

/** Heights as a wall keeps them: none when no segment says its own. */
export function keptHeights(heights: SegmentHeights): SegmentHeights | undefined {
  return heights.some((h) => h !== null) ? heights : undefined
}

/** What two segments made one keep: the taller's height, `null` standing for `own`, the
 * wall's; the first's when they are as high. */
export function tallerOf(a: number | null, b: number | null, own: number): number | null {
  return (b ?? own) > (a ?? own) ? b : a
}
