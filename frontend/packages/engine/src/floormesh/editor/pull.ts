/**
 * A wall's top pulled up or down in the 3D editor (iteration 19): a segment's height, or
 * with Shift the whole wall's, rounded to `PULL_STEP` and caught by the tops nearby (the
 * floor above, the wall's height, its other segments', the walls it meets). Pure math, in
 * site metres; the gesture is `connect.ts`'s.
 */

import type { EditorDocument, EditorItem } from './document'
import { closestOnSegment, distance, type Pt } from '../../core/editor/geometry'
import { chordsOf } from './arcs'
import { heightsOf, keptHeights, segmentCount } from './heights'
import { texts } from '../texts'

/** Metres a pulled height goes by, as the vertical handles'. */
export const PULL_STEP = 0.05

/** The lowest a pulled wall or segment stands, metres. */
export const PULL_MIN = 0.1

/** Metres from a segment within which another wall meets it, its top a catch. */
const MEETING = 0.5

/** A wall as built: its height above its base, and whether it is the floor above's. */
export interface BuiltWall {
  height: number
  upToStorey: boolean
}

/** A height a pulled top is caught by: metres above the floor, and what it is. */
export interface TopCatch {
  top: number
  what: string
}

/** A pulled height, metres above the wall's base: to `PULL_STEP`, and no lower than
 * `PULL_MIN`. */
export function steppedHeight(height: number): number {
  return Math.max(PULL_MIN, Math.round(height / PULL_STEP) * PULL_STEP)
}

/**
 * What the top of segment `segment` of `wall` (or, `whole`, of the whole wall) is caught by:
 * the floor above, the wall's own height, its other segments' tops, the tops of the walls
 * that come within half a metre of it. Metres above the floor, each once.
 */
export function topCatches(
  document: EditorDocument,
  wall: EditorItem,
  segment: number,
  whole: boolean,
  built: (item: EditorItem) => BuiltWall,
  storey: number | null,
): TopCatch[] {
  const base = wallBase(wall)
  const own = built(wall).height
  const found: TopCatch[] = []
  const add = (top: number, what: string) => {
    if (top > base && !found.some((c) => Math.abs(c.top - top) < 1e-6)) found.push({ top, what })
  }
  if (storey !== null) add(storey, texts().floorAbove())
  if (!whole) {
    add(base + own, texts().theWall())
    heightsOf(wall)?.forEach((h, n) => {
      if (h !== null && n !== segment) add(base + h, texts().segment(n + 1))
    })
  }
  const along = whole ? chordsOf(wall).flat() : (chordsOf(wall)[segment] ?? [])
  for (const id of document.ids()) {
    const other = document.get(id)
    if (!other || other.id === wall.id || other.properties.generator !== 'wall') continue
    if (!meets(other, along)) continue
    const otherBase = wallBase(other)
    const name = String(other.properties.id ?? other.id)
    add(otherBase + built(other).height, name)
    for (const h of heightsOf(other) ?? []) if (h !== null) add(otherBase + h, name)
  }
  return found
}

/**
 * The properties a pulled top sets: the segment's own height (`null` when it is the wall's,
 * `heights` gone when no segment has one), or with `whole` the wall's one height, its
 * segments' and the floor above's left.
 */
export function pulledTop(
  wall: EditorItem,
  segment: number,
  height: number,
  whole: boolean,
  built: BuiltWall,
): Record<string, unknown> {
  if (whole) {
    const leaves = built.upToStorey || wall.properties.to_storey === true
    return { height, heights: undefined, ...(leaves ? { to_storey: false } : {}) }
  }
  const next = [...(heightsOf(wall) ?? Array.from({ length: segmentCount(wall) ?? 0 }, () => null))]
  next[segment] = Math.abs(height - built.height) < 1e-6 ? null : height
  return { heights: keptHeights(next) }
}

/** Metres a wall stands above the floor (`base_z`). */
export function wallBase(item: EditorItem): number {
  const z = Number(item.properties.base_z)
  return Number.isFinite(z) && z > 0 ? z : 0
}

/** Whether a wall's line comes within `MEETING` of a segment's chords. */
function meets(other: EditorItem, chords: readonly (readonly [Pt, Pt])[]): boolean {
  for (const [c, d] of chordsOf(other).flat())
    for (const [a, b] of chords) if (segmentsDistance(a, b, c, d) <= MEETING) return true
  return false
}

function segmentsDistance(a: Pt, b: Pt, c: Pt, d: Pt): number {
  const crossing = (p: Pt, q: Pt, r: Pt) =>
    (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
  const [d1, d2, d3, d4] = [
    crossing(a, b, c),
    crossing(a, b, d),
    crossing(c, d, a),
    crossing(c, d, b),
  ]
  if (d1 * d2 < 0 && d3 * d4 < 0) return 0
  const to = (p: Pt, s: Pt, e: Pt) => distance(p, closestOnSegment(p, s, e).point)
  return Math.min(to(a, c, d), to(b, c, d), to(c, a, b), to(d, a, b))
}
