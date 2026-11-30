import { describe, expect, it } from 'vitest'

import type { SketchFeature } from '@floormesh/contracts'
import { cutWall, EditorController, SketchModel, type ToolInput } from '../editor'
import { AFTER, BEFORE } from '../editor/hosting'

function wall(
  id: string,
  coordinates: number[][],
  extra: Record<string, unknown> = {},
): SketchFeature {
  return {
    type: 'Feature',
    geometry: { type: 'LineString', coordinates },
    properties: { layer: 'walls', generator: 'wall', id, thickness: 0.2, ...extra },
  } as unknown as SketchFeature
}

/** A wall 10 m long along x, its line its axis. */
function room(extra: Record<string, unknown> = {}): {
  document: SketchModel
  editor: EditorController
} {
  const document = SketchModel.from({
    type: 'FeatureCollection',
    features: [
      wall(
        'w',
        [
          [0, 0],
          [10, 0],
        ],
        extra,
      ),
    ],
  })
  const editor = new EditorController({ document, scale: () => 50, create: () => null })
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
const openings = (document: SketchModel) =>
  document.ids().filter((id) => document.get(id)!.properties.layer === 'openings')
const jambs = (document: SketchModel, id: string) => document.get(id)!.geometry.coordinates

describe('doors and windows placed on walls (ADR-0062)', () => {
  it('places a door with a click, centred there, opening towards the pointer’s side', () => {
    const { document, editor } = room()
    editor.setTool('opening')
    editor.move(at([3, -0.05])) // below the line: it opens downwards
    editor.down(at([3, -0.05]))

    const [id] = openings(document)
    expect(document.get(id!)!.properties).toEqual({
      id: 'openings-1',
      layer: 'openings',
      generator: 'door',
      wall: 'w',
    })
    // Its front is on the right of its line: running +x, it opens to -y.
    expect(jambs(document, id!)).toEqual([
      [2.55, 0],
      [3.45, 0],
    ])
  })

  it('in 3D, places it on the wall face the pointer is over, the floor behind it aside', () => {
    const { document, editor } = room()
    editor.setTool('opening')
    // The floor under the pointer is 5 m behind the wall; its ray meets the wall 1.6 m up.
    const over = at([4, 5], { hit: 'w', hitPoint: [4, 0.1, 1.6] })
    editor.move(over)
    expect(editor.openingWall).toBe('w')
    editor.down(over)

    const [id] = openings(document)
    expect(jambs(document, id!)).toEqual([
      [4.45, 0],
      [3.55, 0],
    ]) // on the face above the line: it opens upwards
    // Over anything else, the floor's point: no wall there.
    editor.move(at([4, 5], { hit: id!, hitPoint: [4, 0, 1] }))
    expect(editor.openingWall).toBeNull()
    editor.setTool('select')
    expect(editor.openingWall).toBeNull()
  })

  it('turns it with Tab, hinges it on the right with H, keeps it within the segment', () => {
    const { document, editor } = room()
    editor.openingSettings = { generator: 'window', width: 1.2 }
    editor.setTool('opening')
    editor.move(at([0.1, 0.05]))
    key(editor, 'Tab')
    key(editor, 'h')
    editor.down(at([0.1, 0.05]))

    const [id] = openings(document)
    expect(jambs(document, id!)).toEqual([
      [0, 0],
      [1.2, 0],
    ]) // above the line, turned: it opens downwards; not beyond the corner
    expect(document.get(id!)!.properties).toMatchObject({ generator: 'window', hinge: 'right' })
  })

  it('places it a typed distance from the nearer corner, on the axis of a wall on its side', () => {
    const { document, editor } = room({ side: 'left', thickness: 0.7 })
    editor.setTool('opening')
    editor.move(at([8, 0.5]))
    for (const k of '1,5') key(editor, k)
    key(editor, 'Enter')

    const [id] = openings(document)
    expect(jambs(document, id!)).toEqual([
      [8.5, 0.35],
      [7.6, 0.35],
    ]) // 1.5 m from the end, on the axis 35 cm off the line, opening upwards (to its right)
    expect(document.get(id!)!.properties.depth).toBe(0.75) // a cut through the thick wall
  })

  it('slides a door along its wall, within it, and widens it to standard widths', () => {
    const { document, editor } = room()
    editor.setTool('opening')
    editor.down(at([3, -0.05]))
    editor.setTool('select')
    const [id] = openings(document)
    editor.selection.set([id!])
    editor.down(at([3, 0]))
    editor.move(at([20, 4]))
    editor.up(at([20, 4]))
    expect(jambs(document, id!)).toEqual([
      [9.1, 0],
      [10, 0],
    ])

    editor.down(at([9.1, 0])) // its first jamb
    editor.move(at([8.05, 0.3]))
    editor.up(at([8.05, 0.3]))
    expect(jambs(document, id!)).toEqual([
      [8.4, 0],
      [10, 0],
    ]) // dragged to 1.95 m: the nearest door's width is 1.6
  })

  it('keeps doors on their wall as it moves, and takes them away with it', () => {
    const { document, editor } = room()
    editor.setTool('opening')
    editor.down(at([3, -0.05]))
    editor.setTool('select')
    editor.selection.set(['w'])
    editor.down(at([7, 0])) // not its middle, which bends it
    editor.move(at([7, 2]))
    editor.up(at([7, 2]))
    const [id] = openings(document)
    expect(jambs(document, id!)).toEqual([
      [2.55, 2],
      [3.45, 2],
    ])

    key(editor, 'Delete')
    expect(document.get(id!)).toBeUndefined()
    editor.undo()
    expect(document.get(id!)).toBeDefined()
  })

  it('shows a door’s distances from the corners, and moves it to one typed', () => {
    const { document, editor } = room()
    editor.setTool('opening')
    editor.down(at([3, -0.05]))
    editor.setTool('select')
    const [id] = openings(document)
    editor.selection.set([id!])

    const distances = editor.overlay.labels.filter((l) => l.dimension?.item === id)
    expect(distances.map((l) => [l.dimension!.segment, l.text])).toEqual([
      [BEFORE, '2.55 m'],
      [AFTER, '6.55 m'],
    ])
    editor.setLength(id!, AFTER, 1)
    expect(jambs(document, id!)).toEqual([
      [8.1, 0],
      [9, 0],
    ])
  })

  it('keeps a door on the part of a wall cut in two it stands on', () => {
    const { document, editor } = room()
    editor.setTool('opening')
    editor.down(at([8, -0.05]))
    const [id] = openings(document)
    cutWall(document, 'w', [5, 0], 'w2')!.apply(document)

    expect(document.get(id!)!.properties.wall).toBe('w2')
  })
})
