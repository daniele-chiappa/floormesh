/**
 * Arcs of walls (iteration 18, ADR-0062): a wall's segments may be arcs, their `bulges`
 * as DXF polylines keep them (the tangent of a quarter of the arc's angle, counter-clockwise
 * when positive, one a segment). They are drawn as the chords the build draws them as
 * (`floormesh.mapping.walls.arc_points`, `contracts/editing/arcs.json`).
 */

import type { SketchGeometry } from '@floormesh/contracts'
import type { EditorItem } from './document'
import { closestOnSegment, distance, type Pt } from '../../core/editor/geometry'
import { edges, type VertexPath } from './shapes'

/** Radians: chords span no more than this (5°)... */
export const ARC_STEP = Math.PI / 36
/** ...and stand no further than this from the arc (metres). */
export const ARC_SAGITTA = 0.01
const MAX_ARC_PIECES = 128

/** The points between `a` and `b` on the arc their `bulge` makes, as chords. */
export function arcPoints(a: Pt, b: Pt, bulge: number): Pt[] {
  const chord = Math.hypot(b[0] - a[0], b[1] - a[1])
  if (bulge === 0 || chord === 0) return []
  const theta = 4 * Math.atan(bulge)
  const radius = chord / (2 * Math.abs(Math.sin(theta / 2)))
  const sweep = Math.abs(theta)
  let pieces = Math.ceil(sweep / ARC_STEP)
  if (radius > ARC_SAGITTA)
    pieces = Math.max(pieces, Math.ceil(sweep / (2 * Math.acos(1 - ARC_SAGITTA / radius))))
  pieces = Math.min(MAX_ARC_PIECES, Math.max(1, pieces))
  // The centre, from the chord's middle along its left normal (right for a long arc).
  const offset = chord / (2 * Math.tan(theta / 2))
  const cx = (a[0] + b[0]) / 2 - ((b[1] - a[1]) / chord) * offset
  const cy = (a[1] + b[1]) / 2 + ((b[0] - a[0]) / chord) * offset
  const start = Math.atan2(a[1] - cy, a[0] - cx)
  const points: Pt[] = []
  for (let k = 1; k < pieces; k++) {
    const angle = start + (theta * k) / pieces
    points.push([cx + radius * Math.cos(angle), cy + radius * Math.sin(angle)])
  }
  return points
}

/** A line's points with its arcs (`bulges`, one a segment) drawn as chords. */
export function curved(
  points: readonly Pt[],
  bulges: readonly number[] | null,
  closed: boolean,
): Pt[] {
  if (!bulges || !bulges.some((b) => b !== 0)) return [...points]
  const result: Pt[] = []
  const n = points.length
  const segments = closed ? n : n - 1
  for (let i = 0; i < segments; i++) {
    const a = points[i]!
    const b = points[(i + 1) % n]!
    result.push(a)
    if (i < bulges.length) result.push(...arcPoints(a, b, bulges[i]!))
  }
  if (!closed) result.push(points[n - 1]!)
  return result
}

/** A value a segment of a line (its `heights`) for each chord `curved` draws, as the
 * build's `curved_values`. */
export function curvedValues<T>(
  values: readonly T[],
  points: readonly Pt[],
  bulges: readonly number[] | null,
  closed: boolean,
): T[] {
  if (!bulges || !bulges.some((b) => b !== 0)) return [...values]
  const result: T[] = []
  const n = points.length
  for (let i = 0; i < (closed ? n : n - 1); i++) {
    const chords = arcPoints(points[i]!, points[(i + 1) % n]!, bulges[i] ?? 0).length + 1
    for (let k = 0; k < chords; k++) result.push(values[i]!)
  }
  return result
}

/** A wall's segments as drawn, in order: each one's chords (one for a straight segment). */
export function chordsOf(item: EditorItem): [Pt, Pt][][] {
  const line = lineOf(item)
  if (!line) return []
  const bulges = bulgesOf(item)
  const { points, closed } = line
  const n = points.length
  const segments: [Pt, Pt][][] = []
  for (let i = 0; i < (closed ? n : n - 1); i++) {
    const a = points[i]!
    const b = points[(i + 1) % n]!
    const along = [a, ...arcPoints(a, b, bulges?.[i] ?? 0), b]
    segments.push(along.slice(1).map((q, k): [Pt, Pt] => [along[k]!, q]))
  }
  return segments
}

/** The segment of a wall a stretch of its line lies along (site metres; a run's, a chord of
 * an arc's); `null` for none. */
export function segmentAlong(
  item: EditorItem,
  along: readonly (readonly number[])[],
): number | null {
  const near = (p: readonly number[], [a, b]: [Pt, Pt]) =>
    distance(closestOnSegment([p[0]!, p[1]!], a, b).point, [p[0]!, p[1]!]) < 1e-3
  const index = chordsOf(item).findIndex((chords) =>
    chords.some((chord) => along.every((p) => near(p, chord))),
  )
  return index < 0 ? null : index
}

/** A wall's line: its outer ring's points (an outline without its closing one). */
export function lineOf(item: EditorItem): { points: Pt[]; closed: boolean } | null {
  const g = item.geometry
  if (g.type === 'LineString')
    return { points: g.coordinates.map((p) => [p[0], p[1]]), closed: false }
  if (g.type === 'Polygon')
    return { points: g.coordinates[0]!.slice(0, -1).map((p) => [p[0], p[1]]), closed: true }
  return null
}

/** A wall's bulges, one a segment of its line; `null` for none, or not one a segment. */
export function bulgesOf(item: EditorItem): number[] | null {
  const given = item.properties.bulges
  const line = lineOf(item)
  if (!Array.isArray(given) || !line || item.properties.generator !== 'wall') return null
  const segments = line.closed ? line.points.length : line.points.length - 1
  if (given.length !== segments || !given.every((b) => typeof b === 'number' && Number.isFinite(b)))
    return null
  return given.some((b) => b !== 0) ? (given as number[]) : null
}

/** An item as drawn: a wall's arcs as chords; anything else as it is. */
export function curvedGeometry(item: EditorItem): SketchGeometry {
  const bulges = bulgesOf(item)
  const line = lineOf(item)
  if (!bulges || !line) return item.geometry
  const points = curved(line.points, bulges, line.closed)
  if (!line.closed) return { type: 'LineString', coordinates: points as never }
  const g = item.geometry as SketchGeometry & { type: 'Polygon' }
  return {
    type: 'Polygon',
    coordinates: [[...points, points[0]!], ...g.coordinates.slice(1)] as never,
  }
}

/** The middle of the arc from `a` to `b`: the chord's for no bulge. */
export function arcMiddle(a: Pt, b: Pt, bulge: number): Pt {
  const middle: Pt = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
  const chord = distance(a, b)
  if (bulge === 0 || chord === 0) return middle
  // The sagitta, to the chord's right for a counter-clockwise arc.
  const sagitta = (bulge * chord) / 2
  return [
    middle[0] + ((b[1] - a[1]) / chord) * sagitta,
    middle[1] - ((b[0] - a[0]) / chord) * sagitta,
  ]
}

/** The bulge of the arc from `a` through `p` to `b`; none when `p` is on the chord. */
export function bulgeThrough(a: Pt, p: Pt, b: Pt): number {
  const chord = distance(a, b)
  if (chord === 0) return 0
  // How far `p` is from the chord, to its right: the sagitta when `p` is the arc's middle.
  const right = ((b[0] - a[0]) * (a[1] - p[1]) - (b[1] - a[1]) * (a[0] - p[0])) / chord
  if (Math.abs(right) < chord * 1e-3) return 0
  return round((2 * right) / chord)
}

/** The bulge of the arc leaving `a` along `direction` and ending at `b`. */
export function tangentBulge(a: Pt, direction: Pt, b: Pt): number {
  const chord: Pt = [b[0] - a[0], b[1] - a[1]]
  if (Math.hypot(chord[0], chord[1]) === 0) return 0
  // The angle from the tangent to the chord is half the arc's: a quarter is the bulge's.
  const half = Math.atan2(
    direction[0] * chord[1] - direction[1] * chord[0],
    direction[0] * chord[0] + direction[1] * chord[1],
  )
  return Math.abs(half) < 1e-6 ? 0 : round(Math.tan(half / 2))
}

/** The direction an arc (or a straight segment) arrives at `b` along. */
export function endTangent(a: Pt, b: Pt, bulge: number): Pt {
  const chord = distance(a, b)
  if (chord === 0) return [1, 0]
  const along: Pt = [(b[0] - a[0]) / chord, (b[1] - a[1]) / chord]
  const turn = 2 * Math.atan(bulge) // half the arc's angle: the chord to the end's tangent
  const cos = Math.cos(turn)
  const sin = Math.sin(turn)
  return [along[0] * cos - along[1] * sin, along[0] * sin + along[1] * cos]
}

/** An arc's length; a straight segment's for no bulge. */
export function arcLength(a: Pt, b: Pt, bulge: number): number {
  const chord = distance(a, b)
  if (bulge === 0 || chord === 0) return chord
  const theta = 4 * Math.atan(bulge)
  return (chord / (2 * Math.abs(Math.sin(theta / 2)))) * Math.abs(theta)
}

/** Bulges kept to a millionth, as sketches keep numbers. */
const round = (n: number) => Math.round(n * 1e6) / 1e6 + 0

/** The middle handles of an item's segments: on the arc for a wall's arcs. `segment` is the
 * segment of a wall's line (its outer ring), `null` for an inner ring's; `path` is where a
 * vertex goes in when one is dragged out. */
export function itemMidpoints(
  item: EditorItem,
): { path: VertexPath; point: Pt; segment: number | null }[] {
  const bulges = bulgesOf(item)
  let segment = 0
  return edges(item.geometry).map((edge) => {
    const outer = edge.path.ring === 0
    const bulge = outer && bulges ? (bulges[segment] ?? 0) : 0
    const handle = {
      path: edge.path,
      point: arcMiddle(edge.a, edge.b, bulge),
      segment: outer ? segment : null,
    }
    if (outer) segment++
    return handle
  })
}

/**
 * Where `p` cuts the arc from `a` to `b`: its nearest point on it, and the bulges of the
 * arc's two parts. For a straight segment, the nearest point on it, and two straight parts.
 */
export function arcCut(
  a: Pt,
  b: Pt,
  bulge: number,
  p: Pt,
): { point: Pt; first: number; second: number } {
  const chord = distance(a, b)
  if (bulge === 0 || chord === 0)
    return { point: closestOnSegment(p, a, b).point, first: 0, second: 0 }
  const theta = 4 * Math.atan(bulge)
  const radius = chord / (2 * Math.abs(Math.sin(theta / 2)))
  const offset = chord / (2 * Math.tan(theta / 2))
  const cx = (a[0] + b[0]) / 2 - ((b[1] - a[1]) / chord) * offset
  const cy = (a[1] + b[1]) / 2 + ((b[0] - a[0]) / chord) * offset
  const start = Math.atan2(a[1] - cy, a[0] - cx)
  // How far round from `a`, the way the arc turns, clamped to the arc.
  let along = Math.atan2(p[1] - cy, p[0] - cx) - start
  const turn = 2 * Math.PI
  if (theta > 0) along = ((along % turn) + turn) % turn
  else along = -(((-along % turn) + turn) % turn)
  if (Math.abs(along) > Math.abs(theta))
    along = Math.abs(along) - Math.abs(theta) < turn - Math.abs(along) ? theta : 0
  return {
    point: [cx + radius * Math.cos(start + along), cy + radius * Math.sin(start + along)],
    first: round(Math.tan(along / 4)),
    second: round(Math.tan((theta - along) / 4)),
  }
}
