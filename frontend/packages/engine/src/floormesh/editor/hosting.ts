/**
 * Doors, gates and windows on walls (ADR-0062): placed on a wall's segment at a standard
 * width, and kept there as the wall changes.
 *
 * An opening names its wall in `wall`. When the wall moves, stretches or turns, the opening
 * keeps its distance from its segment's start, its distance from the line (on the wall's
 * axis) and its front, within the segment; when the wall goes, its openings go with it. The
 * same as `floormesh.editing.openings`, checked by shared cases
 * (`contracts/editing/openings.json`).
 */

import { closestOnSegment, type Pt } from '../../core/editor/geometry'
import type { EditorDocument, EditorItem } from './document'
import { segmentsOf } from './dimensions'

export const OPENING_GENERATORS = ['door', 'gate', 'sectional-door', 'window'] as const
export type OpeningGenerator = (typeof OPENING_GENERATORS)[number]

/** The widths an opening snaps to, by kind (`Alt` lets it be any). */
export const STANDARD_WIDTHS: Record<OpeningGenerator, readonly number[]> = {
  door: [0.8, 0.9, 1, 1.2, 1.6],
  gate: [3, 4, 5],
  'sectional-door': [3, 4, 5],
  window: [0.6, 0.8, 1, 1.2, 1.4, 1.6, 1.8],
}

export const isOpening = (item: EditorItem | undefined): boolean =>
  (OPENING_GENERATORS as readonly string[]).includes(item?.properties.generator ?? '')

/** The standard width of its kind nearest `width`; `width` for a kind without. */
export function standardWidth(generator: string, width: number): number {
  const widths = STANDARD_WIDTHS[generator as OpeningGenerator]
  if (!widths) return width
  return widths.reduce((best, w) => (Math.abs(w - width) < Math.abs(best - width) ? w : best))
}

/** Where an opening sits on its wall. */
export interface Hosted {
  /** The wall's segment, from 0. */
  segment: number
  /** Metres from the segment's start to the opening's middle, along it. */
  along: number
  /** Metres from the segment's line to the opening's middle, to its left. */
  offset: number
  /** Whether the opening runs the segment's way (its front then on the segment's right). */
  forward: boolean
}

/** Where `opening` (a line from jamb to jamb) sits on `wall`: on its nearest segment. */
export function hostedOn(opening: EditorItem, wall: EditorItem): Hosted | null {
  const jambs = jambsOf(opening)
  if (!jambs) return null
  const [a, b] = jambs
  const middle: Pt = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
  let best: { segment: number; d: number } | null = null
  segmentsOf(wall).forEach((s, segment) => {
    const d = closestOnSegment(middle, s.a, s.b).distance
    if (!best || d < best.d) best = { segment, d }
  })
  const found = best as { segment: number; d: number } | null
  if (!found) return null
  const s = segmentsOf(wall)[found.segment]!
  const length = Math.hypot(s.b[0] - s.a[0], s.b[1] - s.a[1])
  if (length === 0) return null
  const ux = (s.b[0] - s.a[0]) / length
  const uy = (s.b[1] - s.a[1]) / length
  const dx = middle[0] - s.a[0]
  const dy = middle[1] - s.a[1]
  return {
    segment: found.segment,
    along: dx * ux + dy * uy,
    offset: ux * dy - uy * dx,
    forward: (b[0] - a[0]) * ux + (b[1] - a[1]) * uy >= 0,
  }
}

/** An opening `width` wide where `hosted` says on `wall`, within its segment: its jambs. */
export function placedOn(wall: EditorItem, hosted: Hosted, width: number): [Pt, Pt] | null {
  const s = segmentsOf(wall)[hosted.segment]
  if (!s) return null
  const length = Math.hypot(s.b[0] - s.a[0], s.b[1] - s.a[1])
  if (length === 0) return null
  const ux = (s.b[0] - s.a[0]) / length
  const uy = (s.b[1] - s.a[1]) / length
  const along =
    length >= width ? Math.min(Math.max(hosted.along, width / 2), length - width / 2) : length / 2
  const mx = s.a[0] + ux * along - uy * hosted.offset
  const my = s.a[1] + uy * along + ux * hosted.offset
  const half = ((hosted.forward ? 1 : -1) * width) / 2
  return [
    [round(mx - ux * half), round(my - uy * half)],
    [round(mx + ux * half), round(my + uy * half)],
  ]
}

/** The openings of `walls` moved with them, from as they were (`before`) to as they are
 * (`after`); those in `skip` (moved with them already) stay as they are. */
export function followed(
  document: EditorDocument,
  before: ReadonlyMap<string, EditorItem>,
  after: ReadonlyMap<string, EditorItem>,
  skip: ReadonlySet<string> = new Set(),
): EditorItem[] {
  const moved: EditorItem[] = []
  for (const id of document.ids()) {
    const opening = document.get(id)!
    const host = opening.properties.wall
    if (skip.has(id) || !isOpening(opening) || typeof host !== 'string') continue
    const was = before.get(host)
    const now = after.get(host)
    if (!was || !now || was.geometry === now.geometry) continue
    const jambs = jambsOf(opening)
    const hosted = hostedOn(opening, was)
    if (!jambs || !hosted) continue
    const width = Math.hypot(jambs[1][0] - jambs[0][0], jambs[1][1] - jambs[0][1])
    const placed = placedOn(now, hosted, width)
    if (!placed) continue
    moved.push({ ...opening, geometry: { type: 'LineString', coordinates: placed as never } })
  }
  return moved
}

/** The openings `walls` host: they go with them. */
export function hostedBy(document: EditorDocument, walls: readonly string[]): string[] {
  const hosts = new Set(walls)
  return document.ids().filter((id) => {
    const item = document.get(id)!
    return isOpening(item) && hosts.has(item.properties.wall as string) && !hosts.has(id)
  })
}

/** An opening's jambs: the ends of its line; `null` for a point. */
export function jambsOf(opening: EditorItem): [Pt, Pt] | null {
  if (opening.geometry.type !== 'LineString') return null
  const points = opening.geometry.coordinates
  if (points.length < 2) return null
  const [a, b] = [points[0]!, points[points.length - 1]!]
  return [
    [a[0], a[1]],
    [b[0], b[1]],
  ]
}

/** To a tenth of a millimetre, as the walls' corners. */
const round = (n: number) => Math.round(n * 1e4) / 1e4 + 0

/** An opening's distances as dimensions (`OverlayLabel.dimension`): from its segment's start
 * to its first jamb (`BEFORE`), from its last jamb to the segment's end (`AFTER`). */
export const BEFORE = -1
export const AFTER = -2

/** An opening's distances from its wall's segment's corners, and where to show them. */
export function distancesOf(
  opening: EditorItem,
  wall: EditorItem,
): { before: number; after: number; atBefore: Pt; atAfter: Pt } | null {
  const hosted = hostedOn(opening, wall)
  const jambs = jambsOf(opening)
  const s = hosted ? segmentsOf(wall)[hosted.segment] : undefined
  if (!hosted || !jambs || !s) return null
  const length = Math.hypot(s.b[0] - s.a[0], s.b[1] - s.a[1])
  const ux = (s.b[0] - s.a[0]) / length
  const uy = (s.b[1] - s.a[1]) / length
  const width = Math.hypot(jambs[1][0] - jambs[0][0], jambs[1][1] - jambs[0][1])
  const before = hosted.along - width / 2
  const after = length - hosted.along - width / 2
  const at = (t: number): Pt => [
    s.a[0] + ux * t - uy * hosted.offset,
    s.a[1] + uy * t + ux * hosted.offset,
  ]
  return { before, after, atBefore: at(before / 2), atAfter: at(length - after / 2) }
}

/** The opening `metres` from its segment's start (`BEFORE`) or end (`AFTER`), within it. */
export function atDistance(
  opening: EditorItem,
  wall: EditorItem,
  end: typeof BEFORE | typeof AFTER,
  metres: number,
): EditorItem | null {
  const hosted = hostedOn(opening, wall)
  const jambs = jambsOf(opening)
  const s = hosted ? segmentsOf(wall)[hosted.segment] : undefined
  if (!hosted || !jambs || !s) return null
  const length = Math.hypot(s.b[0] - s.a[0], s.b[1] - s.a[1])
  const width = Math.hypot(jambs[1][0] - jambs[0][0], jambs[1][1] - jambs[0][1])
  const along = end === BEFORE ? metres + width / 2 : length - metres - width / 2
  const placed = placedOn(wall, { ...hosted, along }, width)
  return placed
    ? { ...opening, geometry: { type: 'LineString', coordinates: placed as never } }
    : null
}

/** An opening slid along its wall from where it was (`hosted`) by `shift` metres, within
 * its segment. */
export function slid(
  wall: EditorItem,
  opening: EditorItem,
  hosted: Hosted,
  shift: number,
): EditorItem | null {
  const jambs = jambsOf(opening)
  if (!jambs) return null
  const width = Math.hypot(jambs[1][0] - jambs[0][0], jambs[1][1] - jambs[0][1])
  const placed = placedOn(wall, { ...hosted, along: hosted.along + shift }, width)
  return placed
    ? { ...opening, geometry: { type: 'LineString', coordinates: placed as never } }
    : null
}

/**
 * An opening with one jamb (`moving`, 0 or 1) dragged towards `p`, the other kept: its width
 * a standard one of its kind unless `free`, within the segment, its front where it was.
 */
export function widened(
  wall: EditorItem,
  opening: EditorItem,
  moving: 0 | 1,
  p: Pt,
  free: boolean,
): EditorItem | null {
  const hosted = hostedOn(opening, wall)
  const jambs = jambsOf(opening)
  const s = hosted ? segmentsOf(wall)[hosted.segment] : undefined
  if (!hosted || !jambs || !s) return null
  const length = Math.hypot(s.b[0] - s.a[0], s.b[1] - s.a[1])
  const ux = (s.b[0] - s.a[0]) / length
  const uy = (s.b[1] - s.a[1]) / length
  const fixed = jambs[moving === 0 ? 1 : 0]
  // Along the segment: the fixed jamb, and the pointer.
  const at = (q: Pt) => (q[0] - s.a[0]) * ux + (q[1] - s.a[1]) * uy
  const from = at(fixed)
  const to = Math.min(Math.max(at(p), 0), length)
  const reach = Math.abs(to - from)
  const generator = opening.properties.generator ?? ''
  let width = free ? reach : standardWidth(generator, reach)
  width = Math.max(0.3, Math.min(width, to >= from ? length - from : from))
  const direction = to >= from ? 1 : -1
  const middle = from + (direction * width) / 2
  const placed = placedOn(wall, { ...hosted, along: middle }, width)
  if (!placed) return null
  return { ...opening, geometry: { type: 'LineString', coordinates: placed as never } }
}
