/**
 * Where an area's label goes: the point furthest inside it (ADR-0062).
 *
 * The same steps and arithmetic as `floormesh.mapping.labels`, so that the preview puts a
 * room's label where the build does (`contracts/editing/labels.json`): Mapbox's polylabel,
 * square cells over the area, the most promising split first, until none can beat the best
 * by more than the precision. A rectangle's label is at its middle.
 */

import type { Pt } from '../../core/editor/geometry'

/** Metres: how close to the furthest point inside a label is placed. */
export const LABEL_PRECISION = 0.05

interface Cell {
  x: number
  y: number
  h: number
  /** Its centre's signed distance to the outline: positive inside. */
  d: number
  /** The most any point in it can be inside. */
  max: number
  order: number
}

/** The point furthest inside the polygon of `rings` (its outline, then its holes; open or
 * closed), within `precision`, to the millimetre. */
export function labelPoint(
  rings: readonly (readonly Pt[])[],
  precision = LABEL_PRECISION,
): [number, number] {
  const open = rings.map(openRing)
  const outer = open[0] ?? []
  if (!outer.length) return [0, 0]
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (const [x, y] of outer) {
    minX = Math.min(minX, x)
    minY = Math.min(minY, y)
    maxX = Math.max(maxX, x)
    maxY = Math.max(maxY, y)
  }
  const width = maxX - minX
  const height = maxY - minY
  const size = Math.min(width, height)
  if (size === 0) return rounded(outer[0]!)
  const [cx, cy] = centroid(outer)
  let best = { x: cx, y: cy, d: signedDistance(cx, cy, open) }
  const middle = { x: minX + width / 2, y: minY + height / 2, d: 0 }
  middle.d = signedDistance(middle.x, middle.y, open)
  if (middle.d > best.d) best = middle
  // No circle inside is wider than the box: a rectangle's middle.
  if (best.d >= size / 2 - precision) return rounded([best.x, best.y])
  const queue = new CellQueue()
  let order = 0
  const push = (x: number, y: number, h: number): void => {
    const d = signedDistance(x, y, open)
    queue.push({ x, y, h, d, max: d + h * Math.SQRT2, order: order++ })
  }
  const half = size / 2
  for (let x = minX; x < maxX; x += size)
    for (let y = minY; y < maxY; y += size) push(x + half, y + half, half)
  for (let cell = queue.pop(); cell; cell = queue.pop()) {
    if (cell.d > best.d) best = cell
    if (cell.max - best.d <= precision) continue
    const h = cell.h / 2
    push(cell.x - h, cell.y - h, h)
    push(cell.x + h, cell.y - h, h)
    push(cell.x - h, cell.y + h, h)
    push(cell.x + h, cell.y + h, h)
  }
  return rounded([best.x, best.y])
}

function openRing(ring: readonly Pt[]): Pt[] {
  const points = ring.map(([x, y]) => [x, y] as Pt)
  const [first, last] = [points[0], points[points.length - 1]]
  return points.length > 1 && first![0] === last![0] && first![1] === last![1]
    ? points.slice(0, -1)
    : points
}

/** To the millimetre, as the server rounds it. */
function rounded([x, y]: Pt): [number, number] {
  return [Math.floor(x * 1000 + 0.5) / 1000 + 0, Math.floor(y * 1000 + 0.5) / 1000 + 0]
}

function signedDistance(x: number, y: number, rings: readonly Pt[][]): number {
  let inside = false
  let nearest = Infinity
  for (const ring of rings) {
    const n = ring.length
    for (let i = 0; i < n; i++) {
      const [ax, ay] = ring[i]!
      const [bx, by] = ring[(i + n - 1) % n]!
      if (ay > y !== by > y && x < ((bx - ax) * (y - ay)) / (by - ay) + ax) inside = !inside
      nearest = Math.min(nearest, segmentDistance2(x, y, ax, ay, bx, by))
    }
  }
  const distance = Math.sqrt(nearest)
  return inside ? distance : -distance
}

function segmentDistance2(
  px: number,
  py: number,
  ax: number,
  ay: number,
  bx: number,
  by: number,
): number {
  let x = ax
  let y = ay
  let dx = bx - x
  let dy = by - y
  if (dx !== 0 || dy !== 0) {
    const t = ((px - x) * dx + (py - y) * dy) / (dx * dx + dy * dy)
    if (t > 1) {
      x = bx
      y = by
    } else if (t > 0) {
      x += dx * t
      y += dy * t
    }
  }
  dx = px - x
  dy = py - y
  return dx * dx + dy * dy
}

/** The outline's centroid; its first point when it has no area. */
function centroid(ring: readonly Pt[]): Pt {
  let area = 0
  let cx = 0
  let cy = 0
  const n = ring.length
  for (let i = 0; i < n; i++) {
    const [ax, ay] = ring[i]!
    const [bx, by] = ring[(i + n - 1) % n]!
    const f = ax * by - bx * ay
    cx += (ax + bx) * f
    cy += (ay + by) * f
    area += f * 3
  }
  return area === 0 ? ring[0]! : [cx / area, cy / area]
}

/** Cells, the one that may be furthest inside first; of equal ones, the first pushed. */
class CellQueue {
  private readonly heap: Cell[] = []

  push(cell: Cell): void {
    const heap = this.heap
    heap.push(cell)
    let i = heap.length - 1
    while (i > 0) {
      const parent = (i - 1) >> 1
      if (!before(heap[i]!, heap[parent]!)) break
      ;[heap[i], heap[parent]] = [heap[parent]!, heap[i]!]
      i = parent
    }
  }

  pop(): Cell | undefined {
    const heap = this.heap
    const top = heap[0]
    const last = heap.pop()
    if (!heap.length || !last) return top
    heap[0] = last
    let i = 0
    for (;;) {
      const left = 2 * i + 1
      const right = left + 1
      let next = i
      if (left < heap.length && before(heap[left]!, heap[next]!)) next = left
      if (right < heap.length && before(heap[right]!, heap[next]!)) next = right
      if (next === i) break
      ;[heap[i], heap[next]] = [heap[next]!, heap[i]!]
      i = next
    }
    return top
  }
}

function before(a: Cell, b: Cell): boolean {
  return a.max > b.max || (a.max === b.max && a.order < b.order)
}
