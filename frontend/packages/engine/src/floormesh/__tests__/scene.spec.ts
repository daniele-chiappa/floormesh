import * as THREE from 'three/webgpu'
import { describe, expect, it } from 'vitest'

import type { FloorScene, ModelPrimitive, WidgetInfo } from '@floormesh/contracts'
import { createPrimitiveRenderer, ribbon } from '../primitives'
import { normalizeGeometry, WidgetLibrary } from '../widgets'

const base = { floor: 'A1', tags: [], properties: {}, draw_order: 0 }
const style = { fill: '#cccccc', stroke: '#333333', stroke_width: 0.05, opacity: 1, pattern: null }
const square: [number, number][] = [
  [0, 0],
  [4, 0],
  [4, 4],
  [0, 4],
]

const scene: FloorScene = {
  schema_version: 1,
  north: null,
  site: 'demo',
  floor: { id: 'A1', name: null, elevation: 0, height: null, slab: 0.25, ceiling: null },
  bounds: { min: [0, 0], max: [10, 10] },
  primitives: [
    {
      ...base,
      id: 'floor',
      layer: 'floor',
      kind: 'floor',
      style,
      type: 'polygon',
      shape: square as never,
      holes: [],
    },
    {
      ...base,
      id: 'wall',
      layer: 'A-WALL',
      kind: 'wall',
      style: { ...style, stroke: null },
      type: 'extrusion',
      shape: square as never,
      holes: [],
      base_z: 0,
      height: 3,
      draw_order: 2,
    },
    {
      ...base,
      id: 'route',
      layer: 'route',
      kind: 'passthrough',
      style,
      type: 'polyline',
      points: [
        [0, 0],
        [4, 0],
      ],
      width: 0.2,
      closed: false,
    },
    {
      ...base,
      id: 'uprights',
      layer: 'racks',
      kind: 'rack',
      style,
      type: 'instances',
      ref: 'upright',
      transforms: [{ translation: [1, 1, 0], theta: 0, scale: [0.1, 0.1, 3] }],
    },
  ],
}

describe('2D primitives', () => {
  it('builds one batch per layer, kind and draw order, on the floor plane', () => {
    const layer = createPrimitiveRenderer('2d').build(scene)

    expect(layer.group.children.map((c) => c.name)).toEqual([
      'floor:floor',
      'A-WALL:wall',
      'route:passthrough',
      'racks:rack',
    ])
    expect(layer.skipped).toEqual([])
    const floor = layer.group.children[0]!.children[0] as THREE.Mesh
    floor.geometry.computeBoundingBox()
    const box = floor.geometry.boundingBox!
    expect([box.min.x, box.max.x, box.min.z, box.max.z]).toEqual([0, 4, -4, 0]) // site y → world −z
    expect(box.max.y).toBeCloseTo(0)
    expect(layer.group.children[1]!.children[0]!.renderOrder).toBeGreaterThan(floor.renderOrder)
  })

  it('applies a view layer selection', () => {
    const layer = createPrimitiveRenderer('2d').build(scene)
    layer.setLayers({ show: [], hide: ['wall', 'route'] })

    expect(layer.group.children.filter((c) => c.visible).map((c) => c.name)).toEqual([
      'floor:floor',
      'racks:rack',
    ])
  })

  it('turns wide polylines into ribbons', () => {
    const triangles = ribbon(
      [
        [0, 0],
        [2, 0],
      ],
      1,
      false,
    )
    expect(triangles.length).toBe(18)
    const zs = [...triangles].filter((_, i) => i % 3 === 2)
    expect(Math.min(...zs)).toBeCloseTo(-0.5)
    expect(Math.max(...zs)).toBeCloseTo(0.5)
  })
})

function fixtureLibrary(): { library: WidgetLibrary; geometry: THREE.BufferGeometry } {
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(9), 3))
  geometry.setAttribute('color', new THREE.BufferAttribute(new Float32Array(9), 3))
  geometry.setAttribute('_part', new THREE.BufferAttribute(new Float32Array([0, 0, 0]), 1))
  const info: WidgetInfo = {
    id: 'extinguisher',
    version: '0.1.0',
    name: null,
    match: { kind: null, tags_any: [], where: null },
    parts: ['body'],
    spec: {
      id: 'extinguisher',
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
          opacity: 0.8,
          badge: null,
          size_from: null,
          route_from: null,
        },
        view3d: null,
        templates: null,
        line: null,
        parts: { body: { color: '#ff0000', effect: null } },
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
    meshes: { 'icon.svg': '/x.glb' },
    assets: {},
  }
  const library = WidgetLibrary.from([info], {
    'extinguisher/icon.svg': { geometry, size: [0.4, 0.4] },
  })
  return { library, geometry }
}

function fixture(id: string, widget: string, layer = 'fixtures'): ModelPrimitive {
  return {
    ...base,
    id,
    layer,
    kind: 'fixture',
    style: { fill: null, stroke: null, stroke_width: null, opacity: 1, pattern: null },
    draw_order: 40,
    type: 'model',
    ref: `widget:${widget}`,
    transform: { translation: [3, 4, 0], theta: Math.PI / 2, scale: [2, 2, 2] },
  }
}

describe('fixtures', () => {
  const withFixtures: FloorScene = {
    ...scene,
    primitives: [
      ...scene.primitives,
      fixture('fx-1', 'extinguisher'),
      fixture('fx-2', 'extinguisher'),
      fixture('fx-3', 'extinguisher', 'safety'),
      fixture('fx-4', 'unknown'),
    ],
  }

  it('are drawn with their widget icon, one instanced mesh per layer and icon', () => {
    const { library } = fixtureLibrary()
    const layer = createPrimitiveRenderer('2d', library).build(withFixtures)

    const names = layer.group.children.map((c) => c.name)
    // A widget without an icon (here: unknown, and no generic) falls back to a footprint.
    expect(names).toEqual([
      'floor:floor',
      'A-WALL:wall',
      'route:passthrough',
      'racks:rack',
      'fixtures:fixture',
      'fixtures:fixtures:extinguisher/icon.svg',
      'fixtures:safety:extinguisher/icon.svg',
    ])
    const batch = layer.group.children[5]!
    expect(batch.userData).toEqual({ layer: 'fixtures', kind: 'fixture' })
    const mesh = batch.children[0] as THREE.InstancedMesh
    expect(mesh.count).toBe(2)
    expect(mesh.renderOrder).toBe(400)
    const matrix = new THREE.Matrix4()
    mesh.getMatrixAt(0, matrix)
    const position = new THREE.Vector3()
    const rotation = new THREE.Quaternion()
    const scale = new THREE.Vector3()
    matrix.decompose(position, rotation, scale)
    expect(position.toArray()).toEqual([3, 0, -4]) // site (x, y) → world (x, 0, −y)
    expect(scale.x).toBeCloseTo(2)
    expect(scale.z).toBeCloseTo(2)
    expect(new THREE.Euler().setFromQuaternion(rotation).y).toBeCloseTo(Math.PI / 2)
  })

  it('follow the layer selection and leave the library meshes alone on dispose', () => {
    const { library, geometry } = fixtureLibrary()
    const layer = createPrimitiveRenderer('2d', library).build(withFixtures)
    layer.setLayers({ show: [], hide: ['safety'] })

    expect(layer.group.children.filter((c) => !c.visible).map((c) => c.name)).toEqual([
      'fixtures:safety:extinguisher/icon.svg',
    ])
    let disposed = false
    geometry.addEventListener('dispose', () => (disposed = true))
    layer.dispose()
    expect(disposed).toBe(false)
  })

  it('are footprints without a widget library', () => {
    const layer = createPrimitiveRenderer('2d').build(withFixtures)

    const footprints = layer.group.children.slice(4)
    expect(footprints.map((c) => [c.name, c.userData.primitives])).toEqual([
      ['fixtures:fixture', 3],
      ['safety:fixture', 1],
    ])
  })
})

describe('widget meshes', () => {
  it('keep positions, linear colours as vec3 and part indices', () => {
    const source = new THREE.BufferGeometry()
    source.setAttribute(
      'position',
      new THREE.Float32BufferAttribute([0, 0, 0, 1, 0, 0, 0, 0, 1], 3),
    )
    source.setAttribute(
      'color',
      new THREE.BufferAttribute(
        new Uint8Array([255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255]),
        4,
        true,
      ),
    )
    source.setAttribute('_part', new THREE.Float32BufferAttribute([-1, 0, 1], 1))
    source.setAttribute('normal', new THREE.Float32BufferAttribute([0, 1, 0, 0, 1, 0, 0, 1, 0], 3))

    const clean = normalizeGeometry(source)

    expect(Object.keys(clean.attributes).sort()).toEqual(['_part', 'color', 'position'])
    expect(clean.getAttribute('color').itemSize).toBe(3)
    expect(Array.from((clean.getAttribute('color').array as Float32Array).slice(0, 3))).toEqual([
      1, 0, 0,
    ])
    expect(Array.from(clean.getAttribute('_part').array as Float32Array)).toEqual([-1, 0, 1])
  })
})
