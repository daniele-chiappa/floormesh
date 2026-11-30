import { describe, expect, it } from 'vitest'

import type { OpeningPrimitive, SketchFeature, SketchGeometry } from '@floormesh/contracts'
import {
  doorSide,
  doorsOf,
  doorsText,
  EditorController,
  primitivesOf,
  servesOf,
  SketchModel,
  type ToolInput,
} from '../editor'
import type { Pt } from '../../core/editor/geometry'

/** The build's test shaft (`test_verticals.py`): 2 m square, drawn counter-clockwise. */
const SHAFT: Pt[] = [
  [15, 8],
  [17, 8],
  [17, 10],
  [15, 10],
]
const FLOORS = [
  { id: 'F0', elevation: 0 },
  { id: 'F1', elevation: 3.5 },
  { id: 'F2', elevation: 7 },
]

function shaft(properties: Record<string, unknown> = {}, ring: Pt[] = SHAFT) {
  return {
    type: 'Feature',
    geometry: { type: 'Polygon', coordinates: [[...ring, ring[0]!]] as never },
    properties: { layer: 'elevators', generator: 'elevator', id: 'lift', ...properties },
  } as SketchFeature
}

/** The shaft as the editor holds it: an item with its id. */
function item(properties: Record<string, unknown> = {}, ring: Pt[] = SHAFT) {
  const { geometry, properties: said } = shaft(properties, ring)
  return { id: 'lift', geometry, properties: said } as never
}

const door = (properties: Record<string, unknown> = {}, floor = 'F0') =>
  primitivesOf(item(properties), floor, { floors: FLOORS, storeyHeight: 3.5 }).find(
    (p): p is OpeningPrimitive => p.type === 'opening',
  )

describe('elevators’ doors, as a sketch says them', () => {
  it('read `doors` floor by floor, and write back only the floors that differ', () => {
    expect([...doorsOf('F1:2, F2:none')]).toEqual([
      ['F1', '2'],
      ['F2', 'none'],
    ])
    expect([...doorsOf(['F1:3'])]).toEqual([['F1', '3']])
    expect(doorsText(new Map([['F1', '2']]))).toBe('F1:2')
    expect(doorsText(new Map())).toBeUndefined()
    expect(servesOf('F0, F2')).toEqual(['F0', 'F2'])
  })

  it('give each floor its side: its own, else every floor’s, side 0 when it has none', () => {
    const said = { door: 1, doors: 'F1:3, F2:none' }
    expect(doorSide(said, 'F0', 4)).toBe(1)
    expect(doorSide(said, 'F1', 4)).toBe(3)
    expect(doorSide(said, 'F2', 4)).toBeNull()
    expect(doorSide({}, 'F0', 4)).toBe(0)
    expect(doorSide({ door: 7 }, 'F0', 4)).toBe(0)
    expect(doorSide({ door: 'none' }, 'F0', 4)).toBeNull()
  })
})

describe('an elevator’s shaft in the editor’s preview', () => {
  it('has its pit, its walls inside its outline and its door as the build puts them', () => {
    const parts = primitivesOf(item(), 'F0', { floors: FLOORS, storeyHeight: 3.5 })

    expect(parts.map((p) => `${p.type}/${p.kind}`)).toEqual([
      'polygon/elevator',
      ...parts.slice(1, -1).map(() => 'extrusion/wall'),
      'opening/door',
    ])
    for (const wall of parts.slice(1, -1))
      for (const [x, y] of (wall as { shape: Pt[] }).shape) {
        expect(x).toBeGreaterThanOrEqual(15 - 1e-9)
        expect(y).toBeLessThanOrEqual(10 + 1e-9)
      }
    // As the build (`test_a_shaft_has_its_walls_on_every_floor_and_doors_where_it_serves`).
    const found = door()!
    expect([found.center, found.theta, found.width, found.head]).toEqual([[16, 8.1], 0, 0.9, 2.1])
    expect([found.motion, found.leaves]).toEqual(['slide', 2])
  })

  it('puts its door on the side a floor says, on a floor it serves, through walls or not', () => {
    // Side 2 of a counter-clockwise outline: the north side, its front north.
    const north = door({ door: 2 })!
    expect(north.center[0]).toBeCloseTo(16)
    expect(north.center[1]).toBeCloseTo(9.9)
    expect(north.theta).toBeCloseTo(Math.PI)
    expect(door({ doors: 'F0:none' })).toBeUndefined()
    expect(door({ serves: 'F1, F2' })).toBeUndefined()
    const bare = primitivesOf(item({ walls: false }), 'F0', { floors: FLOORS })
    expect(bare.map((p) => p.kind)).toEqual(['elevator', 'door'])
  })
})

describe('the editor with a shaft selected', () => {
  const at = (point: Pt): ToolInput => ({ point, shift: false, alt: false, mod: false, time: 0 })

  function setup() {
    const document = SketchModel.from({ type: 'FeatureCollection', features: [shaft()] })
    const editor = new EditorController({
      document,
      scale: () => 20,
      create: (_kind, geometry: SketchGeometry) => ({ geometry, properties: { layer: 'x' } }),
    })
    editor.selection.set(['lift'])
    return editor
  }

  it('numbers its sides from the outline’s first point, outside it', () => {
    const editor = setup()
    const sides = editor.overlay.labels.filter((l) => /^\d$/.test(l.text))

    expect(sides.map((l) => l.text)).toEqual(['0', '1', '2', '3'])
    expect(sides[0]!.at[0]).toBeCloseTo(16)
    expect(sides[0]!.at[1]).toBeLessThan(8) // side 0, south: its number south of it
  })

  it('picks the side the next click is nearest to, or nothing when given up', async () => {
    const editor = setup()
    const picked = editor.pickSide('lift')
    expect(editor.pickingSide).toBe(true)
    editor.down(at([17.3, 9.2]))
    expect(await picked).toBe(1)
    expect(editor.pickingSide).toBe(false)

    const given = editor.pickSide('lift')
    editor.key({ key: 'Escape', shift: false, alt: false, mod: false })
    expect(await given).toBeNull()
  })
})
