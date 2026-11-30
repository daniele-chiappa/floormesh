import { describe, expect, it } from 'vitest'

import type { SketchFeature } from '@floormesh/contracts'
import buildings from '../../../../../../contracts/editing/buildings.json'
import { EditorController, SketchModel, type ToolInput } from '../editor'

/** The office of `buildings.json`: walls, a room, a door, a rack, a lamp, a lawn; a zone
 * across it, a neighbour touching it and a fence. */
function office(): { document: SketchModel; editor: EditorController } {
  const document = SketchModel.from({
    type: 'FeatureCollection',
    features: buildings.cases[0]!.features as unknown as SketchFeature[],
  })
  const editor = new EditorController({ document, scale: () => 20, create: () => null })
  return { document, editor }
}

const at = (point: [number, number], extra: Partial<ToolInput> = {}): ToolInput => ({
  point,
  shift: false,
  alt: false,
  mod: false,
  time: 0,
  ...extra,
})
const key = (editor: EditorController, k: string) =>
  editor.key({ key: k, shift: false, alt: false, mod: false })
const first = (document: SketchModel, id: string) =>
  (document.get(id)!.geometry.coordinates as unknown as number[][][])[0]![0]

describe('a building moved as one (ADR-0062)', () => {
  it('selects a building whole with B, from any of its items', () => {
    const { editor } = office()
    editor.selection.set(['rack'])
    key(editor, 'b')

    expect([...editor.selection.ids]).toEqual(buildings.cases[0]!.group)
  })

  it('drags a building away from its neighbour, which stays as it is', () => {
    const { document, editor } = office()
    editor.selection.set(['b1'])
    editor.selectBuilding()
    editor.down(at([2, 2]))
    editor.move(at([2, 0]))
    editor.up(at([2, 0]))

    expect(first(document, 'b1')).toEqual([0, -2])
    expect(document.get('theirs')!.geometry.coordinates).toEqual([
      [10, 3],
      [10, 6],
    ]) // a wall of the other building, at a corner of this one: not stretched
    expect(first(document, 'agv')).toEqual([8, 4]) // across the outline: it stays
  })

  it('moves the selection as far as typed while dragging, in one undo', () => {
    const { document, editor } = office()
    editor.selection.set(['b1'])
    editor.selectBuilding()
    editor.down(at([2, 2]))
    editor.move(at([3, 2.1]))
    for (const k of '2,5') key(editor, k)
    key(editor, 'Enter')
    editor.move(at([9, 9])) // the pointer moves it no more
    editor.up(at([9, 9]))

    expect(first(document, 'b1')).toEqual([2.5, 0])
    expect(editor.history.undoLabels).toEqual(['Move'])
    editor.undo()
    expect(first(document, 'b1')).toEqual([0, 0])
  })

  it('turns the selection a quarter with , and . about the building’s middle', () => {
    const { document, editor } = office()
    editor.selection.set(['b1'])
    editor.selectBuilding()
    key(editor, ',')

    const ring = document.get('b1')!.geometry.coordinates[0] as unknown as number[][]
    expect(ring.map(([x, y]) => [Math.round(x! * 1e6) / 1e6, Math.round(y! * 1e6) / 1e6])).toEqual([
      [8, -2],
      [8, 8],
      [2, 8],
      [2, -2],
      [8, -2],
    ])
    expect(document.get('lamp')!.properties.rotation).toBe(30)
    key(editor, '.')
    expect(first(document, 'b1')![0]).toBeCloseTo(0)
  })

  it('moves and turns a building from its panel, selecting it whole', () => {
    const { document, editor } = office()

    expect(editor.moveBuilding('b1', 5, -2, 90)).toBe(true)
    expect([...editor.selection.ids]).toEqual(buildings.cases[0]!.group)
    const moved = document.get('rack')!.geometry.coordinates[0] as unknown as number[][]
    const expected = (
      buildings.cases[0]!.moved.find((f) => f.properties.id === 'rack')!.geometry
        .coordinates as unknown as number[][][]
    )[0]!
    moved.forEach((p, i) => {
      expect(p[0]).toBeCloseTo(expected[i]![0]!, 6)
      expect(p[1]).toBeCloseTo(expected[i]![1]!, 6)
    })
    expect(editor.moveBuilding('rack', 1, 1)).toBe(false) // no building
  })
})

describe('items made elsewhere (ADR-0062)', () => {
  it('adds the zones of a union in one undo, with ids of their layer, selected', () => {
    const { document, editor } = office()
    const zone = {
      geometry: buildings.cases[0]!.features[0]!.geometry,
      properties: { layer: 'zone:agv', generator: 'zone', type: 'agv', id: null, widget: null },
    } as unknown as Parameters<EditorController['addItems']>[0][number]

    const ids = editor.addItems([zone, zone], 'Zone from union')

    expect(ids).toEqual(['zone-agv-1', 'zone-agv-2'])
    expect(document.get('zone-agv-1')!.properties).toEqual({
      layer: 'zone:agv',
      generator: 'zone',
      type: 'agv',
      id: 'zone-agv-1',
    })
    expect([...editor.selection.ids]).toEqual(ids)
    expect(editor.history.undoLabels[0]).toBe('Zone from union')
    editor.undo()
    expect(document.get('zone-agv-1')).toBeUndefined()
  })
})
