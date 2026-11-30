/**
 * Snapping a pointer position to what is around it, in site metres.
 *
 * In order of preference: a vertex, where two edges cross, an edge's midpoint,
 * the foot of the perpendicular from the previous point to an edge, a direction
 * from the previous point (orthogonal and 45°, when drawing), a point on an edge,
 * alignment with a vertex (x or y), then the grid. Targets come from the
 * document and from reference geometry (the drawings, read only), and are
 * indexed in a coarse grid of cells so that large sketches stay fast.
 */

import type { EditorDocument } from './document'
import {
  closestOnSegment,
  distance,
  midpoint,
  segmentIntersection,
  type Pt,
} from '../../core/editor/geometry'
import { edges, vertices } from './shapes'

export type SnapKind =
  | 'none'
  | 'vertex'
  | 'intersection'
  | 'midpoint'
  | 'perpendicular'
  | 'angle'
  | 'edge'
  | 'align'
  | 'grid'

export interface SnapOptions {
  /** Grid step, metres; `null` for no grid. */
  grid: number | null
  vertices: boolean
  /** Where two edges cross (of the sketch, of the drawings, or one of each). */
  intersections: boolean
  midpoints: boolean
  /** The foot of the perpendicular from the previous point to an edge, when drawing. */
  perpendicular: boolean
  edges: boolean
  /** Snap directions from the anchor to multiples of this angle (degrees); `null` for none. */
  angleStep: number | null
  alignment: boolean
}

export const DEFAULT_SNAP: SnapOptions = {
  grid: 0.5,
  vertices: true,
  intersections: true,
  midpoints: true,
  perpendicular: true,
  edges: true,
  angleStep: null,
  alignment: true,
}

export interface Guide {
  from: Pt
  to: Pt
}

export interface SnapResult {
  point: Pt
  kind: SnapKind
  /** The item snapped to, if any. */
  target?: string
  /** Lines to draw while snapping (alignment, direction). */
  guides: Guide[]
}

export interface SnapQuery {
  /** Tolerance in metres (pixels divided by the zoom). */
  tolerance: number
  /** The previous point of the shape being drawn, for directions. */
  anchor?: Pt
  /** Items being moved, which must not snap to themselves. */
  exclude?: ReadonlySet<string>
}

interface Target {
  id: string
  point?: Pt
  kind?: 'vertex' | 'midpoint'
  segment?: [Pt, Pt]
}

const CELL = 4 // metres

/** Metres along a row or a column of cells that alignment looks for vertices in. */
const ALIGN_REACH = 50

type Cells = Map<string, Target[]>

export class Snapper {
  private cells: Cells = new Map()
  /** The drawings', indexed once: hundreds of thousands of targets on a large plan. */
  private referenceCells: Cells = new Map()

  constructor(public options: SnapOptions = DEFAULT_SNAP) {}

  /**
   * Index the document, and the reference shapes when given: left out (`undefined`), those
   * indexed before stay, so that editing the sketch does not index the drawings again.
   */
  index(document: EditorDocument | null, reference?: readonly ReferenceShape[]): void {
    this.cells = new Map()
    for (const id of document?.ids() ?? []) {
      const item = document!.get(id)
      if (item) add(this.cells, id, item.geometry)
    }
    if (reference === undefined) return
    this.referenceCells = new Map()
    for (const shape of reference) add(this.referenceCells, shape.id, shape.geometry)
  }

  snap(p: Pt, query: SnapQuery): SnapResult {
    const { tolerance, anchor, exclude } = query
    const near = this.near(p, tolerance).filter((t) => !exclude?.has(t.id))
    const o = this.options

    const point = (kind: 'vertex' | 'midpoint'): SnapResult | null => {
      let best: { target: Target; d: number } | null = null
      for (const target of near) {
        if (target.kind !== kind || !target.point) continue
        const d = distance(p, target.point)
        if (d <= tolerance && (!best || d < best.d)) best = { target, d }
      }
      return best ? { point: best.target.point!, kind, target: best.target.id, guides: [] } : null
    }
    if (o.vertices) {
      const found = point('vertex')
      if (found) return found
    }
    if (o.intersections) {
      const found = this.intersection(p, near, tolerance)
      if (found) return found
    }
    if (o.midpoints) {
      const found = point('midpoint')
      if (found) return found
    }
    if (anchor && o.perpendicular) {
      const found = this.perpendicular(p, anchor, near, tolerance)
      if (found) return found
    }
    if (anchor && o.angleStep) return this.direction(p, anchor, o.angleStep)
    if (o.edges) {
      let best: { id: string; point: Pt; d: number } | null = null
      for (const target of near) {
        if (!target.segment) continue
        const closest = closestOnSegment(p, target.segment[0], target.segment[1])
        if (closest.distance <= tolerance && (!best || closest.distance < best.d)) {
          best = { id: target.id, point: closest.point, d: closest.distance }
        }
      }
      if (best) return { point: best.point, kind: 'edge', target: best.id, guides: [] }
    }

    let [x, y] = p
    const guides: Guide[] = []
    let aligned = false
    if (o.alignment) {
      const across = this.near(p, tolerance, true).filter(
        (t) => t.kind === 'vertex' && t.point && !exclude?.has(t.id),
      )
      const alongX = closest(across, (t) => Math.abs(t.point![0] - p[0]), tolerance)
      const alongY = closest(across, (t) => Math.abs(t.point![1] - p[1]), tolerance)
      if (alongX) {
        x = alongX.point![0]
        aligned = true
      }
      if (alongY) {
        y = alongY.point![1]
        aligned = true
      }
      if (alongX) guides.push({ from: alongX.point!, to: [x, y] })
      if (alongY) guides.push({ from: alongY.point!, to: [x, y] })
    }
    if (o.grid) {
      const step = o.grid
      const alignedX = guides.some((g) => g.from[0] === x)
      const alignedY = guides.some((g) => g.from[1] === y)
      if (!alignedX) x = roundTo(x, step)
      if (!alignedY) y = roundTo(y, step)
      return { point: [x, y], kind: aligned ? 'align' : 'grid', guides }
    }
    return { point: [x, y], kind: aligned ? 'align' : 'none', guides }
  }

  /** The crossing of two edges nearest to the pointer, within the tolerance. */
  private intersection(p: Pt, near: readonly Target[], tolerance: number): SnapResult | null {
    // Only the edges passing within reach can cross within reach.
    const edges = near.filter(
      (t) => t.segment && closestOnSegment(p, t.segment[0], t.segment[1]).distance <= tolerance,
    )
    let best: { point: Pt; id: string; d: number } | null = null
    for (let i = 0; i < edges.length; i++) {
      const [a, b] = edges[i]!.segment!
      for (let j = i + 1; j < edges.length; j++) {
        const [c, d] = edges[j]!.segment!
        // Edges meeting end to end meet at a vertex, which snaps first.
        if (same(a, c) || same(a, d) || same(b, c) || same(b, d)) continue
        const crossing = segmentIntersection(a, b, c, d)
        if (!crossing) continue
        const away = distance(p, crossing)
        if (away <= tolerance && (!best || away < best.d)) {
          best = { point: crossing, id: edges[i]!.id, d: away }
        }
      }
    }
    return best ? { point: best.point, kind: 'intersection', target: best.id, guides: [] } : null
  }

  /** The foot of the perpendicular from `anchor` to the edge it falls on near the pointer. */
  private perpendicular(
    p: Pt,
    anchor: Pt,
    near: readonly Target[],
    tolerance: number,
  ): SnapResult | null {
    let best: { point: Pt; id: string; d: number } | null = null
    for (const target of near) {
      if (!target.segment) continue
      const foot = closestOnSegment(anchor, target.segment[0], target.segment[1])
      // On the edge itself, not at one of its ends, and not from a point on it.
      if (foot.t <= 0 || foot.t >= 1 || foot.distance < 1e-9) continue
      const away = distance(p, foot.point)
      if (away <= tolerance && (!best || away < best.d)) {
        best = { point: foot.point, id: target.id, d: away }
      }
    }
    if (!best) return null
    return {
      point: best.point,
      kind: 'perpendicular',
      target: best.id,
      guides: [{ from: anchor, to: best.point }],
    }
  }

  /** The pointer projected on the nearest allowed direction from `anchor`. */
  private direction(p: Pt, anchor: Pt, step: number): SnapResult {
    const angle = Math.atan2(p[1] - anchor[1], p[0] - anchor[0])
    const stepRad = (step * Math.PI) / 180
    const snapped = Math.round(angle / stepRad) * stepRad
    const dx = Math.cos(snapped)
    const dy = Math.sin(snapped)
    let length = (p[0] - anchor[0]) * dx + (p[1] - anchor[1]) * dy
    if (this.options.grid) length = roundTo(length, this.options.grid)
    const point: Pt = [clean(anchor[0] + dx * length), clean(anchor[1] + dy * length)]
    return { point, kind: 'angle', guides: [{ from: anchor, to: point }] }
  }

  /** Targets in the cells around `p`; `wide` looks along both axes for alignment, as far
   * as `ALIGN_REACH`: the cells looked at never depend on how much is drawn. */
  private near(p: Pt, tolerance: number, wide = false): Target[] {
    const reach = Math.ceil(tolerance / CELL)
    const far = wide ? Math.ceil(ALIGN_REACH / CELL) : reach
    const cx = Math.floor(p[0] / CELL)
    const cy = Math.floor(p[1] / CELL)
    const found = new Set<Target>()
    const visit = (x: number, y: number): void => {
      for (const cells of [this.cells, this.referenceCells])
        for (const target of cells.get(`${x}:${y}`) ?? []) found.add(target)
    }
    // A band along the row, and one along the column (the same square when not wide).
    for (let x = cx - far; x <= cx + far; x++)
      for (let y = cy - reach; y <= cy + reach; y++) visit(x, y)
    if (wide)
      for (let x = cx - reach; x <= cx + reach; x++)
        for (let y = cy - far; y <= cy + far; y++) visit(x, y)
    return [...found]
  }
}

function add(cells: Cells, id: string, geometry: Parameters<typeof vertices>[0]): void {
  for (const vertex of vertices(geometry)) put(cells, { id, point: vertex.point, kind: 'vertex' })
  for (const edge of edges(geometry)) {
    put(cells, { id, point: midpoint(edge.a, edge.b), kind: 'midpoint' })
    putSegment(cells, { id, segment: [edge.a, edge.b] })
  }
}

function put(cells: Cells, target: Target): void {
  const key = cellKey(target.point![0], target.point![1])
  let cell = cells.get(key)
  if (!cell) cells.set(key, (cell = []))
  cell.push(target)
}

/**
 * A segment goes in the cells it passes through, sampled every half cell: a long diagonal
 * line strays into no cell of its bounding box it does not cross. Lookups visit the cells
 * around the pointer too, so a corner it only grazes is found from a neighbour.
 */
function putSegment(cells: Cells, target: Target): void {
  const [a, b] = target.segment!
  const steps = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / (CELL / 2)))
  const keys = new Set<string>()
  for (let i = 0; i <= steps; i++) {
    const t = i / steps
    keys.add(cellKey(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
  }
  for (const key of keys) {
    let cell = cells.get(key)
    if (!cell) cells.set(key, (cell = []))
    cell.push(target)
  }
}

/** Read-only geometry to snap to (drawings, other floors' outlines). */
export interface ReferenceShape {
  id: string
  geometry: Parameters<typeof vertices>[0]
}

function same(a: Pt, b: Pt): boolean {
  return a[0] === b[0] && a[1] === b[1]
}

function cellKey(x: number, y: number): string {
  return `${Math.floor(x / CELL)}:${Math.floor(y / CELL)}`
}

function closest(targets: Target[], metric: (t: Target) => number, max: number): Target | null {
  let best: { target: Target; d: number } | null = null
  for (const target of targets) {
    const d = metric(target)
    if (d <= max && (!best || d < best.d)) best = { target, d }
  }
  return best?.target ?? null
}

export function roundTo(value: number, step: number): number {
  return clean(Math.round(value / step) * step)
}

/** Millimetre precision, and no `-0`. */
function clean(value: number): number {
  return Math.round(value * 1000) / 1000 + 0
}
