import * as THREE from 'three/webgpu'
import { describe, expect, it } from 'vitest'

import type { PolygonPrimitive, Primitive } from '@floormesh/contracts'
import { SEAM } from '../openings'
import { primitiveAt } from '../primitives'
import { SolidPrimitiveRenderer } from '../primitives3d'
import { flightParts, HANDRAIL, KERB, SLAB, STRINGER_ABOVE, WAIST } from '../verticals3d'

const style = { fill: '#d9d4ca', stroke: '#5d6773', stroke_width: 0.03, opacity: 1, pattern: null }

function primitive(kind: string, properties: Record<string, unknown>): PolygonPrimitive {
  return {
    id: 'st1',
    floor: 'F0',
    layer: kind === 'ramp' ? 'ramps' : 'stairs',
    kind,
    tags: [],
    type: 'polygon',
    shape: [
      [0, -0.6],
      [5.32, -0.6],
      [5.32, 0.6],
      [0, 0.6],
    ] as never,
    holes: [],
    properties: properties as never,
    style,
    draw_order: 15,
  }
}

/** Straight stairs climbing 3.5 m: 20 risers of 0.175 m, treads of 0.28 m. */
const straight = {
  width: 1.2,
  riser: 0.175,
  going: 0.28,
  flights: [{ start: [0, 0], end: [5.32, 0], risers: 20, base: 0 }],
  landings: [],
}

/** The box of some geometries, site metres: [x, y, z] from and to (z up). */
function box(geometries: readonly THREE.BufferGeometry[]): number[][] {
  const all = new THREE.Box3()
  for (const geometry of geometries) {
    geometry.computeBoundingBox()
    all.union(geometry.boundingBox!)
  }
  const round = (v: number) => Math.round(v * 1e6) / 1e6 + 0
  // World y is up and world z is −(site y).
  return [
    [all.min.x, -all.max.z, all.min.y].map(round),
    [all.max.x, -all.min.z, all.max.y].map(round),
  ]
}

describe('stairs and ramps in 3D', () => {
  it('build stairs’ steps on their slab between two stringers, with a handrail each side', () => {
    const parts = flightParts(primitive('stairs', straight))!

    // The steps between the stringers, from the floor to the top tread.
    expect(parts.body).toHaveLength(1)
    expect(box(parts.body)).toEqual([
      [0, -0.56, 0],
      [5.32, 0.56, 3.5],
    ])
    // Two stringers, and each side's rail on six posts (5.32 m, 1.2 m apart at most).
    expect(parts.steel).toHaveLength(2 + 2 * (1 + 6))
    expect(box(parts.steel)).toEqual([
      [0, -0.6, 0],
      [5.32, 0.6, 3.5 + HANDRAIL],
    ])
    expect(box(parts.steel.slice(0, 1))[1]![2]).toBeCloseTo(3.5 + STRINGER_ABOVE)
  })

  it('build a landing’s slab under its height, and a flight on from it', () => {
    const parts = flightParts(
      primitive('stairs', {
        ...straight,
        flights: [
          { start: [0, 0], end: [2.52, 0], risers: 10, base: 0 },
          { start: [3.2, 0.6], end: [3.2, 3.12], risers: 10, base: 1.75 },
        ],
        landings: [
          {
            shape: [
              [2.6, -0.6],
              [3.8, -0.6],
              [3.8, 0.6],
              [2.6, 0.6],
            ],
            z: 1.75,
          },
        ],
      }),
    )!

    expect(parts.body).toHaveLength(3)
    expect(box(parts.body.slice(2))).toEqual([
      [2.6, -0.6, 1.75 - SLAB],
      [3.8, 0.6, 1.75],
    ])
    // The second flight from the landing, its slab under its nosings, up to the top.
    expect(box(parts.body.slice(1, 2))).toEqual([
      [2.64, 0.6, 1.75 + 0.175 - WAIST],
      [3.76, 3.12, 3.5],
    ])
  })

  it('build a ramp for people with handrails, one for vehicles with kerbs', () => {
    const ramp = {
      width: 1.5,
      runs: [{ start: [0, 0], end: [6.25, 0], base: 0, top: 0.5 }],
      landings: [],
    }
    const people = flightParts(primitive('ramp', ramp))!
    const vehicles = flightParts(primitive('ramp', { ...ramp, max_slope: 0.15 }))!

    expect(people.body).toHaveLength(1)
    expect(box(people.body)).toEqual([
      [0, -0.75, 0],
      [6.25, 0.75, 0.5],
    ])
    expect(box(people.steel)[1]![2]).toBeCloseTo(0.5 + HANDRAIL)
    expect(vehicles.steel).toEqual([])
    expect(vehicles.body).toHaveLength(3)
    expect(box(vehicles.body)[1]![2]).toBeCloseTo(0.5 + KERB)
  })

  it('leave stairs drawn flat, and anything else, to their area', () => {
    expect(flightParts(primitive('stairs', { ...straight, flights: [] }))).toBeNull()
    expect(flightParts(primitive('stairs', { ...straight, width: undefined }))).toBeNull()
    expect(flightParts(primitive('void', straight))).toBeNull()
  })

  it('draw an elevator’s shaft: walls cut as the others, its door’s two leaves, its pit', () => {
    const wall = (id: string, shape: number[][]) => ({
      id,
      floor: 'F0',
      layer: 'elevators',
      kind: 'wall',
      tags: [],
      type: 'extrusion',
      shape,
      holes: [],
      base_z: 0,
      height: 3.5,
      properties: { elevator: 'lift', wall: 'lift:wall' },
      style: { ...style, fill: '#a9a59d' },
      draw_order: 30,
    })
    const scene = {
      schema_version: 1,
      north: null,
      site: 'demo',
      floor: { id: 'F0', name: null, elevation: 0, height: 3.5, slab: 0.25, ceiling: null },
      bounds: { min: [0, 0], max: [10, 10] },
      primitives: [
        {
          ...primitive('elevator', {}),
          id: 'lift',
          layer: 'elevators',
          style: { ...style, fill: '#cfd6de' },
        },
        wall('lift:wall', [
          [0, 0],
          [2.2, 0],
          [2.2, 0.2],
          [0, 0.2],
        ]),
        wall('lift:wall:r2', [
          [2, 0.2],
          [2.2, 0.2],
          [2.2, 2.2],
          [2, 2.2],
        ]),
        {
          id: 'lift:door',
          floor: 'F0',
          layer: 'elevators',
          kind: 'door',
          tags: [],
          type: 'opening',
          center: [1.1, 0.1],
          theta: Math.PI,
          width: 0.9,
          depth: 0.6,
          sill: 0,
          head: 2.1,
          motion: 'slide',
          leaves: 2,
          hinge: 'left',
          leaf: 0.04,
          panels: 1,
          columns: 1,
          rows: 1,
          sources: [],
          timeout: 30,
          properties: { elevator: 'lift', landing: 'F0' },
          style: { ...style, fill: '#c9ccd1' },
          draw_order: 32,
        },
      ],
    }
    const layer = new SolidPrimitiveRenderer().build(scene as never)

    // Its walls are the floor's walls: they go down with them.
    expect(layer.inspectWalls!()).toEqual({ runs: 2, down: [], meshes: 1 })
    layer.setWalls!({ mode: 'low', plinth: 0.3 })
    expect(layer.inspectWalls!().down).toEqual(['lift:wall', 'lift:wall:r2'])
    // Its landing door: two leaves, closed a seam apart, instances of the floor's openings.
    const boxes = layer.group.getObjectByName('door:elevators')!.children[0] as THREE.InstancedMesh
    const widths = (boxes.userData.ids as string[]).flatMap((id, i) => {
      const matrix = new THREE.Matrix4()
      boxes.getMatrixAt(i, matrix)
      const size = new THREE.Vector3()
      matrix.decompose(new THREE.Vector3(), new THREE.Quaternion(), size)
      return id === 'lift:door' ? [Math.round(size.x * 1e4) / 1e4] : []
    })
    const leaf = (0.9 - SEAM) / 2
    expect(widths.filter((w) => Math.abs(w - leaf) < 1e-4)).toHaveLength(2)
    expect(layer.openings!.inspect()['lift:door']).toEqual({
      kind: 'door',
      openness: 0,
      color: null,
    })
    // Its pit: dark and opaque, not a translucent area.
    const pit = layer.group.getObjectByName('elevator:elevators')!.children[0] as THREE.Mesh
    expect(pit.userData.ids).toEqual(['lift'])
    const material = pit.material as THREE.MeshStandardNodeMaterial
    expect(material.transparent).toBe(false)
    expect(`#${material.color.getHexString()}`).toBe('#4f545b')
    layer.dispose()
  })

  it('merge a floor’s stairs by material, each vertex knowing its stairs', () => {
    const scene = {
      schema_version: 1,
      north: null,
      site: 'demo',
      floor: { id: 'F0', name: null, elevation: 0, height: 3.5, slab: 0.25, ceiling: null },
      bounds: { min: [0, 0], max: [10, 10] },
      primitives: [
        primitive('stairs', straight) as Primitive,
        { ...primitive('stairs', straight), id: 'st2' } as Primitive,
      ],
    }
    const layer = new SolidPrimitiveRenderer().build(scene as never)
    const meshes = layer.group.children.filter((o): o is THREE.Mesh => o instanceof THREE.Mesh)

    expect(layer.inspectFlights!()).toEqual({ drawn: 2, meshes: 2 })
    expect(meshes.map((m) => m.name)).toEqual(['stairs:stairs', 'stairs:stairs'])
    const steps = meshes[0]!
    const count = steps.geometry.getAttribute('position').count
    expect(primitiveAt(steps, 0)).toBe('st1')
    expect(primitiveAt(steps, count - 1)).toBe('st2')
    expect(layer.group.getObjectByName('st1')).toBeUndefined()
    layer.dispose()
  })
})
