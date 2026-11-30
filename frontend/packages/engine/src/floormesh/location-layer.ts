/**
 * The storage locations of a floor, coloured by occupancy (ADR-0040): the slots of its
 * racks with codes, and the locations drawn by hand. In 3D each slot is a box at its
 * level; in 2D, seen from above, a rack's levels stack, so a cell is a column of slots
 * coloured by what they hold together (`columnOccupancy`). Only the current floor's.
 *
 * Racks' cells are one instanced mesh per floor, coloured per instance; locations drawn by
 * hand (few) are meshes of their own.
 */

import * as THREE from 'three/webgpu'

import type { FloorScene, RackStructure } from '@floormesh/contracts'
import { ON_FLOOR } from './primitives3d'
import { ORDER_STEP } from '../core/order'
import { at, rackStructure, slotIndex } from './racks'
import { ribbon, type RenderMode } from './primitives'

export type Occupancy = 'empty' | 'partial' | 'full' | 'blocked'

/** Colours by occupancy; `unknown`: a location the warehouse system has said nothing of. */
export const OCCUPANCY_COLORS: Record<Occupancy | 'unknown', string> = {
  empty: '#43a047',
  partial: '#f9a825',
  full: '#e53935',
  blocked: '#546e7a',
  unknown: '#b0bec5',
}

/** In 2D, above the racks (`draw_order` 20) and below the walls (30). */
const CELL_ORDER = 25 * ORDER_STEP

export type OccupancyOf = (map: string, code: string) => Occupancy | null | undefined

/** What the layer draws: a slot (3D) or a column of slots (2D), or a location drawn by hand. */
export interface LocationCell {
  map: string
  floor: string
  /** The rack, or the location drawn by hand, it belongs to. */
  source: string
  /** Its codes, from the bottom: one in 3D, a column's in 2D. */
  codes: string[]
  /** The levels of those codes (from 1); none for a location drawn by hand. */
  levels: number[]
  bay?: number
  slot?: number
  side?: number
  /** Its outline on the floor, in site metres. */
  corners: [number, number][]
  /** Its bottom above the floor, and its height (0: flat). */
  base: number
  height: number
  /** A rack's slot: its centre, direction and size, for drawing and picking. */
  box?: { x: number; y: number; theta: number; length: number; depth: number }
}

/** The cells of a floor's scene, as drawn in `mode`. */
export function cellsOf(scene: FloorScene, mode: RenderMode): LocationCell[] {
  const cells: LocationCell[] = []
  for (const p of scene.primitives) {
    if (p.type === 'extrusion' && p.kind === 'rack') {
      const structure = rackStructure(p.properties)
      if (structure?.codes.length)
        cells.push(...rackCells(scene, p.id, p.base_z, p.height, structure, mode))
    } else if (p.type === 'polygon' && p.kind === 'location') {
      const code = p.properties.code
      if (typeof code !== 'string' || !code) continue
      cells.push({
        map: scene.site,
        floor: scene.floor.id,
        source: p.id,
        codes: [code],
        levels: [],
        corners: p.shape.map((q) => [q[0]!, q[1]!] as [number, number]),
        base: Number(p.properties.base_z ?? 0) || 0,
        height: Number(p.properties.height ?? 0) || 0,
      })
    }
  }
  return cells
}

function rackCells(
  scene: FloorScene,
  rack: string,
  base: number,
  height: number,
  s: RackStructure,
  mode: RenderMode,
): LocationCell[] {
  const cells: LocationCell[] = []
  const bayWidth = s.length / s.bays
  const slotWidth = bayWidth / s.slots
  const sideDepth = s.depth / s.sides
  const tops = [...s.levels.slice(1), height]
  for (let side = 0; side < s.sides; side++)
    for (let bay = 0; bay < s.bays; bay++)
      for (let slot = 0; slot < s.slots; slot++) {
        const u = bay * bayWidth + slot * slotWidth
        const v = side * sideDepth
        const [x, y] = at(s, u + slotWidth / 2, v + sideDepth / 2)
        const shape = {
          map: scene.site,
          floor: scene.floor.id,
          source: rack,
          bay: bay + 1,
          slot: slot + 1,
          side: side + 1,
          corners: [
            at(s, u, v),
            at(s, u + slotWidth, v),
            at(s, u + slotWidth, v + sideDepth),
            at(s, u, v + sideDepth),
          ],
          box: { x, y, theta: s.theta, length: slotWidth, depth: sideDepth },
        }
        const levels = s.levels
          .map((bottom, level) => ({
            level,
            bottom,
            code: s.codes[slotIndex(s, bay, level, slot, side)] ?? '',
          }))
          .filter((l) => l.code !== '')
        if (!levels.length) continue
        if (mode === '2d') {
          cells.push({
            ...shape,
            codes: levels.map((l) => l.code),
            levels: levels.map((l) => l.level + 1),
            base,
            height,
          })
        } else {
          for (const l of levels)
            cells.push({
              ...shape,
              codes: [l.code],
              levels: [l.level + 1],
              base: base + l.bottom,
              height: tops[l.level]! - l.bottom,
            })
        }
      }
  return cells
}

/**
 * What a column of slots holds together, seen from above: blocked only if all its slots
 * are; otherwise full or empty if all the usable ones are, partial if not.
 */
export function columnOccupancy(
  values: readonly (Occupancy | null | undefined)[],
): Occupancy | null {
  const known = values.filter((v): v is Occupancy => !!v)
  if (!known.length) return null
  const usable = known.filter((v) => v !== 'blocked')
  if (!usable.length) return 'blocked'
  if (usable.every((v) => v === 'full')) return 'full'
  if (usable.every((v) => v === 'empty')) return 'empty'
  return 'partial'
}

export class LocationLayer {
  readonly group = new THREE.Group()
  readonly cells: LocationCell[]
  /** Racks' cells, one instance each, in this order. */
  private readonly boxed: LocationCell[]
  private readonly mesh: THREE.InstancedMesh | null = null
  private readonly drawn: { cell: LocationCell; mesh: THREE.Mesh }[] = []
  private readonly materials: THREE.Material[] = []
  /** Cells by their state now, for tests and inspection. */
  coloured: Record<Occupancy | 'unknown', number> = {
    empty: 0,
    partial: 0,
    full: 0,
    blocked: 0,
    unknown: 0,
  }

  constructor(
    scene: FloorScene,
    readonly mode: RenderMode,
  ) {
    this.group.name = `locations:${scene.floor.id}`
    this.cells = cellsOf(scene, mode)
    this.boxed = this.cells.filter((c) => c.box)
    if (this.boxed.length) {
      const geometry =
        mode === '3d'
          ? new THREE.BoxGeometry(1, 1, 1)
          : new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2)
      const material = this.material()
      this.mesh = new THREE.InstancedMesh(geometry, material, this.boxed.length)
      this.mesh.name = 'location-cells'
      const matrix = new THREE.Matrix4()
      const turn = new THREE.Quaternion()
      const up = new THREE.Vector3(0, 1, 0)
      this.boxed.forEach((cell, i) => {
        const box = cell.box!
        const flat = mode === '2d'
        // In 3D a slot's box leaves room for beams and uprights; in 2D a gap between cells.
        const size = new THREE.Vector3(
          box.length * (flat ? 0.86 : 0.82),
          flat ? 1 : Math.max(cell.height * 0.78, 0.05),
          box.depth * (flat ? 0.86 : 0.82),
        )
        const y = flat ? ON_FLOOR * 3 : cell.base + cell.height * 0.45
        matrix.compose(
          new THREE.Vector3(box.x, y, -box.y),
          turn.setFromAxisAngle(up, box.theta),
          size,
        )
        this.mesh!.setMatrixAt(i, matrix)
        this.mesh!.setColorAt(i, new THREE.Color(OCCUPANCY_COLORS.unknown))
      })
      this.mesh.instanceMatrix.needsUpdate = true
      if (mode === '2d') this.mesh.renderOrder = CELL_ORDER
      this.mesh.computeBoundingSphere()
      this.group.add(this.mesh)
    }
    for (const cell of this.cells.filter((c) => !c.box)) {
      const shape = new THREE.Shape(cell.corners.map(([x, y]) => new THREE.Vector2(x, y)))
      const tall = mode === '3d' && cell.height > 0
      const geometry = tall
        ? new THREE.ExtrudeGeometry(shape, { depth: cell.height, bevelEnabled: false })
        : new THREE.ShapeGeometry(shape)
      // Site (x, y) lies in z = 0: turn it into the floor plane of the y-up world.
      geometry
        .rotateX(-Math.PI / 2)
        .translate(0, mode === '3d' ? cell.base + ON_FLOOR * 3 : ON_FLOOR * 3, 0)
      const mesh = new THREE.Mesh(geometry, this.material())
      mesh.name = `location:${cell.codes[0]}`
      if (mode === '2d') mesh.renderOrder = CELL_ORDER
      this.drawn.push({ cell, mesh })
      this.group.add(mesh)
    }
  }

  private material(): THREE.Material {
    const material =
      this.mode === '3d'
        ? new THREE.MeshStandardMaterial({ color: '#ffffff', transparent: true, opacity: 0.85 })
        : new THREE.MeshBasicMaterial({
            color: '#ffffff',
            transparent: true,
            opacity: 0.7,
            depthTest: false,
            depthWrite: false,
          })
    this.materials.push(material)
    return material
  }

  /** Colour every cell by its occupancy now. */
  colour(occupancyOf: OccupancyOf): void {
    const counts = { empty: 0, partial: 0, full: 0, blocked: 0, unknown: 0 }
    const colourOf = (cell: LocationCell) => {
      const state = columnOccupancy(cell.codes.map((code) => occupancyOf(cell.map, code)))
      counts[state ?? 'unknown']++
      return new THREE.Color(OCCUPANCY_COLORS[state ?? 'unknown'])
    }
    if (this.mesh) {
      this.boxed.forEach((cell, i) => this.mesh!.setColorAt(i, colourOf(cell)))
      if (this.mesh.instanceColor) this.mesh.instanceColor.needsUpdate = true
    }
    for (const { cell, mesh } of this.drawn)
      (mesh.material as THREE.MeshBasicMaterial).color.copy(colourOf(cell))
    this.coloured = counts
  }

  /** The cell under a site point, seen from above (2D). */
  cellAt(x: number, y: number): LocationCell | null {
    for (const cell of this.cells) {
      if (cell.box) {
        const { theta, length, depth } = cell.box
        const [dx, dy] = [x - cell.box.x, y - cell.box.y]
        const u = dx * Math.cos(theta) + dy * Math.sin(theta)
        const v = -dx * Math.sin(theta) + dy * Math.cos(theta)
        if (Math.abs(u) <= length / 2 && Math.abs(v) <= depth / 2) return cell
      } else if (inside(cell.corners, x, y)) return cell
    }
    return null
  }

  /** The nearest cell a ray meets (3D). */
  cellOnRay(raycaster: THREE.Raycaster): LocationCell | null {
    const hits = raycaster.intersectObjects(this.group.children, false)
    for (const hit of hits) {
      if (hit.object === this.mesh && hit.instanceId !== undefined)
        return this.boxed[hit.instanceId] ?? null
      const drawn = this.drawn.find((d) => d.mesh === hit.object)
      if (drawn) return drawn.cell
    }
    return null
  }

  dispose(): void {
    this.mesh?.geometry.dispose()
    this.mesh?.dispose()
    for (const { mesh } of this.drawn) mesh.geometry.dispose()
    for (const material of this.materials) material.dispose()
  }
}

/** A storage location, by its map and code. */
export interface LocationMark {
  map: string
  code: string
}

/** A floor's cells that hold any of these locations, each once. */
export function cellsHolding(
  scene: FloorScene,
  mode: RenderMode,
  marks: readonly LocationMark[],
): LocationCell[] {
  const wanted = new Set(marks.map((m) => `${m.map}\u0000${m.code}`))
  return cellsOf(scene, mode).filter((c) =>
    c.codes.some((code) => wanted.has(`${c.map}\u0000${code}`)),
  )
}

/** The cell of `map` that holds `code`, among a floor's. */
export function cellOf(
  scene: FloorScene,
  mode: RenderMode,
  map: string,
  code: string,
): LocationCell | null {
  return cellsOf(scene, mode).find((c) => c.map === map && c.codes.includes(code)) ?? null
}

/**
 * A ring around a cell, to show where it is: a band along its outline in 2D; in 3D its
 * box (or its outline, extruded), filled lightly, with its edges. Drawn over everything,
 * so that racks do not hide it.
 */
export function cellOutline(cell: LocationCell, mode: RenderMode, color: string): THREE.Group {
  const group = new THREE.Group()
  group.name = 'location-highlight'
  const over = { color, transparent: true, depthTest: false, depthWrite: false }
  if (mode === '2d') {
    const geometry = new THREE.BufferGeometry()
    const size = cell.box ? Math.min(cell.box.length, cell.box.depth) : 1
    const band = ribbon(cell.corners, Math.min(0.25, size * 0.2), true)
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(band, 3))
    geometry.translate(0, ON_FLOOR * 4, 0)
    const mesh = new THREE.Mesh(
      geometry,
      new THREE.MeshBasicMaterial({ ...over, side: THREE.DoubleSide }),
    )
    mesh.renderOrder = CELL_ORDER + 1
    group.add(mesh)
    return group
  }
  let solid: THREE.BufferGeometry
  if (cell.box) {
    const { x, y, theta, length, depth } = cell.box
    const height = Math.max(cell.height, 0.05)
    solid = new THREE.BoxGeometry(length, height, depth)
      .rotateY(theta)
      .translate(x, cell.base + height / 2, -y)
  } else {
    const shape = new THREE.Shape(cell.corners.map(([x, y]) => new THREE.Vector2(x, y)))
    solid = (
      cell.height > 0
        ? new THREE.ExtrudeGeometry(shape, { depth: cell.height, bevelEnabled: false })
        : new THREE.ShapeGeometry(shape)
    )
      .rotateX(-Math.PI / 2)
      .translate(0, cell.base + ON_FLOOR * 3, 0)
  }
  const fill = new THREE.Mesh(solid, new THREE.MeshBasicMaterial({ ...over, opacity: 0.35 }))
  const edges = new THREE.LineSegments(
    new THREE.EdgesGeometry(solid),
    new THREE.LineBasicMaterial(over),
  )
  fill.renderOrder = edges.renderOrder = 1000
  group.add(fill, edges)
  return group
}

function inside(ring: readonly (readonly [number, number])[], x: number, y: number): boolean {
  let hit = false
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i]!
    const [xj, yj] = ring[j]!
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) hit = !hit
  }
  return hit
}
