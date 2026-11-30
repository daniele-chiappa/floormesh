/**
 * The vertical handles of the 3D editor (ADR-0020): which vertical properties
 * an item has, where their handles stand, and how a height the pointer points
 * at becomes a property value. Pure math, in site metres (z up).
 */

import type { EditorDocument, EditorItem } from './document'
import type { Pt } from '../../core/editor/geometry'
import { heightsOf } from '../racks'
import { centroid } from './shapes'
import { OPENINGS } from './preview'
import { hostedOn } from './hosting'
import { texts } from '../texts'

export type VerticalProperty = 'z' | 'height' | 'base_z' | 'levels' | 'sill'

export interface VerticalHandle {
  id: string
  property: VerticalProperty
  /** Where the handle stands: site x, y, and its height above the floor. */
  at: [number, number, number]
  /** The property's value now. */
  value: number
  /** Heights the value is measured from (a wall's height from its base). */
  from: number
  /** Metres per unit of the value (a rack's level height; 1 otherwise). */
  unit: number
  /** Metres the handle stands above the height it sets (a fixture's: above the object). */
  lift?: number
  /** More properties set with it: a wall up to the floor above gets a height of its own. */
  patch?: Record<string, unknown>
  /** A sill's handle leaves the opening's head here (metres above the floor): its height
   * is what is between (iteration 19). */
  keep?: number
  /** Heights it is caught by, metres above the floor, and the highest it goes. */
  catches?: number[]
  max?: number
}

/** To the millimetre. */
const mm = (v: number) => Math.round(v * 1000) / 1000

/** Defaults of the built-in generators (`floormesh.mapping.generators.builtin`). */
export const DEFAULTS = { wallHeight: 3, rackLevels: 1, levelHeight: 1.5 }

/** A fixture's handle stands this high above it: a small object stays grabbable, to move it. */
export const FIXTURE_LIFT = 0.5

function number(value: unknown, fallback: number): number {
  const n = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(n) && value !== null && value !== '' ? n : fallback
}

/** The vertical handles of an item: a fixture's height; a wall's or rack's top and base.
 * A wall's top is where it is built (`built`: its type's height, the floor above's). */
export function verticalHandles(
  item: EditorItem,
  built?: { height: number; upToStorey: boolean },
): VerticalHandle[] {
  const p = item.properties
  const [x, y] = centroid(item.geometry)
  if (p.generator === 'fixture' && item.geometry.type === 'Point') {
    const z = number(p.z, 0)
    const lift = FIXTURE_LIFT
    return [{ id: item.id, property: 'z', at: [x, y, z + lift], value: z, from: 0, unit: 1, lift }]
  }
  const opening = typeof p.generator === 'string' ? OPENINGS[p.generator] : undefined
  if (opening && item.geometry.type !== 'Polygon') {
    // A door's or window's head, and a window's sill (iteration 19), at its middle.
    const sill = Math.max(0, number(p.sill, opening.sill))
    const height = number(p.height, opening.height)
    const head: VerticalHandle = {
      id: item.id,
      property: 'height',
      at: [x, y, sill + height],
      value: height,
      from: sill,
      unit: 1,
    }
    if (p.generator !== 'window' && sill === 0) return [head]
    return [
      head,
      {
        id: item.id,
        property: 'sill',
        at: [x, y, sill],
        value: sill,
        from: 0,
        unit: 1,
        keep: mm(sill + height),
      },
    ]
  }
  if (item.geometry.type === 'Point') return []
  const base = Math.max(0, number(p.base_z, 0))
  if (p.generator === 'wall') {
    const height = built?.height ?? number(p.height, DEFAULTS.wallHeight)
    return [
      {
        id: item.id,
        property: 'height',
        at: [x, y, base + height],
        value: height,
        from: base,
        unit: 1,
        // Dragged, a wall up to the floor above stands on its own (iteration 19).
        ...(built?.upToStorey ? { patch: { to_storey: false } } : {}),
      },
      { id: item.id, property: 'base_z', at: [x, y, base], value: base, from: 0, unit: 1 },
    ]
  }
  if (p.generator === 'tray') {
    // How high a cable tray hangs (ADR-0021).
    const hung = Math.max(0, number(p.base_z, 3))
    return [{ id: item.id, property: 'base_z', at: [x, y, hung], value: hung, from: 0, unit: 1 }]
  }
  if (p.generator === 'rack') {
    // Levels of their own heights (ADR-0040) are set in the properties, not dragged.
    const own = heightsOf(p.level_heights)
    if (own)
      return [{ id: item.id, property: 'base_z', at: [x, y, base], value: base, from: 0, unit: 1 }]
    const levels = Math.max(1, Math.round(number(p.levels, DEFAULTS.rackLevels)))
    const step = number(p.level_height, DEFAULTS.levelHeight)
    return [
      {
        id: item.id,
        property: 'levels',
        at: [x, y, base + levels * step],
        value: levels,
        from: base,
        unit: step,
      },
      { id: item.id, property: 'base_z', at: [x, y, base], value: base, from: 0, unit: 1 },
    ]
  }
  return []
}

/**
 * The heights an opening's handles are caught by, metres above the floor (iteration 19): its
 * head by its wall's segment's top and the other openings' heads on that wall, its sill by
 * the floor and the other windows' sills; and that top, which neither goes above. `top` says
 * a wall's segment's top; nothing for an opening on no wall.
 */
export function openingCatches(
  document: EditorDocument,
  opening: EditorItem,
  top: (wall: EditorItem, segment: number) => number,
): { heads: number[]; sills: number[]; max: number | null } {
  const wall =
    typeof opening.properties.wall === 'string' ? document.get(opening.properties.wall) : undefined
  const hosted = wall ? hostedOn(opening, wall) : null
  if (!wall || !hosted) return { heads: [], sills: [0], max: null }
  const max = top(wall, hosted.segment)
  const heads = [max]
  const sills = [0]
  for (const id of document.ids()) {
    const other = document.get(id)!
    const generator = other.properties.generator
    const kind = typeof generator === 'string' ? OPENINGS[generator] : undefined
    if (other.id === opening.id || !kind || other.properties.wall !== wall.id) continue
    const sill = Math.max(0, number(other.properties.sill, kind.sill))
    const head = mm(sill + number(other.properties.height, kind.height))
    if (!heads.includes(head)) heads.push(head)
    if (other.properties.generator === 'window' && !sills.includes(sill)) sills.push(sill)
  }
  return { heads, sills, max }
}

/** The property value for a handle dragged to `height` metres above the floor. */
export function valueAt(handle: VerticalHandle, height: number): number {
  const round = (v: number) => Math.round(v * 20) / 20 // to 5 cm: pointers are not more precise
  switch (handle.property) {
    case 'sill':
      // No higher than 5 cm under the head it leaves where it is.
      return Math.max(0, Math.min(round(height), mm((handle.keep ?? Infinity) - 0.05)))
    case 'levels':
      return Math.max(1, Math.round((height - handle.from) / handle.unit))
    case 'height':
      return Math.max(0.1, round(height - handle.from))
    default:
      return Math.max(0, round(height - (handle.lift ?? 0)))
  }
}

/** What a handle shows: its value in metres, or levels. */
export function describe(handle: VerticalHandle): string {
  if (handle.property === 'levels') return texts().levels(handle.value)
  const what = ({ z: 'height', height: 'height', base_z: 'base', sill: 'sill' } as const)[
    handle.property
  ]
  return texts().handle(what, texts().number(handle.value, 2))
}

/**
 * Where a ray meets the vertical plane through `anchor` that faces the ray
 * (its normal is the ray's horizontal direction): the height, in metres; `null`
 * for a ray looking straight down or away.
 */
export function heightOnRay(
  ray: { origin: [number, number, number]; direction: [number, number, number] },
  anchor: Pt,
): number | null {
  const [ox, oy, oz] = ray.origin
  const [dx, dy, dz] = ray.direction
  const horizontal = Math.hypot(dx, dy)
  if (horizontal < 1e-6) return null
  const [nx, ny] = [dx / horizontal, dy / horizontal]
  // Plane: n · (p - anchor) = 0, with p = o + t d.
  const t = (nx * (anchor[0] - ox) + ny * (anchor[1] - oy)) / (nx * dx + ny * dy)
  return t > 0 ? oz + t * dz : null
}
