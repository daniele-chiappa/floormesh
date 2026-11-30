import { describe, expect, it } from 'vitest'

import { EXPLODE_GAP, floorBases, floorShown } from '../floors'

const floors = [
  { id: 'L1', elevation: 4.5 },
  { id: 'G', elevation: 0 },
  { id: 'L2', elevation: 9 },
]

describe('floors in 3D', () => {
  it('stand at their elevation, or pulled apart when exploded', () => {
    expect([...floorBases(floors, 'all')]).toEqual([
      ['G', 0],
      ['L1', 4.5],
      ['L2', 9],
    ])
    expect(floorBases(floors, 'exploded').get('L2')).toBe(9 + 2 * EXPLODE_GAP)
    expect(floorBases(floors, 'current').get('L1')).toBe(4.5)
  })

  it('are drawn when current, or loaded and not only the current one is shown', () => {
    const loaded = new Set(['G', 'L1'])

    expect(floorShown('G', 'G', 'current', loaded)).toBe(true)
    expect(floorShown('L1', 'G', 'current', loaded)).toBe(false)
    expect(floorShown('L1', 'G', 'all', loaded)).toBe(true)
    expect(floorShown('L2', 'G', 'exploded', loaded)).toBe(false) // not loaded yet
  })

  it('are drawn under the current one, never above it, with this floor and those below', () => {
    const loaded = new Set(['G', 'L1', 'L2'])
    const elevations = new Map(floors.map((f) => [f.id, f.elevation]))
    const shown = (floor: string) => floorShown(floor, 'L1', 'below', loaded, elevations)

    expect(['G', 'L1', 'L2'].map(shown)).toEqual([true, true, false])
    expect(floorBases(floors, 'below').get('L2')).toBe(9) // stacked, not pulled apart
  })
})
