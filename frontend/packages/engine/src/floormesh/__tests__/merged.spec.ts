import * as THREE from 'three/webgpu'
import { describe, expect, it, vi } from 'vitest'

import type { FloorScene, Primitive } from '@floormesh/contracts'
import { EditorController, rectangle, SketchModel, Snapper } from '../editor'
import { createPrimitiveRenderer, primitiveAt } from '../primitives'

const style = { fill: null, stroke: '#333333', stroke_width: 0.05, opacity: 1, pattern: null }

function line(id: string, layer: string, x: number): Primitive {
  return {
    id,
    floor: 'A1',
    layer,
    kind: 'line',
    tags: [],
    properties: {},
    style,
    draw_order: 0,
    type: 'polyline',
    points: [
      [x, 0],
      [x, 10],
      [x + 1, 10],
    ],
    width: 0,
    closed: false,
  }
}

function plan(primitives: Primitive[]): FloorScene {
  return {
    schema_version: 1,
    north: null,
    site: 'demo',
    floor: { id: 'A1', name: null, elevation: 0, height: null, slab: 0.25, ceiling: null },
    bounds: { min: [0, 0], max: [1000, 10] },
    primitives,
  }
}

describe('the plan in merged buffers', () => {
  it('draws a thousand lines of a layer as one buffer, and finds each line back', () => {
    const lines = Array.from({ length: 1000 }, (_, i) => line(`cad-${i}`, 'A-WALL', i))
    const layer = createPrimitiveRenderer('2d').build(plan([...lines, line('x', 'A-DOOR', 5)]))

    expect(layer.group.children.map((c) => [c.name, c.userData.primitives])).toEqual([
      ['A-WALL:line', 1000],
      ['A-DOOR:line', 1],
    ])
    const [segments] = layer.group.children[0]!.children as THREE.LineSegments[]
    expect(segments).toBeInstanceOf(THREE.LineSegments)
    expect(segments!.geometry.getAttribute('position').count).toBe(1000 * 4) // 2 segments each
    expect(primitiveAt(segments!, 0)).toBe('cad-0')
    expect(primitiveAt(segments!, 3)).toBe('cad-0')
    expect(primitiveAt(segments!, 4)).toBe('cad-1')
    expect(primitiveAt(segments!, 3999)).toBe('cad-999')
    layer.setLayers({ show: [], hide: ['A-DOOR'] })
    expect(layer.group.children.map((c) => c.visible)).toEqual([true, false])
    layer.dispose()
  })

  it('fills polygons with their holes in one mesh', () => {
    const area: Primitive = {
      ...line('hall', 'floor', 0),
      kind: 'floor',
      type: 'polygon',
      style: { ...style, fill: '#cccccc', stroke: null },
      shape: [
        [0, 0],
        [10, 0],
        [10, 10],
        [0, 10],
      ],
      holes: [
        [
          [4, 4],
          [6, 4],
          [6, 6],
          [4, 6],
        ],
      ],
    } as unknown as Primitive
    const layer = createPrimitiveRenderer('2d').build(plan([area]))

    const [mesh] = layer.group.children[0]!.children as THREE.Mesh[]
    const positions = mesh!.geometry.getAttribute('position')
    let twice = 0 // twice the area of the triangles, in the floor plane (x, −z)
    for (let i = 0; i < positions.count; i += 3) {
      const [ax, az, bx, bz, cx, cz] = [i, i + 1, i + 2].flatMap((v) => [
        positions.getX(v),
        positions.getZ(v),
      ])
      twice += Math.abs((bx! - ax!) * (cz! - az!) - (cx! - ax!) * (bz! - az!))
    }
    expect(twice / 2).toBeCloseTo(100 - 4) // the hole is left out
    expect(primitiveAt(mesh!, positions.count - 1)).toBe('hall')
  })
})

describe('snapping to large drawings', () => {
  const drawing = [{ id: 'cad-wall', geometry: rectangle([10, 10], [12, 20]) }]

  it('keeps the drawings indexed while the sketch is indexed again', () => {
    const s = new Snapper({ ...new Snapper().options, grid: null })
    s.index(null, drawing)
    s.index(SketchModel.from({ type: 'FeatureCollection', features: [] })) // the sketch changed

    expect(s.snap([12.1, 19.9], { tolerance: 0.3 }).target).toBe('cad-wall')
    s.index(null, []) // the drawings changed
    expect(s.snap([12.1, 19.9], { tolerance: 0.3 }).kind).toBe('none')
  })

  it('aligns with vertices within 50 m only, and finds long diagonal edges anywhere', () => {
    const s = new Snapper({ ...new Snapper().options, grid: null })
    s.index(null, [
      { id: 'near', geometry: rectangle([30, 0], [31, 1]) },
      { id: 'far', geometry: rectangle([300, 0], [301, 1]) },
      {
        id: 'diagonal',
        geometry: {
          type: 'LineString',
          coordinates: [
            [-500, -500],
            [500, 500],
          ],
        },
      },
    ])

    expect(s.snap([300.1, 80.1], { tolerance: 0.3 }).kind).toBe('none') // 79 m below: too far
    const aligned = s.snap([30.1, 40.1], { tolerance: 0.3 })
    expect([aligned.kind, aligned.point[0]]).toEqual(['align', 30])
    expect(s.snap([250.1, 250.2], { tolerance: 0.3 })).toMatchObject({
      kind: 'edge',
      target: 'diagonal',
    })
  })

  it('does not index the drawings again when the sketch changes', () => {
    const document = SketchModel.from({ type: 'FeatureCollection', features: [] })
    const editor = new EditorController({ document, scale: () => 20, create: () => null })
    const index = vi.spyOn(editor.snapper, 'index')
    editor.setDrawings([])

    editor.snap([1, 1])
    document.insert({
      id: 'z',
      geometry: rectangle([0, 0], [1, 1]),
      properties: { id: 'z', layer: 'zone:storage' },
    })
    editor.snap([1, 1])

    expect(index.mock.calls.map(([, reference]) => reference)).toEqual([[], undefined])
  })
})
