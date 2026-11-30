import * as THREE from 'three/webgpu'
import { describe, expect, it } from 'vitest'

import type { FloorScene, Primitive } from '@floormesh/contracts'
import {
  cellOf,
  cellOutline,
  cellsHolding,
  cellsOf,
  columnOccupancy,
  LocationLayer,
} from '../location-layer'
import { corners, runOfSegment, structureOf } from '../racks'

// A rack along x from (0, 1): two bays of 2.7 m, one slot, two levels; codes on all but one.
const run = runOfSegment([0, 1], [5.4, 1], 1)!
const structure = structureOf(run, {
  type: 'pallet',
  bayWidth: 2.7,
  slots: 1,
  sides: 1,
  heights: [1.5, 1.2],
})
structure.codes = ['A-1-1', 'A-1-2', 'A-2-1', '']
const style = { fill: null, stroke: null, stroke_width: null, opacity: 1, pattern: null }
const scene = {
  schema_version: 1,
  north: null,
  site: 'hall',
  floor: { id: 'W1', name: null, elevation: 0 },
  bounds: { min: [0, 0], max: [10, 10] },
  primitives: [
    {
      id: 'A',
      floor: 'W1',
      layer: 'racks',
      kind: 'rack',
      tags: [],
      type: 'extrusion',
      shape: corners(run),
      holes: [],
      base_z: 0,
      height: 2.7,
      style,
      draw_order: 20,
      properties: { levels: 2, structure },
    },
    {
      id: 'dock',
      floor: 'W1',
      layer: 'locations',
      kind: 'location',
      tags: [],
      type: 'polygon',
      shape: [
        [7, 0],
        [9, 0],
        [9, 2],
        [7, 2],
      ],
      holes: [],
      style,
      draw_order: 12,
      properties: { code: 'DOCK', height: 1 },
    },
  ] as unknown as Primitive[],
} as FloorScene

describe('the storage locations’ layer (ADR-0040)', () => {
  it('draws a box a slot in 3D, a column a slot position in 2D, and those drawn by hand', () => {
    const three = cellsOf(scene, '3d')
    expect(three.map((c) => c.codes.join())).toEqual(['A-1-1', 'A-1-2', 'A-2-1', 'DOCK'])
    expect(three[1]!.base).toBe(1.5)
    expect(three[1]!.height).toBeCloseTo(1.2)
    expect(three[0]!.box).toMatchObject({ x: 1.35, y: 1, length: 2.7, depth: 1 })
    const two = cellsOf(scene, '2d')
    expect(two.map((c) => [c.codes, c.levels])).toEqual([
      [
        ['A-1-1', 'A-1-2'],
        [1, 2],
      ],
      [['A-2-1'], [1]],
      [['DOCK'], []],
    ])
    expect(two[0]).toMatchObject({
      map: 'hall',
      floor: 'W1',
      source: 'A',
      bay: 1,
      slot: 1,
      side: 1,
    })
  })

  it('colours a column by what its slots hold together', () => {
    expect(columnOccupancy([])).toBeNull()
    expect(columnOccupancy([null, undefined])).toBeNull()
    expect(columnOccupancy(['full', 'full', null])).toBe('full')
    expect(columnOccupancy(['empty', 'blocked'])).toBe('empty') // a blocked slot is no space
    expect(columnOccupancy(['blocked', 'blocked'])).toBe('blocked')
    expect(columnOccupancy(['empty', 'full'])).toBe('partial')
  })

  it('counts its colours, and finds the cell under a point or along a ray', () => {
    const states: Record<string, 'empty' | 'full'> = {
      'A-1-1': 'full',
      'A-1-2': 'full',
      DOCK: 'empty',
    }
    const flat = new LocationLayer(scene, '2d')
    flat.colour((map, code) => (map === 'hall' ? states[code] : null))
    expect(flat.coloured).toEqual({ empty: 1, partial: 0, full: 1, blocked: 0, unknown: 1 })
    expect(flat.cellAt(4, 1.2)?.codes).toEqual(['A-2-1'])
    expect(flat.cellAt(8, 1)?.codes).toEqual(['DOCK'])
    expect(flat.cellAt(4, 5)).toBeNull()

    const solid = new LocationLayer(scene, '3d')
    solid.group.updateMatrixWorld(true)
    const ray = new THREE.Raycaster(new THREE.Vector3(1.35, 10, -1), new THREE.Vector3(0, -1, 0))
    expect(solid.cellOnRay(ray)?.codes).toEqual(['A-1-2']) // the top one, seen from above
    flat.dispose()
    solid.dispose()
  })

  it('finds a code’s cell, and rings it', () => {
    expect(cellOf(scene, '2d', 'hall', 'A-1-2')?.codes).toEqual(['A-1-1', 'A-1-2'])
    expect(cellOf(scene, '3d', 'hall', 'A-1-2')?.codes).toEqual(['A-1-2'])
    expect(cellOf(scene, '3d', 'yard', 'A-1-2')).toBeNull() // another map's
    expect(cellOf(scene, '2d', 'hall', 'A-9-9')).toBeNull()
    const marks = ['A-1-1', 'A-1-2', 'DOCK', 'A-9-9'].map((code) => ({ map: 'hall', code }))
    expect(cellsHolding(scene, '2d', marks).map((c) => c.codes)).toEqual([
      ['A-1-1', 'A-1-2'], // a column holding two, once
      ['DOCK'],
    ])
    expect(cellsHolding(scene, '3d', marks)).toHaveLength(3)

    const bounds = (group: THREE.Group) => new THREE.Box3().setFromObject(group)
    const band = bounds(cellOutline(cellOf(scene, '2d', 'hall', 'A-2-1')!, '2d', '#1f6feb'))
    expect(band.min.x).toBeLessThan(2.7) // along the bay's outline, a little either side
    expect(band.max.x).toBeGreaterThan(5.4)

    const slot = cellOutline(cellOf(scene, '3d', 'hall', 'A-1-2')!, '3d', '#1f6feb')
    expect(slot.children.map((c) => c.type)).toEqual(['Mesh', 'LineSegments'])
    const box = bounds(slot)
    expect([box.min.y, box.max.y]).toEqual([1.5, expect.closeTo(2.7)]) // the upper slot
    expect([box.min.x, box.max.x]).toEqual([expect.closeTo(0), expect.closeTo(2.7)])

    const dock = bounds(cellOutline(cellOf(scene, '3d', 'hall', 'DOCK')!, '3d', '#1f6feb'))
    expect(dock.max.y).toBeCloseTo(1, 1) // up to its height (lifted off the floor as drawn)
  })
})
