import { describe, expect, it } from 'vitest'

import type { SketchFeature, SketchGeometry } from '@floormesh/contracts'
import {
  DEFAULT_WALL,
  EditorController,
  SketchModel,
  type ToolInput,
  type WallSettings,
} from '../editor'
import type { Pt } from '../../core/editor/geometry'

/** 20 px per metre: the 8 px tolerance is 0.4 m. */
const SCALE = 20

function setup(features: SketchFeature[] = [], wall: Partial<WallSettings> = {}) {
  const document = SketchModel.from({ type: 'FeatureCollection', features })
  const editor = new EditorController({
    document,
    scale: () => SCALE,
    create: (_kind, geometry: SketchGeometry) => ({
      geometry,
      properties: { layer: 'walls', generator: 'wall' },
    }),
    snap: { grid: 0.5 },
  })
  editor.wallSettings = { ...DEFAULT_WALL, ...wall }
  editor.setTool('wall')
  return { document, editor }
}

let clock = 0

function at(point: Pt, time = (clock += 1000)): ToolInput {
  return { point, shift: false, alt: false, mod: false, time }
}

function click(editor: EditorController, point: Pt, time?: number): void {
  editor.move(at(point, time))
  editor.down(at(point, time))
  editor.up(at(point, time))
}

function key(editor: EditorController, name: string): void {
  editor.key({ key: name, shift: false, alt: false, mod: false })
}

function items(document: SketchModel) {
  return document.ids().map((id) => document.get(id)!)
}

const ROOM: Pt[] = [
  [0, 0],
  [10, 0],
  [10, 6],
  [0, 6],
]

function building(id: string, ring: Pt[]): SketchFeature {
  return {
    type: 'Feature',
    geometry: { type: 'Polygon', coordinates: [[...ring, ring[0]!]] as never },
    properties: { layer: 'buildings', generator: 'building', id, number: '1' },
  }
}

describe('the Wall tool', () => {
  it('closes a wall round on its first point: a building and its floor', () => {
    const { document, editor } = setup()
    for (const p of [...ROOM, ROOM[0]!]) click(editor, p)

    const [floor, wall] = items(document)
    expect(floor).toMatchObject({
      id: 'building-1',
      geometry: { type: 'Polygon', coordinates: [[...ROOM, ROOM[0]]] },
      properties: { generator: 'building', number: '1' },
    })
    expect(wall).toMatchObject({
      geometry: { type: 'Polygon', coordinates: [[...ROOM, ROOM[0]]] },
      properties: {
        generator: 'wall',
        building: 'building-1',
        thickness: 0.3,
        side: 'inside',
        to_storey: true,
      },
    })
    expect(editor.selection.ids).toEqual([wall!.id])
    editor.undo()
    expect(document.ids()).toEqual([]) // one gesture, one undo
  })

  it('closes it with a double click too, its floor out to the walls’ outer face', () => {
    const { document, editor } = setup([], { side: 'centre', thickness: 0.2, height: 4 })
    for (const p of ROOM.slice(0, 3)) click(editor, p)
    click(editor, ROOM[3]!, (clock += 1000))
    click(editor, ROOM[3]!, clock + 100)

    const [floor, wall] = items(document)
    expect(floor!.geometry).toEqual({
      type: 'Polygon',
      coordinates: [
        [
          [-0.1, -0.1],
          [10.1, -0.1],
          [10.1, 6.1],
          [-0.1, 6.1],
          [-0.1, -0.1],
        ],
      ],
    })
    expect(wall!.properties).toMatchObject({ thickness: 0.2, height: 4 })
    expect(wall!.properties).not.toHaveProperty('side')
  })

  it('ends an open wall with Enter: of no building, it meets the walls it touches', () => {
    const { document, editor } = setup([], { side: 'centre' })
    click(editor, [20, 0])
    click(editor, [25, 0])
    click(editor, [25, 5])
    key(editor, 'Enter')

    expect(items(document)).toMatchObject([
      {
        geometry: {
          type: 'LineString',
          coordinates: [
            [20, 0],
            [25, 0],
            [25, 5],
          ],
        },
        properties: { generator: 'wall', join: true, thickness: 0.3 },
      },
    ])
  })

  it('asks each segment’s thickness without the same one all along', () => {
    const { document, editor } = setup([], { sameThickness: false, thickness: 0.3 })
    click(editor, [0, 0])
    expect(editor.wallPrompt).toBeNull()
    click(editor, [10, 0])
    expect(editor.wallPrompt).toEqual({ at: [10, 0], thickness: 0.3 })
    editor.answerWall(0.1)
    expect(editor.wallPrompt).toBeNull()
    click(editor, [10, 6])
    expect(editor.wallPrompt).toEqual({ at: [10, 6], thickness: 0.1 })
    key(editor, 'Enter')

    expect(items(document).map((i) => [i.geometry, i.properties.thickness])).toEqual([
      [
        {
          type: 'LineString',
          coordinates: [
            [0, 0],
            [10, 0],
          ],
        },
        0.3,
      ],
      [
        {
          type: 'LineString',
          coordinates: [
            [10, 0],
            [10, 6],
          ],
        },
        0.1,
      ],
    ])
  })

  it('makes a wall closed inside a building that building’s', () => {
    const { document, editor } = setup([
      building('b1', [
        [0, 0],
        [20, 0],
        [20, 10],
        [0, 10],
      ]),
    ])
    for (const p of [
      [2, 2],
      [6, 2],
      [6, 5],
      [2, 5],
      [2, 2],
    ] as Pt[])
      click(editor, p)

    const made = items(document).filter((i) => i.id !== 'b1')
    expect(made.map((i) => i.properties.generator)).toEqual(['wall'])
    expect(made[0]!.properties.building).toBe('b1')
  })

  it('makes an open wall starting on a building’s wall that building’s', () => {
    const { document, editor } = setup([
      {
        type: 'Feature',
        geometry: {
          type: 'LineString',
          coordinates: [
            [0, 0],
            [20, 0],
          ],
        },
        properties: { layer: 'walls', generator: 'wall', id: 'outer', building: 'b7' },
      },
    ])
    click(editor, [5, 0])
    click(editor, [5, 8])
    key(editor, 'Enter')

    expect(items(document)[1]!.properties).toMatchObject({ building: 'b7' })
    expect(items(document)[1]!.properties).not.toHaveProperty('join')
  })

  it('puts the inside where the wall turns, and Tab turns it over', () => {
    const drawn = (tab: boolean) => {
      const { document, editor } = setup([], { side: 'inside' })
      click(editor, [0, 0])
      click(editor, [0, 5])
      click(editor, [5, 5]) // a right turn: the inside on the right
      if (tab) key(editor, 'Tab')
      key(editor, 'Enter')
      return items(document)[0]!.properties.side
    }

    expect([drawn(false), drawn(true)]).toEqual(['right', 'left'])
  })

  it('numbers the floor’s buildings', () => {
    const { document, editor } = setup([
      building('b1', [
        [30, 0],
        [40, 0],
        [40, 10],
        [30, 10],
      ]),
    ])
    for (const p of [...ROOM, ROOM[0]!]) click(editor, p)

    const made = items(document).find((i) => i.id !== 'b1' && i.properties.generator === 'building')
    expect(made!.properties).toMatchObject({ number: '2' })
    expect(made!.properties.name).toBeUndefined() // the interface names it by its number
  })

  it('takes a typed length towards the pointer, and an angle from the segment before', () => {
    const { document, editor } = setup([], { side: 'centre' })
    click(editor, [0, 0])
    editor.move(at([3, 0.2])) // towards +x, near enough
    for (const k of '5,2') key(editor, k)
    key(editor, 'Enter')
    for (const k of '3<90') key(editor, k) // a left turn of 90°
    key(editor, 'Enter')
    for (const k of '2<-45') key(editor, k)
    key(editor, 'Backspace') // `2<-4`: typed text is edited
    key(editor, '5')
    key(editor, 'Enter')
    key(editor, 'Enter') // nothing typed: the wall ends

    const [wall] = items(document)
    const points = (wall!.geometry.coordinates as number[][]).map(([x, y]) => [
      Math.round(x! * 1000) / 1000,
      Math.round(y! * 1000) / 1000,
    ])
    expect(points).toEqual([
      [0, 0],
      [5.2, 0],
      [5.2, 3],
      [6.614, 4.414],
    ])
  })

  it('lets Escape drop what is typed before the wall', () => {
    const { document, editor } = setup()
    click(editor, [0, 0])
    key(editor, '4')
    key(editor, 'Escape') // the typed length only
    click(editor, [2, 0])
    key(editor, 'Enter')

    expect(items(document)[0]!.geometry.coordinates).toEqual([
      [0, 0],
      [2, 0],
    ])
  })

  it('writes a wall’s type, and only what differs from it', () => {
    const { document, editor } = setup([], { side: 'centre', type: 'drywall-10', thickness: 0.1 })
    editor.wallTypes = new Map([
      ['drywall-10', { id: 'drywall-10', name: 'Drywall', thickness: 0.1, to_storey: true }],
    ])
    click(editor, [0, 0])
    click(editor, [4, 0])
    key(editor, 'Enter')
    editor.wallSettings = { ...editor.wallSettings, thickness: 0.15, height: 2.5 }
    click(editor, [0, 3])
    click(editor, [4, 3])
    key(editor, 'Enter')

    const [plain, changed] = items(document)
    expect(plain!.properties).toMatchObject({ type: 'drywall-10' })
    expect(plain!.properties).not.toHaveProperty('thickness')
    expect(plain!.properties).not.toHaveProperty('to_storey')
    expect(changed!.properties).toMatchObject({ type: 'drywall-10', thickness: 0.15, height: 2.5 })
  })
})
