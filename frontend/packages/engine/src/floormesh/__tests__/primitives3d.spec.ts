import * as THREE from 'three/webgpu'
import { describe, expect, it } from 'vitest'

import type { FloorScene, ModelPrimitive, Primitive, WidgetInfo } from '@floormesh/contracts'
import { createPrimitiveRenderer, primitiveAt } from '../primitives'
import {
  corners,
  CURTAIN,
  ON_FLOOR,
  ON_GROUND,
  ROOM_LABEL_Z,
  shelfHeights,
  SLAB,
  SLAB_INSET,
  UNDER_SLAB,
} from '../primitives3d'
import { WidgetLibrary } from '../widgets'

const base = { floor: 'A1', tags: [], properties: {}, draw_order: 0 }
const style = { fill: '#cccccc', stroke: '#333333', stroke_width: 0.05, opacity: 1, pattern: null }
const square = [
  [0, 0],
  [4, 0],
  [4, 2],
  [0, 2],
  [0, 0],
] as never

function scene(...primitives: Primitive[]): FloorScene {
  return {
    schema_version: 1,
    north: null,
    site: 'demo',
    floor: { id: 'A1', name: null, elevation: 0, height: null, slab: 0.25, ceiling: null },
    bounds: { min: [0, 0], max: [10, 10] },
    primitives,
  }
}

const floor = {
  ...base,
  id: 'floor',
  layer: 'FLOOR',
  kind: 'floor',
  style,
  type: 'polygon',
  shape: square,
  holes: [],
} as Primitive
const wall = {
  ...base,
  id: 'wall',
  layer: 'A-WALL',
  kind: 'wall',
  style,
  type: 'extrusion',
  shape: square,
  holes: [],
  base_z: 0.5,
  height: 3,
} as Primitive
const rack = {
  ...base,
  id: 'rack',
  layer: 'RACKS',
  kind: 'rack',
  style,
  type: 'extrusion',
  shape: square,
  holes: [],
  base_z: 0,
  height: 6,
  properties: { levels: 5, level_height: 1.2 },
} as Primitive
const zone = {
  ...base,
  id: 'zone',
  layer: 'zone:danger',
  kind: 'zone',
  style: { ...style, opacity: 0.4 },
  type: 'polygon',
  shape: square,
  holes: [],
} as Primitive

/** The area of a flat geometry's triangles. */
function area(geometry: THREE.BufferGeometry): number {
  const position = geometry.getAttribute('position')
  const index = geometry.getIndex()
  const count = index ? index.count : position.count
  const corner = (i: number) =>
    new THREE.Vector3().fromBufferAttribute(position, index ? index.getX(i) : i)
  let total = 0
  for (let i = 0; i < count; i += 3) {
    const [a, b, c] = [corner(i), corner(i + 1), corner(i + 2)]
    total += b.sub(a).cross(c.sub(a)).length() / 2
  }
  return total
}

/** A floor's merged areas of a layer and kind: their mesh of `name` drawing `id`. */
function areaMesh(
  group: THREE.Object3D,
  batch: string,
  name: string,
  id: string,
): THREE.Mesh | undefined {
  return group
    .getObjectByName(batch)
    ?.children.find(
      (c) => c.name === name && (c.userData as { ids: string[] }).ids.includes(id),
    ) as THREE.Mesh | undefined
}

function bounds(object: THREE.Object3D): THREE.Box3 {
  object.updateMatrixWorld(true)
  return new THREE.Box3().setFromObject(object)
}

describe('3D primitives', () => {
  it('lay the floor as a slab below its level, and raise walls from their base', () => {
    const layer = createPrimitiveRenderer('3d').build(scene(floor, wall))
    const slab = areaMesh(layer.group, 'floor:FLOOR', 'fill', 'floor')! // its outline lies on it
    const volume = layer.group.children[0]! // the floor's walls, then its areas

    expect(bounds(slab!).min.y).toBeCloseTo(-SLAB)
    expect(bounds(slab!).max.y).toBeCloseTo(0)
    expect(bounds(volume!).min.y).toBeCloseTo(0.5)
    expect(bounds(volume!).max.y).toBeCloseTo(3.5)
    // site (x, y) → world (x, z = -y)
    expect(bounds(volume!).min.z).toBeCloseTo(-2)
    expect(bounds(volume!).max.x).toBeCloseTo(4)
    expect((volume as THREE.Mesh).castShadow).toBe(true)
  })

  it('merge a floor’s walls into a buffer a layer, kind and material, each vertex of its run', () => {
    const at = (id: string, x: number, more: Partial<Record<string, unknown>> = {}) =>
      ({
        ...wall,
        id,
        shape: [
          [x, 0],
          [x + 1, 0],
          [x + 1, 0.2],
          [x, 0.2],
          [x, 0],
        ],
        ...more,
      }) as Primitive
    const glass = { ...style, fill: '#9ec5e8', opacity: 0.35 }
    const layer = createPrimitiveRenderer('3d').build(
      scene(
        at('d1:lintel', 0, { kind: 'lintel', base_z: 2.1, height: 0.9, properties: { wall: 'b' } }),
        at('a', 0),
        at('b', 2),
        at('g', 4, { style: glass }),
        at('other', 6, { layer: 'B-WALL' }),
      ),
    )
    const meshes = layer.group.children as THREE.Mesh[]
    const data = meshes.map((m) => m.userData as { kind: string; layer: string; ids: string[] })

    expect(data.map((d) => [d.layer, d.kind, d.ids])).toEqual([
      ['A-WALL', 'lintel', ['d1:lintel']],
      ['A-WALL', 'wall', ['a', 'b']],
      ['A-WALL', 'wall', ['g']],
      ['B-WALL', 'wall', ['other']],
    ])
    const [lintel, plain] = meshes
    const starts = Array.from(plain!.userData.starts as Uint32Array)
    const runs = plain!.geometry.getAttribute('_run')
    expect(starts[0]).toBe(0)
    expect([runs.getX(0), runs.getX(starts[1]!)]).toEqual([0, 1]) // a, then b
    expect(lintel!.geometry.getAttribute('_run').getX(0)).toBe(1) // b's: down with it
    expect(plain!.userData.primitives).toBe(2)
    expect(plain!.castShadow && plain!.receiveShadow).toBe(true)
    expect((meshes[2]!.material as THREE.Material).transparent).toBe(true)
    expect(plain!.geometry.getAttribute('uv')).toBeUndefined()

    layer.setLayers({ show: [], hide: ['B-WALL'] })
    expect(meshes.map((m) => m.visible)).toEqual([true, true, true, false])
  })

  it('lay bricks on the faces of its line a wall’s finish says, never on its top', () => {
    // Along +x: its left is site +y, world -z.
    const brick = (id: string, on: string | null, more: Partial<Record<string, unknown>> = {}) =>
      ({
        ...wall,
        id,
        base_z: 0,
        shape: [
          [0, -0.1],
          [4, -0.1],
          [4, 0.1],
          [0, 0.1],
          [0, -0.1],
        ],
        properties: {
          line: [
            [0, 0],
            [4, 0],
          ],
          ...(on ? { finish: 'brick', finish_on: on } : {}),
        },
        ...more,
      }) as Primitive
    // Which way the faces with bricks look, by vertex: '-z', '+z', '+x', '-x' or '' (none).
    const looks = (mesh: THREE.Mesh, from: number, to: number) => {
      const faces = mesh.geometry.getAttribute('_brick')
      const normal = mesh.geometry.getAttribute('normal')
      const seen = new Set<string>()
      for (let i = from; i < to; i++) {
        if (!faces.getX(i)) continue
        const [x, z] = [Math.round(normal.getX(i)), Math.round(normal.getZ(i))]
        seen.add(x ? (x > 0 ? '+x' : '-x') : z > 0 ? '+z' : '-z')
      }
      return [...seen].sort()
    }
    const layer = createPrimitiveRenderer('3d').build(
      scene(
        brick('left', 'left'),
        brick('right', 'right'),
        brick('both', 'both'),
        brick('lintel', 'left', {
          kind: 'lintel',
          base_z: 2.1,
          height: 0.9,
          properties: { wall: 'right', finish: 'brick', finish_on: 'left' },
        }),
        brick('plain', null),
      ),
    )
    const [walls, lintel, plain] = layer.group.children as THREE.Mesh[]
    const starts = Array.from(walls!.userData.starts as Uint32Array)
    const count = walls!.geometry.getAttribute('position').count

    expect(walls!.userData.ids).toEqual(['left', 'right', 'both'])
    expect(looks(walls!, 0, starts[1]!)).toEqual(['-z'])
    expect(looks(walls!, starts[1]!, starts[2]!)).toEqual(['+z'])
    expect(looks(walls!, starts[2]!, count)).toEqual(['+x', '+z', '-x', '-z'].sort())
    // A lintel's sides are its wall's: by the line of the run it stands in.
    expect(looks(lintel!, 0, lintel!.geometry.getAttribute('position').count)).toEqual(['-z'])
    expect(plain!.geometry.getAttribute('_brick')).toBeUndefined()
    expect(walls!.material).not.toBe(plain!.material)
  })

  it('lay a building on its slab, just above the ground, under its ceilings', () => {
    const inner = [
      [1, 0.5],
      [3, 0.5],
      [3, 1.5],
      [1, 1.5],
      [1, 0.5],
    ] as never
    const building = { ...floor, id: 'b1', properties: { building: 'b1' } } as Primitive
    const yard = { ...floor, id: 'yard', properties: { building: 'b1', use: 'yard' } } as Primitive
    const room = (id: string, ceiling: number) =>
      ({
        ...zone,
        id,
        shape: inner,
        style: { ...style, fill: null },
        properties: { type: 'room', ceiling },
      }) as Primitive
    const layer = createPrimitiveRenderer('3d').build({
      ...scene(building, yard, room('low', 2.7), room('high', 5)),
      floor: { id: 'A1', name: null, elevation: 0, height: 4, slab: 0.3, ceiling: 3.7 },
    })
    const slab = bounds(areaMesh(layer.group, 'floor:FLOOR', 'fill', 'b1')!)
    const above = areaMesh(layer.group, 'floor:FLOOR', 'ceiling', 'b1')!
    const rooms = 'zone:zone:danger'

    expect(slab.min.y).toBeCloseTo(-0.3)
    expect(slab.max.y).toBeCloseTo(ON_GROUND, 6)
    // Inside its outer walls' faces, so that the slab does not shimmer with the walls below.
    expect(slab.min.x).toBeCloseTo(SLAB_INSET)
    expect(slab.max.x).toBeCloseTo(4 - SLAB_INSET)
    // A yard lies on the ground's slab, casting no shadow, under no ceiling.
    const ground = areaMesh(layer.group, 'floor:FLOOR', 'fill', 'yard')!
    const built = areaMesh(layer.group, 'floor:FLOOR', 'fill', 'b1')!
    expect(bounds(ground).min.y).toBeCloseTo(-SLAB)
    expect([ground.castShadow, built.castShadow]).toEqual([false, true])
    expect(areaMesh(layer.group, 'floor:FLOOR', 'ceiling', 'yard')).toBeUndefined()
    expect(bounds(above).min.y).toBeCloseTo(3.7 - UNDER_SLAB, 6)
    expect(bounds(above).min.z).toBeCloseTo(-2) // site y is world -z
    expect(above.geometry.getAttribute('normal').getY(0)).toBeCloseTo(-1) // seen from below
    expect(above.castShadow).toBe(false)
    const lowest = areaMesh(layer.group, rooms, 'ceiling', 'low')!
    expect(bounds(lowest).max.y).toBeCloseTo(2.7)
    expect(areaMesh(layer.group, rooms, 'ceiling', 'high')).toBeUndefined() // above the building's
    // With walls cut down or low, the camera looks into the building: no ceilings.
    layer.setWalls!({ mode: 'cut', plinth: 0.3 })
    expect([above.visible, lowest.visible]).toEqual([false, false])
    expect(layer.inspectRooms!().ceilings).toEqual({ shown: 0, of: 2 })
    layer.setWalls!({ mode: 'high', plinth: 0.3 })
    expect([above.visible, lowest.visible]).toEqual([true, true])
    expect(layer.inspectRooms!().ceilings).toEqual({ shown: 2, of: 2 })
  })

  it('cut a ceiling where stairs or a shaft go on above, as the build says (ADR-0064)', () => {
    const well = [
      [1, 0.5],
      [3, 0.5],
      [3, 1.5],
      [1, 1.5],
    ]
    const half = (x0: number) => [
      [x0, 0],
      [x0 + 1, 0],
      [x0 + 1, 2],
      [x0, 2],
    ]
    const building = {
      ...floor,
      id: 'b1',
      properties: { building: 'b1', ceiling_parts: [{ shape: square, holes: [well] }] },
    } as Primitive
    const room = {
      ...zone,
      id: 'hall',
      style: { ...style, fill: null },
      properties: {
        type: 'room',
        ceiling: 2.7,
        ceiling_parts: [
          { shape: half(0), holes: [] },
          { shape: half(3), holes: [] },
        ],
      },
    } as Primitive
    const void_ = {
      ...floor,
      id: 'st1',
      kind: 'void',
      style: { ...style, fill: null },
      properties: { vertical: 'st1', of: 'stairs', from: 'A0' },
    } as Primitive
    const layer = createPrimitiveRenderer('3d').build({
      ...scene(building, room, void_),
      floor: { id: 'A1', name: null, elevation: 0, height: 4, slab: 0.3, ceiling: 3.7 },
    })
    const [built, hall, hole] = layer.group.children
    const ceilings = [built, hall].map((o) =>
      o!.children.filter((c) => c.name === 'ceiling'),
    ) as THREE.Mesh[][]

    expect(ceilings.map((c) => c.length)).toEqual([1, 1]) // one mesh each, however many parts
    expect(area(ceilings[0]![0]!.geometry)).toBeCloseTo(8 - 2)
    expect(area(ceilings[1]![0]!.geometry)).toBeCloseTo(2 + 2)
    expect(layer.inspectRooms!().ceilings.of).toBe(2)
    // A void is its outline only: nothing to stand on.
    expect(hole!.children.every((c) => c instanceof THREE.Line)).toBe(true)
  })

  it('show a room’s label in 3D where it fits, is on the screen, and no wall hides it', () => {
    const room = {
      ...zone,
      id: 'room',
      style: { ...style, fill: null },
      properties: { type: 'room', label: '1.01 Office', label_at: [2, 1] },
    } as Primitive
    const front = {
      ...wall,
      id: 'front',
      base_z: 0,
      shape: [
        [0, -0.2],
        [4, -0.2],
        [4, 0],
        [0, 0],
        [0, -0.2],
      ],
      properties: {
        line: [
          [0, -0.1],
          [4, -0.1],
        ],
      },
    } as Primitive
    const layer = createPrimitiveRenderer('3d').build(scene(room, front))
    const label = layer.group.getObjectByName('label:room')!.children[0]!
    const eye = (camera: [number, number, number], scale = 100, inView = true) => {
      layer.setEye!({ camera, inView: () => inView, scaleAt: () => scale })
      return label.visible
    }

    expect(label.visible).toBe(false) // until the camera says
    expect(label.position.y).toBeCloseTo(ROOM_LABEL_Z)
    expect(eye([2, -10, 60])).toBe(true) // from high above: over the front wall, 6.45 m up
    expect(eye([2, -10, 2])).toBe(false) // behind it
    expect(eye([2, -10, 60], 5)).toBe(false) // too small to read
    expect(eye([2, -10, 60], 100, false)).toBe(false) // off the screen
    // An entity's label behind the wall, and over it (the engine's, iteration 20).
    expect(layer.wallsHide!([2, -10, 2], [2, 5, 1])).toBe(true)
    expect(layer.wallsHide!([2, -10, 60], [2, 5, 1])).toBe(false)
    layer.setWalls!({ mode: 'low', plinth: 0.3 })
    expect(eye([2, -10, 2])).toBe(true) // the wall cut down
    expect(layer.wallsHide!([2, -10, 2], [2, 5, 1])).toBe(false)
    expect(layer.inspectRooms!().labels).toEqual({ shown: 1, of: 1 })
  })

  it('draw racks as shelves at their levels, and uprights at their corners', () => {
    expect(shelfHeights({ height: 6, properties: { levels: 5, level_height: 1.2 } })).toEqual([
      0, 1.2, 2.4, 3.6, 4.8,
    ])
    expect(shelfHeights({ height: 4, properties: { levels: 4 } })).toEqual([0, 1, 2, 3])
    expect(shelfHeights({ height: 4, properties: {} })).toEqual([])
    expect(corners(square)).toHaveLength(4)

    const [drawn] = createPrimitiveRenderer('3d').build(scene(rack)).group.children
    const [shelves, posts] = drawn!.children as THREE.Mesh[]
    expect([shelves!.name, posts!.name]).toEqual(['shelves', 'uprights'])
    // six shelves (five levels and the top), each a prism of the outline: 12 vertices a side
    const heights = new Set<number>()
    const position = shelves!.geometry.getAttribute('position')
    for (let i = 0; i < position.count; i++) heights.add(+position.getY(i).toFixed(2))
    expect([...heights].sort((a, b) => a - b)).toEqual([
      0, 0.05, 1.2, 1.25, 2.4, 2.45, 3.6, 3.65, 4.8, 4.85, 5.95, 6,
    ])
    expect(bounds(posts!).max.y).toBeCloseTo(6)
    expect(posts!.geometry.getAttribute('position').count).toBe(4 * 24) // four boxes
  })

  it('draw structured racks with uprights at every bay, and beams or shelves (ADR-0040)', () => {
    const structure = {
      type: 'pallet',
      origin: [0, 0],
      theta: 0,
      length: 4,
      depth: 2,
      bays: 2,
      slots: 1,
      sides: 2,
      levels: [0, 1.5],
    }
    const pallets = { ...rack, height: 3, properties: { levels: 2, structure } } as Primitive

    const [drawn] = createPrimitiveRenderer('3d').build(scene(pallets)).group.children
    const [beams, posts] = drawn!.children as THREE.Mesh[]
    expect([beams!.name, posts!.name]).toEqual(['shelves', 'uprights'])
    // Three frames of three uprights (two sides back to back); beams on the three faces
    // at the second level and at the top, none on the floor.
    expect(posts!.geometry.getAttribute('position').count).toBe(9 * 24)
    expect(beams!.geometry.getAttribute('position').count).toBe(2 * 3 * 24)
    expect(bounds(beams!).min.y).toBeCloseTo(1.5)
    expect(bounds(posts!).max.y).toBeCloseTo(3)
    expect(bounds(posts!).min.z).toBeCloseTo(-2) // site y 2 → world z -2

    const shelving = {
      ...pallets,
      properties: { levels: 2, structure: { ...structure, type: 'shelving', sides: 1 } },
    } as Primitive
    const [shelved] = createPrimitiveRenderer('3d').build(scene(shelving)).group.children
    const [shelves] = shelved!.children as THREE.Mesh[]
    // A shelf at both levels and the top, each across the whole rack.
    expect(shelves!.geometry.getAttribute('position').count).toBe(3 * 24)

    // In 2D: the footprint, its outline, and the lines between bays and along the spine,
    // drawn with the outline's stroke in the same buffer.
    const [plan] = createPrimitiveRenderer('2d').build(scene(pallets)).group.children
    const lines = plan!.children.find((c) => c instanceof THREE.LineSegments) as THREE.LineSegments
    expect(lines.geometry.getAttribute('position').count).toBe(4 * 2 + 2 * 2)
  })

  it('draw zones as translucent areas on the floor that hide nothing, with their outline', () => {
    const [drawn] = createPrimitiveRenderer('3d').build(scene(zone)).group.children
    const [fill, outline] = drawn!.children as [THREE.Mesh, THREE.Line]
    const material = fill.material as THREE.MeshStandardNodeMaterial

    expect(bounds(fill).min.y).toBeCloseTo(ON_FLOOR)
    expect(material.transparent).toBe(true)
    expect(material.depthWrite).toBe(false)
    expect(material.opacity).toBeCloseTo(0.4)
    expect(outline).toBeInstanceOf(THREE.Line)
  })

  it('merge a floor’s areas a layer and kind, each vertex knowing its area (iteration 21)', () => {
    const room = (n: number) =>
      ({
        ...zone,
        id: `r${n}`,
        layer: 'rooms',
        style: { ...style, fill: null },
        shape: [
          [n * 4, 0],
          [n * 4 + 4, 0],
          [n * 4 + 4, 3],
          [n * 4, 3],
          [n * 4, 0],
        ],
        properties: { type: 'room' },
      }) as Primitive
    const rooms = Array.from({ length: 50 }, (_, n) => room(n))
    const layer = createPrimitiveRenderer('3d').build(scene(floor, ...rooms, zone))
    const names = layer.group.children.map((c) => c.name)

    expect(names).toEqual(['floor:FLOOR', 'zone:rooms', 'zone:zone:danger'])
    const [, drawn] = layer.group.children
    expect(drawn!.userData).toMatchObject({ layer: 'rooms', kind: 'zone', primitives: 50 })
    const [outlines] = drawn!.children as [THREE.LineSegments]
    expect(outlines).toBeInstanceOf(THREE.LineSegments)
    expect(drawn!.children).toHaveLength(1) // rooms are their outline only
    expect(outlines.geometry.getAttribute('position').count).toBe(50 * 4 * 2)
    expect(bounds(outlines).min.y).toBeCloseTo(ON_FLOOR * 1.5)
    // Picking: the room whose segment was hit, by its first vertex.
    expect(primitiveAt(outlines, 0)).toBe('r0')
    expect(primitiveAt(outlines, 8 * 17 + 3)).toBe('r17')
    // Layers go by batch.
    layer.setLayers({ show: [], hide: ['rooms'] })
    expect(layer.group.children.map((c) => c.visible)).toEqual([true, false, true])
    layer.dispose()
  })

  it('draw translucent areas in a fixed order: their draw order, then as the scene lists them', () => {
    const area = (id: string, layer: string, order: number) =>
      ({ ...zone, id, layer, draw_order: order }) as Primitive
    const { group } = createPrimitiveRenderer('3d').build(
      scene(area('late', 'b', 12), area('first', 'a', 10), area('second', 'c', 10)),
    )
    const fills = ['first', 'second', 'late'].map((id) =>
      group.children.flatMap((g) => g.children).find((c) => c.userData.ids?.[0] === id)!,
    )

    const orders = fills.map((f) => f.renderOrder)
    expect(orders[0]).toBeGreaterThanOrEqual(1)
    expect(orders[0]).toBeLessThan(orders[1]!)
    expect(orders[1]).toBeLessThan(orders[2]!)
    expect(orders[2]).toBeLessThan(2) // under danger zones' curtains
  })

  it('put a pulsing curtain along danger zones', () => {
    const danger = { ...zone, properties: { type: 'danger' } } as Primitive
    const picking = { ...zone, id: 'picking', properties: { type: 'picking' } } as Primitive
    const { group } = createPrimitiveRenderer('3d').build(scene(danger, picking))

    const curtain = areaMesh(group, 'zone:zone:danger', 'curtain', 'zone')!
    expect(curtain).toBeDefined()
    expect(bounds(curtain).max.y).toBeCloseTo(CURTAIN)
    expect(curtain.geometry.getAttribute('position').count).toBe(4 * 6) // four edges, two triangles each
    expect((curtain.material as THREE.MeshBasicNodeMaterial).opacityNode).toBeTruthy()
    expect(curtain.userData.ids).toEqual(['zone']) // none along the picking area
  })

  it('draw instances as boxes of their scale, and follow layer selections', () => {
    const instances = {
      ...base,
      id: 'posts',
      layer: 'posts',
      kind: 'rack',
      style,
      type: 'instances',
      ref: 'post',
      transforms: [{ translation: [1, 1, 0], theta: 0, scale: [0.1, 0.2, 3] }],
    } as Primitive
    const layer = createPrimitiveRenderer('3d').build(scene(floor, instances))
    const box = layer.group.children[0] as THREE.InstancedMesh // the floor's areas come after

    expect(box.count).toBe(1)
    const matrix = new THREE.Matrix4()
    box.getMatrixAt(0, matrix)
    const scale = new THREE.Vector3()
    matrix.decompose(new THREE.Vector3(), new THREE.Quaternion(), scale)
    expect(scale.x).toBeCloseTo(0.1)
    expect(scale.y).toBeCloseTo(3)
    expect(scale.z).toBeCloseTo(0.2)
    layer.setLayers({ show: [], hide: ['posts'] })
    expect(layer.group.children.map((c) => c.visible)).toEqual([false, true])
  })

  it('draw fixtures with their widget model, or their icon flat on the floor', () => {
    const geometry = new THREE.BufferGeometry()
    geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(9), 3))
    geometry.setAttribute('color', new THREE.BufferAttribute(new Float32Array(9), 3))
    geometry.setAttribute('_part', new THREE.BufferAttribute(new Float32Array([0, 0, 0]), 1))
    const info = (id: string, meshes: Record<string, string>, fallback: boolean): WidgetInfo => ({
      id,
      version: '0.1.0',
      name: null,
      match: { kind: null, tags_any: [], where: null },
      parts: ['body'],
      spec: {
        id,
        type: 'entity',
        version: '0.1.0',
        name: null,
        match: { kind: null, tags_any: [], where: null },
        attributes_schema: {},
        parts: ['body'],
        base: {
          view2d: {
            icon: 'icon.svg',
            size: [0.4, 0.4],
            rotate: null,
            trail: null,
            opacity: null,
            badge: null,
            size_from: null,
            route_from: null,
          },
          view3d: fallback
            ? {
                model: null,
                rotation_offset: null,
                fallback: { generator: 'box', params: {}, params_from: null, parts: null },
                bindings: null,
              }
            : null,
          templates: null,
          line: null,
          parts: null,
        },
        states: [],
        events: [],
        relations: [],
        endpoints: [],
        history: null,
        actions: [],
        metrics: [],
        totals: [],
        meter: null,
        aas: null,
        station: null,
        presence: null,
        probes: [],
        oee: null,
        interaction: null,
      },
      meshes,
      assets: {},
    })
    const library = WidgetLibrary.from(
      [
        info('cabinet', { 'icon.svg': '/a', fallback: '/b' }, true),
        info('sign', { 'icon.svg': '/c' }, false),
      ],
      {
        'cabinet/icon.svg': { geometry, size: [0.4, 0.4] },
        'cabinet/fallback': { geometry, size: [0.4, 0.4] },
        'sign/icon.svg': { geometry, size: [0.4, 0.4] },
      },
    )
    const fixture = (id: string, widget: string): ModelPrimitive => ({
      ...base,
      id,
      layer: 'fixtures',
      kind: 'fixture',
      style: { fill: null, stroke: null, stroke_width: null, opacity: 1, pattern: null },
      type: 'model',
      ref: `widget:${widget}`,
      transform: { translation: [3, 4, 0], theta: 0, scale: [1, 1, 1] },
    })

    const layer = createPrimitiveRenderer('3d', library).build(
      scene(fixture('c1', 'cabinet'), fixture('s1', 'sign'), fixture('x', 'unknown')),
    )

    expect(layer.group.children.map((c) => c.name)).toEqual([
      'x',
      'fixtures:cabinet/fallback',
      'fixtures:sign/icon.svg',
    ])
    const [model, icon] = layer.group.children
      .slice(1)
      .map((c) => c.children[0] as THREE.InstancedMesh)
    expect((model!.material as THREE.Material).type).toContain('Standard')
    const position = new THREE.Vector3()
    const matrix = new THREE.Matrix4()
    icon!.getMatrixAt(0, matrix)
    matrix.decompose(position, new THREE.Quaternion(), new THREE.Vector3())
    expect(position.y).toBeCloseTo(ON_FLOOR * 2) // the icon lies just above the floor
  })
})

describe('3D primitives of the sketch being edited', () => {
  it('raise walls drawn as lines, from their base', () => {
    const wall = {
      ...base,
      id: 'w',
      layer: 'walls',
      kind: 'wall',
      style,
      type: 'polyline',
      points: [
        [0, 0],
        [10, 0],
        [10, 5],
      ],
      width: 0.3,
      closed: false,
      properties: { height: 2.5, base_z: 3 },
    } as Primitive
    const [drawn] = createPrimitiveRenderer('3d').build(scene(wall)).group.children
    const box = bounds(drawn!)

    expect(box.min.y).toBeCloseTo(3)
    expect(box.max.y).toBeCloseTo(5.5)
    expect(box.max.x).toBeCloseTo(10.15) // corners closed by half the width
    expect(box.min.z).toBeCloseTo(-5.15)
  })
})

describe('3D routes between floors (ADR-0065)', () => {
  it('lift each point of a route by its height: the line climbs the stairs', () => {
    const route = {
      ...base,
      id: 'route-1',
      layer: 'route',
      kind: 'route',
      style: { ...style, fill: null, stroke: '#8250df' },
      type: 'polyline',
      points: [
        [1.7, 2],
        [2, 2],
        [7.32, 2],
        [7.62, 2],
      ],
      width: 0.3,
      closed: false,
      properties: { z: [0, 0, 3.5, 3.5] },
    } as Primitive
    const [drawn] = createPrimitiveRenderer('3d').build(scene(route)).group.children
    const position = ((drawn as THREE.Mesh).geometry as THREE.BufferGeometry).getAttribute(
      'position',
    )
    const heights = Array.from({ length: position.count }, (_, i) => position.getY(i))
    const xs = Array.from({ length: position.count }, (_, i) => position.getX(i))

    expect(Math.min(...heights)).toBeCloseTo(ON_FLOOR * 2)
    expect(Math.max(...heights)).toBeCloseTo(3.5 + ON_FLOOR * 2)
    // Halfway up the flight, halfway up the rise: each segment from its start's height to
    // its end's.
    const at = (x0: number) => heights.filter((_, i) => Math.abs(xs[i]! - x0) < 1e-6)
    expect(new Set(at(7.32).map((h) => h.toFixed(3)))).toEqual(
      new Set([(3.5 + ON_FLOOR * 2).toFixed(3)]),
    )
    expect(new Set(at(1.7).map((h) => h.toFixed(3)))).toEqual(new Set([(ON_FLOOR * 2).toFixed(3)]))
    const flat = createPrimitiveRenderer('3d').build(
      scene({ ...route, properties: { z: [0, 1] } } as Primitive), // not one a point: flat
    ).group.children[0] as THREE.Mesh
    const flatY = (flat.geometry as THREE.BufferGeometry).getAttribute('position')
    expect(flatY.getY(0)).toBeCloseTo(ON_FLOOR * 2)
  })
})
