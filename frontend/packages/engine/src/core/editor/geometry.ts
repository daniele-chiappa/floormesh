/**
 * Plane geometry in site metres for the editor: distances, containment,
 * areas, angles. Points are `[x, y]`; rings may be closed (GeoJSON) or not.
 */

export type Pt = readonly [number, number]

export interface Rect {
  minX: number
  minY: number
  maxX: number
  maxY: number
}

export function distance(a: Pt, b: Pt): number {
  return Math.hypot(b[0] - a[0], b[1] - a[1])
}

export function midpoint(a: Pt, b: Pt): Pt {
  return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
}

/** The point of segment `ab` closest to `p`, its parameter along `ab` (0–1) and its distance. */
export function closestOnSegment(p: Pt, a: Pt, b: Pt): { point: Pt; t: number; distance: number } {
  const dx = b[0] - a[0]
  const dy = b[1] - a[1]
  const length2 = dx * dx + dy * dy
  const t =
    length2 === 0
      ? 0
      : Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
  const point: Pt = [a[0] + t * dx, a[1] + t * dy]
  return { point, t, distance: distance(p, point) }
}

/** Where segments `ab` and `cd` cross, ends included; `null` when they do not, or are parallel. */
export function segmentIntersection(a: Pt, b: Pt, c: Pt, d: Pt): Pt | null {
  const rx = b[0] - a[0]
  const ry = b[1] - a[1]
  const sx = d[0] - c[0]
  const sy = d[1] - c[1]
  const cross = rx * sy - ry * sx
  // Parallel, or as good as: relative to the segments' lengths.
  if (Math.abs(cross) <= 1e-12 * Math.hypot(rx, ry) * Math.hypot(sx, sy)) return null
  const qx = c[0] - a[0]
  const qy = c[1] - a[1]
  const t = (qx * sy - qy * sx) / cross
  const u = (qx * ry - qy * rx) / cross
  const slack = 1e-9
  if (t < -slack || t > 1 + slack || u < -slack || u > 1 + slack) return null
  return [a[0] + t * rx, a[1] + t * ry]
}

/** Without the closing position, if the ring repeats its first one. */
export function openRing(ring: readonly Pt[]): Pt[] {
  const last = ring[ring.length - 1]
  const first = ring[0]
  return ring.length > 1 && first && last && first[0] === last[0] && first[1] === last[1]
    ? ring.slice(0, -1)
    : [...ring]
}

/** Even-odd ray casting; points on the boundary may land either side. */
export function pointInRing(p: Pt, ring: readonly Pt[]): boolean {
  const points = openRing(ring)
  let inside = false
  for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
    const [xi, yi] = points[i]!
    const [xj, yj] = points[j]!
    if (yi > p[1] !== yj > p[1] && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) {
      inside = !inside
    }
  }
  return inside
}

/** Inside the outline and outside every hole. */
export function pointInPolygon(p: Pt, rings: readonly (readonly Pt[])[]): boolean {
  const [outline, ...holes] = rings
  return !!outline && pointInRing(p, outline) && !holes.some((hole) => pointInRing(p, hole))
}

/** Shoelace area: positive for counter-clockwise rings. */
export function signedArea(ring: readonly Pt[]): number {
  const points = openRing(ring)
  let sum = 0
  for (let i = 0; i < points.length; i++) {
    const [x1, y1] = points[i]!
    const [x2, y2] = points[(i + 1) % points.length]!
    sum += x1 * y2 - x2 * y1
  }
  return sum / 2
}

export function polygonArea(rings: readonly (readonly Pt[])[]): number {
  const [outline, ...holes] = rings
  if (!outline) return 0
  return Math.abs(signedArea(outline)) - holes.reduce((s, h) => s + Math.abs(signedArea(h)), 0)
}

export function pathLength(points: readonly Pt[], closed = false): number {
  let length = 0
  for (let i = 1; i < points.length; i++) length += distance(points[i - 1]!, points[i]!)
  if (closed && points.length > 2) length += distance(points[points.length - 1]!, points[0]!)
  return length
}

/** Direction of `a → b` in degrees, counter-clockwise from +x, in `[0, 360)`. */
export function heading(a: Pt, b: Pt): number {
  const degrees = (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI
  return (degrees + 360) % 360
}

/** The angle at `vertex` between the directions to `a` and `b`, in degrees (0–180). */
export function angleAt(a: Pt, vertex: Pt, b: Pt): number {
  const difference = Math.abs(heading(vertex, a) - heading(vertex, b))
  return difference > 180 ? 360 - difference : difference
}

export function rotatePoint(p: Pt, pivot: Pt, radians: number): Pt {
  const cos = Math.cos(radians)
  const sin = Math.sin(radians)
  const dx = p[0] - pivot[0]
  const dy = p[1] - pivot[1]
  return [pivot[0] + dx * cos - dy * sin, pivot[1] + dx * sin + dy * cos]
}

export function boundsOf(points: Iterable<Pt>): Rect | null {
  let rect: Rect | null = null
  for (const [x, y] of points) {
    if (!rect) rect = { minX: x, minY: y, maxX: x, maxY: y }
    else {
      rect.minX = Math.min(rect.minX, x)
      rect.minY = Math.min(rect.minY, y)
      rect.maxX = Math.max(rect.maxX, x)
      rect.maxY = Math.max(rect.maxY, y)
    }
  }
  return rect
}

export function rectFrom(a: Pt, b: Pt): Rect {
  return {
    minX: Math.min(a[0], b[0]),
    minY: Math.min(a[1], b[1]),
    maxX: Math.max(a[0], b[0]),
    maxY: Math.max(a[1], b[1]),
  }
}

export function inRect(p: Pt, rect: Rect): boolean {
  return p[0] >= rect.minX && p[0] <= rect.maxX && p[1] >= rect.minY && p[1] <= rect.maxY
}

/** Whether segment `ab` touches the rectangle (Liang–Barsky clipping). */
export function segmentTouchesRect(a: Pt, b: Pt, rect: Rect): boolean {
  let t0 = 0
  let t1 = 1
  const dx = b[0] - a[0]
  const dy = b[1] - a[1]
  const checks: [number, number][] = [
    [-dx, a[0] - rect.minX],
    [dx, rect.maxX - a[0]],
    [-dy, a[1] - rect.minY],
    [dy, rect.maxY - a[1]],
  ]
  for (const [p, q] of checks) {
    if (p === 0) {
      if (q < 0) return false
    } else {
      const r = q / p
      if (p < 0) t0 = Math.max(t0, r)
      else t1 = Math.min(t1, r)
      if (t0 > t1) return false
    }
  }
  return true
}

/**
 * `points` moved `distance` metres sideways, to the left of their direction when positive
 * (inside a counter-clockwise ring), to the right when negative: each edge parallel to
 * its own, corners mitred. A ring (`closed`, given closed or open) comes back closed.
 * Mitres longer than `limit` times the distance, at sharp corners, are cut back to it.
 */
export function offsetPath(
  points: readonly Pt[],
  distance: number,
  closed = false,
  limit = 4,
): Pt[] {
  const path = (closed ? openRing(points) : [...points]).filter(
    (p, i, all) => i === 0 || Math.hypot(p[0] - all[i - 1]![0], p[1] - all[i - 1]![1]) > 1e-9,
  )
  const n = path.length
  if (n < 2 || distance === 0) return closed && n > 0 ? [...path, path[0]!] : path
  // The left normal of the edge from vertex i to the next.
  const normal = (i: number): Pt => {
    const a = path[i]!
    const b = path[(i + 1) % n]!
    const length = Math.hypot(b[0] - a[0], b[1] - a[1])
    return [-(b[1] - a[1]) / length, (b[0] - a[0]) / length]
  }
  const moved: Pt[] = path.map((p, i) => {
    const before = closed ? (i - 1 + n) % n : i - 1
    const after = closed || i < n - 1 ? i : -1
    if (before < 0 || after < 0) {
      const only = normal(before < 0 ? after : before)
      return [p[0] + only[0] * distance, p[1] + only[1] * distance]
    }
    const a = normal(before)
    const b = normal(after)
    const mx = a[0] + b[0]
    const my = a[1] + b[1]
    const squared = mx * mx + my * my
    // Straight back on itself: no mitre, the point moves along the incoming edge's normal.
    if (squared < 1e-12) return [p[0] + a[0] * distance, p[1] + a[1] * distance]
    // Along the bisector, as far as both edges' parallels meet: (m·a)k = distance.
    let k = (2 * distance) / squared
    const mitre = Math.sqrt(squared) * Math.abs(k)
    if (mitre > Math.abs(distance) * limit) k *= (Math.abs(distance) * limit) / mitre
    return [p[0] + mx * k, p[1] + my * k]
  })
  return closed ? [...moved, moved[0]!] : moved
}

/** The convex hull, counter-clockwise from the lowest point on the left (Andrew's monotone
 * chain), points on its edges left out. */
export function hull(points: readonly Pt[]): Pt[] {
  const sorted = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1])
  const unique = sorted.filter(
    (p, i) => i === 0 || p[0] !== sorted[i - 1]![0] || p[1] !== sorted[i - 1]![1],
  )
  if (unique.length < 3) return unique
  const turn = (o: Pt, a: Pt, b: Pt) =>
    (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
  const chain = (from: readonly Pt[]): Pt[] => {
    const kept: Pt[] = []
    for (const p of from) {
      while (kept.length >= 2 && turn(kept[kept.length - 2]!, kept[kept.length - 1]!, p) <= 0)
        kept.pop()
      kept.push(p)
    }
    return kept.slice(0, -1)
  }
  return [...chain(unique), ...chain([...unique].reverse())]
}

/** A rectangle in any direction: from `start` to `end` along `along` (a unit vector, its
 * longer side) and from `low` to `high` along `across` (`along` turned left). */
export interface Box {
  along: Pt
  across: Pt
  start: number
  end: number
  low: number
  high: number
}

/** The point `s` along a box and `t` across it. */
export function boxAt(box: Box, s: number, t: number): Pt {
  return [s * box.along[0] + t * box.across[0], s * box.along[1] + t * box.across[1]]
}

/** How far along a box and across it `p` is. */
export function inBox(box: Box, p: Pt): Pt {
  return [p[0] * box.along[0] + p[1] * box.along[1], p[0] * box.across[0] + p[1] * box.across[1]]
}

/** The smallest rectangle around a ring, one of its sides on an edge of the ring's hull
 * (the first such edge of the smallest); `null` for a ring of no area. */
export function boxOf(ring: readonly Pt[]): Box | null {
  const points = hull(ring)
  if (points.length < 3) return null
  let best: { area: number; box: Box } | null = null
  for (let i = 0; i < points.length; i++) {
    const a = points[i]!
    const b = points[(i + 1) % points.length]!
    const dx = b[0] - a[0]
    const dy = b[1] - a[1]
    const length = Math.sqrt(dx * dx + dy * dy)
    const u: Pt = [dx / length, dy / length]
    const v: Pt = [-u[1], u[0]]
    const s = points.map((p) => p[0] * u[0] + p[1] * u[1])
    const t = points.map((p) => p[0] * v[0] + p[1] * v[1])
    const box = {
      along: u,
      across: v,
      start: Math.min(...s),
      end: Math.max(...s),
      low: Math.min(...t),
      high: Math.max(...t),
    }
    const area = (box.end - box.start) * (box.high - box.low)
    if (!best || area < best.area - 1e-9) best = { area, box }
  }
  const box = best?.box
  if (!box) return null
  if (box.end - box.start >= box.high - box.low) return box
  // The longer side along: across turns to along, and along to across's right.
  const u = box.along
  return {
    along: box.across,
    across: [-u[0], -u[1]],
    start: box.low,
    end: box.high,
    low: -box.end,
    high: -box.start,
  }
}
