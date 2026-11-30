/**
 * The floor's built scene as read-only geometry for the editor: what the
 * drawings produced, to snap to and to select for hiding or converting.
 */

import type {
  FloorScene,
  Primitive,
  RackStructure,
  SketchGeometry,
  SketchProperties,
} from '@floormesh/contracts'
import { at, rackStructure } from '../racks'
import type { EditorItem } from './document'
import type { ItemSource } from './hittest'
import type { ReferenceShape } from './snap'

export interface ReferenceItem extends ReferenceShape {
  layer: string
  kind: string
  primitive: Primitive
}

export function referenceItems(
  scene: FloorScene,
  include: (primitive: Primitive) => boolean = () => true,
): ReferenceItem[] {
  return scene.primitives.flatMap((primitive) => {
    if (!include(primitive)) return []
    const geometry = geometryOf(primitive)
    return geometry
      ? [{ id: primitive.id, layer: primitive.layer, kind: primitive.kind, geometry, primitive }]
      : []
  })
}

function geometryOf(primitive: Primitive): SketchGeometry | null {
  switch (primitive.type) {
    case 'polygon':
    case 'extrusion': {
      const close = (ring: number[][]): [number, number][] => {
        const points = ring.map((p) => [p[0]!, p[1]!] as [number, number])
        return [...points, points[0]!]
      }
      const rings = [primitive.shape, ...primitive.holes].map((r) => close(r as number[][]))
      return { type: 'Polygon', coordinates: rings as never }
    }
    case 'polyline': {
      const points = primitive.points.map((p) => [p[0], p[1]] as [number, number])
      if (primitive.closed && points.length > 2) points.push(points[0]!)
      return points.length >= 2 ? { type: 'LineString', coordinates: points as never } : null
    }
    case 'model': {
      const [x, y] = primitive.transform.translation
      return { type: 'Point', coordinates: [x, y] }
    }
    default:
      return null
  }
}

/** Drawings as a read-only item source, for hit-testing. */
export function referenceSource(items: readonly ReferenceItem[]): ItemSource {
  const byId = new Map(items.map((item) => [item.id, item]))
  const ids = items.map((item) => item.id)
  return {
    ids: () => ids,
    get: (id) => {
      const item = byId.get(id)
      return item && { id, geometry: item.geometry, properties: { layer: item.layer } }
    },
  }
}

/**
 * A drawing element as a sketch item that builds the same way: same id, layer
 * and meaning (zone type and name, wall height, rack levels). `null` for what
 * the sketch cannot hold (instances, models).
 */
export function convertToSketch(item: ReferenceItem): EditorItem | null {
  const primitive = item.primitive
  const own = primitive.properties
  const name = typeof own.name === 'string' ? own.name : undefined
  const base: SketchProperties = {
    layer: primitive.layer,
    id: primitive.id,
    ...(name ? { name } : {}),
  }
  let properties: SketchProperties
  let geometry = item.geometry
  switch (primitive.kind) {
    case 'floor':
      properties = { ...base, generator: 'floor' }
      break
    case 'zone':
      properties = { ...base, generator: 'zone', type: String(own.type ?? 'zone') }
      break
    case 'wall':
    case 'column':
      // The drawing's wall (or pillar) is its footprint: keep it as is.
      properties = {
        ...base,
        generator: 'wall',
        mode: 'solid',
        ...(primitive.kind === 'column' ? { kind: 'column' } : {}),
        ...(primitive.type === 'extrusion' ? { height: primitive.height } : {}),
      }
      break
    case 'rack': {
      const structure = rackStructure(own)
      properties = {
        ...base,
        generator: 'rack',
        ...(typeof own.levels === 'number' ? { levels: own.levels } : {}),
        ...(typeof own.level_height === 'number' ? { level_height: own.level_height } : {}),
        ...(primitive.type === 'extrusion' && primitive.base_z > 0
          ? { base_z: primitive.base_z }
          : {}),
        ...(structure && primitive.type === 'extrusion'
          ? structureSettings(structure, primitive.height, own)
          : {}),
      }
      if (structure) {
        // Its centre line, from its start: the same run, numbered the same way.
        const [a, b] = [
          at(structure, 0, structure.depth / 2),
          at(structure, structure.length, structure.depth / 2),
        ]
        geometry = { type: 'LineString', coordinates: [a, b] as never }
        properties.depth = structure.depth
      }
      break
    }
    case 'location':
      // A storage location drawn by hand (ADR-0040): its code, height and base.
      properties = {
        ...base,
        generator: 'location',
        ...Object.fromEntries(
          (['code', 'height', 'base_z'] as const)
            .filter((key) => own[key] !== undefined)
            .map((key) => [key, own[key]]),
        ),
      }
      break
    default:
      if (primitive.type === 'model' || primitive.type === 'instances') return null
      properties = { ...base, generator: 'passthrough' }
  }
  if (primitive.type === 'model' || primitive.type === 'instances') return null
  return { id: primitive.id, geometry, properties }
}

/** A structured rack's settings (ADR-0040), to build the same bays again from its footprint. */
function structureSettings(
  structure: RackStructure,
  height: number,
  own: Record<string, unknown>,
): Record<string, string | number | boolean | number[] | string[]> {
  const tops = [...structure.levels.slice(1), height]
  const heights = structure.levels.map((bottom, i) => Math.round((tops[i]! - bottom) * 1000) / 1000)
  // Its codes' settings, as the build kept them (the codes themselves are worked out again).
  const codes = Object.fromEntries(
    CODE_SETTINGS.filter((key) => own[key] !== undefined).map((key) => [key, own[key]]),
  ) as Record<string, string | number | string[]>
  return {
    type: structure.type,
    bay_width: Math.round((structure.length / structure.bays) * 1000) / 1000,
    slots_per_bay: structure.slots,
    ...(structure.sides === 2 ? { double_sided: true } : {}),
    ...(new Set(heights).size > 1 ? { level_heights: heights } : {}),
    ...codes,
  }
}

/** The generator's code settings it keeps on a rack's primitive (ADR-0040). */
const CODE_SETTINGS = [
  'code_pattern',
  'aisle',
  'aisle_b',
  'numbering',
  'first_column',
  'column_step',
  'first_level',
  'first_slot',
  'codes',
] as const
