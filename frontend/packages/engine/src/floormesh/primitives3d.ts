/**
 * Floor scene primitives as volumes, for the 3D mode (ADR-0019).
 *
 * The same scene as in 2D, built by the client: walls and columns as extrusions, merged
 * into a few buffers a floor (`walls3d`), and so are its areas (`areas3d`: floors as thin
 * slabs, zones as translucent areas on the floor with their outline, danger zones with a
 * pulsing translucent curtain along their edge, ceilings) and its stairs (`verticals3d`);
 * racks as shelves at their `levels` with uprights at their corners (structured racks,
 * ADR-0040: uprights at every bay, and beams or shelves at every level), polylines as
 * ribbons, instances and unknown models as boxes of their scale, fixtures with their
 * widget's 3D model (or its icon, flat). Everything is lit and depth-tested; layers toggle
 * by object, a merged one with all it draws.
 */

import * as THREE from 'three/webgpu'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'
import { float, sin, time } from 'three/tsl'
import { bricked, patterned } from './patterns'

import type {
  ExtrusionPrimitive,
  FloorScene,
  Primitive,
  RackStructure,
  Ring,
  Style,
  Transform,
} from '@floormesh/contracts'
import { AreaBatches, ON_FLOOR, prism, toShape } from './areas3d'
import { fixtureWidget } from './fixtures'
import { InstanceGroup } from './instances'
import { layerVisible } from './layers'
import { OpeningBatches } from './openings3d'
import { at, rackStructure } from './racks'
import type { LabelEye, PrimitiveLayer, PrimitiveRenderer } from './primitives'
import { areaLabels, ribbon } from './primitives'
import { FlightBatches, flightParts } from './verticals3d'
import { type Eye, WallBatches, wallGeometry, type WallView } from './walls3d'
import type { WidgetLibrary, WidgetMesh } from './widgets'

export {
  ceilingParts,
  CURTAIN,
  curtainGeometry,
  DANGER_TYPES,
  ON_FLOOR,
  ON_GROUND,
  prism,
  SLAB,
  SLAB_INSET,
  UNDER_SLAB,
} from './areas3d'

/** Metres above the floor a room's label stands in 3D (iteration 19). */
export const ROOM_LABEL_Z = 0.5
/** Stairs' stringers and handrails when their primitive says no stroke. */
const STEEL = '#5d6773'
/** Shelf thickness and upright width of racks. */
export const SHELF = 0.05
export const UPRIGHT = 0.08
/** Height and thickness of a pallet rack's beams. */
export const BEAM = 0.12
export const BEAM_DEPTH = 0.05

interface Tagged {
  layer: string
  kind: string
}

type Point = readonly number[]

/** The heights of a rack's shelves: from its base, every `level_height`, up to its height. */
export function shelfHeights(
  primitive: Pick<ExtrusionPrimitive, 'height' | 'properties'>,
): number[] {
  const levels = Number(primitive.properties.levels ?? 0)
  const step =
    Number(primitive.properties.level_height ?? 0) || (levels ? primitive.height / levels : 0)
  if (!levels || step <= 0) return []
  const heights: number[] = []
  for (let i = 0; i < levels && i * step < primitive.height; i++)
    heights.push(Math.round(i * step * 1e6) / 1e6)
  return heights
}

export class SolidPrimitiveRenderer implements PrimitiveRenderer {
  readonly mode = '3d'

  constructor(private readonly widgets?: WidgetLibrary) {}

  build(scene: FloorScene): PrimitiveLayer {
    const group = new THREE.Group()
    group.name = `floor:${scene.floor.id}`
    const materials = new SolidMaterials()
    const fixtures = new Map<string, { mesh: WidgetMesh; parts: string[]; items: Fixture[] }>()
    const walls = new WallBatches()
    const flights = new FlightBatches()
    const areas = new AreaBatches(materials, scene.floor)
    const openings = new OpeningBatches()
    const skipped: string[] = []
    for (const primitive of scene.primitives) {
      if (WallBatches.takes(primitive)) {
        const part = wallPart(primitive, materials)
        if (part) walls.add(primitive, wallGeometry(part.geometry), part.material)
        else skipped.push(primitive.id)
        continue
      }
      // Stairs and ramps: their steps or slopes, merged (ADR-0064); drawn flat, their area.
      const flight = primitive.type === 'polygon' ? flightParts(primitive) : null
      if (flight && primitive.type === 'polygon') {
        const steel = { ...primitive.style, fill: primitive.style.stroke ?? STEEL, opacity: 1 }
        const body = { ...primitive.style, opacity: 1 }
        flights.add(primitive, flight, materials.surface(body), materials.surface(steel))
        continue
      }
      // Doors, gates and windows: instances of a box, by layer and kind (iteration 21).
      if (primitive.type === 'opening') {
        openings.add(primitive)
        continue
      }
      // Floors, zones, voids, pits and ceilings: merged by layer and kind (iteration 21).
      if (primitive.type === 'polygon') {
        if (!areas.add(primitive)) skipped.push(primitive.id)
        continue
      }
      const fixture = this.fixture(primitive)
      if (fixture) {
        const batch = fixtures.get(fixture.meshId) ?? {
          mesh: fixture.mesh,
          parts: fixture.parts,
          items: [],
        }
        batch.items.push(fixture)
        fixtures.set(fixture.meshId, batch)
        continue
      }
      const object = solid(primitive, materials)
      if (!object) {
        skipped.push(primitive.id)
        continue
      }
      object.name = primitive.id
      object.userData = { ...object.userData, layer: primitive.layer, kind: primitive.kind }
      group.add(object)
    }
    const instances: InstanceGroup[] = []
    for (const [meshId, batch] of fixtures) {
      const instanced = new InstanceGroup(`fixtures:${meshId}`, batch.mesh.geometry, batch.parts, {
        capacity: batch.items.length,
        lit: true,
      })
      for (const item of batch.items) {
        instanced.add(item.primitive.id)
        instanced.setStyle(item.primitive.id, item.styles, 1)
        const [x, y, z] = item.primitive.transform.translation as [number, number, number]
        const [sx, sy, sz] = item.primitive.transform.scale as [number, number, number]
        instanced.place(item.primitive.id, {
          x,
          y,
          z: z + (item.flat ? ON_FLOOR * 2 : 0),
          theta: item.primitive.transform.theta,
          scaleLength: sx * item.scale[0],
          scaleWidth: sy * item.scale[1],
          scaleHeight: sz,
        })
      }
      instanced.flush()
      // One batch may hold fixtures of several layers: each keeps its own visibility below.
      instanced.root.userData = {
        layer: batch.items[0]!.primitive.layer,
        kind: 'fixture',
        layers: [...new Set(batch.items.map((i) => i.primitive.layer))],
        ids: instanced.ids(), // the fixture of each instance, for picking
      }
      instanced.root.name = instanced.key
      group.add(instanced.root)
      instances.push(instanced)
    }
    for (const mesh of walls.build()) group.add(mesh)
    for (const mesh of flights.build()) group.add(mesh)
    for (const batch of areas.build()) group.add(batch)
    for (const batch of openings.build()) group.add(batch)
    const shared = new Set<THREE.Object3D>(instances.map((i) => i.root))
    const ceilings: THREE.Object3D[] = []
    group.traverse((object) => {
      if (object.userData.ceiling) ceilings.push(object)
    })
    // Rooms' labels, half a metre above the floor: hidden until the camera says (`setEye`).
    const labels = areaLabels(scene.primitives, ROOM_LABEL_Z)
    for (const label of labels) {
      label.object.visible = false
      group.add(label.holder)
    }
    return {
      group,
      skipped,
      openings,
      setWalls(view: WallView, eye?: Eye | null, now?: number) {
        const cut = view.mode === 'cut' && eye ? walls.lookedPast(eye) : undefined
        walls.apply(view, cut, now ?? null)
        // Ceilings with walls whole only: cut down or low, the camera looks into the building.
        for (const ceiling of ceilings)
          ceiling.visible = view.mode === 'high' && !ceiling.userData.ghost
      },
      stepWalls(now: number) {
        return walls.step(now)
      },
      inspectWalls() {
        return { runs: walls.runs.runs.length, down: walls.down(), meshes: walls.meshes }
      },
      inspectFlights() {
        return { drawn: flights.drawn, meshes: flights.meshes }
      },
      inspectRooms() {
        const objects = labels.map((label) => label.object)
        // A merged ceiling is the ceilings of all the areas it draws.
        const weight = (o: THREE.Object3D) => Number(o.userData.ceilings ?? 1)
        const count = (all: THREE.Object3D[]) => ({
          shown: all.filter((o) => o.visible).reduce((n, o) => n + weight(o), 0),
          of: all.reduce((n, o) => n + weight(o), 0),
        })
        return {
          ceilings: count(ceilings),
          labels: { shown: objects.filter((o) => o.visible).length, of: objects.length },
        }
      },
      setEye(eye: LabelEye) {
        for (const label of labels) {
          const at = [label.at[0], label.at[1], ROOM_LABEL_Z]
          label.object.visible =
            eye.inView(at) && label.fits(eye.scaleAt(at)) && !walls.hides(eye.camera, at)
        }
      },
      wallsHide(from, to) {
        return walls.hides(from, to)
      },
      setLayers(selection) {
        for (const child of group.children) {
          const data = child.userData as Tagged & { layers?: string[] }
          child.visible = (data.layers ?? [data.layer]).some((layer) =>
            layerVisible(selection, layer, data.kind),
          )
        }
      },
      dispose() {
        for (const label of labels) label.object.element.remove() // not removed with the group
        for (const child of group.children) {
          if (shared.has(child)) continue
          child.traverse((object) => {
            if (object instanceof THREE.Mesh || object instanceof THREE.Line)
              object.geometry.dispose()
          })
        }
        for (const instanced of instances) instanced.dispose()
        openings.dispose()
        walls.dispose()
        materials.dispose()
      },
    }
  }

  /** A fixture drawn with its widget's 3D model, or its icon laid on the floor. */
  private fixture(primitive: Primitive): Fixture | null {
    const widget = fixtureWidget(primitive)
    if (!widget || primitive.type !== 'model' || !this.widgets?.ids.includes(widget)) return null
    const info = this.widgets.info(widget)!
    const view3d = info.spec.base.view3d
    const model = view3d?.model ?? (view3d?.fallback ? 'fallback' : null)
    const found3d = model && model in info.meshes ? this.widgets.mesh(widget, model) : undefined
    const icon = info.spec.base.view2d?.icon
    const found = found3d ?? (icon ? this.widgets.mesh(widget, icon) : undefined)
    if (!found) return null
    const size = info.spec.base.view2d?.size ?? found.mesh.size
    return {
      primitive,
      meshId: found.id,
      mesh: found.mesh,
      parts: this.widgets.parts(widget),
      styles: info.spec.base.parts ?? {},
      flat: !found3d,
      // Models are in metres; icons are baked at the base size and scaled to it.
      scale: found3d
        ? [1, 1]
        : [size[0]! / (found.mesh.size[0] || 1), size[1]! / (found.mesh.size[1] || 1)],
    }
  }
}

interface Fixture {
  primitive: Extract<Primitive, { type: 'model' }>
  meshId: string
  mesh: WidgetMesh
  parts: string[]
  styles: Record<
    string,
    { color: string | null; effect: 'none' | 'blink' | 'pulse' | null } | undefined
  >
  flat: boolean
  scale: [number, number]
}

// --- geometry ------------------------------------------------------------------------------

function solid(primitive: Primitive, materials: SolidMaterials): THREE.Object3D | null {
  switch (primitive.type) {
    case 'extrusion': {
      const structure = primitive.kind === 'rack' ? rackStructure(primitive.properties) : null
      if (structure) return structuredRack(primitive, structure, materials)
      return primitive.kind === 'rack' && shelfHeights(primitive).length
        ? rack(primitive, materials)
        : volume(primitive, materials)
    }
    case 'polyline': {
      const color = primitive.style.stroke ?? primitive.style.fill
      if (!color) return null
      const style = { ...primitive.style, fill: color }
      const tall = Number(primitive.properties.height ?? 0)
      if (primitive.width > 0 && tall > 0) {
        // A wall (or a rack) drawn as a centre line: a box per segment, `height` high.
        const bottom = Math.max(0, Number(primitive.properties.base_z ?? 0))
        const mesh = new THREE.Mesh(
          segmentBoxes(primitive.points, primitive.width, primitive.closed, bottom, tall),
          materials.surface({ ...style, fill: color }),
        )
        mesh.castShadow = true
        mesh.receiveShadow = true
        return mesh
      }
      const heights = pointHeights(primitive)
      if (primitive.width > 0) {
        const geometry = new THREE.BufferGeometry()
        const points = ribbon(primitive.points, primitive.width, primitive.closed, heights)
        for (let i = 1; i < points.length; i += 3) points[i] = points[i]! + ON_FLOOR * 2
        geometry.setAttribute('position', new THREE.BufferAttribute(points, 3))
        geometry.computeVertexNormals()
        return new THREE.Mesh(geometry, materials.surface(style))
      }
      const points = primitive.points.map(
        (q, i) => new THREE.Vector3(q[0], ON_FLOOR * 2 + (heights?.[i] ?? 0), -q[1]!),
      )
      if (primitive.closed && points.length > 2) points.push(points[0]!.clone())
      return new THREE.Line(new THREE.BufferGeometry().setFromPoints(points), materials.line(style))
    }
    case 'instances':
      return boxes(primitive.transforms, primitive.style, materials)
    case 'model':
      return boxes([primitive.transform], primitive.style, materials)
    default:
      return null
  }
}

/**
 * How high each point of a polyline is above its floor, when it says (`properties.z`, a
 * number a point: a route climbing stairs, ADR-0065); `null` when it does not.
 */
export function pointHeights(primitive: Primitive): number[] | null {
  if (primitive.type !== 'polyline') return null
  const said = primitive.properties.z
  if (!Array.isArray(said) || said.length !== primitive.points.length) return null
  return said.every((h) => typeof h === 'number' && Number.isFinite(h)) ? (said as number[]) : null
}

/** Boxes along a polyline, `width` wide, from `bottom` to `bottom + height` (site metres). */
export function segmentBoxes(
  points: readonly Point[],
  width: number,
  closed: boolean,
  bottom: number,
  height: number,
): THREE.BufferGeometry {
  const pairs: [Point, Point][] = []
  for (let i = 1; i < points.length; i++) pairs.push([points[i - 1]!, points[i]!])
  if (closed && points.length > 2) pairs.push([points[points.length - 1]!, points[0]!])
  const boxes = pairs.map(([a, b]) => {
    const dx = b[0]! - a[0]!
    const dy = b[1]! - a[1]!
    // Overlap the joints by half the width, so that corners close.
    const length = Math.hypot(dx, dy) + width
    const box = new THREE.BoxGeometry(length, height, width)
    box.rotateY(Math.atan2(dy, dx)) // site heading → world yaw (site y is world -z)
    box.translate((a[0]! + b[0]!) / 2, bottom + height / 2, -(a[1]! + b[1]!) / 2)
    return box
  })
  return boxes.length ? mergeGeometries(boxes) : new THREE.BufferGeometry()
}

/** A wall's volume and its material, for the floor's wall batches; `null` with no colour. */
function wallPart(
  primitive: Primitive,
  materials: SolidMaterials,
): { geometry: THREE.BufferGeometry; material: THREE.Material } | null {
  if (primitive.type === 'extrusion') {
    const shape = toShape(primitive.shape, primitive.holes)
    const top = primitive.base_z + primitive.height
    return {
      geometry: prism(shape, primitive.base_z, top),
      material: wallMaterial(primitive, primitive.style, materials),
    }
  }
  if (primitive.type !== 'polyline') return null
  // A wall drawn as a centre line: a box per segment, `height` high.
  const color = primitive.style.stroke ?? primitive.style.fill
  if (!color) return null
  const bottom = Math.max(0, Number(primitive.properties.base_z ?? 0))
  const tall = Number(primitive.properties.height ?? 0)
  return {
    geometry: segmentBoxes(primitive.points, primitive.width, primitive.closed, bottom, tall),
    material: wallMaterial(primitive, { ...primitive.style, fill: color }, materials),
  }
}

/** A wall's surface, of bricks if its type says so: its own, to be cut down (iteration 19). */
function wallMaterial(primitive: Primitive, style: Style, materials: SolidMaterials) {
  return primitive.properties.finish === 'brick' ? materials.bricks(style) : materials.wall(style)
}

function volume(primitive: ExtrusionPrimitive, materials: SolidMaterials): THREE.Object3D {
  const mesh = new THREE.Mesh(
    prism(
      toShape(primitive.shape, primitive.holes),
      primitive.base_z,
      primitive.base_z + primitive.height,
    ),
    materials.surface(primitive.style),
  )
  mesh.castShadow = true
  mesh.receiveShadow = true
  return mesh
}

/**
 * A rack: a shelf at every level, and uprights at the corners of its outline,
 * merged into two meshes (shelves, uprights) to keep draw calls low.
 */
function rack(primitive: ExtrusionPrimitive, materials: SolidMaterials): THREE.Object3D {
  const group = new THREE.Group()
  const shape = toShape(primitive.shape, primitive.holes)
  const top = primitive.base_z + primitive.height
  const levels = [...shelfHeights(primitive).map((h) => primitive.base_z + h), top - SHELF]
  const shelves = new THREE.Mesh(
    mergeGeometries(levels.map((height) => prism(shape, height, height + SHELF))),
    materials.surface(primitive.style),
  )
  shelves.name = 'shelves'
  const posts = new THREE.Mesh(
    mergeGeometries(
      corners(primitive.shape).map((corner) =>
        new THREE.BoxGeometry(UPRIGHT, primitive.height, UPRIGHT).translate(
          corner[0]!,
          primitive.base_z + primitive.height / 2,
          -corner[1]!,
        ),
      ),
    ),
    materials.surface({
      ...primitive.style,
      fill: primitive.style.stroke ?? primitive.style.fill ?? '#5d6773',
    }),
  )
  posts.name = 'uprights'
  for (const mesh of [shelves, posts]) {
    mesh.castShadow = true
    mesh.receiveShadow = true
    group.add(mesh)
  }
  return group
}

/**
 * A structured rack (ADR-0040): uprights at every bay on each face, and beams along
 * each face at every level above the floor and at the top (pallet racks), or a shelf
 * at every level and the top (shelving). Two meshes, as a plain rack.
 */
function structuredRack(
  primitive: ExtrusionPrimitive,
  s: RackStructure,
  materials: SolidMaterials,
): THREE.Object3D {
  const group = new THREE.Group()
  const base = primitive.base_z
  const top = base + primitive.height
  const bay = s.length / s.bays
  const faces = s.sides === 2 ? [0, s.depth / 2, s.depth] : [0, s.depth]
  const inside = (value: number, size: number) =>
    Math.min(Math.max(value, UPRIGHT / 2), size - UPRIGHT / 2)
  const uprights: THREE.BufferGeometry[] = []
  for (let b = 0; b <= s.bays; b++)
    for (const v of faces)
      uprights.push(
        runBox(s, inside(b * bay, s.length), inside(v, s.depth), UPRIGHT, UPRIGHT, base, top),
      )
  const levels: THREE.BufferGeometry[] = []
  if (s.type === 'pallet') {
    const heights = [...s.levels.filter((z) => z > 0).map((z) => base + z), top - BEAM]
    for (const z of heights)
      for (const v of faces)
        levels.push(runBox(s, s.length / 2, inside(v, s.depth), s.length, BEAM_DEPTH, z, z + BEAM))
  } else {
    const heights = [...s.levels.map((z) => base + Math.max(z, ON_FLOOR)), top - SHELF]
    for (const z of heights)
      levels.push(runBox(s, s.length / 2, s.depth / 2, s.length, s.depth, z, z + SHELF))
  }
  const shelves = new THREE.Mesh(mergeGeometries(levels), materials.surface(primitive.style))
  shelves.name = 'shelves'
  const posts = new THREE.Mesh(
    mergeGeometries(uprights),
    materials.surface({
      ...primitive.style,
      fill: primitive.style.stroke ?? primitive.style.fill ?? '#5d6773',
    }),
  )
  posts.name = 'uprights'
  for (const mesh of [shelves, posts]) {
    mesh.castShadow = true
    mesh.receiveShadow = true
    group.add(mesh)
  }
  return group
}

/** A box in a run's frame: centred `u` along it and `v` across, `du` by `dv`, from `z0` to `z1`. */
function runBox(
  s: RackStructure,
  u: number,
  v: number,
  du: number,
  dv: number,
  z0: number,
  z1: number,
): THREE.BufferGeometry {
  const [x, y] = at(s, u, v)
  return new THREE.BoxGeometry(du, z1 - z0, dv).rotateY(s.theta).translate(x, (z0 + z1) / 2, -y)
}

/** The corners of a ring (its closing point once), pulled inwards by half an upright. */
export function corners(ring: Ring): Point[] {
  const points =
    ring.length > 1 && samePoint(ring[0]!, ring[ring.length - 1]!) ? ring.slice(0, -1) : ring
  const cx = points.reduce((sum, p) => sum + p[0]!, 0) / (points.length || 1)
  const cy = points.reduce((sum, p) => sum + p[1]!, 0) / (points.length || 1)
  return points.map((p) => {
    const dx = cx - p[0]!
    const dy = cy - p[1]!
    const length = Math.hypot(dx, dy) || 1
    const inset = Math.min(UPRIGHT / 2, length)
    return [p[0]! + (dx / length) * inset, p[1]! + (dy / length) * inset]
  })
}

function samePoint(a: Point, b: Point): boolean {
  return Math.abs(a[0]! - b[0]!) < 1e-9 && Math.abs(a[1]! - b[1]!) < 1e-9
}

/** Boxes of each transform's scale (x, y, and z as height, 1 m if flat), on the floor. */
function boxes(
  transforms: Transform[],
  style: Style,
  materials: SolidMaterials,
): THREE.Object3D | null {
  if (!transforms.length) return null
  const mesh = new THREE.InstancedMesh(
    new THREE.BoxGeometry(1, 1, 1).translate(0, 0.5, 0),
    materials.surface(style.fill ? style : { ...style, fill: '#9aa0a6' }),
    transforms.length,
  )
  const matrix = new THREE.Matrix4()
  const rotation = new THREE.Quaternion()
  const up = new THREE.Vector3(0, 1, 0)
  transforms.forEach((t, i) => {
    const [x, y, z] = t.translation as [number, number, number]
    const [sx, sy, sz] = t.scale as [number, number, number]
    matrix.compose(
      new THREE.Vector3(x, z, -y),
      rotation.setFromAxisAngle(up, t.theta),
      new THREE.Vector3(sx, sz > 0 && sz !== 1 ? sz : 1, sy),
    )
    mesh.setMatrixAt(i, matrix)
  })
  mesh.castShadow = true
  mesh.receiveShadow = true
  return mesh
}

// --- materials -----------------------------------------------------------------------------

class SolidMaterials {
  private readonly materials = new Map<string, THREE.Material>()

  /** Opaque (or translucent by its opacity) lit surfaces: floors, walls, racks. */
  surface(style: Style): THREE.Material {
    return this.cached(`surface:${style.fill}:${style.opacity}:${style.pattern ?? ''}`, () => {
      const translucent = style.opacity < 1
      const material = new THREE.MeshStandardNodeMaterial({
        color: new THREE.Color(style.fill ?? '#9aa0a6'),
        roughness: 0.9,
        metalness: 0,
        transparent: translucent,
        opacity: style.opacity,
        depthWrite: !translucent,
      })
      return patterned(material, style) // a lawn's grass (ADR-0062)
    })
  }

  /** A wall's surface: as a volume's, but a floor's walls' own, as they are cut down. */
  wall(style: Style): THREE.Material {
    return this.cached(`wall:${style.fill}:${style.opacity}`, () => {
      const translucent = style.opacity < 1
      return new THREE.MeshStandardNodeMaterial({
        color: new THREE.Color(style.fill ?? '#9aa0a6'),
        roughness: 0.9,
        metalness: 0,
        transparent: translucent,
        opacity: style.opacity,
        depthWrite: !translucent,
      })
    })
  }

  /** A wall's surface with bricks on the faces its `_brick` attribute says (`walls3d`). */
  bricks(style: Style): THREE.Material {
    return this.cached(`bricks:${style.fill}:${style.opacity}`, () => {
      const translucent = style.opacity < 1
      const material = new THREE.MeshStandardNodeMaterial({
        roughness: 0.95,
        metalness: 0,
        transparent: translucent,
        opacity: style.opacity,
        depthWrite: !translucent,
      })
      return bricked(material, style)
    })
  }

  /** Ceilings: an off-white, unlit, as no sun reaches them and a lit room shows them so. */
  ceiling(): THREE.Material {
    return this.cached('ceiling', () => {
      return new THREE.MeshBasicNodeMaterial({ color: new THREE.Color('#dedcd6') })
    })
  }

  /** Areas on the floor: translucent, never hiding what stands on them. */
  area(style: Style): THREE.Material {
    return this.cached(`area:${style.fill}:${style.opacity}:${style.pattern ?? ''}`, () => {
      const material = new THREE.MeshStandardNodeMaterial({
        color: new THREE.Color(style.fill ?? '#9aa0a6'),
        roughness: 1,
        metalness: 0,
        transparent: true,
        opacity: Math.min(style.opacity, 0.6),
        depthWrite: false,
        side: THREE.DoubleSide,
        polygonOffset: true,
        polygonOffsetFactor: -1,
      })
      return patterned(material, style)
    })
  }

  /** A translucent surface whose opacity pulses once a second (danger zones). */
  pulse(style: Style): THREE.Material {
    return this.cached(`pulse:${style.fill ?? style.stroke}`, () => {
      const material = new THREE.MeshBasicNodeMaterial({
        color: new THREE.Color(style.fill ?? style.stroke ?? '#e24b4a'),
        transparent: true,
        depthWrite: false,
        side: THREE.DoubleSide,
      })
      material.opacityNode = float(0.3).add(sin(time.mul(Math.PI * 2)).mul(0.15))
      return material
    })
  }

  line(style: Style): THREE.Material {
    return this.cached(`line:${style.stroke ?? style.fill}`, () => {
      return new THREE.LineBasicNodeMaterial({
        color: new THREE.Color(style.stroke ?? style.fill ?? '#5f6368'),
        transparent: true,
        opacity: Math.min(1, style.opacity + 0.3),
      })
    })
  }

  private cached(key: string, make: () => THREE.Material): THREE.Material {
    let material = this.materials.get(key)
    if (!material) this.materials.set(key, (material = make()))
    return material
  }

  dispose(): void {
    for (const material of this.materials.values()) material.dispose()
    this.materials.clear()
  }
}
