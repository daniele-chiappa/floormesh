/**
 * Stairs, ramps and elevators in 2D, as drawings show them (ADR-0064): lines over the area
 * they take up, worked out from what the build says of them.
 *
 * - Stairs, on the floor they start from: their risers up to the plan's cut, 1.2 m above
 *   the floor, a break line there, slanting across them, and an arrow from a dot at their
 *   foot to the cut. On the floor they reach (their void there), the risers above the cut
 *   and the arrow on to the top. Stairs below the cut all along are drawn whole on the floor
 *   they start from.
 * - A ramp, on the floor it starts from: an arrow along its axis, from a dot at its foot to
 *   its top.
 * - An elevator's shaft, on every floor: a cross from corner to corner.
 */
import type { PolygonPrimitive } from '@floormesh/contracts'

export type Pt = readonly [number, number]
export type Segment = readonly [Pt, Pt]

/** Metres above the floor where a plan is cut: what stands lower is drawn below it. */
export const CUT = 1.2
const DOT = 0.07
const HEAD = 0.25
const HEAD_WIDTH = 0.12
const EPSILON = 1e-9

/** A flight of stairs as the build says it: its first riser's foot to its last, on the axis. */
export interface Flight {
  start: Pt
  end: Pt
  risers: number
  base: number
}

/** The lines a stairs', a ramp's or a shaft's primitive is drawn with in 2D; none else. */
export function verticalSymbol(primitive: PolygonPrimitive): Segment[] {
  const said = primitive.properties
  const of = primitive.kind === 'void' ? said.of : primitive.kind
  if (of === 'elevator') return cross(primitive.shape as unknown as Pt[])
  if (primitive.kind === 'stairs') return stairs(said, 'below')
  if (primitive.kind === 'void' && of === 'stairs') return stairs(said, 'above')
  if (primitive.kind === 'ramp') return arrow(points(said.axis), true)
  return []
}

function stairs(said: Record<string, unknown>, part: 'below' | 'above'): Segment[] {
  const flights = flightsOf(said.flights)
  const axis = points(said.axis)
  const riser = Number(said.riser)
  const going = Number(said.going)
  const width = Number(said.width)
  if (!flights.length || axis.length < 2 || !(riser > 0) || !(going > 0) || !(width > 0)) return []
  // How high the tread after a riser is: the risers below the cut, below it.
  const above = (flight: Flight, j: number) => flight.base + (j + 1) * riser > CUT + EPSILON
  // The plan cuts the stairs on their axis, before the first riser whose tread is above the cut.
  let cut: { flight: Flight; at: Pt; along: Pt } | null = null
  for (const flight of flights) {
    const along = unit(flight.start, flight.end)
    const j = Array.from({ length: flight.risers }, (_, j) => j).find((j) => above(flight, j))
    if (!along || j === undefined) continue
    const at = plus(flight.start, along, j * going - Math.min(going / 2, 0.15))
    cut = { flight, at, along }
    break
  }
  const broken = cut ? brokenAcross(cut.at, cut.along, width) : []
  const lines: Segment[] = []
  for (const flight of flights) {
    const along = unit(flight.start, flight.end)
    if (!along) continue
    const across: Pt = [-along[1] * (width / 2), along[0] * (width / 2)]
    for (let j = 0; j < flight.risers; j++) {
      const foot = plus(flight.start, along, j * going)
      const [right, left] = [plus(foot, across, -1), plus(foot, across, 1)]
      // A riser the break line crosses is drawn up to it below, and from it on above: the
      // break line slants back towards the flight's left.
      const at = flight === cut?.flight ? crossing(right, left, broken) : null
      if (at) lines.push(part === 'below' ? [right, at] : [at, left])
      else if (above(flight, j) === (part === 'above')) lines.push([right, left])
    }
  }
  if (!cut) return part === 'below' ? [...lines, ...arrow(axis, true)] : []
  const [up, on] = split(axis, cut.at)
  return [...lines, ...broken, ...(part === 'below' ? arrow(up, true) : arrow(on, false))]
}

/** Where segment `a`–`b` crosses `path`, short of its ends; null where it does not. */
function crossing(a: Pt, b: Pt, path: readonly Segment[]): Pt | null {
  const r: Pt = [b[0] - a[0], b[1] - a[1]]
  for (const [c, d] of path) {
    const s: Pt = [d[0] - c[0], d[1] - c[1]]
    const denominator = r[0] * s[1] - r[1] * s[0]
    if (Math.abs(denominator) < EPSILON) continue
    const t = ((c[0] - a[0]) * s[1] - (c[1] - a[1]) * s[0]) / denominator
    const u = ((c[0] - a[0]) * r[1] - (c[1] - a[1]) * r[0]) / denominator
    if (t > EPSILON && t < 1 - EPSILON && u >= -EPSILON && u <= 1 + EPSILON) return plus(a, r, t)
  }
  return null
}

/** An arrow along `path`, a dot at its start when `dotted`, its head at its end. */
function arrow(path: readonly Pt[], dotted: boolean): Segment[] {
  if (path.length < 2) return []
  const lines: Segment[] = []
  for (let i = 1; i < path.length; i++) lines.push([path[i - 1]!, path[i]!])
  if (dotted) {
    const [x, y] = path[0]!
    const corners = 10
    for (let i = 0; i < corners; i++) {
      const a = (2 * Math.PI * i) / corners
      const b = (2 * Math.PI * (i + 1)) / corners
      lines.push([
        [x + DOT * Math.cos(a), y + DOT * Math.sin(a)],
        [x + DOT * Math.cos(b), y + DOT * Math.sin(b)],
      ])
    }
  }
  const end = path[path.length - 1]!
  const along = unit(path[path.length - 2]!, end)
  if (along) {
    const back = plus(end, along, -HEAD)
    const side: Pt = [-along[1] * HEAD_WIDTH, along[0] * HEAD_WIDTH]
    lines.push([end, plus(back, side, 1)], [end, plus(back, side, -1)])
  }
  return lines
}

/** The break line across a flight where the plan cuts it: a slant with a jog in its middle. */
function brokenAcross(at: Pt, along: Pt, width: number): Segment[] {
  const half: Pt = [-along[1] * (width / 2), along[0] * (width / 2)]
  // From one side to the other, slanting back a quarter of the width, jogging at the axis.
  const point = (u: number, jog: number): Pt => [
    at[0] + half[0] * u - (along[0] * (u * width)) / 4 + along[0] * jog,
    at[1] + half[1] * u - (along[1] * (u * width)) / 4 + along[1] * jog,
  ]
  const [a, b, c, d] = [point(1, 0), point(0.12, 0), point(0.04, 0.12), point(-1, 0)]
  return [
    [a, b],
    [b, c],
    [c, d],
  ]
}

/** `path` cut at `point`, which is on it: up to it, and from it on. */
function split(path: readonly Pt[], point: Pt): [Pt[], Pt[]] {
  let best = 0
  let nearest = Infinity
  for (let i = 1; i < path.length; i++) {
    const away = distanceToSegment(point, path[i - 1]!, path[i]!)
    if (away < nearest - EPSILON) {
      nearest = away
      best = i
    }
  }
  return [
    [...path.slice(0, best), point],
    [point, ...path.slice(best)],
  ]
}

/** An elevator's cross, from corner to corner of its four-cornered outline. */
function cross(ring: readonly Pt[]): Segment[] {
  const corners = closedOff(ring)
  if (corners.length !== 4) return []
  return [
    [corners[0]!, corners[2]!],
    [corners[1]!, corners[3]!],
  ]
}

function closedOff(ring: readonly Pt[]): Pt[] {
  const first = ring[0]
  const last = ring[ring.length - 1]
  const closed = ring.length > 1 && first![0] === last![0] && first![1] === last![1]
  return closed ? ring.slice(0, -1) : [...ring]
}

export function flightsOf(value: unknown): Flight[] {
  if (!Array.isArray(value)) return []
  return value.flatMap((item) => {
    const f = (item ?? {}) as Record<string, unknown>
    const [start, end] = [points([f.start])[0], points([f.end])[0]]
    const risers = Number(f.risers)
    const base = Number(f.base)
    return start && end && risers > 0 && Number.isFinite(base) ? [{ start, end, risers, base }] : []
  })
}

export function points(value: unknown): Pt[] {
  if (!Array.isArray(value)) return []
  return value.flatMap((p) =>
    Array.isArray(p) && p.length >= 2 && p.every((n) => typeof n === 'number')
      ? [[p[0] as number, p[1] as number] as const]
      : [],
  )
}

export function unit(a: Pt, b: Pt): Pt | null {
  const length = Math.hypot(b[0] - a[0], b[1] - a[1])
  return length > EPSILON ? [(b[0] - a[0]) / length, (b[1] - a[1]) / length] : null
}

function plus(p: Pt, direction: Pt, k: number): Pt {
  return [p[0] + direction[0] * k, p[1] + direction[1] * k]
}

function distanceToSegment(p: Pt, a: Pt, b: Pt): number {
  const [dx, dy] = [b[0] - a[0], b[1] - a[1]]
  const squared = dx * dx + dy * dy
  const t = squared > 0 ? ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / squared : 0
  const k = Math.max(0, Math.min(1, t))
  return Math.hypot(p[0] - (a[0] + dx * k), p[1] - (a[1] + dy * k))
}
