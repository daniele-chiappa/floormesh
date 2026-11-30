import { describe, expect, it } from 'vitest'

import type { SketchFeature } from '@floormesh/contracts'
import {
  EditorController,
  MAX_DIMENSIONS,
  SketchModel,
  setSegmentLength,
  wallDimensions,
} from '../editor'

function feature(id: string, generator: string, coordinates: number[][], closed = false) {
  return {
    type: 'Feature',
    geometry: closed
      ? { type: 'Polygon', coordinates: [[...coordinates, coordinates[0]]] }
      : { type: 'LineString', coordinates },
    properties: { layer: generator === 'zone' ? 'zones' : 'walls', generator, id },
  } as unknown as SketchFeature
}

const ROOM = [
  [0, 0],
  [10, 0],
  [10, 6],
  [0, 6],
]

function plan(): SketchModel {
  return SketchModel.from({
    type: 'FeatureCollection',
    features: [
      feature('outer', 'wall', ROOM, true),
      feature('inner', 'wall', [
        [10, 0],
        [14, 0],
      ]),
      feature('b1', 'building', ROOM, true),
      feature('z', 'zone', ROOM, true),
    ],
  })
}

describe('walls’ dimensions', () => {
  it('measures each segment of a wall’s line, the outline’s closing one too', () => {
    const outer = plan().get('outer')!

    expect(wallDimensions(outer)).toEqual([
      { at: [5, 0], text: '10.00 m', dimension: { item: 'outer', segment: 0 } },
      { at: [10, 3], text: '6.00 m', dimension: { item: 'outer', segment: 1 } },
      { at: [5, 6], text: '10.00 m', dimension: { item: 'outer', segment: 2 } },
      { at: [0, 3], text: '6.00 m', dimension: { item: 'outer', segment: 3 } },
    ])
  })

  it('moves a segment’s end to the length typed, the walls and buildings there with it', () => {
    const document = plan()
    const command = setSegmentLength(document, 'outer', 0, 12)!
    for (const item of command.after) document.replace(item)

    const ring = (id: string) => (document.get(id)!.geometry.coordinates as number[][][])[0]
    expect(ring('outer')![1]).toEqual([12, 0])
    expect(ring('b1')![1]).toEqual([12, 0]) // its corner was there
    expect(ring('z')![1]).toEqual([10, 0]) // a zone does not follow
    expect(document.get('inner')!.geometry.coordinates[0]).toEqual([12, 0])
    expect(command.before.map((i) => i.id).sort()).toEqual(['b1', 'inner', 'outer'])
  })

  it('makes the closing segment of an outline as long as asked from its start', () => {
    const document = plan()
    const command = setSegmentLength(document, 'outer', 3, 4)! // from (0, 6) down to (0, 0)
    const after = command.after.find((i) => i.id === 'outer')!
    const ring = (after.geometry.coordinates as number[][][])[0]!

    expect(ring[0]).toEqual([0, 2])
    expect(ring[ring.length - 1]).toEqual([0, 2]) // still closed
  })

  it('shows the selection’s dimensions, and every wall’s when asked', () => {
    const document = plan()
    const editor = new EditorController({
      document,
      scale: () => 20,
      create: () => null,
    })
    const dimensions = () => editor.overlay.labels.filter((l) => l.dimension).length

    editor.selection.set(['inner'])
    expect(dimensions()).toBe(1)
    editor.dimensions = true
    expect(dimensions()).toBe(5)
    expect(MAX_DIMENSIONS).toBeGreaterThan(5)

    const asked: unknown[] = []
    editor.on('dimension', (event) => asked.push(event))
    editor.askDimension('outer', 1)
    expect(asked).toEqual([{ item: 'outer', segment: 1, at: [10, 3], length: 6 }])
    expect(editor.setLength('outer', 1, 7)).toBe(true)
    editor.undo()
    expect((document.get('outer')!.geometry.coordinates as number[][][])[0]![2]).toEqual([10, 6])
  })

  it('show, but let a click through, while a door or a window is placed', () => {
    const editor = new EditorController({ document: plan(), scale: () => 20, create: () => null })
    const clickable = () => editor.overlay.labels.filter((l) => l.dimension).length
    editor.dimensions = true
    expect(clickable()).toBe(5)

    editor.setTool('opening')
    expect(clickable()).toBe(0)
    expect(editor.overlay.labels.length).toBeGreaterThanOrEqual(5) // still written

    editor.setTool('select')
    expect(clickable()).toBe(5)
  })
})
