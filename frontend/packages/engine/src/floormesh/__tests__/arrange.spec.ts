import { describe, expect, it } from 'vitest'

import type { SketchFeature, SketchGeometry } from '@floormesh/contracts'
import {
  arrange,
  EditorController,
  History,
  rectangle,
  shapes,
  SketchModel,
  type EditorItem,
} from '../editor'

function feature(id: string, layer: string, geometry: SketchGeometry, extra = {}): SketchFeature {
  return { type: 'Feature', geometry, properties: { id, layer, ...extra } } as SketchFeature
}

function model(...features: SketchFeature[]): SketchModel {
  return SketchModel.from({ type: 'FeatureCollection', features })
}

/** The first vertex of an item, as plain numbers. */
function first(document: SketchModel, id: string): number[] {
  return shapes.allPoints(document.get(id)!.geometry)[0]!.slice(0, 2)
}

/** The y range an item spans. */
function ys(document: SketchModel, id: string): [number, number] {
  const values = shapes.allPoints(document.get(id)!.geometry).map((p) => p[1])
  return [Math.min(...values), Math.max(...values)]
}

describe('series of copies', () => {
  it('repeats a rack 1 x 12 at 2.8 m: twelve in all, exactly 2.8 m apart', () => {
    const rack = feature('r', 'racks', rectangle([10, 5], [12.7, 6.1]), {
      generator: 'rack',
      levels: 4,
    })
    const document = model(rack)
    const history = new History(document)

    history.execute(arrange.series(document, ['r'], { columns: 12, columnStep: 2.8 }))

    const ids = document.ids()
    expect(ids).toHaveLength(12)
    expect(new Set(ids).size).toBe(12)
    expect(ids.map((id) => first(document, id)[0])).toEqual([
      10, 12.8, 15.6, 18.4, 21.2, 24, 26.8, 29.6, 32.4, 35.2, 38, 40.8,
    ])
    expect(document.get(ids[11]!)!.properties).toMatchObject({ generator: 'rack', levels: 4 })
    history.undo() // one step
    expect(document.ids()).toEqual(['r'])
  })

  it('makes grids along a turned direction, rows to its left', () => {
    const document = model(feature('z', 'zone:storage', rectangle([0, 0], [1, 1])))

    const add = arrange.series(document, ['z'], {
      columns: 2,
      rows: 3,
      columnStep: 5,
      rowStep: 2,
      angle: 90,
    })!

    expect(add.items.map((item) => shapes.allPoints(item.geometry)[0])).toEqual([
      [0, 5],
      [-2, 0],
      [-2, 5],
      [-4, 0],
      [-4, 5],
    ])
    expect(arrange.series(document, ['z'], { columns: 1, columnStep: 3 })).toBeNull()
  })

  it('duplicates with ids of their own, leaving the devices behind', () => {
    const door = feature(
      'd',
      'openings',
      {
        type: 'LineString',
        coordinates: [
          [0, 0],
          [1, 0],
        ],
      },
      {
        generator: 'door',
        sources: 'contact=door-sensor',
        name: 'Dock door',
      },
    )
    const zone = feature('z', 'openings', rectangle([3, 3], [4, 4]))
    const document = model(door, zone)
    document.reserve(['openings-1']) // a drawing's id

    const add = arrange.duplicate(document, ['d', 'z'], [0.5, -0.5])!

    expect(add.items.map((item) => item.id)).toEqual(['openings-2', 'openings-3'])
    expect(add.items[0]!.properties).toEqual({
      id: 'openings-2',
      layer: 'openings',
      generator: 'door',
      name: 'Dock door',
    })
    expect(add.items[0]!.geometry.coordinates).toEqual([
      [0.5, -0.5],
      [1.5, -0.5],
    ])
  })

  it('duplicates the selection with Ctrl+D, a grid step away, and selects the copies', () => {
    const document = model(feature('z', 'zone:storage', rectangle([0, 0], [2, 2])))
    const editor = new EditorController({
      document,
      scale: () => 20,
      create: () => null,
      snap: { grid: 0.5 },
    })
    editor.selection.set(['z'])

    expect(editor.key({ key: 'd', mod: true, shift: false, alt: false })).toBe(true)

    const [copy] = editor.selection.ids
    expect(copy).toBe('zone-storage-1')
    expect(first(document, copy!)).toEqual([0.5, -0.5])
  })
})

describe('a row of racks from a rectangle', () => {
  it('splits it across, with aisles, the first rack keeping its id, in one step', () => {
    const area = feature('area', 'zone:storage', rectangle([0, 0], [30, 10]), {
      generator: 'zone',
      name: 'Hall A',
    })
    const document = model(area)
    const history = new History(document)

    const row = arrange.rackRow(document, 'area', { count: 3, aisle: 2 })!
    history.execute(row.command)

    expect(row.ids).toEqual(['area', 'racks-1', 'racks-2'])
    expect(row.ids.map((id) => ys(document, id))).toEqual([
      [0, 2],
      [4, 6],
      [8, 10],
    ]) // 30 m long, 2 m deep: (10 - 2 × 2) / 3
    expect(document.get('area')!.properties).toEqual({
      id: 'area',
      layer: 'racks',
      generator: 'rack',
      levels: 1,
      name: 'Hall A',
    })
    history.undo()
    expect(document.ids()).toEqual(['area'])
    expect(document.get('area')!.properties.generator).toBe('zone')
  })

  it('runs along the short side when asked, and refuses what cannot be split', () => {
    const area = rectangle([0, 0], [30, 10])
    const across = arrange.rackLayout(area, { count: 3, aisle: 2, along: 'short' })!

    expect(across.depth).toBeCloseTo((30 - 4) / 3)
    expect(across.racks[0]!.map((p) => p[1])).toEqual([0, 10, 10, 0]) // 10 m long, along y
    expect(arrange.rackLayout(area, { count: 5, aisle: 3 })).toBeNull() // no room left
    const triangle: SketchGeometry = {
      type: 'Polygon',
      coordinates: [
        [
          [0, 0],
          [4, 0],
          [0, 3],
          [0, 0],
        ],
      ],
    }
    expect(arrange.rectangleOf(triangle)).toBeNull()
  })
})

describe('the direction shapes are drawn along', () => {
  const item = (geometry: SketchGeometry): EditorItem => ({
    id: 'x',
    geometry,
    properties: { id: 'x', layer: 'racks' },
  })

  it('is their longest edge, square to the nearest axis, and their extent follows it', () => {
    const a = (20 * Math.PI) / 180
    const turned = (x: number, y: number): [number, number] => [
      x * Math.cos(a) - y * Math.sin(a),
      x * Math.sin(a) + y * Math.cos(a),
    ]
    const tilted: SketchGeometry = {
      type: 'Polygon',
      coordinates: [[turned(0, 0), turned(10, 0), turned(10, 2), turned(0, 2), turned(0, 0)]],
    }

    expect(arrange.axisOf([item(tilted)])).toBeCloseTo(20)
    expect(arrange.axisOf([item(rectangle([0, 0], [1, 8]))])).toBe(0) // upright: 90° is 0
    expect(arrange.extentAlong([item(tilted)], 20)).toEqual([10, 2])
  })
})
