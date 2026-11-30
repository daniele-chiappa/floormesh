import { describe, expect, it } from 'vitest'

import type { SketchFeature } from '@floormesh/contracts'
import {
  arcLength,
  arcMiddle,
  bulgeThrough,
  bulgesOf,
  curvedGeometry,
  endTangent,
  itemMidpoints,
  tangentBulge,
} from '../editor/arcs'
import { commands, DEFAULT_WALL, EditorController, SketchModel, wallDimensions } from '../editor'

const HALF = 1 // the bulge of a semicircle
const QUARTER = Math.tan(Math.PI / 8)

function wall(bulges?: number[]): SketchFeature {
  return {
    type: 'Feature',
    geometry: {
      type: 'LineString',
      coordinates: [
        [0, 0],
        [10, 0],
        [10, 10],
      ],
    },
    properties: { layer: 'walls', generator: 'wall', id: 'w', ...(bulges ? { bulges } : {}) },
  } as SketchFeature
}

describe('walls’ arcs', () => {
  it('finds an arc’s middle, its length, and the bulge through a point', () => {
    expect(arcMiddle([0, 0], [10, 0], HALF)).toEqual([5, -5]) // counter-clockwise: below
    expect(arcLength([0, 0], [10, 0], HALF)).toBeCloseTo(5 * Math.PI)
    expect(bulgeThrough([0, 0], [5, -5], [10, 0])).toBeCloseTo(HALF)
    expect(bulgeThrough([0, 0], [5, 0.001], [10, 0])).toBe(0) // on the chord: straight
  })

  it('turns an arc from a tangent, and leaves it along its end’s', () => {
    expect(tangentBulge([10, 0], [1, 0], [10, 10])).toBeCloseTo(HALF) // a U-turn, left
    const end = endTangent([10, 0], [10, 10], HALF)
    expect(end[0]).toBeCloseTo(-1)
    expect(end[1]).toBeCloseTo(0)
  })

  it('draws a wall’s arcs as chords, its handles on them', () => {
    const item = SketchModel.from({
      type: 'FeatureCollection',
      features: [wall([0, QUARTER])],
    }).get('w')!

    expect(bulgesOf(item)).toEqual([0, QUARTER])
    expect((curvedGeometry(item).coordinates as number[][]).length).toBe(3 + 17)
    const [straight, arc] = itemMidpoints(item)
    expect(straight!.point).toEqual([5, 0])
    expect(arc!.point[0]).toBeCloseTo(10 + 5 * (1 - Math.SQRT1_2) * Math.SQRT2)
    expect(arc!.segment).toBe(1)
    expect(wallDimensions(item)[1]).not.toHaveProperty('dimension') // an arc's is not typed
  })

  it('ignores bulges that are not one a segment', () => {
    const item = SketchModel.from({ type: 'FeatureCollection', features: [wall([0.5])] }).get('w')!

    expect(bulgesOf(item)).toBeNull()
    expect(curvedGeometry(item)).toBe(item.geometry)
  })

  it('halves an arc where a vertex is put in it', () => {
    const document = SketchModel.from({ type: 'FeatureCollection', features: [wall([0, HALF])] })
    const command = commands.insertVertex(document, 'w', { ring: 0, index: 2 }, [15, 5])!

    expect(command.after[0]!.properties.bulges).toEqual(
      [0, QUARTER, QUARTER].map((b) => Math.round(b * 1e6) / 1e6),
    )
  })

  it('bends a wall’s segment with Alt on its middle, and straightens it back', () => {
    const document = SketchModel.from({ type: 'FeatureCollection', features: [wall()] })
    const editor = new EditorController({ document, scale: () => 20, create: () => null })
    editor.selection.set(['w'])
    const input = (point: [number, number], alt: boolean) => ({
      point,
      shift: false,
      alt,
      mod: false,
      time: 0,
    })
    editor.down(input([5, 0], true))
    editor.move(input([5, -5], true))
    editor.up(input([5, -5], true))
    expect(document.get('w')!.properties.bulges).toEqual([1, 0])

    editor.down(input([5, -5], true))
    editor.move(input([5, 0], true))
    editor.up(input([5, 0], true))
    expect(document.get('w')!.properties).not.toHaveProperty('bulges')
  })

  it('draws an arc tangent to the segment before with A', () => {
    const document = SketchModel.from({ type: 'FeatureCollection', features: [] })
    const editor = new EditorController({
      document,
      scale: () => 20,
      create: () => null,
      snap: { grid: 0.5 },
    })
    editor.wallSettings = { ...DEFAULT_WALL, side: 'centre' }
    editor.setTool('wall')
    let time = 0
    const click = (point: [number, number]) => {
      const input = { point, shift: false, alt: false, mod: false, time: (time += 1000) }
      editor.move(input)
      editor.down(input)
      editor.up(input)
    }
    const key = (name: string) => editor.key({ key: name, shift: false, alt: false, mod: false })
    click([0, 0])
    click([10, 0])
    key('a')
    click([10, 10]) // a U-turn: half a circle
    key('Enter')

    expect(document.get(document.ids()[0]!)!.properties.bulges).toEqual([0, 1])
  })
})
