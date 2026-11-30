import { describe, expect, it } from 'vitest'

import type { Primitive, SketchGeometry } from '@floormesh/contracts'

import { convertTo, sidesOf, targetsOf } from '../editor/convert'
import type { ReferenceItem } from '../editor/reference'

function element(id: string, geometry: SketchGeometry, name?: string): ReferenceItem {
  const primitive = {
    id,
    layer: 'A-WALL',
    kind: 'line',
    properties: name ? { name } : {},
  } as unknown as Primitive
  return { id, layer: 'A-WALL', kind: 'line', geometry, primitive }
}

const line = element('cad-1', {
  type: 'LineString',
  coordinates: [
    [0, 0],
    [10, 0],
  ],
})
const outline = element(
  'cad-2',
  {
    type: 'LineString',
    coordinates: [
      [0, 0],
      [10, 0],
      [10, 5],
      [0, 5],
      [0, 0],
    ],
  },
  'Hall A',
)
const footprint = element('cad-3', {
  type: 'Polygon',
  coordinates: [
    [
      [0, 0],
      [2.7, 0],
      [2.7, 1.1],
      [0, 1.1],
      [0, 0],
    ],
  ],
})

describe('converting elements of the drawings', () => {
  it('offers what each shape can become', () => {
    expect(targetsOf(line)).toEqual(['wall', 'door', 'stairs', 'ramp'])
    expect(targetsOf(outline)).toEqual([
      'wall',
      'zone',
      'floor',
      'rack',
      'location',
      'stairs',
      'ramp',
      'elevator',
    ])
    expect(sidesOf(line)).toEqual(['axis', 'left', 'right'])
    expect(sidesOf(outline)).toEqual(['axis', 'inside', 'outside'])
  })

  it('makes a 20 cm wall with its face on a line: its axis 10 cm off it', () => {
    const wall = convertTo(line, 'wall', { thickness: 0.2, side: 'right', height: 4 })!

    expect(wall.id).toBe('cad-1') // the element's own: views using it keep it
    expect(wall.properties).toEqual({
      id: 'cad-1',
      layer: 'walls',
      generator: 'wall',
      thickness: 0.2,
      height: 4,
    })
    const [[x0, y0], [x1, y1]] = wall.geometry.coordinates as [[number, number], [number, number]]
    expect([x0, x1]).toEqual([0, 10])
    expect(Math.abs(y0! + 0.1)).toBeLessThan(0.001)
    expect(Math.abs(y1! + 0.1)).toBeLessThan(0.001)
    expect(convertTo(line, 'wall', { side: 'inside' })).toBeNull() // a line has no inside
  })

  it('puts the walls of an outline inside it, their outer face on the line', () => {
    const walls = convertTo(outline, 'wall', { thickness: 0.2, side: 'inside' })!

    expect(walls.properties.mode).toBe('outline') // the ring is their axis
    const ring = (walls.geometry.coordinates as number[][][])[0]!
    expect(ring[0]).toEqual([0.1, 0.1])
    expect(ring[2]).toEqual([9.9, 4.9])
    expect(walls.properties.name).toBe('Hall A')
  })

  it('makes zones, floors, racks and locations of outlines, doors of lines', () => {
    const zone = convertTo(outline, 'zone', { zoneType: 'storage' })!
    const rack = convertTo(footprint, 'rack')!
    const door = convertTo(
      element('cad-4', {
        type: 'LineString',
        coordinates: [
          [0, 0],
          [0.45, 0.4],
          [0.9, 0],
        ],
      }),
      'door',
    )!

    expect(zone.geometry.type).toBe('Polygon')
    expect(zone.properties).toMatchObject({
      layer: 'zone:storage',
      generator: 'zone',
      type: 'storage',
    })
    expect(convertTo(outline, 'floor')!.properties.generator).toBe('floor')
    expect(rack.properties).toMatchObject({ layer: 'racks', generator: 'rack', levels: 1 })
    expect(rack.geometry).toEqual(footprint.geometry)
    expect(convertTo(footprint, 'location')!.properties.generator).toBe('location')
    expect(door.geometry.coordinates).toEqual([
      [0, 0],
      [0.9, 0],
    ]) // jamb to jamb
    expect(convertTo(line, 'zone')).toBeNull() // an open line encloses nothing
  })
})
