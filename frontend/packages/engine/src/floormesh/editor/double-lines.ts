/**
 * Walls from a drawing's double lines (ADR-0062): CAD draws a wall as its two faces.
 *
 * The straight segments of the elements chosen pair up when they are parallel (within a
 * degree), `minimum` to `maximum` apart, and run alongside each other: the nearest pairs
 * first, each segment along the stretch no nearer one took (a face broken where another wall
 * meets it). A pair's stretch is a wall: its axis halfway between the lines, as thick as
 * they are apart. Each wall's ends then reach the axis of the wall they meet within its half
 * thickness, so that corners and T junctions meet; the walls join (`join`). Elements none
 * of whose segments found a pair are said. The same steps and arithmetic as
 * `floormesh.editing.double_lines` (`contracts/editing/double-lines.json`).
 */

import type { SketchGeometry, SketchProperties } from '@floormesh/contracts'
import type { Pt } from '../../core/editor/geometry'
import type { EditorItem } from './document'

export const DOUBLE_MINIMUM = 0.05
export const DOUBLE_MAXIMUM = 0.6
const SIN_PARALLEL = Math.sin((1 * Math.PI) / 180)
/** Metres: the shortest stretch of wall a pair makes; shorter ones are frames and jambs. */
const MIN_RUN = 0.2
/** Metres a wall's end may fall short of, or beyond, the axis it reaches. */
const SLACK = 0.05
const EPS = 1e-9
const MAX_ID = 128

interface Segment {
  element: string
  ax: number
  ay: number
  ux: number
  uy: number
  length: number
}

interface Piece {
  elements: [string, string]
  ax: number
  ay: number
  ux: number
  uy: number
  length: number
  thickness: number
  ends: Pt[]
}

export interface DoubleLines {
  walls: EditorItem[]
  /** The elements that made walls: hidden once converted. */
  used: string[]
  /** The elements none of whose segments found a pair. */
  unpaired: string[]
}

export interface DoubleLineOptions {
  minimum?: number
  maximum?: number
  height?: number
}

/** The walls the elements' double lines make, `minimum` to `maximum` thick. */
export function doubleLineWalls(
  elements: readonly { id: string; geometry: SketchGeometry }[],
  options: DoubleLineOptions = {},
): DoubleLines {
  const minimum = options.minimum ?? DOUBLE_MINIMUM
  const maximum = options.maximum ?? DOUBLE_MAXIMUM
  const segments = segmentsOf(elements)
  const candidates: [number, number, number, number][] = []
  const longest = segments.reduce((most, s) => Math.max(most, s.length), 0)
  const margin = maximum + longest * SIN_PARALLEL + SLACK
  const boxes = segments.map((s): Box => [
    s.ax,
    s.ay,
    s.ax + s.ux * s.length,
    s.ay + s.uy * s.length,
  ])
  for (const [i, j] of near(boxes, margin)) {
    const found = alongside(segments[i]!, segments[j]!)
    if (!found) continue
    const [distance, low, high] = found
    if (distance >= minimum - EPS && distance <= maximum + EPS && high - low >= MIN_RUN)
      candidates.push([distance, low - high, i, j])
  }
  candidates.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2] || a[3] - b[3])
  const covered: Pt[][] = segments.map(() => [])
  const pieces: Piece[] = []
  for (const [distance, , i, j] of candidates) {
    const s = segments[i]!
    const t = segments[j]!
    const [, low, high] = alongside(s, t)!
    // The stretch on `t`, along `s`: t's own measure is k0 + k1 x.
    const k0 = (s.ax - t.ax) * t.ux + (s.ay - t.ay) * t.uy
    const k1 = s.ux * t.ux + s.uy * t.uy
    let free = minus([[low, high]], covered[i]!)
    free = minus(
      free,
      covered[j]!.map(([c0, c1]): Pt => [(c0 - k0) / k1, (c1 - k0) / k1]),
    )
    for (const [a, b] of free) {
      if (b - a < MIN_RUN) continue
      covered[i]!.push([a, b])
      covered[j]!.push([k0 + k1 * a, k0 + k1 * b])
      const nx = -s.uy
      const ny = s.ux
      // Halfway between the lines: s's line moved by half the distance towards t's.
      const mx =
        (t.ax + (t.ux * t.length) / 2 - s.ax) * nx + (t.ay + (t.uy * t.length) / 2 - s.ay) * ny
      const shift = mx / 2
      pieces.push({
        elements: [s.element, t.element],
        ax: s.ax + s.ux * a + nx * shift,
        ay: s.ay + s.uy * a + ny * shift,
        ux: s.ux,
        uy: s.uy,
        length: b - a,
        thickness: distance,
        ends: [],
      })
    }
  }
  // Each end reaches no further than the half thicknesses and the slack beyond the others.
  const around: number[][] = pieces.map(() => [])
  const pieceBoxes = pieces.map((p): Box => [
    p.ax,
    p.ay,
    p.ax + p.ux * p.length,
    p.ay + p.uy * p.length,
  ])
  for (const [i, j] of near(pieceBoxes, 2 * maximum + 2 * SLACK)) {
    around[i]!.push(j)
    around[j]!.push(i)
  }
  const ends = pieces.map((piece, n) => {
    const others = [...around[n]!].sort((a, b) => a - b).map((k) => pieces[k]!)
    return [reach(piece, 0, others), reach(piece, 1, others)]
  })
  pieces.forEach((piece, n) => (piece.ends = ends[n]!))
  const made = (e: string) => pieces.some((p) => p.elements.includes(e))
  return {
    walls: wallsOf(pieces, options.height ?? 3),
    used: elements.map((e) => e.id).filter(made),
    unpaired: [...new Set(segments.map((s) => s.element))].filter((e) => !made(e)),
  }
}

type Box = [number, number, number, number]

/**
 * The pairs of segments whose boxes, `margin` wider, may meet: those of a grid's cells in
 * common, in order. Only these can pair up: every pair a full search finds is among them.
 */
function near(boxes: readonly Box[], margin: number): [number, number][] {
  const size = Math.max(2 * margin, 1)
  const cells = new Map<string, number[]>()
  boxes.forEach(([x0, y0, x1, y1], n) => {
    const cx0 = Math.floor((Math.min(x0, x1) - margin) / size)
    const cx1 = Math.floor((Math.max(x0, x1) + margin) / size)
    const cy0 = Math.floor((Math.min(y0, y1) - margin) / size)
    const cy1 = Math.floor((Math.max(y0, y1) + margin) / size)
    for (let cx = cx0; cx <= cx1; cx++)
      for (let cy = cy0; cy <= cy1; cy++) {
        const key = `${cx},${cy}`
        const members = cells.get(key)
        if (members) members.push(n)
        else cells.set(key, [n])
      }
  })
  const pairs = new Set<number>()
  const count = boxes.length
  for (const members of cells.values())
    for (let a = 0; a < members.length; a++)
      for (let b = a + 1; b < members.length; b++) pairs.add(members[a]! * count + members[b]!)
  return [...pairs]
    .sort((a, b) => a - b)
    .map((key): [number, number] => [Math.floor(key / count), key % count])
}

/** The elements' straight segments, each running towards +x (or +y, upright). */
function segmentsOf(elements: readonly { id: string; geometry: SketchGeometry }[]): Segment[] {
  const result: Segment[] = []
  for (const { id, geometry } of elements) {
    const points =
      geometry.type === 'LineString'
        ? geometry.coordinates
        : geometry.type === 'Polygon'
          ? geometry.coordinates[0]!
          : null
    if (!points) continue
    for (let k = 1; k < points.length; k++) {
      let x0 = points[k - 1]![0]!
      let y0 = points[k - 1]![1]!
      const x1 = points[k]![0]!
      const y1 = points[k]![1]!
      let dx = x1 - x0
      let dy = y1 - y0
      if (dx < 0 || (dx === 0 && dy < 0)) {
        x0 = x1
        y0 = y1
        dx = -dx
        dy = -dy
      }
      const length = Math.sqrt(dx * dx + dy * dy)
      if (length >= MIN_RUN)
        result.push({ element: id, ax: x0, ay: y0, ux: dx / length, uy: dy / length, length })
    }
  }
  return result
}

/** How far apart parallel segments are, and the stretch of `s` (from its start) that `t`
 * runs alongside; `null` when they are not parallel. */
function alongside(s: Segment, t: Segment): [number, number, number] | null {
  if (Math.abs(s.ux * t.uy - s.uy * t.ux) > SIN_PARALLEL) return null
  const nx = -s.uy
  const ny = s.ux
  const distance = Math.abs(
    (t.ax + (t.ux * t.length) / 2 - s.ax) * nx + (t.ay + (t.uy * t.length) / 2 - s.ay) * ny,
  )
  const t0 = (t.ax - s.ax) * s.ux + (t.ay - s.ay) * s.uy
  const t1 = (t.ax + t.ux * t.length - s.ax) * s.ux + (t.ay + t.uy * t.length - s.ay) * s.uy
  return [distance, Math.max(0, Math.min(t0, t1)), Math.min(s.length, Math.max(t0, t1))]
}

/** What of `intervals` the `cuts` leave. */
function minus(intervals: Pt[], cuts: readonly Pt[]): Pt[] {
  for (const [c0, c1] of cuts) {
    const lo = Math.min(c0, c1)
    const hi = Math.max(c0, c1)
    const left: Pt[] = []
    for (const [a, b] of intervals) {
      if (hi <= a || lo >= b) {
        left.push([a, b])
        continue
      }
      if (lo > a) left.push([a, lo])
      if (hi < b) left.push([hi, b])
    }
    intervals = left
  }
  return intervals
}

/** A wall's end (0 its start, 1 its end), moved onto the axis of the wall it meets ahead
 * within their half thicknesses; where it is when it meets none. */
function reach(piece: Piece, end: 0 | 1, pieces: readonly Piece[]): Pt {
  const sign = end ? 1 : -1
  const ex = piece.ax + piece.ux * piece.length * end
  const ey = piece.ay + piece.uy * piece.length * end
  const ox = piece.ux * sign
  const oy = piece.uy * sign
  let best: [number, Pt] | null = null
  for (const other of pieces) {
    if (other === piece) continue
    const denom = ox * other.uy - oy * other.ux
    if (Math.abs(denom) < SIN_PARALLEL) continue
    const wx = other.ax - ex
    const wy = other.ay - ey
    const ahead = (wx * other.uy - wy * other.ux) / denom
    const along = (wx * oy - wy * ox) / denom
    const reachable = other.thickness / 2 + piece.thickness / 2 + SLACK
    const spare = piece.thickness / 2 + SLACK
    if (ahead < -EPS || ahead > reachable || along < -spare || along > other.length + spare)
      continue
    if (!best || ahead < best[0]) best = [ahead, [ex + ox * ahead, ey + oy * ahead]]
  }
  return best ? best[1] : [ex, ey]
}

function wallsOf(pieces: readonly Piece[], height: number): EditorItem[] {
  const counts = new Map<string, number>()
  const walls: EditorItem[] = []
  for (const piece of pieces) {
    const key = piece.elements.join('\u0000')
    const n = (counts.get(key) ?? 0) + 1
    counts.set(key, n)
    // After its two lines (`:` would be a cut wall's piece's): `A..B`, then `A..B..2`.
    let id = piece.elements.join('..') + (n > 1 ? `..${n}` : '')
    if (id.length > MAX_ID) id = `double-line-${walls.length + 1}`
    const properties = {
      id,
      layer: 'walls',
      generator: 'wall',
      thickness: fixed(piece.thickness),
      height,
      join: true,
    } as SketchProperties
    walls.push({
      id,
      geometry: {
        type: 'LineString',
        coordinates: piece.ends.map(([x, y]) => [fixed(x), fixed(y)]) as never,
      },
      properties,
    })
  }
  return walls
}

/** To a tenth of a millimetre, as the server's `fixed(value, 4)`. */
const fixed = (n: number) => Math.round(n * 1e4) / 1e4 + 0
