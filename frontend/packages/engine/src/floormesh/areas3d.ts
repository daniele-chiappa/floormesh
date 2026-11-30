/**
 * A floor's areas in 3D, merged (iteration 21): its floors' slabs, zones and rooms, the
 * voids stairs and shafts leave, elevators' pits, stairs and ramps drawn flat, ceilings and
 * danger zones' curtains.
 *
 * As the plan in 2D (`PlanBatches`), a floor's areas are a group a layer and kind, holding
 * a mesh or a set of line segments a material however many areas they draw: three floors
 * of a thousand rooms are a few objects, not three thousand. Each mesh and set of lines
 * knows which area each run of its vertices is (`Merged`), for picking; layers, ghosts and
 * disposal go by group, ceilings by mesh. Translucent areas are drawn in a fixed order, by
 * their draw order and then as the scene lists them, as in 2D: two that overlap look the
 * same from anywhere, where one an object would swap colours as the camera goes round.
 */

import * as THREE from 'three/webgpu'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'

import { offsetPath, type Pt, signedArea } from '../core/editor/geometry'
import type { FloorInfo, PolygonPrimitive, Ring, Style } from '@floormesh/contracts'
import type { Merged } from './primitives'

/** Thickness of floor slabs, below the floor level (metres); a building's says its floor. */
export const SLAB = 0.08
/** How far a building's floor stands above the ground around it (iteration 19). */
export const ON_GROUND = 0.001
/** How far a building's slab stays inside its outer walls' faces, not to shimmer with the
 * walls of the floor below. */
export const SLAB_INSET = 0.01
/** How far a building's ceiling hangs under the slab of the floor above. */
export const UNDER_SLAB = 0.002
/** Height of zone areas and markings above the floor, to stay clear of it. */
export const ON_FLOOR = 0.01
/** Height of areas' outlines, over their fills. */
export const OUTLINE_Z = ON_FLOOR * 1.5
/** Height of the pulsing curtain around danger zones. */
export const CURTAIN = 0.6
/** The bottom of an elevator's shaft, on the floor it starts from (ADR-0064). */
export const PIT = '#4f545b'
/** Zone types that get a curtain. */
export const DANGER_TYPES: ReadonlySet<string> = new Set(['danger'])
/** `renderOrder` of translucent areas, after the opaque scene: the first, then a step each. */
export const AREA_ORDER = 1
const AREA_STEP = 1e-3
/** `renderOrder` of danger zones' curtains, after the areas. */
export const CURTAIN_ORDER = 2

type Point = readonly number[]
type Outline = readonly [Ring, readonly Ring[]]

/** The materials areas are drawn with (the floor's cache). */
export interface AreaMaterials {
  /** Opaque (or translucent by its opacity) lit surfaces: slabs, pits. */
  surface(style: Style): THREE.Material
  /** Translucent areas on the floor. */
  area(style: Style): THREE.Material
  ceiling(): THREE.Material
  /** Danger zones' curtains. */
  pulse(style: Style): THREE.Material
  line(style: Style): THREE.Material
}

/** What a mesh of a batch draws, beside its material. */
interface MeshKind {
  name: 'fill' | 'ceiling' | 'curtain'
  castShadow?: boolean
  receiveShadow?: boolean
  /** Translucent: drawn in the floor's order of translucent areas. */
  translucent?: boolean
  renderOrder?: number
  /** Where it falls in that order: its draw order. */
  order?: number
}

/** One material's triangles in a batch, with the areas they draw. */
class MeshRun {
  readonly parts: [string, THREE.BufferGeometry][] = []
  /** Where it first comes in the scene, for the order of translucent areas. */
  constructor(
    readonly material: THREE.Material,
    readonly kind: MeshKind,
    readonly first: number,
  ) {}

  add(id: string, geometry: THREE.BufferGeometry): void {
    this.parts.push([id, geometry.index ? toNonIndexed(geometry) : geometry])
  }
}

/** One material's line segments in a batch, at `OUTLINE_Z`. */
class LineRun {
  private data = new Float32Array(3 * 64)
  private length = 0
  readonly ids: string[] = []
  readonly starts: number[] = []

  constructor(readonly material: THREE.Material) {}

  /** A ring's segments, back to its first point. */
  ring(id: string, ring: readonly Point[]): void {
    if (this.ids[this.ids.length - 1] !== id) {
      this.ids.push(id)
      this.starts.push(this.length / 3)
    }
    const [first, end] = [ring[0], ring[ring.length - 1]]
    const shut = !!first && !!end && first[0] === end[0] && first[1] === end[1]
    const last = !shut && ring.length > 2 ? ring.length : ring.length - 1
    for (let i = 0; i < last; i++) {
      this.vertex(ring[i]!)
      this.vertex(ring[(i + 1) % ring.length]!)
    }
  }

  done(): Float32Array {
    return this.data.slice(0, this.length)
  }

  private vertex(p: Point): void {
    if (this.length + 3 > this.data.length) {
      const bigger = new Float32Array(this.data.length * 2)
      bigger.set(this.data)
      this.data = bigger
    }
    // Site (x, y) at `OUTLINE_Z` in the y-up world: (x, z, −y).
    this.data[this.length++] = p[0]!
    this.data[this.length++] = OUTLINE_Z
    this.data[this.length++] = 0 - p[1]! // never −0
  }
}

/** A floor's areas by layer and kind, each with its runs. */
export class AreaBatches {
  /** Areas drawn. */
  drawn = 0
  private readonly batches = new Map<
    string,
    {
      layer: string
      kind: string
      meshes: Map<string, MeshRun>
      lines: Map<string, LineRun>
      ids: Set<string>
      /** Areas with a ceiling, for `inspectRooms`. */
      ceilings: number
    }
  >()
  private added = 0

  constructor(
    private readonly materials: AreaMaterials,
    private readonly info: FloorInfo,
  ) {}

  /**
   * Adds what of an area is drawn: floors as slabs below the floor level, a building's on
   * its own slab (`FloorInfo.slab`) and under its ceiling; zones and markings as areas just
   * above it, a room under its false ceiling (iteration 19), a danger zone with its
   * curtain; outlines over them. `false` when nothing.
   */
  add(primitive: PolygonPrimitive): boolean {
    const { materials, info } = this
    const at = this.added++
    const style = primitive.style
    const id = primitive.id
    const batch = this.batch(primitive)
    const mesh = (material: THREE.Material, kind: MeshKind) => {
      const key = `${material.uuid}\u0000${kind.name}\u0000${kind.castShadow ?? false}\u0000${kind.order ?? 0}`
      let run = batch.meshes.get(key)
      if (!run) batch.meshes.set(key, (run = new MeshRun(material, kind, at)))
      return run
    }
    let drawn = false
    // The building's own floor, not one of its areas outside its walls (a yard).
    const building = primitive.kind === 'floor' && primitive.properties.building === primitive.id
    if (style.fill) {
      const shape = toShape(primitive.shape, primitive.holes)
      if (building) {
        const slab = prism(
          toShape(...inset(primitive.shape, primitive.holes)),
          -info.slab,
          ON_GROUND,
        )
        mesh(materials.surface(style), { name: 'fill', castShadow: true, receiveShadow: true }).add(
          id,
          slab,
        )
      } else if (primitive.kind === 'floor') {
        mesh(materials.surface(style), { name: 'fill', receiveShadow: true }).add(
          id,
          prism(shape, -SLAB, 0),
        )
      } else if (primitive.kind === 'elevator') {
        // An elevator's shaft: its pit, dark and opaque, between its walls (ADR-0064).
        const pit = materials.surface({ ...style, fill: PIT, opacity: 1 })
        mesh(pit, { name: 'fill', receiveShadow: true }).add(id, flat(shape))
      } else {
        const kind: MeshKind = {
          name: 'fill',
          receiveShadow: true,
          translucent: true,
          order: primitive.draw_order,
        }
        mesh(materials.area(style), kind).add(id, flat(shape))
      }
      drawn = true
    }
    const ceilings: number[] = []
    if (building && info.ceiling) ceilings.push(info.ceiling - UNDER_SLAB)
    const lower = Number(primitive.properties.ceiling)
    if (
      primitive.kind === 'zone' &&
      primitive.properties.type === 'room' &&
      lower > 0 &&
      (info.ceiling === null || lower < info.ceiling - UNDER_SLAB)
    )
      ceilings.push(lower)
    for (const height of ceilings) {
      const run = mesh(materials.ceiling(), { name: 'ceiling', receiveShadow: true })
      run.add(id, ceilingGeometry(ceilingParts(primitive), height))
      batch.ceilings++
      drawn = true
    }
    if (style.stroke) {
      const key = materials.line(style).uuid
      let run = batch.lines.get(key)
      if (!run) batch.lines.set(key, (run = new LineRun(materials.line(style))))
      for (const ring of [primitive.shape, ...primitive.holes]) run.ring(id, ring)
      drawn = true
    }
    if (primitive.kind === 'zone' && DANGER_TYPES.has(String(primitive.properties.type ?? ''))) {
      const curtain: MeshKind = { name: 'curtain', renderOrder: CURTAIN_ORDER }
      mesh(materials.pulse(style), curtain).add(id, curtainGeometry(primitive.shape))
      drawn = true
    }
    if (drawn) {
      batch.ids.add(id)
      this.drawn++
    }
    return drawn
  }

  /**
   * A group a layer and kind, a mesh a material and what it draws, a set of line segments
   * a material: each knowing the area each run of its vertices is.
   */
  build(): THREE.Group[] {
    // Translucent areas in a fixed order: by their draw order, then as the scene lists them.
    const translucent = [...this.batches.values()]
      .flatMap((batch) => [...batch.meshes.values()])
      .filter((run) => run.kind.translucent)
      .sort((a, b) => (a.kind.order ?? 0) - (b.kind.order ?? 0) || a.first - b.first)
    const orders = new Map(translucent.map((run, i) => [run, AREA_ORDER + i * AREA_STEP]))
    const groups: THREE.Group[] = []
    for (const { layer, kind, meshes, lines, ids, ceilings } of this.batches.values()) {
      const group = new THREE.Group()
      group.name = `${kind}:${layer}`
      for (const run of meshes.values()) {
        const merged = merge(run.parts)
        if (!merged) continue
        const mesh = new THREE.Mesh(merged.geometry, run.material)
        mesh.name = run.kind.name
        mesh.castShadow = run.kind.castShadow ?? false
        mesh.receiveShadow = run.kind.receiveShadow ?? false
        mesh.renderOrder = orders.get(run) ?? run.kind.renderOrder ?? 0
        mesh.userData = {
          ids: merged.ids,
          starts: merged.starts,
          ...(run.kind.name === 'ceiling' ? { ceiling: true, ceilings: merged.ids.length } : {}),
        }
        group.add(mesh)
      }
      for (const run of lines.values()) {
        const positions = run.done()
        if (!positions.length) continue
        const geometry = new THREE.BufferGeometry()
        geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3))
        const segments = new THREE.LineSegments(geometry, run.material)
        segments.name = 'outlines'
        segments.userData = { ids: run.ids, starts: Uint32Array.from(run.starts) } satisfies Merged
        group.add(segments)
      }
      if (!group.children.length) continue
      group.userData = { layer, kind, primitives: ids.size, ceilings }
      groups.push(group)
    }
    return groups
  }

  private batch(primitive: PolygonPrimitive) {
    const key = `${primitive.layer}\u0000${primitive.kind}`
    let batch = this.batches.get(key)
    if (!batch) {
      batch = {
        layer: primitive.layer,
        kind: primitive.kind,
        meshes: new Map(),
        lines: new Map(),
        ids: new Set(),
        ceilings: 0,
      }
      this.batches.set(key, batch)
    }
    return batch
  }
}

/** Geometries merged, with the area each run of their vertices is (`Merged`). */
function merge(
  parts: readonly [string, THREE.BufferGeometry][],
): ({ geometry: THREE.BufferGeometry } & Merged) | null {
  if (!parts.length) return null
  const geometries = parts.map(([, geometry]) => geometry)
  const geometry = geometries.length === 1 ? geometries[0]! : mergeGeometries(geometries)
  if (geometries.length > 1) for (const part of geometries) part.dispose()
  if (!geometry) return null
  const ids: string[] = []
  const starts: number[] = []
  let vertex = 0
  for (const [id, part] of parts) {
    if (ids[ids.length - 1] !== id) {
      ids.push(id)
      starts.push(vertex)
    }
    vertex += part.getAttribute('position').count
  }
  return { geometry, ids, starts: Uint32Array.from(starts) }
}

/** A geometry's triangles each with vertices of their own (merged buffers pick by vertex). */
function toNonIndexed(geometry: THREE.BufferGeometry): THREE.BufferGeometry {
  const plain = geometry.toNonIndexed()
  geometry.dispose()
  return plain
}

// --- geometry ------------------------------------------------------------------------------

export function toShape(
  ring: readonly Point[],
  holes: readonly (readonly Point[])[] = [],
): THREE.Shape {
  const shape = new THREE.Shape(ring.map((p) => new THREE.Vector2(p[0], p[1])))
  for (const hole of holes)
    shape.holes.push(new THREE.Path(hole.map((p) => new THREE.Vector2(p[0], p[1]))))
  return shape
}

/** A prism from `bottom` to `top` metres (site z), in the y-up world. */
export function prism(shape: THREE.Shape, bottom: number, top: number): THREE.BufferGeometry {
  const geometry = new THREE.ExtrudeGeometry(shape, {
    depth: Math.max(top - bottom, 0.001),
    bevelEnabled: false,
  })
  geometry.rotateX(-Math.PI / 2) // site z (the extrusion) becomes world y
  geometry.translate(0, bottom, 0)
  return geometry
}

/** An area on the floor, `ON_FLOOR` above it, facing up. */
function flat(shape: THREE.Shape): THREE.BufferGeometry {
  return new THREE.ShapeGeometry(shape).rotateX(-Math.PI / 2).translate(0, ON_FLOOR, 0)
}

/** A building's outline and holes `SLAB_INSET` inside its outer walls' faces. */
function inset(ring: Ring, holes: readonly Ring[]): [Pt[], Pt[][]] {
  const turn = signedArea(ring as readonly Pt[]) > 0 ? 1 : -1 // left is inside, counter-clockwise
  const moved = (r: Ring, distance: number) => offsetPath(r as readonly Pt[], distance, true)
  return [
    moved(ring, turn * SLAB_INSET),
    holes.map((hole) => moved(hole, (signedArea(hole as readonly Pt[]) > 0 ? -1 : 1) * SLAB_INSET)),
  ]
}

/**
 * A floor's or a room's ceiling as the build cut it where stairs and shafts go on above
 * (`ceiling_parts`, ADR-0064), else its own outline.
 */
export function ceilingParts(primitive: PolygonPrimitive): Outline[] {
  const parts = primitive.properties.ceiling_parts
  if (!Array.isArray(parts)) return [[primitive.shape, primitive.holes]]
  return parts.flatMap((part) => {
    const { shape, holes } = (part ?? {}) as { shape?: unknown; holes?: unknown }
    if (!Array.isArray(shape) || shape.length < 3) return []
    return [[shape as Ring, Array.isArray(holes) ? (holes as Ring[]) : []] as const]
  })
}

/**
 * A ceiling `height` above the floor (iteration 19): facing down, so that it is seen from
 * below only, from inside, and hides nothing from above; casting no shadow.
 */
function ceilingGeometry(parts: readonly Outline[], height: number): THREE.BufferGeometry {
  // Its outline mirrored, turned the other way than a floor's: in the same place, face down.
  const mirrored = (r: Ring) => r.map((p) => [p[0]!, -p[1]!])
  const shapes = parts.map(([ring, holes]) =>
    toNonIndexed(new THREE.ShapeGeometry(toShape(mirrored(ring), holes.map(mirrored)))),
  )
  const merged = shapes.length === 1 ? shapes[0]! : shapes.length ? mergeGeometries(shapes) : null
  if (shapes.length > 1) for (const shape of shapes) shape.dispose()
  return (merged ?? emptyArea()).rotateX(Math.PI / 2).translate(0, height, 0)
}

/** No triangles, with the attributes of an area's (to merge with them). */
function emptyArea(): THREE.BufferGeometry {
  const geometry = new THREE.BufferGeometry()
  for (const [name, size] of [
    ['position', 3],
    ['normal', 3],
    ['uv', 2],
  ] as const)
    geometry.setAttribute(name, new THREE.Float32BufferAttribute([], size))
  return geometry
}

/** Vertical quads along a ring, from the floor up to `CURTAIN`. */
export function curtainGeometry(ring: readonly Point[]): THREE.BufferGeometry {
  const positions: number[] = []
  for (let i = 1; i < ring.length; i++) {
    const [ax, ay] = ring[i - 1]!
    const [bx, by] = ring[i]!
    const [a0, a1, b0, b1] = [
      [ax!, ON_FLOOR, -ay!],
      [ax!, CURTAIN, -ay!],
      [bx!, ON_FLOOR, -by!],
      [bx!, CURTAIN, -by!],
    ]
    positions.push(...a0!, ...b0!, ...b1!, ...a0!, ...b1!, ...a1!)
  }
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
  geometry.computeVertexNormals()
  return geometry
}
