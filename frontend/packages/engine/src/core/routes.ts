/**
 * Routes (ADR-0047): where an entity is to go, as its widget resolves it
 * (`view2d.route`, from a vehicle's order), drawn dashed from where it is
 * drawn now through the route's points. The dashes are cut here, as line
 * segments: one buffer for every route, in 2D and 3D alike.
 *
 * A route may go from one floor to another (an order through an elevator,
 * ADR-0067): each point says its floor (`view2d.route_floors`), and each floor
 * shown draws its part. In 3D, two floors shown whose parts meet in plan (a
 * shaft) are joined by a line straight up; otherwise each end says where the
 * route goes, or where it comes from.
 */

/** Metres of a dash, and of the gap after it. */
export const DASH = 0.4
export const GAP = 0.25

/**
 * The dashes of the line from `from` through `points`, as segments
 * `[x1, y1, x2, y2]`, starting with a dash; the pattern runs on across
 * the points, as along one line.
 */
export function dashes(
  from: readonly [number, number],
  points: readonly (readonly [number, number])[],
  dash = DASH,
  gap = GAP,
): [number, number, number, number][] {
  const out: [number, number, number, number][] = []
  const period = dash + gap
  // Dash k covers [k × period, k × period + dash] metres from the line's start: counted by
  // its index, never by adding up steps, which rounding could leave stuck short of the end.
  let start = 0
  let [ax, ay] = from
  for (const [bx, by] of points) {
    const length = Math.hypot(bx - ax, by - ay)
    if (length > 1e-6) {
      const ux = (bx - ax) / length
      const uy = (by - ay) / length
      const end = start + length
      for (let k = Math.floor(start / period); k * period < end; k++) {
        const a = Math.max(k * period, start) - start
        const b = Math.min(k * period + dash, end) - start
        if (b - a > 1e-9) out.push([ax + ux * a, ay + uy * a, ax + ux * b, ay + uy * b])
      }
      start = end
    }
    ;[ax, ay] = [bx, by]
  }
  return out
}

type Point = readonly [number, number]

/** A route's run of points on one floor. */
export interface RoutePart {
  floor: string
  /** Where its line starts: the entity, or the first point on this floor. */
  from: Point
  /** The points after `from` on this floor. */
  points: Point[]
  /** The floor the route comes from onto this one, or `null` (the entity's own). */
  previous: string | null
  /** The floor the route goes on to after this one, or `null` (it ends here). */
  next: string | null
}

/**
 * A route as its floors have it: from where the entity is, on its floor, through its
 * points, each on its floor (`floors[i]`; none or `null`: the entity's), one part each
 * time the floor changes.
 */
export function routeParts(
  at: { x: number; y: number; floor: string },
  points: readonly Point[],
  floors: readonly (string | null)[] = [],
): RoutePart[] {
  const parts: RoutePart[] = []
  let part: RoutePart = {
    floor: at.floor,
    from: [at.x, at.y],
    points: [],
    previous: null,
    next: null,
  }
  points.forEach((point, i) => {
    const floor = floors[i] ?? at.floor
    if (floor === part.floor) {
      part.points.push(point)
      return
    }
    part.next = floor
    parts.push(part)
    part = { floor, from: point, points: [], previous: part.floor, next: null }
  })
  parts.push(part)
  return parts
}

/** Metres in plan within which a route leaving a floor and coming onto the next are in
 * one shaft: in 3D, joined by a line straight up or down. */
export const SHAFT_REACH = 3

/** Which way a route goes from one floor to another, by their elevations: `→` when
 * either is not known. */
export function direction(
  from: string,
  to: string,
  elevations: Readonly<Record<string, number>>,
): '↑' | '↓' | '→' {
  const [a, b] = [elevations[from], elevations[to]]
  if (a === undefined || b === undefined || a === b) return '→'
  return b > a ? '↑' : '↓'
}

export interface RouteDrawing {
  /** Dashes on a floor: `[x1, y1, x2, y2, its floor's height]`. */
  flat: [number, number, number, number, number][]
  /** Dashes straight up, in a shaft: `[x, y, from height, to height]`. */
  upright: [number, number, number, number][]
  /** Where a part ends or starts, what it says: `↑ F1` (going up to F1), `↑ from A1`. */
  labels: { x: number; y: number; height: number; text: string }[]
}

/**
 * What to draw of a route's parts: those on the floors shown (`heightOf`: a floor's
 * height, or `null` when it is not shown), joined straight up where two shown floors'
 * parts meet in plan when `join` (3D), and otherwise labelled at the ends where the
 * route leaves a floor shown or comes onto one.
 */
export function drawRoute(
  parts: readonly RoutePart[],
  heightOf: (floor: string) => number | null,
  elevations: Readonly<Record<string, number>>,
  join: boolean,
): RouteDrawing {
  const drawing: RouteDrawing = { flat: [], upright: [], labels: [] }
  parts.forEach((part, i) => {
    const height = heightOf(part.floor)
    let from: Point = part.from
    let points = part.points
    const before = parts[i - 1]
    if (before) {
      const below = heightOf(before.floor)
      const end = before.points[before.points.length - 1] ?? before.from
      const way = direction(before.floor, part.floor, elevations)
      const near = Math.hypot(part.from[0] - end[0], part.from[1] - end[1]) <= SHAFT_REACH
      if (join && height !== null && below !== null && near) {
        for (const [, a, , b] of dashes([0, below], [[0, height]])) {
          drawing.upright.push([end[0], end[1], a, b])
        }
        // On from where the line lands, the dash pattern starting again.
        from = end
        points = [part.from, ...part.points]
      } else {
        if (below !== null)
          drawing.labels.push({ x: end[0], y: end[1], height: below, text: `${way} ${part.floor}` })
        if (height !== null) {
          const text = `${way} from ${before.floor}`
          drawing.labels.push({ x: part.from[0], y: part.from[1], height, text })
        }
      }
    }
    if (height === null) return
    for (const dash of dashes(from, points)) drawing.flat.push([...dash, height])
  })
  return drawing
}
