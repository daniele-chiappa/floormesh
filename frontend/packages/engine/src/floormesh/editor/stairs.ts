/**
 * Stairs' flights, steps and landings, and ramps' slopes, from their walking line
 * (ADR-0064), as the server's `floormesh.mapping.stairs` works them out, number for number:
 * both pass `contracts/editing/stairs.json` and `ramps.json`.
 *
 * The steps are worked out along the stairs' axis: the line drawn, or that line moved half
 * the width when it is drawn along an edge (`side`), without the points it goes straight
 * on through. Each corner of the axis is a landing, as deep along each segment as the
 * corner needs (half the width at a right angle); a segment too short for a tread once its
 * landings are taken is a landing all along (the middle of a U). The fewest risers no
 * higher than `riserMax` climb the rise, and the treads share the flights' length while
 * twice a riser and a tread make 0.60 to 0.66 m (Blondel's rule): a longer line takes a
 * riser more, a shorter one is too steep. A ramp climbs at one slope along its segments,
 * its corners landings as the stairs' are; it is too steep beyond `maxSlope` (8 %).
 */
import { offsetPath, signedArea, type Pt } from '../../core/editor/geometry'

export const RISER_MAX = 0.18
/** Twice a riser and a tread, in metres: Blondel's rule. */
export const STRIDE: readonly [number, number] = [0.6, 0.66]
export const STRIDE_BEST = 0.63
/** The least a flight's segment needs for a tread (0.24 m); a shorter one is a landing. */
export const TREAD_MIN = STRIDE[0] - 2 * RISER_MAX
/** Risers in a row beyond which a flight wants a landing (`stairs-long`). */
export const MAX_RISERS = 15
/** A ramp's slope for people, at most (`ramp-steep`); vehicles' ramps say their own. */
export const SLOPE_MAX = 0.08
/** How deep a corner's landing goes at most, in half widths (`offsetPath`'s limit). */
const MITRE = 4
const EPSILON = 1e-9

export type StairsSide = 'axis' | 'left' | 'right'

export interface Flight {
  /** On the axis: its first riser's foot and its last riser's. */
  start: Pt
  end: Pt
  risers: number
  /** How high its first riser starts, above the floor the stairs start from. */
  base: number
}

export interface Landing {
  /** Counter-clockwise, open. */
  shape: Pt[]
  z: number
}

/** A ramp's sloped run, on the axis: where it starts climbing and where it stops. */
export interface Slope {
  start: Pt
  end: Pt
  base: number
  top: number
}

export interface Ramp {
  slope: number
  runs: Slope[]
  landings: Landing[]
  ends: [Pt, Pt]
  steep: boolean
  /** When steep, how long the line drawn would make the slope the most allowed. */
  length: number | null
}

export interface Stairs {
  risers: number
  riser: number
  going: number
  flights: Flight[]
  landings: Landing[]
  /** The axis' first point and last: where one steps on and where one steps off. */
  ends: [Pt, Pt]
  steep: boolean
  /** When steep, how long the line drawn would make a stride of 0.63 m. */
  length: number | null
}

/** JavaScript's own rounding, as the server's `js_round`. */
const round = Math.round

/**
 * The stairs a walking line makes, climbing `rise` metres; `null` when it has no room for
 * a flight or nothing to climb.
 */
export function stairsLayout(
  points: readonly Pt[],
  width: number,
  side: StairsSide,
  rise: number,
  riserMax = RISER_MAX,
): Stairs | null {
  const band = bandOf(points, width, side)
  if (!band || rise <= 0) return null
  const runs = band.runs()
  const flights = runs.flatMap((run, i) => (run >= TREAD_MIN - EPSILON ? [i] : []))
  if (!flights.length) return null
  let total = 0
  for (const i of flights) total += runs[i]!

  // The treads of each flight for `n` risers, and the tread that fits them all.
  const fit = (n: number): [number[], number] => {
    const treads = n - flights.length
    const shares = sharesOf(
      flights.map((i) => (runs[i]! * treads) / total),
      treads,
    )
    let going = Infinity
    flights.forEach((i, k) => (going = Math.min(going, runs[i]! / shares[k]!)))
    return [shares, going]
  }
  const stride = (n: number) => (2 * rise) / n + fit(n)[1]

  const least = Math.max(Math.ceil(rise / riserMax - EPSILON), 2 * flights.length)
  let risers = least
  let steep = false
  let length: number | null = null
  if (stride(least) < STRIDE[0] - EPSILON) {
    steep = true
    const needed = (least - flights.length) * (STRIDE_BEST - (2 * rise) / least)
    length = lineLength(points) + needed - total
  } else {
    while (stride(risers) > STRIDE[1] + EPSILON && risers < least + 500) risers += 1
    if (risers > least && stride(risers) < STRIDE[0] - EPSILON) {
      const closer =
        Math.abs(stride(risers - 1) - STRIDE_BEST) <= Math.abs(stride(risers) - STRIDE_BEST)
      if (closer) risers -= 1
    }
  }
  const riser = rise / risers
  const [shares, going] = fit(risers)

  const placed: [number, number, number][] = [] // chainage from, to, segment
  flights.forEach((i, k) => {
    const run = shares[k]! * going
    if (k === flights.length - 1) {
      const end = band.starts[i]! + band.lengths[i]! - band.after[i]!
      placed.push([end - run, end, i])
    } else {
      const begin = band.starts[i]! + band.before[i]!
      placed.push([begin, begin + run, i])
    }
  })
  const made: Flight[] = []
  let base = 0
  placed.forEach(([begin, end, i], k) => {
    made.push({ start: band.at(i, begin), end: band.at(i, end), risers: shares[k]! + 1, base })
    base += (shares[k]! + 1) * riser
  })
  // What the flights leave of the band: landings, at the height of the flight below.
  const gaps: [number, number, number][] = [[0, placed[0]![0], 0]]
  for (let k = 1; k < placed.length; k++)
    gaps.push([placed[k - 1]![1], placed[k]![0], made[k]!.base])
  gaps.push([placed[placed.length - 1]![1], band.full, rise])
  return {
    risers,
    riser,
    going,
    flights: made,
    landings: band.landings(gaps),
    ends: [band.axis[0]!, band.axis[band.axis.length - 1]!],
    steep,
    length,
  }
}

/**
 * The ramp a line makes, climbing `rise` metres at one slope along its segments, its
 * corners landings; `null` when it has no room to slope or nothing to climb.
 */
export function rampLayout(
  points: readonly Pt[],
  width: number,
  side: StairsSide,
  rise: number,
  maxSlope = SLOPE_MAX,
): Ramp | null {
  const band = bandOf(points, width, side)
  if (!band || rise <= 0) return null
  const runs = band.runs()
  const sloped = runs.flatMap((run, i) => (run >= TREAD_MIN - EPSILON ? [i] : []))
  if (!sloped.length) return null
  let total = 0
  for (const i of sloped) total += runs[i]!
  const slope = rise / total
  const steep = slope > maxSlope + EPSILON
  const length = steep ? lineLength(points) + rise / maxSlope - total : null
  const placed: [number, number, Slope][] = []
  let base = 0
  for (const i of sloped) {
    const begin = band.starts[i]! + band.before[i]!
    const end = band.starts[i]! + band.lengths[i]! - band.after[i]!
    const top = base + runs[i]! * slope
    placed.push([begin, end, { start: band.at(i, begin), end: band.at(i, end), base, top }])
    base = top
  }
  const gaps: [number, number, number][] = [[0, placed[0]![0], 0]]
  for (let k = 1; k < placed.length; k++)
    gaps.push([placed[k - 1]![1], placed[k]![0], placed[k - 1]![2].top])
  gaps.push([placed[placed.length - 1]![1], band.full, rise])
  return {
    slope,
    runs: placed.map(([, , run]) => run),
    landings: band.landings(gaps),
    ends: [band.axis[0]!, band.axis[band.axis.length - 1]!],
    steep,
    length,
  }
}

/** A stairs' or a ramp's band: its axis and both edges, corners mitred. */
interface Band {
  axis: Pt[]
  starts: number[]
  lengths: number[]
  /** How far the corner's landing at each segment's start, and at its end, reaches. */
  before: number[]
  after: number[]
  full: number
  /** What each segment has once its landings are taken. */
  runs(): number[]
  at(segment: number, chainage: number): Pt
  /** The band between chainages, at a height each, where there is some. */
  landings(gaps: readonly (readonly [number, number, number])[]): Landing[]
}

/**
 * The band a line makes `width` wide on its `side`: its axis (without the points it goes
 * straight on through), its edges, and how far each corner's landing reaches.
 */
function bandOf(points: readonly Pt[], width: number, side: StairsSide): Band | null {
  const shift = side === 'left' ? width / 2 : side === 'right' ? -width / 2 : 0
  const axis = straightened(offsetPath(points, shift))
  if (axis.length < 2 || width <= 0) return null
  const lengths: number[] = []
  const directions: Pt[] = []
  for (let i = 1; i < axis.length; i++) {
    const [a, b] = [axis[i - 1]!, axis[i]!]
    const size = Math.hypot(b[0] - a[0], b[1] - a[1])
    lengths.push(size)
    directions.push([(b[0] - a[0]) / size, (b[1] - a[1]) / size])
  }
  const count = lengths.length
  // How far each corner's landing reaches along both its segments.
  const corners: number[] = []
  for (let i = 1; i < count; i++) {
    const [ux, uy] = directions[i - 1]!
    const [vx, vy] = directions[i]!
    const cross = Math.abs(ux * vy - uy * vx)
    const dot = ux * vx + uy * vy
    const halfTurn = 1 + dot > EPSILON ? cross / (1 + dot) : MITRE
    corners.push((width / 2) * Math.min(halfTurn, MITRE))
  }
  const starts = [0]
  for (const size of lengths.slice(0, -1)) starts.push(starts[starts.length - 1]! + size)
  const before = [0, ...corners]
  const after = [...corners, 0]
  const left = offsetPath(axis, width / 2)
  const right = offsetPath(axis, -width / 2)
  const at = (segment: number, chainage: number): Pt => {
    const along = chainage - starts[segment]!
    const [x, y] = axis[segment]!
    const [ux, uy] = directions[segment]!
    return [x + ux * along, y + uy * along]
  }
  // The segment a chainage is on: the one it goes into (`entering`) or comes from.
  const segmentOf = (chainage: number, entering: boolean): number => {
    for (let i = 0; i < count; i++) {
      const start = starts[i]!
      const end = start + lengths[i]!
      const inside = entering
        ? start - EPSILON <= chainage && chainage < end - EPSILON
        : start + EPSILON < chainage && chainage <= end + EPSILON
      if (inside) return i
    }
    return entering || chainage > 0 ? count - 1 : 0
  }
  const cut = (chainage: number, segment: number): [Pt, Pt] => {
    const [x, y] = at(segment, chainage)
    const [ux, uy] = directions[segment]!
    const half = width / 2
    return [
      [x + uy * half, y - ux * half],
      [x - uy * half, y + ux * half],
    ]
  }
  // The band from one chainage to another, cut square to the axis at both:
  // counter-clockwise, along its right edge and back along its left.
  const between = (begin: number, end: number): Pt[] => {
    const first = segmentOf(begin, true)
    const last = segmentOf(end, false)
    const [rightFrom, leftFrom] = cut(begin, first)
    const [rightTo, leftTo] = cut(end, last)
    const ring: Pt[] = [rightFrom]
    for (let i = first + 1; i <= last; i++) ring.push(right[i]!)
    ring.push(rightTo, leftTo)
    for (let i = last; i >= first + 1; i--) ring.push(left[i]!)
    ring.push(leftFrom)
    const kept: Pt[] = []
    for (const p of ring) {
      const previous = kept[kept.length - 1]
      if (!previous || Math.hypot(p[0] - previous[0], p[1] - previous[1]) > 1e-9) kept.push(p)
    }
    const [head, tail] = [kept[0]!, kept[kept.length - 1]!]
    if (kept.length > 1 && Math.hypot(head[0] - tail[0], head[1] - tail[1]) <= 1e-9) kept.pop()
    return kept
  }
  return {
    axis,
    starts,
    lengths,
    before,
    after,
    full: starts[count - 1]! + lengths[count - 1]!,
    runs: () => lengths.map((size, i) => size - before[i]! - after[i]!),
    at,
    landings: (gaps) =>
      gaps.flatMap(([begin, end, z]) =>
        end - begin > 1e-6 ? [{ shape: between(begin, end), z }] : [],
      ),
  }
}

/** The path without the points it goes straight on through: a flight is not cut there. */
function straightened(path: readonly Pt[]): Pt[] {
  const kept: Pt[] = path.slice(0, 1)
  for (let i = 1; i < path.length - 1; i++) {
    const [a, b, c] = [kept[kept.length - 1]!, path[i]!, path[i + 1]!]
    const [ux, uy, vx, vy] = [b[0] - a[0], b[1] - a[1], c[0] - b[0], c[1] - b[1]]
    const size = Math.hypot(ux, uy) * Math.hypot(vx, vy)
    if (Math.abs(ux * vy - uy * vx) > EPSILON * size || ux * vx + uy * vy < 0) kept.push(b)
  }
  return path.length > 1 ? [...kept, path[path.length - 1]!] : kept
}

function lineLength(points: readonly Pt[]): number {
  let length = 0
  for (let i = 1; i < points.length; i++) {
    length += Math.hypot(points[i]![0] - points[i - 1]![0], points[i]![1] - points[i - 1]![1])
  }
  return length
}

/**
 * Whole treads for each flight, at least one, adding up to `total`: the largest remainders
 * first, then the first flights (remainders within a nanometre are equal).
 */
function sharesOf(ideal: readonly number[], total: number): number[] {
  const shares = ideal.map((x) => Math.max(1, Math.floor(x + EPSILON)))
  const order = ideal
    .map((_, i) => i)
    .sort((a, b) => {
      const ka = -round((ideal[a]! - shares[a]!) * 1e9)
      const kb = -round((ideal[b]! - shares[b]!) * 1e9)
      return ka - kb || a - b
    })
  let left = total
  for (const share of shares) left -= share
  for (const i of order.slice(0, Math.max(left, 0))) shares[i]! += 1
  while (left < 0) {
    // Every flight given one took more than there are: the longest give.
    let widest = 0
    shares.forEach((share, i) => {
      if (share > shares[widest]!) widest = i
    })
    shares[widest]! -= 1
    left += 1
  }
  return shares
}

/** A stairs' or a ramp's axis: the line moved to it, without the points it goes straight on
 * through (the server's `axis_of`); `null` for a line that makes none. */
export function axisOf(points: readonly Pt[], width: number, side: StairsSide): Pt[] | null {
  return bandOf(points, width, side)?.axis ?? null
}

/**
 * The area a stairs or a ramp takes up: its line `width` wide on its `side`, ends square and
 * corners mitred, counter-clockwise (the server's `footprint`, for a line that does not cross
 * itself); `null` for one that covers no ground.
 */
export function stairsOutline(points: readonly Pt[], width: number, side: StairsSide): Pt[] | null {
  if (points.length < 2 || !(width > 0)) return null
  const [left, right] =
    side === 'left' ? [width, 0] : side === 'right' ? [0, -width] : [width / 2, -width / 2]
  const edge = (shift: number) => (shift ? offsetPath(points, shift) : [...points])
  const ring = [...edge(left), ...edge(right).reverse()]
  const area = signedArea(ring)
  if (Math.abs(area) < 1e-9) return null
  return area > 0 ? ring : ring.reverse()
}
