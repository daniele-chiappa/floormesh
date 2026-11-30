/**
 * What elements of the drawings become in the sketch (ADR-0057, iteration 15): walls on a
 * line or an outline, their axis or one of their faces on it; zones and floors from
 * closed outlines; racks from footprints (a block's, a rectangle drawn in CAD); storage
 * locations; doors from their opening; stairs and ramps on a walking line or filling a
 * rectangle, elevators' shafts from outlines (ADR-0064). Each keeps the element's id, so
 * that the original, hidden once converted, is replaced where views use it.
 */

import type { SketchGeometry, SketchProperties } from '@floormesh/contracts'
import {
  boxAt,
  boxOf,
  inBox,
  offsetPath,
  openRing,
  signedArea,
  type Box,
  type Pt,
} from '../../core/editor/geometry'
import type { EditorItem } from './document'
import type { ReferenceItem } from './reference'
import { DEFAULT_STAIRS, RAMP_WIDTH } from './stairs-tool'

export type ConvertTarget =
  'wall' | 'zone' | 'floor' | 'rack' | 'location' | 'door' | 'stairs' | 'ramp' | 'elevator'

/** Stairs filling a rectangle: one flight along it, or two side by side. */
export type StairsShape = 'straight' | 'U'

/** How much of its rectangle an outline fills, at least, to be stairs or a ramp. */
export const FILLED = 0.9
/** How wide a U's flights are, and how long they run, at least, metres. */
export const FLIGHT_MIN = 0.6
/** Between a U's two flights, metres (as `make_stairs`'). */
export const WELL = 0.1
const WIDTHS = { stairs: DEFAULT_STAIRS.width, ramp: RAMP_WIDTH }

/**
 * Where a wall stands on its line: its `axis` on it, or one of its faces, the wall to
 * the `left` or the `right` of the line's direction; on an outline, the wall `inside`
 * (its outer face on the line) or `outside` (its inner face on it).
 */
export type WallSide = 'axis' | 'left' | 'right' | 'inside' | 'outside'

export interface ConvertOptions {
  /** Walls: metres (0.2 by default). */
  thickness?: number
  /** Walls: metres (3 by default). */
  height?: number
  side?: WallSide
  /** Zones: their type (`zone` by default). */
  zoneType?: string
  /** Stairs in a rectangle: one flight or two (`straight` by default). */
  shape?: StairsShape
  /** Stairs and ramps on a line: metres (theirs by default). */
  width?: number
  /** Stairs, ramps and shafts: the floor they reach (the next one up by default). */
  to?: string
  /** Stairs and ramps: where they climb from. On a line, its end nearer it; in a
   * rectangle, its corner nearer it (the outline's first point by default). */
  foot?: Pt
}

/** An element's shape, as conversions read it. */
type Shape = { kind: 'line'; points: Pt[] } | { kind: 'ring'; points: Pt[] } | { kind: 'point' }

function shapeOf(geometry: SketchGeometry): Shape | null {
  switch (geometry.type) {
    case 'Point':
      return { kind: 'point' }
    case 'Polygon': {
      const ring = openRing(geometry.coordinates[0] as Pt[])
      return ring.length >= 3 ? { kind: 'ring', points: ring } : null
    }
    case 'LineString': {
      const points = geometry.coordinates as Pt[]
      const first = points[0]
      const last = points[points.length - 1]
      // A polyline whose ends meet is an outline, as CAD draws many.
      const closed =
        points.length >= 4 && !!first && !!last && first[0] === last[0] && first[1] === last[1]
      if (closed) return { kind: 'ring', points: openRing(points) }
      return points.length >= 2 ? { kind: 'line', points: [...points] } : null
    }
    default:
      return null
  }
}

/** What an element can become, from its shape. */
export function targetsOf(item: ReferenceItem): ConvertTarget[] {
  const shape = shapeOf(item.geometry)
  if (!shape) return []
  if (shape.kind === 'point') return ['location']
  if (shape.kind === 'line') return ['wall', 'door', 'stairs', 'ramp']
  const climbs: ConvertTarget[] = rectangle(shape.points) ? ['stairs', 'ramp'] : []
  return ['wall', 'zone', 'floor', 'rack', 'location', ...climbs, 'elevator']
}

/** The rectangle an outline fills, `FILLED` of it at least (stairs drawn in CAD by their
 * outline); `null` for another shape. */
export function rectangle(ring: readonly Pt[]): Box | null {
  const box = boxOf(ring)
  if (!box || box.high - box.low <= 0) return null
  const area = (box.end - box.start) * (box.high - box.low)
  return Math.abs(signedArea(ring)) >= FILLED * area ? box : null
}

/**
 * The walking line of stairs (or a ramp) filling `box`, and how wide they are, climbing
 * from its end nearer `foot`: one flight along it, as wide as it; or (`U`) two side by
 * side, `WELL` apart, the first the one nearer `foot`, and at the far end a landing as
 * deep as they are wide. `null` when a U's flights would be under `FLIGHT_MIN`.
 */
export function climbing(
  box: Box,
  foot: Pt,
  shape: StairsShape = 'straight',
): { points: Pt[]; width: number } | null {
  const [s, t] = inBox(box, foot)
  const fromStart = s - box.start <= box.end - s
  const [near, far] = fromStart ? [box.start, box.end] : [box.end, box.start]
  if (shape === 'straight') {
    const middle = (box.low + box.high) / 2
    return {
      points: [boxAt(box, near, middle), boxAt(box, far, middle)],
      width: box.high - box.low,
    }
  }
  const flight = (box.high - box.low - WELL) / 2
  if (flight < FLIGHT_MIN || box.end - box.start - flight < FLIGHT_MIN) return null
  const low = box.low + flight / 2
  const high = box.high - flight / 2
  const [first, second] = t - box.low <= box.high - t ? [low, high] : [high, low]
  const turn = fromStart ? far - flight / 2 : far + flight / 2
  const points = [
    boxAt(box, near, first),
    boxAt(box, turn, first),
    boxAt(box, turn, second),
    boxAt(box, near, second),
  ]
  return { points, width: flight }
}

/** The wall sides that fit an element: faces left or right of a line, inside or outside
 * an outline, the axis on either. */
export function sidesOf(item: ReferenceItem): WallSide[] {
  const shape = shapeOf(item.geometry)
  if (!shape || shape.kind === 'point') return []
  return shape.kind === 'line' ? ['axis', 'left', 'right'] : ['axis', 'inside', 'outside']
}

/**
 * `item` as a sketch item that builds a `target`, with the element's id and name;
 * `null` when its shape cannot be one (a line as a zone, an outline's side on a line, a
 * ramp in a U). Stairs and ramps reach the floor `to` (the next one up without it) and
 * climb from `foot`: on a line, from its end nearer it, `width` wide on its `side`; in a
 * rectangle, from its corner nearer it.
 */
export function convertTo(
  item: ReferenceItem,
  target: ConvertTarget,
  options: ConvertOptions = {},
): EditorItem | null {
  const shape = shapeOf(item.geometry)
  if (!shape || !targetsOf(item).includes(target)) return null
  const own = item.primitive.properties
  const base: SketchProperties = {
    id: item.id,
    layer: '',
    ...(typeof own.name === 'string' && own.name ? { name: own.name } : {}),
  }
  const polygon = (ring: Pt[]): SketchGeometry => ({
    type: 'Polygon',
    coordinates: [closeRing(ring)] as never,
  })
  switch (target) {
    case 'wall': {
      if (shape.kind === 'point') return null
      const thickness = options.thickness ?? 0.2
      const side = options.side ?? 'axis'
      const half = thickness / 2
      const properties: SketchProperties = {
        ...base,
        layer: 'walls',
        generator: 'wall',
        thickness,
        height: options.height ?? 3,
      }
      if (shape.kind === 'line') {
        if (side === 'inside' || side === 'outside') return null
        const moved =
          side === 'axis' ? shape.points : offsetPath(shape.points, side === 'left' ? half : -half)
        return { id: item.id, geometry: line(moved), properties }
      }
      if (side === 'left' || side === 'right') return null
      // Inside a counter-clockwise ring is its left: the wall moves in, or out.
      const inward = signedArea(shape.points) > 0 ? half : -half
      const moved =
        side === 'axis'
          ? shape.points
          : openRing(offsetPath(shape.points, side === 'inside' ? inward : -inward, true))
      return {
        id: item.id,
        geometry: polygon(moved),
        properties: { ...properties, mode: 'outline' }, // the ring is the walls' axis
      }
    }
    case 'zone': {
      if (shape.kind !== 'ring') return null
      const type = options.zoneType ?? 'zone'
      return {
        id: item.id,
        geometry: polygon(shape.points),
        properties: { ...base, layer: `zone:${type}`, generator: 'zone', type },
      }
    }
    case 'floor':
      if (shape.kind !== 'ring') return null
      return {
        id: item.id,
        geometry: polygon(shape.points),
        properties: { ...base, layer: 'floor', generator: 'floor' },
      }
    case 'rack':
      if (shape.kind !== 'ring') return null
      return {
        id: item.id,
        geometry: polygon(shape.points),
        properties: { ...base, layer: 'racks', generator: 'rack', levels: 1 },
      }
    case 'location':
      return {
        id: item.id,
        geometry: shape.kind === 'ring' ? polygon(shape.points) : item.geometry,
        properties: { ...base, layer: 'locations', generator: 'location' },
      }
    case 'door': {
      if (shape.kind !== 'line') return null
      // From jamb to jamb: the line's ends.
      const ends = [shape.points[0]!, shape.points[shape.points.length - 1]!]
      return {
        id: item.id,
        geometry: line(ends),
        properties: { ...base, layer: 'openings', generator: 'door' },
      }
    }
    case 'stairs':
    case 'ramp': {
      if (shape.kind === 'point') return null
      const stairsShape = options.shape ?? 'straight'
      const reach = options.to ? { to: options.to } : {}
      const properties: SketchProperties = {
        ...base,
        layer: target === 'stairs' ? 'stairs' : 'ramps',
        generator: target,
      }
      const usual = WIDTHS[target]
      if (shape.kind === 'line') {
        let side = options.side ?? 'axis'
        if (side === 'inside' || side === 'outside' || stairsShape !== 'straight') return null
        const width = options.width ?? usual
        let points = shape.points
        const foot = options.foot
        const last = points[points.length - 1]!
        if (foot && apart(foot, last) < apart(foot, points[0]!)) {
          // It climbs from the other end, on the same side.
          points = [...points].reverse()
          side = side === 'left' ? 'right' : side === 'right' ? 'left' : side
        }
        return {
          id: item.id,
          geometry: line(points),
          properties: {
            ...properties,
            ...(width !== usual ? { width } : {}),
            ...(side !== 'axis' ? { side } : {}),
            ...reach,
          },
        }
      }
      const box = rectangle(shape.points)
      const made =
        box && (target === 'stairs' || stairsShape === 'straight')
          ? climbing(box, options.foot ?? shape.points[0]!, stairsShape)
          : null
      if (!made) return null
      const width = round(made.width)
      return {
        id: item.id,
        geometry: line(made.points),
        properties: { ...properties, ...(width !== usual ? { width } : {}), ...reach },
      }
    }
    case 'elevator':
      if (shape.kind !== 'ring') return null
      return {
        id: item.id,
        geometry: polygon(shape.points),
        properties: {
          ...base,
          layer: 'elevators',
          generator: 'elevator',
          ...(options.to ? { to: options.to } : {}),
        },
      }
  }
}

const apart = (a: Pt, b: Pt) => Math.hypot(a[0] - b[0], a[1] - b[1])

const round = (n: number) => Math.round(n * 1e4) / 1e4 // a tenth of a millimetre

function line(points: readonly Pt[]): SketchGeometry {
  return { type: 'LineString', coordinates: points.map((p) => [round(p[0]), round(p[1])]) as never }
}

function closeRing(ring: readonly Pt[]): number[][] {
  const points = ring.map((p) => [round(p[0]), round(p[1])])
  return [...points, points[0]!]
}
