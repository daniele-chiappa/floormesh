/**
 * Copies of sketch shapes (iteration 15): duplicated once, repeated in a series along a
 * direction or on a grid of rows and columns, and a rectangle split into a row of racks
 * with aisles between them. Each is one step to undo; copies get ids of their own and
 * leave the original's devices (`sources`) behind: a copied door is another door.
 */

import type { SketchGeometry, SketchProperties } from '@floormesh/contracts'
import { Add, Batch, Replace, type Command } from './commands'
import { idPrefix, type EditorDocument, type EditorItem } from './document'
import { openRing, type Pt } from '../../core/editor/geometry'
import * as shapes from './shapes'

export interface SeriesOptions {
  /** Shapes along the direction, the selected ones first: 1 or more. */
  columns: number
  /** Rows of them, to the left of the direction: 1 or more. */
  rows?: number
  /** Metres from a column to the next. */
  columnStep: number
  /** Metres from a row to the next. */
  rowStep?: number
  /** Degrees counter-clockwise from the site's x axis: the columns' direction. */
  angle?: number
}

/**
 * The items of `ids` repeated on a grid of `columns` × `rows`, themselves first: one `Add`
 * of the copies, or `null` with nothing to add (a 1 × 1 grid, no items).
 */
export function series(
  document: EditorDocument,
  ids: readonly string[],
  options: SeriesOptions,
): Add | null {
  const items = ids.flatMap((id) => document.get(id) ?? [])
  const columns = Math.max(1, Math.floor(options.columns))
  const rows = Math.max(1, Math.floor(options.rows ?? 1))
  if (!items.length || columns * rows < 2) return null
  const [u, v] = axes(options.angle ?? 0)
  const across = options.rowStep ?? 0
  const offsets: Pt[] = []
  for (let row = 0; row < rows; row++) {
    for (let column = 0; column < columns; column++) {
      if (!row && !column) continue
      const a = column * options.columnStep
      const b = row * across
      offsets.push([a * u[0] + b * v[0], a * u[1] + b * v[1]])
    }
  }
  return new Add(copiesOf(document, items, offsets), `Series of ${columns * rows}`)
}

/** The items of `ids` copied once, moved by `offset`. */
export function duplicate(
  document: EditorDocument,
  ids: readonly string[],
  offset: Pt,
): Add | null {
  const items = ids.flatMap((id) => document.get(id) ?? [])
  if (!items.length) return null
  return new Add(copiesOf(document, items, [offset]), 'Duplicate')
}

export interface RackRowOptions {
  /** Racks across the rectangle: 2 or more. */
  count: number
  /** Metres between two racks. */
  aisle: number
  /** Racks running along the rectangle's long side (the default), or its short one. */
  along?: 'long' | 'short'
}

/**
 * The rectangle `id` split into `count` racks with an aisle between each two, as one step,
 * and the racks' ids: the first keeps the rectangle's id and name (and its rack properties,
 * if it was a rack), the others copy them. `null` when it is not a rectangle or the racks
 * would have no depth.
 */
export function rackRow(
  document: EditorDocument,
  id: string,
  options: RackRowOptions,
): { command: Command; ids: string[] } | null {
  const item = document.get(id)
  const layout = item ? rackLayout(item.geometry, options) : null
  if (!item || !layout) return null
  const own = item.properties
  const properties: SketchProperties =
    own.generator === 'rack'
      ? own
      : {
          id,
          layer: 'racks',
          generator: 'rack',
          levels: 1,
          ...(typeof own.name === 'string' && own.name ? { name: own.name } : {}),
        }
  const [first, ...others] = layout.racks.map(polygon)
  const kept: EditorItem = { id, geometry: first!, properties }
  const taken = new Set<string>()
  const copies = others.map((geometry) => {
    const copy = withoutDevices(kept.properties)
    const newId = document.newId(idPrefix(copy.layer), taken)
    taken.add(newId)
    return { id: newId, geometry, properties: { ...copy, id: newId } }
  })
  const label = `Rack row of ${options.count}`
  return {
    command: new Batch(label, [new Replace(label, [item], [kept]), new Add(copies, label)]),
    ids: [id, ...copies.map((copy) => copy.id)],
  }
}

/**
 * How a rectangle splits into a row of racks: their outlines and their depth; `null` when
 * the geometry is not a rectangle, or too narrow for the racks and their aisles.
 */
export function rackLayout(
  geometry: SketchGeometry,
  options: RackRowOptions,
): { racks: Pt[][]; depth: number } | null {
  const corners = rectangleOf(geometry)
  const count = Math.floor(options.count)
  if (!corners || count < 2) return null
  const [p0, p1, , p3] = corners
  const first: Pt = [p1[0] - p0[0], p1[1] - p0[1]]
  const second: Pt = [p3[0] - p0[0], p3[1] - p0[1]]
  const firstLonger = Math.hypot(...first) >= Math.hypot(...second)
  const alongLong = (options.along ?? 'long') === 'long'
  // Racks run along one side and stand side by side across the other.
  const [along, across] = firstLonger === alongLong ? [first, second] : [second, first]
  const width = Math.hypot(...across)
  const depth = (width - (count - 1) * options.aisle) / count
  if (!(depth > 0)) return null
  const unit: Pt = [across[0] / width, across[1] / width]
  const racks = Array.from({ length: count }, (_, i) => {
    const offset = i * (depth + options.aisle)
    const start: Pt = [p0[0] + unit[0] * offset, p0[1] + unit[1] * offset]
    const end: Pt = [start[0] + along[0], start[1] + along[1]]
    const deep: Pt = [unit[0] * depth, unit[1] * depth]
    const corners: Pt[] = [
      start,
      end,
      [end[0] + deep[0], end[1] + deep[1]],
      [start[0] + deep[0], start[1] + deep[1]],
    ]
    return corners
  })
  return { racks, depth }
}

/** The four corners of a rectangle (in any direction), or `null` for another shape. */
export function rectangleOf(geometry: SketchGeometry): [Pt, Pt, Pt, Pt] | null {
  if (geometry.type !== 'Polygon' || geometry.coordinates.length !== 1) return null
  const ring = openRing(geometry.coordinates[0]!.map((p) => [p[0], p[1]] as Pt))
  if (ring.length !== 4) return null
  for (let i = 0; i < 4; i++) {
    const [a, b, c] = [ring[i]!, ring[(i + 1) % 4]!, ring[(i + 2) % 4]!]
    const e1: Pt = [b[0] - a[0], b[1] - a[1]]
    const e2: Pt = [c[0] - b[0], c[1] - b[1]]
    const lengths = Math.hypot(...e1) * Math.hypot(...e2)
    // Right angles, within about a tenth of a degree.
    if (!lengths || Math.abs(e1[0] * e2[0] + e1[1] * e2[1]) / lengths > 0.002) return null
  }
  return ring as [Pt, Pt, Pt, Pt]
}

/**
 * The direction the shapes are drawn along, degrees in (-45, 45]: that of the first one's
 * longest edge, turned by right angles. A series follows it by default, so that copies of
 * racks drawn square to a turned hall line up with them.
 */
export function axisOf(items: readonly EditorItem[]): number {
  let best: { length: number; angle: number } | null = null
  for (const edge of items.flatMap((i) => shapes.edges(i.geometry)).slice(0, 64)) {
    const length = Math.hypot(edge.b[0] - edge.a[0], edge.b[1] - edge.a[1])
    if (!best || length > best.length + 1e-9) {
      const angle = (Math.atan2(edge.b[1] - edge.a[1], edge.b[0] - edge.a[0]) * 180) / Math.PI
      best = { length, angle }
    }
  }
  if (!best) return 0
  const turned = ((((best.angle + 45) % 90) + 90) % 90) - 45
  return turned === -45 ? 45 : micro(turned)
}

/** How far the shapes reach along the direction `angle` (degrees) and across it, metres. */
export function extentAlong(items: readonly EditorItem[], angle: number): [number, number] {
  const [u, v] = axes(angle)
  const points = items.flatMap((i) => shapes.allPoints(i.geometry))
  if (!points.length) return [0, 0]
  const along = points.map((p) => p[0] * u[0] + p[1] * u[1])
  const across = points.map((p) => p[0] * v[0] + p[1] * v[1])
  return [
    micro(Math.max(...along) - Math.min(...along)),
    micro(Math.max(...across) - Math.min(...across)),
  ]
}

function axes(degrees: number): [Pt, Pt] {
  const radians = (degrees * Math.PI) / 180
  const [cos, sin] = [Math.cos(radians), Math.sin(radians)]
  return [
    [cos, sin],
    [-sin, cos],
  ]
}

/** Copies of `items` moved by each offset in turn, with ids of their own. */
function copiesOf(
  document: EditorDocument,
  items: readonly EditorItem[],
  offsets: readonly Pt[],
): EditorItem[] {
  const taken = new Set<string>()
  return offsets.flatMap((offset) =>
    items.map((item) => {
      const properties = withoutDevices(item.properties)
      const id = document.newId(idPrefix(properties.layer), taken)
      taken.add(id)
      return {
        id,
        geometry: exact(shapes.translate(item.geometry, offset[0], offset[1])),
        properties: { ...properties, id },
      }
    }),
  )
}

function withoutDevices(properties: SketchProperties): SketchProperties {
  const { sources: _devices, ...rest } = properties
  return rest as SketchProperties
}

function polygon(ring: Pt[]): SketchGeometry {
  const points = ring.map((p) => [micro(p[0]), micro(p[1])])
  return { type: 'Polygon', coordinates: [[...points, points[0]!]] as never }
}

/** Coordinates to the micrometre, so that 10 + 8.4 is 18.4. */
function exact(geometry: SketchGeometry): SketchGeometry {
  const fix = (value: unknown): unknown =>
    typeof value === 'number' ? micro(value) : Array.isArray(value) ? value.map(fix) : value
  return { ...geometry, coordinates: fix(geometry.coordinates) } as SketchGeometry
}

/** To the micrometre, dividing by a power of ten: `18.4`, never `18.400000000000002`. */
function micro(value: number): number {
  return Math.round(value * 1e6) / 1e6 + 0
}
