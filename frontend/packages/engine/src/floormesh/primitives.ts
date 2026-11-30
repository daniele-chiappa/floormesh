/**
 * Floor scene primitives → Three.js objects.
 *
 * `PrimitiveRenderer` is the seam between the renderer-agnostic scene
 * (ADR-0001) and a way of drawing it. The 2D renderer draws every primitive
 * flat on the floor, seen from above: polygons filled, extrusions as filled
 * footprints with an outline (and a structured rack's bays), polylines as lines or ribbons, fixtures with
 * their widget's icon, other instances and models as footprints of their scale.
 * Lintels are not drawn: a plan is cut below them, so a door shows its gap in
 * the wall (ADR-0022).
 * The 3D renderer (`primitives3d.ts`) implements the same interface with lit
 * volumes (ADR-0019).
 *
 * In 2D nothing is depth-tested: objects are drawn in `draw_order`, and
 * entities above everything else. The plan is drawn in merged buffers (iteration 15): one
 * mesh of triangles and one set of line segments for each layer, kind, draw order and
 * material, however many primitives they hold, so that a drawing of 200,000 lines is a few
 * hundred draw calls; each buffer knows which primitive each run of its vertices is
 * (`primitiveAt`). Openings, which move, and fixtures, instanced by icon, stay apart.
 */

import * as THREE from 'three/webgpu'
import { CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js'

import type { FloorScene, LayerSelection, Primitive, Ring, Style } from '@floormesh/contracts'
import { FixtureBatches } from './fixtures'
import { disposeOpening, openingObject, openingOf } from './openings'
import { layerVisible } from './layers'
import type { OpeningInstances } from './openings3d'
import { patterned } from './patterns'
import { ORDER_STEP } from '../core/order'
import { SolidPrimitiveRenderer } from './primitives3d'
import { bayLines, rackStructure } from './racks'
import { verticalSymbol } from './verticals2d'
import type { Eye, WallView } from './walls3d'
import type { WidgetLibrary } from './widgets'

/** A stairs' or a shaft's symbol when its primitive says no stroke. */
const SYMBOL_STROKE = '#5d6773'

export type RenderMode = '2d' | '3d'

export interface PrimitiveLayer {
  readonly group: THREE.Group
  /** Ids of primitives this renderer does not draw. */
  readonly skipped: readonly string[]
  setLayers(selection: LayerSelection | null): void
  /** The view's pixels a metre: the labels of areas too small to hold them are hidden. */
  setScale?(pixelsPerMetre: number): void
  /**
   * How the floor's walls are drawn in 3D (iteration 19): whole, cut down where `eye` looks
   * into a building, or low; at once, or from `now` (ms) on, going up or down (`stepWalls`).
   */
  setWalls?(view: WallView, eye?: Eye | null, now?: number): void
  /** Walls going up or down moved on to `now` (ms); whether some still are. */
  stepWalls?(now: number): boolean
  /** Its walls' runs, those set lower than their top (by id), and their meshes. */
  inspectWalls?(): { runs: number; down: string[]; meshes: number }
  /** Its stairs and ramps drawn in 3D, and their meshes (ADR-0064). */
  inspectFlights?(): { drawn: number; meshes: number }
  /** Its ceilings and rooms' labels in 3D: how many are shown, of how many. */
  inspectRooms?(): Record<'ceilings' | 'labels', { shown: number; of: number }>
  /** In 3D, the labels of rooms shown where they fit and no wall hides them (iteration 19). */
  setEye?(eye: LabelEye): void
  /**
   * In 3D, whether its walls, as they stand now, are between two points (site metres, z
   * above its floor): in plan, along their lines, rather than against their triangles.
   */
  wallsHide?(from: readonly number[], to: readonly number[]): boolean
  /**
   * In 3D, its doors, gates and windows, instanced (iteration 21): moved and coloured by
   * their live entities through it. In 2D each is an object of its own (`openingOf`).
   */
  readonly openings?: OpeningInstances
  dispose(): void
}

/** Where the camera is, for the labels of rooms in 3D (iteration 19). */
export interface LabelEye {
  /** Site metres, z above the layer's floor. */
  camera: readonly [number, number, number]
  /** Whether a point (site metres, z above the floor) is on the screen. */
  inView(point: readonly number[]): boolean
  /** The screen's pixels a metre at a point. */
  scaleAt(point: readonly number[]): number
}

export interface PrimitiveRenderer {
  readonly mode: RenderMode
  build(scene: FloorScene): PrimitiveLayer
}

export { ENTITY_ORDER, ORDER_STEP } from '../core/order'

/**
 * `widgets` lets the renderer draw fixtures (models referencing `widget:<id>`)
 * with their widget's icon; without it, they are drawn as footprints.
 */
export function createPrimitiveRenderer(
  mode: RenderMode,
  widgets?: WidgetLibrary,
): PrimitiveRenderer {
  return mode === '3d' ? new SolidPrimitiveRenderer(widgets) : new FlatPrimitiveRenderer(widgets)
}

interface Tagged {
  layer: string
  kind: string
}

export class FlatPrimitiveRenderer implements PrimitiveRenderer {
  readonly mode = '2d'

  constructor(private readonly widgets?: WidgetLibrary) {}

  build(scene: FloorScene): PrimitiveLayer {
    const group = new THREE.Group()
    group.name = `floor:${scene.floor.id}`
    const materials = new MaterialCache()
    const plan = new PlanBatches(materials)
    const fixtures = this.widgets ? new FixtureBatches(this.widgets) : null
    const skipped: string[] = []
    const openings: THREE.Object3D[] = []
    for (const primitive of scene.primitives) {
      if (fixtures?.add(primitive)) continue
      if (primitive.type === 'opening') {
        // Doors, gates and windows open and close with their entity: each on its own.
        const object = openingObject(primitive, '2d', primitive.draw_order * ORDER_STEP)
        object.name = primitive.id
        object.userData = { ...object.userData, layer: primitive.layer, kind: primitive.kind }
        openings.push(object)
      } else if (!plan.add(primitive)) {
        skipped.push(primitive.id)
      }
    }
    for (const batch of plan.build()) group.add(batch)
    for (const opening of openings) group.add(opening)
    // Fixture meshes belong to the widget library: dispose the instances, not the geometry.
    const instances = fixtures?.build() ?? []
    for (const { layer, group: batch } of instances) {
      batch.root.name = batch.key
      batch.root.userData = { layer, kind: 'fixture' } satisfies Tagged
      group.add(batch.root)
    }
    const shared = new Set<THREE.Object3D>(instances.map((i) => i.group.root))
    const labels = areaLabels(scene.primitives)
    for (const label of labels) group.add(label.holder)
    return {
      group,
      skipped,
      setLayers(selection) {
        for (const child of group.children) {
          const { layer, kind } = child.userData as Tagged
          child.visible = layerVisible(selection, layer, kind)
        }
      },
      setScale(pixelsPerMetre) {
        for (const label of labels) label.object.visible = label.fits(pixelsPerMetre)
      },
      dispose() {
        for (const label of labels) label.object.element.remove() // not removed with the group
        for (const child of group.children) {
          if (shared.has(child)) continue
          if (openingOf(child)) {
            disposeOpening(child)
            continue
          }
          child.traverse((object) => {
            if (object instanceof THREE.Mesh || object instanceof THREE.Line)
              object.geometry.dispose()
          })
        }
        for (const { group: batch } of instances) batch.dispose()
        materials.dispose()
      },
    }
  }
}

// --- merged buffers ------------------------------------------------------------------------

/** Which primitive a vertex of a merged buffer is part of: `ids[i]` from vertex `starts[i]`. */
export interface Merged {
  ids: string[]
  starts: Uint32Array
}

/** The primitive whose vertices hold `vertex` in a merged buffer, or `null`. */
export function primitiveAt(object: THREE.Object3D, vertex: number): string | null {
  const { ids, starts } = object.userData as Partial<Merged>
  if (!ids || !starts || vertex < 0) return null
  let low = 0
  let high = starts.length - 1
  while (low < high) {
    const middle = (low + high + 1) >> 1
    if (starts[middle]! <= vertex) low = middle
    else high = middle - 1
  }
  return starts[low]! <= vertex ? (ids[low] ?? null) : null
}

/** A growing buffer of floats, three per vertex. */
class Floats {
  private data = new Float32Array(3 * 256)
  length = 0

  vertex(x: number, y: number): void {
    // Site (x, y) on the floor plane of the y-up world: (x, 0, −y).
    this.room(3)
    this.data[this.length++] = x
    this.data[this.length++] = 0
    this.data[this.length++] = 0 - y // never −0
  }

  append(values: Float32Array): void {
    this.room(values.length)
    this.data.set(values, this.length)
    this.length += values.length
  }

  get vertices(): number {
    return this.length / 3
  }

  done(): Float32Array {
    return this.data.slice(0, this.length)
  }

  private room(more: number): void {
    if (this.length + more <= this.data.length) return
    let size = this.data.length * 2
    while (size < this.length + more) size *= 2
    const bigger = new Float32Array(size)
    bigger.set(this.data.subarray(0, this.length))
    this.data = bigger
  }
}

/** One material's triangles or line segments in a batch, with the primitives they draw. */
class Run {
  readonly positions = new Floats()
  readonly ids: string[] = []
  readonly starts: number[] = []

  constructor(
    readonly material: THREE.Material,
    readonly lines: boolean,
    readonly order: number,
  ) {}

  /** What follows is `id`'s. */
  of(id: string): this {
    if (this.ids[this.ids.length - 1] !== id) {
      this.ids.push(id)
      this.starts.push(this.positions.vertices)
    }
    return this
  }

  /** Segments along `points`, back to the first if `closed` (and not closed already). */
  path(points: readonly Point[], closed: boolean): void {
    const [first, end] = [points[0], points[points.length - 1]]
    const shut = !!first && !!end && first[0] === end[0] && first[1] === end[1]
    const last = closed && !shut && points.length > 2 ? points.length : points.length - 1
    for (let i = 0; i < last; i++) {
      const a = points[i]!
      const b = points[(i + 1) % points.length]!
      this.positions.vertex(a[0]!, a[1]!)
      this.positions.vertex(b[0]!, b[1]!)
    }
  }
}

/** The plan's primitives by layer, kind and draw order, each with its runs. */
class PlanBatches {
  private readonly batches = new Map<
    string,
    { layer: string; kind: string; runs: Map<string, Run> }
  >()

  constructor(private readonly materials: MaterialCache) {}

  /** Adds what of `primitive` the plan draws; `false` when nothing. */
  add(primitive: Primitive): boolean {
    const order = primitive.draw_order * ORDER_STEP
    const run = (material: THREE.Material, lines: boolean, at: number): Run =>
      this.run(primitive, material, lines, at).of(primitive.id)
    switch (primitive.type) {
      case 'polygon': {
        const drawn = this.area(primitive.shape, primitive.holes, primitive.style, order, run)
        // Stairs, ramps and shafts: their symbol over the area they take up (ADR-0064).
        const symbol = verticalSymbol(primitive)
        if (symbol.length) {
          const style = { ...primitive.style, stroke: primitive.style.stroke ?? SYMBOL_STROKE }
          const lines = run(this.materials.stroke(style), true, order + 2)
          for (const segment of symbol) lines.path(segment, false)
        }
        return drawn || symbol.length > 0
      }
      case 'extrusion': {
        if (primitive.kind === 'lintel') return false
        const drawn = this.area(primitive.shape, primitive.holes, primitive.style, order, run)
        const structure = primitive.kind === 'rack' ? rackStructure(primitive.properties) : null
        if (drawn && structure && primitive.style.stroke) {
          // A structured rack's bays (ADR-0040), and the spine of a double-sided one.
          const bays = run(this.materials.stroke(primitive.style), true, order + 1)
          for (const [a, b] of bayLines(structure)) bays.path([a, b], false)
        }
        return drawn
      }
      case 'polyline': {
        const color = primitive.style.stroke ?? primitive.style.fill
        if (!color) return false
        const colored = { ...primitive.style, fill: color, stroke: color }
        if (primitive.width > 0) {
          run(this.materials.fill(colored), false, order).positions.append(
            ribbon(primitive.points, primitive.width, primitive.closed),
          )
        } else {
          run(this.materials.stroke(colored), true, order).path(primitive.points, primitive.closed)
        }
        return true
      }
      case 'instances':
        return this.footprints(primitive.transforms, primitive.style, order, run)
      case 'model':
        return this.footprints([primitive.transform], primitive.style, order, run)
      default:
        return false
    }
  }

  /** One group per layer, kind and draw order, a mesh or line segments per material. */
  build(): THREE.Group[] {
    const groups: THREE.Group[] = []
    for (const { layer, kind, runs } of this.batches.values()) {
      const group = new THREE.Group()
      group.name = `${layer}:${kind}`
      const drawn = new Set<string>()
      for (const run of runs.values()) {
        if (!run.positions.length) continue
        const geometry = new THREE.BufferGeometry()
        geometry.setAttribute('position', new THREE.BufferAttribute(run.positions.done(), 3))
        const object = run.lines
          ? new THREE.LineSegments(geometry, run.material)
          : new THREE.Mesh(geometry, run.material)
        object.renderOrder = run.order
        object.userData = { ids: run.ids, starts: Uint32Array.from(run.starts) } satisfies Merged
        for (const id of run.ids) drawn.add(id)
        group.add(object)
      }
      if (!group.children.length) continue
      group.userData = { layer, kind, primitives: drawn.size }
      groups.push(group)
    }
    return groups
  }

  private run(primitive: Primitive, material: THREE.Material, lines: boolean, order: number): Run {
    const key = `${primitive.layer}\u0000${primitive.kind}\u0000${primitive.draw_order}`
    let batch = this.batches.get(key)
    if (!batch) {
      batch = { layer: primitive.layer, kind: primitive.kind, runs: new Map() }
      this.batches.set(key, batch)
    }
    const at = `${material.uuid}:${lines}:${order}`
    let found = batch.runs.get(at)
    if (!found) {
      found = new Run(material, lines, order)
      batch.runs.set(at, found)
    }
    return found
  }

  private area(
    shape: Ring,
    holes: Ring[],
    style: Style,
    order: number,
    run: (material: THREE.Material, lines: boolean, at: number) => Run,
  ): boolean {
    if (style.fill) triangulate(shape, holes, run(this.materials.fill(style), false, order))
    if (style.stroke) {
      const outline = run(this.materials.stroke(style), true, order + 1)
      for (const ring of [shape, ...holes]) outline.path(ring, true)
    }
    return !!(style.fill || style.stroke)
  }

  private footprints(
    transforms: { translation: number[]; theta: number; scale: number[] }[],
    style: Style,
    order: number,
    run: (material: THREE.Material, lines: boolean, at: number) => Run,
  ): boolean {
    if (!style.fill && !style.stroke) style = { ...style, fill: '#9aa0a6' }
    for (const t of transforms) {
      const [x, y] = t.translation as [number, number]
      const [sx, sy] = t.scale as [number, number]
      const cos = Math.cos(t.theta)
      const sin = Math.sin(t.theta)
      const corners: [number, number][] = [
        [-sx / 2, -sy / 2],
        [sx / 2, -sy / 2],
        [sx / 2, sy / 2],
        [-sx / 2, sy / 2],
      ]
      const ring = corners.map(([u, v]) => [x + u * cos - v * sin, y + u * sin + v * cos])
      this.area(ring as Ring, [], style, order, run)
    }
    return transforms.length > 0
  }
}

/** A polygon's triangles, with its holes, into `run`. */
function triangulate(shape: Ring, holes: Ring[], run: Run): void {
  const contour = shape.map((p) => new THREE.Vector2(p[0], p[1]))
  const inner = holes.map((hole) => hole.map((p) => new THREE.Vector2(p[0], p[1])))
  // Triangulating drops a ring's closing point: index the points once it is done.
  const faces = THREE.ShapeUtils.triangulateShape(contour, inner)
  const points = [...contour, ...inner.flat()]
  for (const face of faces)
    for (const index of face) run.positions.vertex(points[index]!.x, points[index]!.y)
}

// --- area labels ---------------------------------------------------------------------------

/** Pixels: what an area must have around its label for it to be shown. */
const LABEL_ROOM_PX = 18
/** Pixels a character of a label takes, about. */
const LABEL_CHAR_PX = 6

export interface AreaLabel {
  holder: THREE.Group
  object: CSS2DObject
  /** Where it stands, site metres. */
  at: readonly [number, number]
  fits(pixelsPerMetre: number): boolean
}

/**
 * The labels areas say they have (ADR-0062): a room's number and name, at its
 * `label_at`, `above` metres above the floor, shown while the room is wide enough on
 * screen to hold it.
 */
export function areaLabels(primitives: readonly Primitive[], above = 0): AreaLabel[] {
  const result: AreaLabel[] = []
  for (const primitive of primitives) {
    if (primitive.type !== 'polygon') continue
    const { label, label_at: at } = primitive.properties as { label?: unknown; label_at?: unknown }
    if (typeof label !== 'string' || !label || !Array.isArray(at) || at.length < 2) continue
    const [x, y] = at as [number, number]
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue
    const xs = primitive.shape.map((p) => p[0]!)
    const ys = primitive.shape.map((p) => p[1]!)
    const width = Math.max(...xs) - Math.min(...xs)
    const height = Math.max(...ys) - Math.min(...ys)
    const element = document.createElement('div')
    element.className = 'floormesh-area-label'
    element.textContent = label
    Object.assign(element.style, {
      font: '11px/1.2 system-ui, sans-serif',
      color: '#3c4043',
      textShadow: '0 0 2px #fff, 0 0 2px #fff',
      whiteSpace: 'nowrap',
      pointerEvents: 'none',
    })
    const object = new CSS2DObject(element)
    object.position.set(x, above, 0 - y) // above the floor plane of the y-up world
    const holder = new THREE.Group()
    holder.name = `label:${primitive.id}`
    holder.userData = { layer: primitive.layer, kind: primitive.kind } satisfies Tagged
    holder.add(object)
    const needed = label.length * LABEL_CHAR_PX
    result.push({
      holder,
      object,
      at: [x, y],
      fits: (scale) => Math.min(width, height) * scale >= LABEL_ROOM_PX && width * scale >= needed,
    })
  }
  return result
}

// --- geometry ------------------------------------------------------------------------------

type Point = readonly [number, number] | readonly number[]

/**
 * Triangles of a polyline `width` metres wide, in world coordinates (y-up):
 * two per segment, without joins. Good enough for markings seen from above.
 * `heights`, one a point, lift each point (a route climbing stairs, ADR-0065).
 */
export function ribbon(
  points: readonly Point[],
  width: number,
  closed: boolean,
  heights: readonly number[] | null = null,
): Float32Array {
  const segments: [Point, Point, number, number][] = []
  const at = (i: number) => heights?.[i] ?? 0
  for (let i = 1; i < points.length; i++)
    segments.push([points[i - 1]!, points[i]!, at(i - 1), at(i)])
  if (closed && points.length > 2)
    segments.push([points[points.length - 1]!, points[0]!, at(points.length - 1), at(0)])
  const half = width / 2
  const out = new Float32Array(segments.length * 18)
  let o = 0
  for (const [a, b, za, zb] of segments) {
    const dx = b[0]! - a[0]!
    const dy = b[1]! - a[1]!
    const length = Math.hypot(dx, dy) || 1
    const nx = (-dy / length) * half
    const ny = (dx / length) * half
    const corners = [
      [a[0]! + nx, a[1]! + ny, za],
      [a[0]! - nx, a[1]! - ny, za],
      [b[0]! - nx, b[1]! - ny, zb],
      [a[0]! + nx, a[1]! + ny, za],
      [b[0]! - nx, b[1]! - ny, zb],
      [b[0]! + nx, b[1]! + ny, zb],
    ]
    for (const [x, y, z] of corners) {
      out[o++] = x!
      out[o++] = z!
      out[o++] = -y!
    }
  }
  return out
}

// --- materials -----------------------------------------------------------------------------

class MaterialCache {
  private materials = new Map<string, THREE.Material>()

  fill(style: Style): THREE.Material {
    const key = `fill:${style.fill}:${style.opacity}:${style.pattern ?? ''}`
    let material = this.materials.get(key)
    if (!material) {
      const plain = new THREE.MeshBasicNodeMaterial({
        color: new THREE.Color(style.fill ?? '#9aa0a6'),
        opacity: style.opacity,
        transparent: true,
        depthTest: false,
        depthWrite: false,
        side: THREE.DoubleSide,
      })
      material = patterned(plain, style)
      this.materials.set(key, material)
    }
    return material
  }

  stroke(style: Style): THREE.Material {
    const key = `stroke:${style.stroke}:${style.opacity}`
    let material = this.materials.get(key)
    if (!material) {
      material = new THREE.LineBasicNodeMaterial({
        color: new THREE.Color(style.stroke ?? '#5f6368'),
        opacity: Math.min(1, style.opacity + 0.3),
        transparent: true,
        depthTest: false,
        depthWrite: false,
      })
      this.materials.set(key, material)
    }
    return material
  }

  dispose(): void {
    for (const material of this.materials.values()) material.dispose()
    this.materials.clear()
  }
}
