/**
 * Walls that meet (ADR-0062), joined while they are drawn as `floormesh.mapping.walls`
 * joins them in the build: the same steps in the same order, on the cases of
 * `contracts/editing/walls.json`.
 *
 * 1. **Joins.** The walls' lines are noded where they touch, and at each node the faces of
 *    two runs side by side meet where their lines cross: inner corners, mitres bevelled
 *    past `MITRE_LIMIT` thicknesses, steps, the node's middle shared in slices.
 * 2. **The taller owns the corner**, then the thicker: what a weaker run has within a
 *    stronger one's faces about a node goes to it, when it lies against it. A run is as
 *    high as its segment (`WallLine.tops`): a wall's taller segment turns its corners.
 *
 * The build's third pass, cutting walls drawn on one another or ending inside another's
 * thickness, is the server's alone: here they overlap until the draft is built.
 */

import type { Pt } from '../../core/editor/geometry'

export type LineSide = 'axis' | 'left' | 'right'

/** A wall to join: its line as drawn, and where it stands on it. */
export interface WallLine {
  key: string
  points: readonly Pt[]
  thickness: number
  side?: LineSide
  closed?: boolean
  /** Its top above the floor (`base_z + height`): the taller owns a corner. */
  top?: number
  /** Each segment's top, one a segment of `points` (the closing one too), when a wall's
   * segments differ (`heights`, iteration 19); none: `top` all along. */
  tops?: readonly number[] | null
}

/** A wall's run between two nodes, and its outline (counter-clockwise). */
export interface WallRun {
  wall: string
  /** Its place along its wall's line, from 0. */
  index: number
  start: Pt
  end: Pt
  /** Its segment's top above the floor: the taller owns a corner. */
  top: number
  ring: Pt[]
}

/** Metres: an end this close to another wall's line meets it there. */
export const TOLERANCE = 1e-4
/** An outer corner further from its node than this many thicknesses is bevelled. */
export const MITRE_LIMIT = 4

const PARALLEL = 1e-9
const SLIVER = 1e-9
const PER_METRE = 1e6

interface End {
  run: number
  atStart: boolean
  direction: Pt
  left: number
  right: number
  length: number
  thickness: number
}

/** Each wall's runs, in order along its line, joined to the others'. */
export function resolveWalls(lines: readonly WallLine[]): Map<string, WallRun[]> {
  const { runs, nodes } = network(lines)
  const walls = new Map(lines.map((line) => [line.key, line]))
  runs.forEach((run, i) => (run.ring = ringOf(i, run, nodes, walls)))
  tallerOwns(runs, nodes)
  const result = new Map<string, WallRun[]>(lines.map((line) => [line.key, []]))
  for (const run of runs) if (area(run.ring) > SLIVER) result.get(run.wall)!.push(run)
  return result
}

function offsets(line: WallLine): [number, number] {
  if (line.side === 'left') return [line.thickness, 0]
  if (line.side === 'right') return [0, line.thickness]
  return [line.thickness / 2, line.thickness / 2]
}

// --- 1. Joins ----------------------------------------------------------------------------

function network(lines: readonly WallLine[]): { runs: WallRun[]; nodes: Map<Pt, End[]> } {
  const segments: [number, Pt, Pt][] = []
  const tops: number[] = []
  lines.forEach((line, index) => {
    const kept = distinct(line.points, line.closed ?? false)
    const points = kept.map(([, p]) => p)
    const following =
      line.closed && points.length > 2 ? [...points.slice(1), points[0]!] : points.slice(1)
    following.forEach((b, i) => {
      segments.push([index, points[i]!, b])
      tops.push(topOf(line, kept[i]![0]))
    })
  })
  const cuts: number[][] = segments.map(() => [0, 1])
  for (const [i, j] of nearPairs(segments)) {
    const [, a, b] = segments[i]!
    const [, c, d] = segments[j]!
    for (const [t, u] of meetings(a, b, c, d)) {
      cuts[i]!.push(t)
      cuts[j]!.push(u)
    }
  }
  const snap = new Snap()
  const runs: WallRun[] = []
  const nodes = new Map<Pt, End[]>()
  const atNode = (p: Pt): End[] => {
    let ends = nodes.get(p) // the snap gives a node's every run the same point
    if (!ends) nodes.set(p, (ends = []))
    return ends
  }
  const counts = new Map<number, number>()
  segments.forEach(([index, a, b], s) => {
    const line = lines[index]!
    const [left, right] = offsets(line)
    const along = [...new Set(cuts[s])].sort((x, y) => x - y)
    const points = along.map((t) => snap.at(at(a, b, t)))
    for (let k = 0; k + 1 < points.length; k++) {
      const start = points[k]!
      const end = points[k + 1]!
      const length = Math.hypot(end[0] - start[0], end[1] - start[1])
      if (length <= TOLERANCE) continue
      const direction: Pt = [(end[0] - start[0]) / length, (end[1] - start[1]) / length]
      const run = runs.length
      runs.push({
        wall: line.key,
        index: counts.get(index) ?? 0,
        start,
        end,
        top: tops[s]!,
        ring: [],
      })
      counts.set(index, (counts.get(index) ?? 0) + 1)
      const back: Pt = [-direction[0], -direction[1]]
      const t = line.thickness
      atNode(start).push({ run, atStart: true, direction, left, right, length, thickness: t })
      atNode(end).push({
        run,
        atStart: false,
        direction: back,
        left: right,
        right: left,
        length,
        thickness: t,
      })
    }
  })
  for (const ends of nodes.values())
    ends.sort(
      (x, y) =>
        Math.atan2(x.direction[1], x.direction[0]) - Math.atan2(y.direction[1], y.direction[0]),
    )
  return { runs, nodes }
}

/** The points of a line apart from the one before, each with its place in the line. */
function distinct(points: readonly Pt[], closed: boolean): [number, Pt][] {
  const kept: [number, Pt][] = []
  points.forEach((p, i) => {
    const last = kept[kept.length - 1]
    if (!last || dist(last[1], p) > TOLERANCE) kept.push([i, [p[0], p[1]]])
  })
  if (closed && kept.length > 2 && dist(kept[0]![1], kept[kept.length - 1]![1]) <= TOLERANCE)
    kept.pop()
  return kept
}

/** The top of a line's segment drawn from its point `start` on: past the points drawn on
 * that one, the first segment that goes somewhere. */
function topOf(line: WallLine, start: number): number {
  const top = line.top ?? 3
  if (!line.tops?.length) return top
  const n = line.points.length
  for (let k = start; k < (line.closed ? n : n - 1); k++)
    if (dist(line.points[k]!, line.points[(k + 1) % n]!) > TOLERANCE) return line.tops[k] ?? top
  return top
}

/** Pairs of segments whose boxes, grown by the tolerance, overlap: on a grid of cells. */
function nearPairs(segments: readonly [number, Pt, Pt][]): [number, number][] {
  const size = 2
  const cells = new Map<string, number[]>()
  const boxes = segments.map(([, a, b]) => [
    Math.min(a[0], b[0]) - TOLERANCE,
    Math.min(a[1], b[1]) - TOLERANCE,
    Math.max(a[0], b[0]) + TOLERANCE,
    Math.max(a[1], b[1]) + TOLERANCE,
  ])
  const pairs = new Set<number>()
  const found: [number, number][] = []
  boxes.forEach(([x1, y1, x2, y2], i) => {
    for (let cx = Math.floor(x1! / size); cx <= Math.floor(x2! / size); cx++)
      for (let cy = Math.floor(y1! / size); cy <= Math.floor(y2! / size); cy++) {
        const cell = `${cx},${cy}`
        const seen = cells.get(cell) ?? []
        for (const j of seen) {
          const pair = j * segments.length + i
          if (pairs.has(pair)) continue
          const [a1, b1, a2, b2] = boxes[j]!
          if (a1! <= x2! && x1! <= a2! && b1! <= y2! && y1! <= b2!) found.push([j, i])
          pairs.add(pair)
        }
        seen.push(i)
        cells.set(cell, seen)
      }
  })
  return found
}

/** Where segments `ab` and `cd` meet, as parameters along each (`_meetings`). */
function meetings(a: Pt, b: Pt, c: Pt, d: Pt): [number, number][] {
  const r: Pt = [b[0] - a[0], b[1] - a[1]]
  const s: Pt = [d[0] - c[0], d[1] - c[1]]
  const lr = Math.hypot(r[0], r[1])
  const ls = Math.hypot(s[0], s[1])
  if (lr === 0 || ls === 0) return []
  const denominator = cross(r, s)
  const w: Pt = [c[0] - a[0], c[1] - a[1]]
  const clamp = (v: number) => Math.min(1, Math.max(0, v))
  if (Math.abs(denominator) > PARALLEL * lr * ls) {
    const t = cross(w, s) / denominator
    const u = cross(w, r) / denominator
    if (
      -TOLERANCE / lr <= t &&
      t <= 1 + TOLERANCE / lr &&
      -TOLERANCE / ls <= u &&
      u <= 1 + TOLERANCE / ls
    )
      return [[clamp(t), clamp(u)]]
    return []
  }
  if (Math.abs(cross(w, r)) / lr > TOLERANCE) return [] // parallel, apart
  const found: [number, number][] = []
  for (const [p, onAb] of [
    [c, true],
    [d, true],
    [a, false],
    [b, false],
  ] as const) {
    if (onAb) {
      const t = dot([p[0] - a[0], p[1] - a[1]], r) / (lr * lr)
      if (-TOLERANCE / lr <= t && t <= 1 + TOLERANCE / lr)
        found.push([clamp(t), same(p, c) ? 0 : 1])
    } else {
      const u = dot([p[0] - c[0], p[1] - c[1]], s) / (ls * ls)
      if (-TOLERANCE / ls <= u && u <= 1 + TOLERANCE / ls)
        found.push([same(p, a) ? 0 : 1, clamp(u)])
    }
  }
  return found
}

/** Points within the tolerance of one already seen become it (`_Snap`). */
class Snap {
  private readonly cells = new Map<string, Pt[]>()

  at(point: Pt): Pt {
    const cx = Math.floor(point[0] / TOLERANCE)
    const cy = Math.floor(point[1] / TOLERANCE)
    for (const dx of [-1, 0, 1])
      for (const dy of [-1, 0, 1])
        for (const seen of this.cells.get(`${cx + dx},${cy + dy}`) ?? [])
          if (dist(seen, point) <= TOLERANCE) return seen
    const cell = `${cx},${cy}`
    this.cells.set(cell, [...(this.cells.get(cell) ?? []), point])
    return point
  }
}

function ringOf(
  index: number,
  run: WallRun,
  nodes: Map<Pt, End[]>,
  walls: Map<string, WallLine>,
): Pt[] {
  const start = endPoints(index, nodes, run.start, true)
  const end = endPoints(index, nodes, run.end, false)
  if (start && end) {
    const ring = onGrid([...start, ...end])
    if (simple(ring)) return ring
  }
  return body(run, walls.get(run.wall)!)
}

function body(run: WallRun, line: WallLine): Pt[] {
  const [left, right] = offsets(line)
  const dx = run.end[0] - run.start[0]
  const dy = run.end[1] - run.start[1]
  const length = Math.hypot(dx, dy)
  const nx = -dy / length
  const ny = dx / length
  return onGrid([
    [run.start[0] - nx * right, run.start[1] - ny * right],
    [run.start[0] + nx * left, run.start[1] + ny * left],
    [run.end[0] + nx * left, run.end[1] + ny * left],
    [run.end[0] - nx * right, run.end[1] - ny * right],
  ])
}

function endPoints(run: number, nodes: Map<Pt, End[]>, node: Pt, atStart: boolean): Pt[] | null {
  const ends = nodes.get(node)!
  const k = ends.findIndex((e) => e.run === run && e.atStart === atStart)
  const own = ends[k]!
  if (ends.length === 1) {
    const normal = leftNormal(own.direction)
    return [shift(node, normal, -own.right), shift(node, normal, own.left)]
  }
  const right = corner(node, ends[(k - 1 + ends.length) % ends.length]!, own)
  const left = corner(node, own, ends[(k + 1) % ends.length]!)
  if (!right || !left) return null
  const points: Pt[] = [right[right.length - 1]!, split(right)]
  if (ends.length > 2) {
    // The node's middle, shared in slices: the node lies between each run's faces.
    for (let i = 0; i < ends.length; i++)
      if (!corner(node, ends[(i - 1 + ends.length) % ends.length]!, ends[i]!)) return null
    points.push(node)
  }
  points.push(split(left), left[0]!)
  return deduped(points)
}

/** Where the left face of `first` meets the right face of `second` (`_corner`). */
function corner(node: Pt, first: End, second: End): Pt[] | null {
  const a = first.direction
  const b = second.direction
  const onFirst = shift(node, leftNormal(a), first.left)
  const onSecond = shift(node, leftNormal(b), -second.right)
  const sine = cross(a, b)
  const cosine = dot(a, b)
  if (Math.abs(sine) <= PARALLEL) {
    if (cosine > 0) return null // two runs leaving the node the same way
    return dist(onFirst, onSecond) <= TOLERANCE ? [onFirst] : [onFirst, onSecond]
  }
  const w: Pt = [onSecond[0] - onFirst[0], onSecond[1] - onFirst[1]]
  const s = cross(w, b) / sine
  const u = cross(w, a) / sine
  const point: Pt = [onFirst[0] + a[0] * s, onFirst[1] + a[1] * s]
  if (sine > 0) {
    // The faces close in: an inner corner, ahead on both runs.
    if (!(-TOLERANCE <= s && s <= first.length + TOLERANCE)) return null
    if (!(-TOLERANCE <= u && u <= second.length + TOLERANCE)) return null
    return [point]
  }
  // The faces open out: a mitre behind the node on both runs, bevelled when too far, or
  // when it would fall ahead on one (a face on the line meeting nothing on that side).
  if (s > TOLERANCE || u > TOLERANCE) return [onFirst, onSecond]
  if (dist(point, node) > MITRE_LIMIT * Math.max(first.thickness, second.thickness))
    return [onFirst, onSecond] // bevelled
  return [point]
}

function split(corner: Pt[]): Pt {
  if (corner.length === 1) return corner[0]!
  const [x1, y1] = corner[0]!
  const [x2, y2] = corner[corner.length - 1]!
  return [(x1 + x2) / 2, (y1 + y2) / 2]
}

// --- 2. The taller owns the corner -------------------------------------------------------

function tallerOwns(runs: WallRun[], nodes: Map<Pt, End[]>): void {
  for (const ends of nodes.values()) {
    const node = runs[ends[0]!.run]![ends[0]!.atStart ? 'start' : 'end']
    const weights = new Map(
      ends.map((e): [End, [number, number]] => [e, [runs[e.run]!.top, e.thickness]]),
    )
    const weight = (e: End): [number, number] => weights.get(e)!
    if (new Set(ends.map((e) => weight(e).join())).size < 2) continue
    let far = 0
    for (let i = 0; i < ends.length; i++)
      for (const p of corner(node, ends[(i - 1 + ends.length) % ends.length]!, ends[i]!) ?? [])
        far = Math.max(far, dist(node, p))
    const reach = far * (1 + 1e-6) + TOLERANCE
    const stronger = (x: End, y: End) => compare(weight(x), weight(y)) > 0
    const byWeight = [...ends].sort((x, y) => compare(weight(y), weight(x)))
    for (const higher of byWeight)
      for (const lower of ends) {
        if (!stronger(higher, lower)) continue
        if (Math.abs(cross(higher.direction, lower.direction)) <= PARALLEL) continue
        handOver(node, higher, lower, reach, runs)
      }
  }
}

function compare(a: [number, number], b: [number, number]): number {
  return a[0] !== b[0] ? a[0] - b[0] : a[1] - b[1]
}

function handOver(node: Pt, higher: End, lower: End, reach: number, runs: WallRun[]): void {
  const giving = runs[lower.run]!
  const taking = runs[higher.run]!
  const d = higher.direction
  const n = leftNormal(d)
  const band: [Pt, Pt][] = [
    [shift(node, n, -higher.right), n],
    [shift(node, n, higher.left), [-n[0], -n[1]]],
    [shift(node, d, reach), [-d[0], -d[1]]],
    [shift(node, d, -reach), d],
  ]
  const piece = onGrid(clip(giving.ring, band))
  if (area(piece) <= SLIVER) return
  const beyond: [Pt, Pt] =
    cross(d, lower.direction) > 0
      ? [shift(node, n, higher.left), n]
      : [shift(node, n, -higher.right), [-n[0], -n[1]]]
  const kept = onGrid(clip(giving.ring, [beyond]))
  if (Math.abs(area(kept) + area(piece) - area(giving.ring)) > SLIVER || !simple(kept)) return
  const grown = spliced(taking.ring, piece)
  if (!grown || !simple(grown)) return
  taking.ring = grown
  giving.ring = kept
}

/** `ring` within half-planes, each a point on its edge and the normal into it. */
function clip(ring: readonly Pt[], planes: readonly [Pt, Pt][]): Pt[] {
  let result = [...ring]
  for (const [origin, normal] of planes) {
    if (!result.length) break
    const inside = (p: Pt) => (p[0] - origin[0]) * normal[0] + (p[1] - origin[1]) * normal[1]
    const clipped: Pt[] = []
    result.forEach((current, i) => {
      const previous = result[(i - 1 + result.length) % result.length]!
      const now = inside(current)
      const before = inside(previous)
      if (now >= 0) {
        if (before < 0) clipped.push(between(previous, current, before, now))
        clipped.push(current)
      } else if (before >= 0) clipped.push(between(previous, current, before, now))
    })
    result = clipped
  }
  return result
}

function between(a: Pt, b: Pt, atA: number, atB: number): Pt {
  const t = atA / (atA - atB)
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]
}

/** Two counter-clockwise rings sharing a chain of edges, made one along it (`_spliced`). */
function spliced(ring: readonly Pt[], piece: readonly Pt[]): Pt[] | null {
  const n = ring.length
  const m = piece.length
  const shared = (from: Pt, to: Pt) =>
    piece.some((p, j) => same(p, from) && same(piece[(j + 1) % m]!, to))
  let start = -1
  for (let i = 0; i < n; i++)
    if (shared(ring[(i + 1) % n]!, ring[i]!)) {
      start = i
      break
    }
  if (start < 0) return null
  let s = start
  let e = (start + 1) % n
  for (let k = 0; k < n; k++) {
    const before = (s - 1 + n) % n
    if (shared(ring[s]!, ring[before]!) && before !== e) s = before
    else break
  }
  for (let k = 0; k < n; k++) {
    const after = (e + 1) % n
    if (shared(ring[after]!, ring[e]!) && after !== s) e = after
    else break
  }
  const outside: Pt[] = []
  for (let k = 0; k <= (s - e + n) % n; k++) outside.push(ring[(e + k) % n]!)
  const atS = piece.findIndex((p) => same(p, ring[s]!))
  const atE = piece.findIndex((p) => same(p, ring[e]!))
  const beside: Pt[] = []
  for (let k = 1; k < (atE - atS + m) % m; k++) beside.push(piece[(atS + k) % m]!)
  return onGrid([...outside, ...beside])
}

// --- Helpers -----------------------------------------------------------------------------

/** The grid's nearest value, as the build's `_to_grid`: the same operations, the same float. */
function toGrid(value: number): number {
  return Math.floor(value * PER_METRE + 0.5) / PER_METRE + 0
}

/** A ring's points on the grid, counter-clockwise, without points repeated. */
function onGrid(points: readonly Pt[]): Pt[] {
  const gridded: Pt[] = []
  for (const [x, y] of points) {
    const point: Pt = [toGrid(x), toGrid(y)]
    const last = gridded[gridded.length - 1]
    if (!last || !same(point, last)) gridded.push(point)
  }
  while (gridded.length > 1 && same(gridded[0]!, gridded[gridded.length - 1]!)) gridded.pop()
  const ring = unspiked(gridded)
  return area(ring) < 0 ? ring.reverse() : ring
}

/**
 * `ring` without the points where it turns right back on itself, within `TOLERANCE`, nor
 * points repeated: a run drawn by its face, its face through a node where its neighbour's
 * face meets it behind the node, goes out along that face and back.
 */
function unspiked(ring: Pt[]): Pt[] {
  let i = 0
  while (ring.length > 2 && i < ring.length) {
    const before = ring[(i - 1 + ring.length) % ring.length]!
    const point = ring[i]!
    const after = ring[(i + 1) % ring.length]!
    const u: Pt = [before[0] - point[0], before[1] - point[1]]
    const v: Pt = [after[0] - point[0], after[1] - point[1]]
    const longer = Math.max(dot(u, u), dot(v, v))
    const off = cross(u, v)
    if (same(point, after) || (dot(u, v) > 0 && off * off <= TOLERANCE * TOLERANCE * longer)) {
      ring.splice(i, 1)
      i = 0
    } else i++
  }
  return ring
}

/** Signed: positive counter-clockwise. */
export function area(ring: readonly Pt[]): number {
  let total = 0
  ring.forEach((a, i) => {
    const b = ring[(i + 1) % ring.length]!
    total += a[0] * b[1] - b[0] * a[1]
  })
  return total / 2
}

/** A ring with an area, whose edges meet only their neighbours, at their ends. */
function simple(ring: readonly Pt[]): boolean {
  const n = ring.length
  if (n < 3 || Math.abs(area(ring)) <= SLIVER) return false
  for (let i = 0; i < n; i++)
    for (let j = i + 1; j < n; j++) {
      if (j === i + 1 || (i === 0 && j === n - 1)) continue
      if (touch(ring[i]!, ring[(i + 1) % n]!, ring[j]!, ring[(j + 1) % n]!)) return false
    }
  return true
}

function touch(a: Pt, b: Pt, c: Pt, d: Pt): boolean {
  const d1 = side(c, d, a)
  const d2 = side(c, d, b)
  const d3 = side(a, b, c)
  const d4 = side(a, b, d)
  if (((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0)) && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0)))
    return true
  return (
    (d1 === 0 && within(c, d, a)) ||
    (d2 === 0 && within(c, d, b)) ||
    (d3 === 0 && within(a, b, c)) ||
    (d4 === 0 && within(a, b, d))
  )
}

const side = (a: Pt, b: Pt, p: Pt): number =>
  cross([b[0] - a[0], b[1] - a[1]], [p[0] - a[0], p[1] - a[1]])

const within = (a: Pt, b: Pt, p: Pt): boolean =>
  Math.min(a[0], b[0]) <= p[0] &&
  p[0] <= Math.max(a[0], b[0]) &&
  Math.min(a[1], b[1]) <= p[1] &&
  p[1] <= Math.max(a[1], b[1])

function deduped(points: readonly Pt[]): Pt[] {
  const kept: Pt[] = []
  for (const p of points) {
    const last = kept[kept.length - 1]
    if (!last || dist(last, p) > 1e-12) kept.push(p)
  }
  return kept
}

const at = (a: Pt, b: Pt, t: number): Pt => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]
const shift = (p: Pt, d: Pt, distance: number): Pt => [
  p[0] + d[0] * distance,
  p[1] + d[1] * distance,
]
const leftNormal = (d: Pt): Pt => [-d[1], d[0]]
const cross = (a: Pt, b: Pt): number => a[0] * b[1] - a[1] * b[0]
const dot = (a: Pt, b: Pt): number => a[0] * b[0] + a[1] * b[1]
const dist = (a: Pt, b: Pt): number => Math.hypot(a[0] - b[0], a[1] - b[1])
const same = (a: Pt, b: Pt): boolean => a[0] === b[0] && a[1] === b[1]
