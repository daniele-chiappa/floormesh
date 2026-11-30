import * as THREE from 'three/webgpu'
import { describe, expect, it } from 'vitest'

import type { PolygonPrimitive, Primitive } from '@floormesh/contracts'
import { createPrimitiveRenderer } from '../primitives'
import { CUT, verticalSymbol } from '../verticals2d'

const style = { fill: '#d9d4ca', stroke: '#5d6773', stroke_width: 0.03, opacity: 1, pattern: null }
const footprint = [
  [0, -0.6],
  [5.32, -0.6],
  [5.32, 0.6],
  [0, 0.6],
]

function primitive(kind: string, properties: Record<string, unknown>): PolygonPrimitive {
  return {
    id: 'st1',
    floor: 'F0',
    layer: 'stairs',
    kind,
    tags: [],
    type: 'polygon',
    shape: footprint as never,
    holes: [],
    properties: properties as never,
    style,
    draw_order: 15,
  }
}

/** Straight stairs climbing 3.5 m: 20 risers of 0.175 m, treads of 0.28 m. */
const straight = {
  width: 1.2,
  axis: [
    [0, 0],
    [5.32, 0],
  ],
  riser: 0.175,
  going: 0.28,
  flights: [{ start: [0, 0], end: [5.32, 0], risers: 20, base: 0 }],
}

/** The risers among `lines`: those across the flight, 1.2 m long, square to x. */
const risers = (lines: readonly (readonly (readonly number[])[])[]) =>
  lines
    .filter(([a, b]) => a![0] === b![0] && Math.abs(Math.abs(a![1]! - b![1]!) - 1.2) < 1e-9)
    .map(([a]) => Math.round(a![0]! * 1000) / 1000)

describe('stairs, ramps and shafts in 2D', () => {
  it('draw stairs’ risers below the cut where they start, the rest where they reach', () => {
    const below = verticalSymbol(primitive('stairs', straight))
    const above = verticalSymbol(primitive('void', { ...straight, of: 'stairs' }))

    // Treads at 0.175 m a riser: six up to 1.05 m are under the cut at 1.2 m. The break line
    // slants across the 6th and 7th risers, drawn up to it below and from it on above.
    expect(CUT).toBe(1.2)
    expect(risers(below)).toEqual([0, 0.28, 0.56, 0.84, 1.12])
    expect(risers(above)).toHaveLength(13)
    expect(risers(above)[0]).toBeCloseTo(1.96)
    for (const x of [1.4, 1.68]) {
      const [lower] = below.filter(([a, b]) => Math.abs(a[0] - x) < 1e-9 && a[0] === b[0])
      const [upper] = above.filter(([a, b]) => Math.abs(a[0] - x) < 1e-9 && a[0] === b[0])
      expect(lower![0][1]).toBeCloseTo(-0.6)
      expect(lower![1]).toEqual(upper![0])
      expect(upper![1][1]).toBeCloseTo(0.6)
    }
    // Below: the break line (3), the arrow to the cut (1), its dot (10) and head (2).
    expect(below).toHaveLength(7 + 3 + 1 + 10 + 2)
    // Above: the break line, and the arrow from the cut on to the top with its head.
    expect(above).toHaveLength(15 + 3 + 1 + 2)
    const head = above[above.length - 1]!
    expect(head[0]).toEqual([5.32, 0])
  })

  it('draw stairs lower than the cut whole where they start, and nothing where they reach', () => {
    const low = {
      ...straight,
      riser: 1 / 6,
      flights: [{ start: [0, 0], end: [5.32, 0], risers: 6, base: 0 }],
      going: 5.32 / 5,
    }

    expect(risers(verticalSymbol(primitive('stairs', low)))).toHaveLength(6)
    expect(verticalSymbol(primitive('stairs', low))).toHaveLength(6 + 1 + 10 + 2)
    expect(verticalSymbol(primitive('void', { ...low, of: 'stairs' }))).toEqual([])
  })

  it('draw a ramp’s arrow along its axis, and a shaft’s cross on every floor', () => {
    const ramp = verticalSymbol(
      primitive('ramp', {
        axis: [
          [0, 0],
          [8, 0],
          [8, 8],
        ],
      }),
    )
    const shaft = verticalSymbol(primitive('elevator', {}))
    const through = verticalSymbol(primitive('void', { of: 'elevator' }))

    expect(ramp).toHaveLength(2 + 10 + 2)
    expect(ramp[ramp.length - 1]![0]).toEqual([8, 8])
    expect(shaft).toEqual([
      [
        [0, -0.6],
        [5.32, 0.6],
      ],
      [
        [5.32, -0.6],
        [0, 0.6],
      ],
    ])
    expect(through).toEqual(shaft)
    expect(verticalSymbol(primitive('void', { of: 'ramp' }))).toEqual([])
    expect(verticalSymbol(primitive('floor', {}))).toEqual([])
  })

  it('draw the symbol over the stairs in the plan', () => {
    const scene = {
      schema_version: 1,
      north: null,
      site: 'demo',
      floor: { id: 'F0', name: null, elevation: 0, height: 3.5, slab: 0.25, ceiling: null },
      bounds: { min: [0, 0], max: [10, 10] },
      primitives: [primitive('stairs', straight) as Primitive],
    }
    const layer = createPrimitiveRenderer('2d').build(scene as never)
    const lines = layer.group.children
      .flatMap((g) => g.children)
      .filter((o): o is THREE.LineSegments => o instanceof THREE.LineSegments)
    const vertices = lines.reduce((n, l) => n + l.geometry.getAttribute('position').count, 0)

    // The outline (4 sides) and the symbol (23 lines), two vertices a line.
    expect(vertices).toBe(2 * (4 + 23))
  })
})
