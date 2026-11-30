import type { SketchFeature } from '@floormesh/contracts'
import { describe, expect, it } from 'vitest'

import { SketchModel } from '../editor'
import { sketchPrimitives, storeyHeight } from '../editor/preview'
import { verticalHandles } from '../editor/vertical'

describe('the live preview of the sketch', () => {
  it('builds walls, racks and fixtures with their heights, bases and levels', () => {
    const model = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          geometry: {
            type: 'LineString',
            coordinates: [
              [0, 0],
              [10, 0],
            ],
          },
          properties: { layer: 'walls', generator: 'wall', id: 'w', height: 4.5, base_z: 3 },
        },
        {
          type: 'Feature',
          geometry: {
            type: 'Polygon',
            coordinates: [
              [
                [0, 2],
                [5, 2],
                [5, 3],
                [0, 3],
                [0, 2],
              ],
            ],
          },
          properties: {
            layer: 'racks',
            generator: 'rack',
            id: 'r',
            levels: 3,
            level_height: 1.2,
            base_z: 3,
          },
        },
        {
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [4, 4] },
          properties: {
            layer: 'fixtures',
            generator: 'fixture',
            id: 'f',
            widget: 'camera',
            z: 2.8,
            rotation: 90,
          },
        },
      ],
    })

    const [wall, rack, fixture] = sketchPrimitives(model, 'A1')

    expect(wall).toMatchObject({
      type: 'polyline',
      width: 0.2,
      properties: { height: 4.5, base_z: 3 },
    })
    expect(rack).toMatchObject({
      type: 'extrusion',
      base_z: 3,
      properties: { levels: 3, level_height: 1.2 },
    })
    expect((rack as { height: number }).height).toBeCloseTo(3.6)
    expect(fixture).toMatchObject({ type: 'model', ref: 'widget:camera' })
    const transform = (fixture as { transform: { translation: number[]; theta: number } }).transform
    expect(transform.translation).toEqual([4, 4, 2.8])
    expect(transform.theta).toBeCloseTo(Math.PI / 2)
  })

  it('cuts structured racks into runs as the build does (ADR-0040)', () => {
    const model = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          geometry: {
            type: 'LineString',
            coordinates: [
              [0, 0],
              [0, 10],
              [5, 10],
            ],
          },
          properties: {
            layer: 'racks',
            generator: 'rack',
            id: 'B',
            type: 'shelving',
            depth: 2.4,
            double_sided: true,
            level_heights: [1, 1, 1.5],
          },
        },
      ],
    })

    const [first, second] = sketchPrimitives(model, 'A1')

    expect(first).toMatchObject({ id: 'B', type: 'extrusion', height: 3.5 })
    expect(second).toMatchObject({ id: 'B-2' })
    expect(first!.properties.structure).toMatchObject({
      type: 'shelving',
      origin: [1.2, 0],
      length: 10,
      depth: 2.4,
      bays: 10,
      sides: 2,
      levels: [0, 1, 2],
    })
  })

  it('names a row’s slots along its runs, as the build does (ADR-0040)', () => {
    const model = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          geometry: {
            type: 'LineString',
            coordinates: [
              [0, 0],
              [5.4, 0],
              [5.4, 2.7],
            ],
          },
          properties: {
            layer: 'racks',
            generator: 'rack',
            id: 'R',
            type: 'pallet',
            levels: 2,
            code_pattern: '{aisle}-{column:02}-{level}',
            aisle: 7,
            numbering: 'reverse',
            codes: ['1/2/1=TOP'],
          },
        },
      ],
    })

    const [first, second] = sketchPrimitives(model, 'A1')

    // The server's test: three bays in all, counted from the end of the row.
    expect((first!.properties.structure as { codes: string[] }).codes).toEqual([
      '7-03-1',
      'TOP',
      '7-02-1',
      '7-02-2',
    ])
    expect((second!.properties.structure as { codes: string[] }).codes).toEqual([
      '7-01-1',
      '7-01-2',
    ])
  })

  it('draws locations drawn by hand: areas, and squares for points (ADR-0040)', () => {
    const model = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [5, 5] },
          properties: {
            layer: 'locations',
            generator: 'location',
            id: 'd',
            code: ' DOCK ',
            size: 2,
          },
        },
        {
          type: 'Feature',
          geometry: {
            type: 'Polygon',
            coordinates: [
              [
                [0, 0],
                [4, 0],
                [4, 3],
                [0, 0],
              ],
            ],
          },
          properties: { layer: 'locations', generator: 'location', id: 'a', height: 1.2 },
        },
      ],
    })

    const [dock, area] = sketchPrimitives(model, 'A1')

    expect(dock).toMatchObject({ kind: 'location', type: 'polygon', properties: { code: 'DOCK' } })
    expect((dock as { shape: number[][] }).shape).toEqual([
      [4, 4],
      [6, 4],
      [6, 6],
      [4, 6],
    ])
    expect(area).toMatchObject({ kind: 'location', properties: { height: 1.2 } })
  })

  it('hangs cable trays at their height, as wide as they are', () => {
    const model = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          geometry: {
            type: 'LineString',
            coordinates: [
              [0, 5],
              [20, 5],
            ],
          },
          properties: { layer: 'trays', generator: 'tray', id: 't', width: 0.5, base_z: 2.8 },
        },
      ],
    })
    const [tray] = sketchPrimitives(model, 'A1')
    expect(tray).toMatchObject({
      kind: 'tray',
      type: 'polyline',
      width: 0.5,
      properties: { height: 0.1, base_z: 2.8 },
    })
    expect(verticalHandles(model.get('t')!)).toMatchObject([{ property: 'base_z', value: 2.8 }])
  })

  it('draws doors jamb to jamb, and windows placed as points', () => {
    const model = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          geometry: {
            type: 'LineString',
            coordinates: [
              [5, 0],
              [5, 2],
            ],
          },
          properties: { layer: 'openings', generator: 'door', id: 'd1', leaves: 2, timeout: 12 },
        },
        {
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [8, 0] },
          properties: { layer: 'openings', generator: 'window', id: 'w1', rotation: 180 },
        },
        {
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [1, 1] },
          properties: { layer: 'openings', generator: 'sectional-door', id: 'bay', width: 3 },
        },
      ],
    })
    const [door, window, bay] = sketchPrimitives(model, 'A1')
    expect(door).toMatchObject({
      type: 'opening',
      kind: 'door',
      center: [5, 1],
      width: 2,
      head: 2.1,
      leaves: 2,
      motion: 'swing',
      timeout: 12,
    })
    expect((door as { theta: number }).theta).toBeCloseTo(Math.PI / 2)
    expect(window).toMatchObject({ kind: 'window', width: 1.2, sill: 1, head: 2.2, leaves: 2 })
    expect((window as { theta: number }).theta).toBeCloseTo(Math.PI)
    expect(bay).toMatchObject({ kind: 'sectional_door', width: 3, head: 4, motion: 'roll' })
  })

  describe('buildings (ADR-0062)', () => {
    const line = (id: string, properties: Record<string, unknown>): SketchFeature => ({
      type: 'Feature',
      geometry: {
        type: 'LineString',
        coordinates: [
          [0, 0],
          [10, 0],
        ],
      },
      properties: { layer: 'walls', generator: 'wall', id, thickness: 0.3, ...properties },
    })
    const square = (id: string, properties: Record<string, unknown>): SketchFeature => ({
      type: 'Feature',
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [0, 0],
            [10, 0],
            [10, 10],
            [0, 10],
            [0, 0],
          ],
        ],
      },
      properties: { layer: 'walls', id, ...properties },
    })

    it('puts a face of a wall on its line, the wall on the side it says', () => {
      const model = SketchModel.from({
        type: 'FeatureCollection',
        features: [
          line('left', { side: 'left' }),
          line('right', { side: 'right' }),
          line('axis', {}),
          square('inside', { layer: 'walls', generator: 'wall', thickness: 0.3, side: 'inside' }),
          square('outside', { layer: 'walls', generator: 'wall', thickness: 0.3, side: 'outside' }),
        ],
      })
      const centres = sketchPrimitives(model, 'A1').map(
        (p) => (p as { points: number[][] }).points[0]!,
      )

      expect(centres[0]![1]).toBeCloseTo(0.15)
      expect(centres[1]![1]).toBeCloseTo(-0.15)
      expect(centres[2]![1]).toBeCloseTo(0)
      expect(centres[3]).toEqual([expect.closeTo(0.15), expect.closeTo(0.15)])
      expect(centres[4]).toEqual([expect.closeTo(-0.15), expect.closeTo(-0.15)])
    })

    it('raises walls up to the floor above, from their base', () => {
      const model = SketchModel.from({
        type: 'FeatureCollection',
        features: [
          line('up', { to_storey: true }),
          line('raised', { to_storey: 'yes', base_z: 1 }),
        ],
      })

      const heights = (storey: number | null) =>
        sketchPrimitives(model, 'A1', { storeyHeight: storey }).map(
          (p) => (p.properties as { height: number }).height,
        )
      expect(heights(4.5)).toEqual([4.5, 3.5])
      expect(heights(null)).toEqual([3, 3]) // the floor does not say: their own
    })

    it('draws a building as its floor and its rooms as outlines', () => {
      const model = SketchModel.from({
        type: 'FeatureCollection',
        features: [
          square('building-1', { layer: 'buildings', generator: 'building', number: 1 }),
          square('room-1', { layer: 'rooms', generator: 'zone', type: 'room', ceiling: '2,7' }),
          square('agv', { layer: 'zone:agv', generator: 'zone', type: 'agv', ceiling: 2.7 }),
        ],
      })
      const [building, room, agv] = sketchPrimitives(model, 'A1')

      expect(building).toMatchObject({
        kind: 'floor',
        properties: { building: 'building-1', number: '1' },
        style: { fill: '#e8e6e1' },
      })
      expect(room).toMatchObject({ kind: 'zone', style: { fill: null, stroke: '#5c6370' } })
      expect(room!.properties.ceiling).toBeUndefined() // '2,7' is no number to the build
      expect(agv).toMatchObject({ style: { fill: '#f08c00', opacity: 0.3 } })
      expect(agv!.properties.ceiling).toBeUndefined() // only a room's
      const low = SketchModel.from({
        type: 'FeatureCollection',
        features: [square('r', { layer: 'rooms', generator: 'zone', type: 'room', ceiling: 2.7 })],
      })
      // With no number nor name to label it, still a room to the 3D.
      expect(sketchPrimitives(low, 'A1')[0]!.properties).toEqual({ type: 'room', ceiling: 2.7 })
    })

    it('draws a room separation as a thin line', () => {
      const model = SketchModel.from({
        type: 'FeatureCollection',
        features: [line('s', { layer: 'rooms', generator: 'separation' })],
      })

      expect(sketchPrimitives(model, 'A1')).toMatchObject([
        { kind: 'separation', type: 'polyline', width: 0.02, style: { stroke: '#8a8f98' } },
      ])
    })

    it('joins a building’s walls run by run, as the build does', () => {
      const model = SketchModel.from({
        type: 'FeatureCollection',
        features: [
          square('outer', {
            layer: 'walls',
            generator: 'wall',
            building: 'b1',
            thickness: 0.3,
            side: 'inside',
          }),
          {
            ...line('inner', { building: 'b1', thickness: 0.1 }),
            geometry: {
              type: 'LineString',
              coordinates: [
                [5, 0],
                [5, 10],
              ],
            },
          },
          {
            ...line('old', {}),
            geometry: {
              type: 'LineString',
              coordinates: [
                [0, 20],
                [10, 20],
              ],
            },
          },
        ],
      })
      const walls = sketchPrimitives(model, 'A1')
      const area = (ring: number[][]) =>
        Math.abs(
          ring.reduce((t, [x, y], i) => {
            const [u, v] = ring[(i + 1) % ring.length]!
            return t + x! * v! - u! * y!
          }, 0),
        ) / 2

      expect(walls.map((w) => [w.id, w.type])).toEqual([
        ['outer', 'extrusion'],
        ['outer:r2', 'extrusion'],
        ['outer:r3', 'extrusion'],
        ['outer:r4', 'extrusion'],
        ['outer:r5', 'extrusion'],
        ['outer:r6', 'extrusion'],
        ['inner', 'extrusion'],
        ['old', 'polyline'], // walls drawn before stay as they were
      ])
      // The outer wall's ring of 10 by 10 m, 0.3 thick inside, and the partition between
      // its faces: no gap, no overlap.
      const total = walls
        .filter((w) => w.type === 'extrusion')
        .reduce((t, w) => t + area((w as unknown as { shape: number[][] }).shape), 0)
      expect(total).toBeCloseTo(10 * 10 - 9.4 * 9.4 + 0.1 * 9.4, 9)
      expect(walls[6]!.properties).toMatchObject({ wall: 'inner', building: 'b1' })
    })

    it('builds a wall of a type with the type’s values, unless it says otherwise', () => {
      const model = SketchModel.from({
        type: 'FeatureCollection',
        features: [
          line('typed', { type: 'glass', thickness: undefined }),
          line('own', { type: 'glass', thickness: 0.3, height: 2 }),
        ],
      })
      const wallTypes = new Map([
        [
          'glass',
          { id: 'glass', name: 'Glass', thickness: 0.12, to_storey: true, color: '#9ec5e8' },
        ],
      ])
      const [typed, own] = sketchPrimitives(model, 'A1', { storeyHeight: 4, wallTypes })

      expect(typed).toMatchObject({
        width: 0.12,
        style: { stroke: '#9ec5e8' },
        properties: { height: 4 },
      })
      expect(own).toMatchObject({ width: 0.3, properties: { height: 4 } }) // its type reaches up
    })

    it('says of a wall what the build does: never cut down, always low, its glass', () => {
      const at = (id: string, y: number, properties: Record<string, unknown>): SketchFeature => ({
        ...line(id, properties),
        geometry: {
          type: 'LineString',
          coordinates: [
            [0, y],
            [10, y],
          ],
        },
      })
      const model = SketchModel.from({
        type: 'FeatureCollection',
        features: [
          at('glass', 0, { type: 'glass' }),
          at('low', 2, { always_low: 'true' }),
          at('fence', 4, { type: 'fence', always_low: true }),
          at('open', 6, { type: 'fence', keep_whole: 'no' }),
          at('both', 8, { keep_whole: true, always_low: true }),
          at('joined', 10, { type: 'glass', join: true }),
        ],
      })
      const wallTypes = new Map([
        ['glass', { id: 'glass', name: 'Glass', thickness: 0.12, keep_whole: true, opacity: 0.35 }],
        ['fence', { id: 'fence', name: 'Fence', thickness: 0.05, keep_whole: true }],
      ])
      const walls = new Map(
        sketchPrimitives(model, 'A1', { wallTypes }).map((w) => [w.id, w] as const),
      )
      const said = (id: string) => {
        const { keep_whole, always_low } = walls.get(id)!.properties as Record<string, unknown>
        return { keep_whole, always_low }
      }

      expect(said('glass')).toEqual({ keep_whole: true, always_low: undefined })
      expect(walls.get('glass')!.style.opacity).toBe(0.35)
      expect(said('low')).toEqual({ keep_whole: undefined, always_low: true })
      expect(said('fence')).toEqual({ keep_whole: undefined, always_low: true }) // its own word
      expect(said('open')).toEqual({ keep_whole: undefined, always_low: undefined })
      expect(said('both')).toEqual({ keep_whole: true, always_low: undefined })
      expect(walls.get('joined')).toMatchObject({
        type: 'extrusion',
        style: { opacity: 0.35 },
        properties: { type: 'glass', keep_whole: true, wall: 'joined' },
      })
    })

    it('tells a storey’s height as the manifest does', () => {
      const floors = [
        { id: 'A0', elevation: 0 },
        { id: 'M', elevation: 3.5, height: 2.5 },
        { id: 'A1', elevation: 6 },
      ]

      expect(['A0', 'M', 'A1', 'none'].map((id) => storeyHeight(floors, id))).toEqual([
        3.5,
        2.5,
        null,
        null,
      ])
    })
  })
})
