import { describe, expect, it } from 'vitest'

import type { ResolvedInteraction } from '@floormesh/contracts'
import {
  allowedZones,
  DragSession,
  headingTo,
  place,
  snapTo,
  zonesAt,
  type DragZone,
} from '../drag'

const CART: ResolvedInteraction = {
  draggable: true,
  rotatable: true,
  snap: 0.5,
  within: ['picking', 'storage'],
  floors: [],
}

const ZONES: DragZone[] = [
  {
    id: 'picking-area',
    type: 'picking',
    rings: [
      [
        [10, 10],
        [20, 10],
        [20, 20],
        [10, 20],
      ],
      [
        [14, 14],
        [16, 14],
        [16, 16],
        [14, 16],
      ], // a hole: a column
    ],
  },
  {
    id: 'press',
    type: 'danger',
    rings: [
      [
        [30, 0],
        [40, 0],
        [40, 10],
        [30, 10],
      ],
    ],
  },
]

describe('placing by hand', () => {
  it('snaps to the widget grid', () => {
    expect(snapTo(12.26, 0.5)).toBe(12.5)
    expect(snapTo(12.24, 0.5)).toBe(12)
    expect(snapTo(12.24, 0)).toBe(12.24)
  })

  it('finds zones, holes excluded', () => {
    expect(zonesAt([12, 12], ZONES).map((z) => z.id)).toEqual(['picking-area'])
    expect(zonesAt([15, 15], ZONES)).toEqual([]) // in the hole
  })

  it('allows only the zone types and floors the widget says', () => {
    expect(place(CART, 'A1', [12.2, 12.3], ZONES)).toEqual({
      x: 12,
      y: 12.5,
      theta: null,
      problem: null,
    })
    expect(place(CART, 'A1', [35, 5], ZONES).problem).toBe(
      'only in a zone of type picking or storage',
    )
    expect(place({ ...CART, floors: ['B1'] }, 'A1', [12, 12], ZONES).problem).toBe(
      'only on floor B1',
    )
    expect(place({ ...CART, within: [] }, 'A1', [35, 5], ZONES).problem).toBeNull()
    expect(place({ ...CART, rotatable: false }, 'A1', [12, 12], ZONES, 1).theta).toBeNull()
    expect(allowedZones(CART, ZONES).map((z) => z.id)).toEqual(['picking-area'])
    expect(allowedZones({ ...CART, within: [] }, ZONES)).toEqual([])
  })
})

describe('a drag', () => {
  it('keeps the grab offset, so the entity does not jump under the pointer', () => {
    const drag = new DragSession(
      'cart-1',
      CART,
      'A1',
      { x: 12, y: 12, theta: 0 },
      [12.4, 11.8],
      ZONES,
    )

    expect(drag.moved).toBe(false)
    const placed = drag.update([17.4, 11.8])
    expect([placed.x, placed.y, placed.problem]).toEqual([17, 12, null])
    expect(drag.moved).toBe(true)
    expect(drag.update([35.4, 5.8]).problem).toMatch(/picking or storage/)
  })

  it('turns the entity towards the pointer, in 15° steps with Shift', () => {
    const drag = new DragSession(
      'cart-1',
      CART,
      'A1',
      { x: 12, y: 12, theta: 0 },
      [13, 12],
      ZONES,
      'rotate',
    )

    const free = drag.update([12, 13.2])
    expect([free.x, free.y]).toEqual([12, 12]) // turning does not move it
    expect(free.theta).toBeCloseTo(Math.PI / 2)
    expect(drag.update([13, 12.3], true).theta).toBeCloseTo(Math.PI / 12) // 16.7° → 15°
    expect(headingTo([0, 0], [-1, 0])).toBeCloseTo(Math.PI)
  })
})
