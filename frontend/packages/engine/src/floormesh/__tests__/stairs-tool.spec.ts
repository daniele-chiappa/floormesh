import { describe, expect, it } from 'vitest'

import type { SketchFeature, SketchGeometry } from '@floormesh/contracts'
import {
  DEFAULT_STAIRS,
  EditorController,
  primitivesOf,
  riseOf,
  SketchModel,
  type StairsSettings,
  type ToolInput,
} from '../editor'
import type { Pt } from '../../core/editor/geometry'

/** 20 px per metre: the 8 px tolerance is 0.4 m. */
const SCALE = 20
const FLOORS = [
  { id: 'F0', elevation: 0 },
  { id: 'F1', elevation: 3.5 },
  { id: 'F2', elevation: 7 },
]

function setup(features: SketchFeature[] = [], stairs: Partial<StairsSettings> = {}, floor = 'F0') {
  const document = SketchModel.from({ type: 'FeatureCollection', features })
  const editor = new EditorController({
    document,
    scale: () => SCALE,
    create: (_kind, geometry: SketchGeometry) => ({ geometry, properties: { layer: 'stairs' } }),
    snap: { grid: null },
    preview: () => ({ floors: FLOORS, floor }),
  })
  editor.stairsSettings = { ...DEFAULT_STAIRS, ...stairs }
  editor.setTool('stairs')
  return { document, editor }
}

let clock = 0

function at(point: Pt, time = (clock += 1000), alt = false): ToolInput {
  return { point, shift: false, alt, mod: false, time }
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

/** A wall 20 cm thick along y = 0 from x = 0 to 10, drawn on its axis. */
const WALL: SketchFeature = {
  type: 'Feature',
  geometry: {
    type: 'LineString',
    coordinates: [
      [0, 0],
      [10, 0],
    ],
  },
  properties: { layer: 'walls', generator: 'wall', id: 'w1', thickness: 0.2 },
}

describe('the Stairs tool', () => {
  it('draws stairs by their walking line, one step to undo, and selects them', () => {
    const { document, editor } = setup()
    click(editor, [2, 2])
    click(editor, [7.32, 2])
    key(editor, 'Enter')

    expect(items(document)).toEqual([
      {
        id: 'stairs-1',
        geometry: {
          type: 'LineString',
          coordinates: [
            [2, 2],
            [7.32, 2],
          ],
        },
        properties: { layer: 'stairs', generator: 'stairs', id: 'stairs-1' },
      },
    ])
    expect(editor.selection.ids).toEqual(['stairs-1'])
    expect(editor.tool).toBe('stairs')
    editor.undo()
    expect(items(document)).toEqual([])
  })

  it('says only what differs from the defaults, and turns the line to an edge with Tab', () => {
    const { document, editor } = setup([], { width: 1.5, riserMax: 0.17, to: 'F2' })
    click(editor, [0, 3])
    key(editor, 'Tab')
    click(editor, [6, 3])
    key(editor, 'Enter')

    expect(items(document)[0]!.properties).toEqual({
      layer: 'stairs',
      generator: 'stairs',
      id: 'stairs-1',
      width: 1.5,
      side: 'left',
      riser_max: 0.17,
      to: 'F2',
    })
  })

  it('counts the steps while they are drawn, and says when the line is too short', () => {
    const { editor } = setup()
    click(editor, [0, 2])
    editor.move(at([5.32, 2]))

    expect(editor.stairsDrawn?.rise).toBe(3.5)
    expect(editor.stairsDrawn?.stairs).toMatchObject({ risers: 20, riser: 0.175, steep: false })
    expect(editor.overlay.labels.map((l) => l.text)).toContain('20 risers · 17.5 × 28 cm')

    editor.move(at([3, 2]))
    const steep = editor.overlay.labels.find((l) => l.warning)
    expect(steep?.text).toMatch(/^too steep: 5\.\d\d m of line needed$/)
  })

  it('says there is nothing to climb to on the top floor', () => {
    const { editor } = setup([], {}, 'F2')
    click(editor, [0, 2])
    editor.move(at([5, 2]))

    expect(editor.stairsDrawn).toEqual({ kind: 'stairs', rise: null, stairs: null, ramp: null })
    expect(editor.overlay.labels.find((l) => l.warning)?.text).toBe('no floor above to reach')
  })

  it('takes a typed length towards the pointer', () => {
    const { document, editor } = setup()
    click(editor, [1, 1])
    editor.move(at([4, 1]))
    for (const k of '5,32') key(editor, k)
    key(editor, 'Enter')
    key(editor, 'Enter')

    expect(items(document)[0]!.geometry).toEqual({
      type: 'LineString',
      coordinates: [
        [1, 1],
        [6.32, 1],
      ],
    })
  })

  it('snaps to a wall’s face as built, not only to its line', () => {
    const { editor } = setup([WALL])
    // Near the wall's face on its left (y = 0.1), far from its line's ends and middle.
    editor.move(at([3.3, 0.3]))
    const snap = editor.overlay.snap!
    expect(snap.kind).toBe('edge')
    expect(snap.point[0]).toBeCloseTo(3.3)
    expect(snap.point[1]).toBeCloseTo(0.1)
    // Alt leaves the pointer free.
    editor.move(at([3.3, 0.3], undefined, true))
    expect(editor.overlay.snap).toBeNull()
  })
})

describe('the Stairs tool drawing a ramp', () => {
  it('draws it on the ramps’ layer, saying its slope when it is for vehicles', () => {
    const { document, editor } = setup([], { kind: 'ramp', width: 1.5, maxSlope: 0.15 })
    click(editor, [0, 0])
    click(editor, [8, 0])
    key(editor, 'Enter')

    expect(items(document)[0]).toMatchObject({
      id: 'ramps-1',
      properties: { layer: 'ramps', generator: 'ramp', id: 'ramps-1', max_slope: 0.15 },
    })
    expect(items(document)[0]!.properties.width).toBeUndefined()
  })

  it('counts its slope, and says how long it must be for people', () => {
    const { editor } = setup([], { kind: 'ramp', width: 1.5 })
    click(editor, [0, 0])
    editor.move(at([10, 0]))

    // 3.5 m up in 10 m: steeper than 8 %, 43.75 m of line needed.
    expect(editor.overlay.labels.find((l) => l.warning)?.text).toBe(
      'too steep: 43.75 m of line needed',
    )
    editor.move(at([50, 0]))
    expect(editor.overlay.labels.map((l) => l.text)).toContain('slope 7 % · 1 run')
  })
})

describe('stairs in the editor’s preview', () => {
  it('climb to the floor they name, else the next one up', () => {
    expect(riseOf(FLOORS, 'F0')).toBe(3.5)
    expect(riseOf(FLOORS, 'F0', 'F2')).toBe(7)
    expect(riseOf(FLOORS, 'F1', 'F0')).toBeNull()
    expect(riseOf(FLOORS, 'F2')).toBeNull()
  })

  it('take up their area, with their steps for the 2D symbol and 3D', () => {
    const item = {
      id: 'st1',
      geometry: {
        type: 'LineString',
        coordinates: [
          [0, 0],
          [5.32, 0],
        ],
      },
      properties: { layer: 'stairs', generator: 'stairs', id: 'st1' },
    } as never
    const [stairs] = primitivesOf(item, 'F0', { floors: FLOORS })

    expect(stairs).toMatchObject({
      kind: 'stairs',
      type: 'polygon',
      shape: [
        [0, -0.6],
        [5.32, -0.6],
        [5.32, 0.6],
        [0, 0.6],
      ],
      properties: {
        width: 1.2,
        side: 'axis',
        axis: [
          [0, 0],
          [5.32, 0],
        ],
        rise: 3.5,
        risers: 20,
        flights: [{ start: [0, 0], end: [5.32, 0], risers: 20, base: 0 }],
      },
    })
    // A ramp: its area and slope, for the 2D arrow and the 3D slab.
    const ramp = { ...(item as object), id: 'r1' } as never
    ;(ramp as { properties: object }).properties = { layer: 'ramps', generator: 'ramp', id: 'r1' }
    const [slab] = primitivesOf(ramp, 'F0', { floors: FLOORS })
    expect(slab).toMatchObject({ kind: 'ramp', properties: { width: 1.5, rise: 3.5, steep: true } })
    expect((slab!.properties as { runs: unknown[] }).runs).toHaveLength(1)
    // On the top floor: their area only, drawn flat.
    const [flat] = primitivesOf(item, 'F2', { floors: FLOORS })
    expect(flat!.properties).toEqual({
      width: 1.2,
      side: 'axis',
      axis: [
        [0, 0],
        [5.32, 0],
      ],
    })
  })
})
