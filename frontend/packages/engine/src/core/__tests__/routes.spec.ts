import { describe, expect, it } from 'vitest'

import { DASH, GAP, SHAFT_REACH, dashes, direction, drawRoute, routeParts } from '../routes'

describe('routes', () => {
  it('cuts the line into dashes, the pattern running on across its points', () => {
    const cut = dashes(
      [0, 0],
      [
        [1, 0],
        [1, 1],
      ],
      0.4,
      0.25,
    )
    const rounded = cut.map((d) => d.map((v) => Math.round(v * 100) / 100))

    expect(rounded).toEqual([
      [0, 0, 0.4, 0],
      [0.65, 0, 1, 0], // a dash going round the corner: its two parts
      [1, 0, 1, 0.05],
      [1, 0.3, 1, 0.7],
      [1, 0.95, 1, 1],
    ])
  })

  it('ends, whatever the rounding (a route from a vehicle at 10, 6)', () => {
    const cut = dashes(
      [10, 6],
      [
        [12, 6],
        [14, 6],
      ],
    )
    expect(cut).toHaveLength(8) // 4 m: dashes at 0, 0.65 … 3.9, the one at the corner in two
    expect(cut[cut.length - 1]![2]).toBeCloseTo(14)
    expect(dashes([0.1, 0.2], [[1000.3, 0.2]]).length).toBe(1539)
  })

  it('draws nothing for a route that goes nowhere', () => {
    expect(dashes([2, 2], [])).toEqual([])
    expect(dashes([2, 2], [[2, 2]])).toEqual([])
    expect(DASH + GAP).toBeGreaterThan(0)
  })
})

/** An AGV on A1 at (0, 0), to the lift at (4, 0), up to B1 and on to (4, 6). */
const AGV = { x: 0, y: 0, floor: 'A1' }
const UP: [number, number][] = [
  [2, 0],
  [4, 0],
  [4, 0.5],
  [4, 6],
]
const FLOORS = ['A1', 'A1', 'B1', 'B1']
const ELEVATIONS = { A1: 0, B1: 4.5 }

describe('routes over several floors (ADR-0067)', () => {
  it('cuts a route into a part a floor', () => {
    const parts = routeParts(AGV, UP, FLOORS)

    expect(parts).toEqual([
      {
        floor: 'A1',
        from: [0, 0],
        points: [
          [2, 0],
          [4, 0],
        ],
        previous: null,
        next: 'B1',
      },
      { floor: 'B1', from: [4, 0.5], points: [[4, 6]], previous: 'A1', next: null },
    ])
    // Points that say no floor are on the entity's.
    expect(routeParts(AGV, UP)).toHaveLength(1)
    expect(routeParts(AGV, UP, ['A1', null, 'B1', null]).map((p) => p.floor)).toEqual([
      'A1',
      'B1',
      'A1',
    ])
  })

  it("knows up from down by the floors' elevations", () => {
    expect(direction('A1', 'B1', ELEVATIONS)).toBe('↑')
    expect(direction('B1', 'A1', ELEVATIONS)).toBe('↓')
    expect(direction('A1', 'C9', ELEVATIONS)).toBe('→') // not known
  })

  it("in 2D, draws the floor shown's part and says where the route goes", () => {
    const parts = routeParts(AGV, UP, FLOORS)
    const onA1 = drawRoute(parts, (f) => (f === 'A1' ? 0 : null), ELEVATIONS, false)
    const onB1 = drawRoute(parts, (f) => (f === 'B1' ? 0 : null), ELEVATIONS, false)

    expect(onA1.flat.length).toBeGreaterThan(0)
    expect(Math.max(...onA1.flat.map((d) => d[2]))).toBeCloseTo(4) // up to the lift
    expect(onA1.upright).toEqual([])
    expect(onA1.labels).toEqual([{ x: 4, y: 0, height: 0, text: '↑ B1' }])
    // Where the vehicle is not yet: from the lift on, and where it comes from.
    expect(Math.min(...onB1.flat.map((d) => d[1]))).toBeCloseTo(0.5)
    expect(onB1.labels).toEqual([{ x: 4, y: 0.5, height: 0, text: '↑ from A1' }])
  })

  it('in 3D, joins two floors shown straight up the shaft, and says nothing there', () => {
    const parts = routeParts(AGV, UP, FLOORS)
    const both = drawRoute(parts, (f) => (f === 'A1' ? 0 : 4.5), ELEVATIONS, true)

    expect(both.labels).toEqual([])
    expect(both.upright.length).toBeGreaterThan(0)
    expect(both.upright.every(([x, y]) => x === 4 && y === 0)).toBe(true) // where it left A1
    const heights = both.upright.flatMap((d) => [d[2], d[3]])
    expect(Math.min(...heights)).toBe(0) // from A1's floor up to B1's: dashed, as on floors
    expect(Math.max(...heights)).toBeGreaterThan(4.5 - DASH - GAP)
    expect(Math.max(...heights)).toBeLessThanOrEqual(4.5)
    // On B1 from where the line lands, through the first point there.
    const onB1 = both.flat.filter((d) => d[4] === 4.5)
    expect(onB1[0]!.slice(0, 2)).toEqual([4, 0])
    // A floor not shown: its part is not drawn, and the other end says where it goes.
    const below = drawRoute(parts, (f) => (f === 'A1' ? 0 : null), ELEVATIONS, true)
    expect(below.upright).toEqual([])
    expect(below.labels.map((l) => l.text)).toEqual(['↑ B1'])
  })

  it('in 3D, labels the ends of parts too far apart in plan to be one shaft', () => {
    const far: [number, number][] = [
      [4, 0],
      [4 + SHAFT_REACH + 1, 0],
    ]
    const parts = routeParts(AGV, far, ['A1', 'B1'])
    const both = drawRoute(parts, (f) => (f === 'A1' ? 0 : 4.5), ELEVATIONS, true)

    expect(both.upright).toEqual([])
    expect(both.labels.map((l) => [l.text, l.height])).toEqual([
      ['↑ B1', 0],
      ['↑ from A1', 4.5],
    ])
  })

  it('says where a vehicle already in the lift goes, from where it is', () => {
    const parts = routeParts({ x: 4, y: 0, floor: 'A1' }, [[4, 6]], ['B1'])
    const onA1 = drawRoute(parts, (f) => (f === 'A1' ? 0 : null), ELEVATIONS, false)

    expect(onA1.flat).toEqual([])
    expect(onA1.labels).toEqual([{ x: 4, y: 0, height: 0, text: '↑ B1' }])
  })
})
