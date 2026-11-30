/**
 * A wall's side and end faces pulled in the 3D editor (iteration 19): a straight segment
 * moved parallel to itself, the segments beside it keeping their direction; the wall made
 * thicker or thinner, its other face standing; an open end drawn out or back along its
 * segment. And where each is caught: the parallel faces of the walls nearby, the walls an
 * end meets. Pure math in site metres; the gesture is `connect.ts`'s.
 */

import type { SketchGeometry } from '@floormesh/contracts'
import type { EditorDocument, EditorItem } from './document'
import { closestOnSegment, distance, offsetPath, type Pt } from '../../core/editor/geometry'
import { bulgesOf, chordsOf, lineOf } from './arcs'
import { setVertex } from './shapes'

/** A wall's faces as built: its thickness, and how far its left and right faces stand from
 * its line as drawn. */
export interface WallFaces {
  thickness: number
  offsets: readonly [number, number]
}

/** Metres a moved face or a drawn-out end goes by, as a pulled top. */
export const SIDE_STEP = 0.05

/** Metres a wall's thickness goes by. */
export const THICKNESS_STEP = 0.01

/** The thinnest a wall gets, metres. */
export const THINNEST = 0.01

/** Parallel: directions within this sine of one another (about a degree). */
const PARALLEL = 0.02

const round = (n: number) => Math.round(n * 1e4) / 1e4 + 0
const rounded = (p: Pt): Pt => [round(p[0]), round(p[1])]

/** A wall's segment's direction (unit) and its left normal; `null` for none, or an arc. */
export function segmentFrame(
  item: EditorItem,
  segment: number,
): { a: Pt; b: Pt; along: Pt; left: Pt } | null {
  const line = lineOf(item)
  if (!line || bulgesOf(item)?.[segment]) return null
  const n = line.points.length
  if (segment < 0 || segment >= (line.closed ? n : n - 1)) return null
  const a = line.points[segment]!
  const b = line.points[(segment + 1) % n]!
  const length = distance(a, b)
  if (length === 0) return null
  const along: Pt = [(b[0] - a[0]) / length, (b[1] - a[1]) / length]
  return { a, b, along, left: [-along[1], along[0]] }
}

/**
 * The wall with its straight segment `segment` moved `offset` metres to its left (to its
 * right when negative): each segment beside it keeps its direction, the corner sliding
 * along it (across, beside an arc or a segment in line, or at an open end). `null` for an
 * arc, or a move that folds a segment beside it.
 */
export function movedSegment(
  item: EditorItem,
  segment: number,
  offset: number,
): SketchGeometry | null {
  const frame = segmentFrame(item, segment)
  const line = lineOf(item)
  if (!frame || !line) return null
  const { points, closed } = line
  const n = points.length
  const bulges = bulgesOf(item)
  const shift = (p: Pt): Pt => [p[0] + frame.left[0] * offset, p[1] + frame.left[1] * offset]
  const [a2, b2] = [shift(frame.a), shift(frame.b)]
  /** Where the corner at `corner` goes: along the segment from `far` to it, if it can. */
  const slid = (corner: Pt, far: Pt | null, beside: number, moved: Pt): Pt | null => {
    if (!far || bulges?.[beside]) return moved
    const met = meet(far, corner, a2, b2)
    if (!met) return moved // in line with it: across
    const [dx, dy] = [corner[0] - far[0], corner[1] - far[1]]
    return (met[0] - far[0]) * dx + (met[1] - far[1]) * dy > 1e-9 ? met : null // folded
  }
  const before = closed || segment > 0 ? (segment - 1 + n) % n : null
  const after = closed || segment + 2 < n ? (segment + 1) % n : null
  const start = slid(frame.a, before === null ? null : points[before]!, before ?? -1, a2)
  const endIndex = (segment + 1) % n
  const end = slid(frame.b, after === null ? null : points[(endIndex + 1) % n]!, after ?? -1, b2)
  if (!start || !end) return null
  let geometry = setVertex(item.geometry, { ring: 0, index: segment }, rounded(start))
  geometry = setVertex(geometry, { ring: 0, index: endIndex }, rounded(end))
  return geometry
}

/**
 * The wall `delta` metres thicker (thinner when negative) on its `face`, the other face
 * standing where it was: its thickness, and its line moved when the wall stands on it (on
 * its axis, or on the face pulled). `null` below `THINNEST`, or for a wall with arcs whose
 * line would move.
 */
export function thickened(
  item: EditorItem,
  face: 'left' | 'right',
  delta: number,
  faces: WallFaces,
): { thickness: number; geometry: SketchGeometry } | null {
  const line = lineOf(item)
  const thickness = Math.round((faces.thickness + delta) * 1000) / 1000
  if (!line || thickness < THINNEST) return null
  // The faces along the left normal, the line at 0; the pulled one moves, the other stays.
  const [left, right] = faces.offsets
  const [l, r] = face === 'left' ? [left + delta, -right] : [left, -right - delta]
  const onAxis = Math.abs(left - right) < 1e-9
  const line2 = onAxis ? (l + r) / 2 : left === 0 ? l : r // the face it stands on, or between
  if (Math.abs(line2) < 1e-9) return { thickness, geometry: item.geometry }
  if (bulgesOf(item)) return null
  const moved = offsetPath(line.points, line2, line.closed).map((p) => rounded(p))
  const count = line.closed ? moved.length - 1 : moved.length
  if (count !== line.points.length) return null // a sharp corner bevelled: a vertex more
  const geometry: SketchGeometry = line.closed
    ? ({
        type: 'Polygon',
        coordinates: [moved.slice(0, line.points.length).concat([moved[0]!])],
      } as never)
    : ({ type: 'LineString', coordinates: moved } as never)
  return { thickness, geometry }
}

/** The end of an open wall nearer `p`: its first point or its last. */
export function endNear(item: EditorItem, p: readonly number[]): 'start' | 'end' | null {
  const line = lineOf(item)
  if (!line || line.closed || line.points.length < 2) return null
  const [first, last] = [line.points[0]!, line.points[line.points.length - 1]!]
  const at: Pt = [p[0]!, p[1]!]
  return distance(at, first) <= distance(at, last) ? 'start' : 'end'
}

/** An open wall's `end` and the way out of it along its straight segment there (unit). */
export function endFrame(
  item: EditorItem,
  end: 'start' | 'end',
): { at: Pt; out: Pt; length: number } | null {
  const line = lineOf(item)
  if (!line || line.closed) return null
  const n = line.points.length
  const [at, from, segment] =
    end === 'start'
      ? [line.points[0]!, line.points[1]!, 0]
      : [line.points[n - 1]!, line.points[n - 2]!, n - 2]
  if (bulgesOf(item)?.[segment]) return null
  const length = distance(at, from)
  if (length === 0) return null
  return { at, out: [(at[0] - from[0]) / length, (at[1] - from[1]) / length], length }
}

/** The wall with its `end` drawn `delta` metres out along its segment (back when negative);
 * `null` when its segment there would be shorter than `SIDE_STEP`, or is an arc. */
export function extendedEnd(
  item: EditorItem,
  end: 'start' | 'end',
  delta: number,
): SketchGeometry | null {
  const frame = endFrame(item, end)
  if (!frame || frame.length + delta < SIDE_STEP) return null
  const to: Pt = [
    round(frame.at[0] + frame.out[0] * delta),
    round(frame.at[1] + frame.out[1] * delta),
  ]
  const index = end === 'start' ? 0 : lineOf(item)!.points.length - 1
  return setVertex(item.geometry, { ring: 0, index }, to)
}

/**
 * How far (metres along `out`, the pulled face's outward normal) the face of `segment` on
 * `face` would go to line up with a face parallel to it: of the walls of `document`, this
 * one's other segments too, as `faces` builds each.
 */
export function faceCatches(
  document: EditorDocument,
  item: EditorItem,
  segment: number,
  face: 'left' | 'right',
  faces: (wall: EditorItem) => WallFaces,
): number[] {
  const frame = segmentFrame(item, segment)
  if (!frame) return []
  const own = faces(item).offsets
  const out: Pt = face === 'left' ? frame.left : [-frame.left[0], -frame.left[1]]
  const reach = face === 'left' ? own[0] : own[1]
  const at: Pt = [frame.a[0] + out[0] * reach, frame.a[1] + out[1] * reach]
  const found: number[] = []
  for (const id of document.ids()) {
    const wall = document.get(id)
    if (!wall || wall.properties.generator !== 'wall' || wall.geometry.type === 'Point') continue
    const [left, right] = faces(wall).offsets
    chordsOf(wall).forEach((chords, index) => {
      if (wall.id === item.id && index === segment) return
      for (const [c, d] of chords) {
        const length = distance(c, d)
        if (length === 0) continue
        const dir: Pt = [(d[0] - c[0]) / length, (d[1] - c[1]) / length]
        if (Math.abs(dir[0] * frame.along[1] - dir[1] * frame.along[0]) > PARALLEL) continue
        const normal: Pt = [-dir[1], dir[0]]
        for (const position of [left, -right]) {
          const p: Pt = [c[0] + normal[0] * position, c[1] + normal[1] * position]
          const away = round((p[0] - at[0]) * out[0] + (p[1] - at[1]) * out[1])
          if (Math.abs(away) > 1e-6 && !found.includes(away)) found.push(away)
        }
      }
    })
  }
  return found
}

/**
 * How far (metres along the way out of `end`) the end would go to meet another wall of
 * `document`: its line, or a face of it, crossed within its length.
 */
export function endCatches(
  document: EditorDocument,
  item: EditorItem,
  end: 'start' | 'end',
  faces: (wall: EditorItem) => WallFaces,
): number[] {
  const frame = endFrame(item, end)
  if (!frame) return []
  const far: Pt = [frame.at[0] + frame.out[0], frame.at[1] + frame.out[1]]
  const found: number[] = []
  for (const id of document.ids()) {
    const wall = document.get(id)
    if (!wall || wall.id === item.id || wall.properties.generator !== 'wall') continue
    if (wall.geometry.type === 'Point') continue
    const [left, right] = faces(wall).offsets
    for (const [c, d] of chordsOf(wall).flat()) {
      const length = distance(c, d)
      if (length === 0) continue
      const normal: Pt = [-(d[1] - c[1]) / length, (d[0] - c[0]) / length]
      for (const position of [0, left, -right]) {
        const shift = (p: Pt): Pt => [p[0] + normal[0] * position, p[1] + normal[1] * position]
        const [p, q] = [shift(c), shift(d)]
        const met = meet(frame.at, far, p, q)
        if (!met || closestOnSegment(met, p, q).distance > 1e-6) continue
        const away = round(
          (met[0] - frame.at[0]) * frame.out[0] + (met[1] - frame.at[1]) * frame.out[1],
        )
        if (Math.abs(away) > 1e-6 && frame.length + away >= SIDE_STEP && !found.includes(away))
          found.push(away)
      }
    }
  }
  return found
}

/** Where the line through `p` and `q` meets the line through `r` and `s`; `null` if they
 * are parallel. */
function meet(p: Pt, q: Pt, r: Pt, s: Pt): Pt | null {
  const [dx, dy] = [q[0] - p[0], q[1] - p[1]]
  const [ex, ey] = [s[0] - r[0], s[1] - r[1]]
  const cross = dx * ey - dy * ex
  if (Math.abs(cross) < 1e-12 * Math.hypot(dx, dy) * Math.hypot(ex, ey)) return null
  const t = ((r[0] - p[0]) * ey - (r[1] - p[1]) * ex) / cross
  return [p[0] + dx * t, p[1] + dy * t]
}
