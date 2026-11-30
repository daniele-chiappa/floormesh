import { afterEach, describe, expect, it } from 'vitest'

import type { FloorScene, Journey } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import {
  bandOf,
  describeJourney,
  describeLeg,
  journeyScene,
  legTime,
  profilesOf,
  refusalText,
} from '../routes'

const BASE: FloorScene = {
  schema_version: 1,
  north: null,
  site: 'demo',
  floor: { id: 'F1', name: null, elevation: 3.5, height: null, slab: 0.25, ceiling: null },
  bounds: { min: [0, 0], max: [20, 12] },
  primitives: [],
}

/** Down the stairs from F1 to F0 (as the server's `test_journeys.py` has it). */
const DOWN: Journey = {
  start: { floor: 'F1', x: 18, y: 2 },
  goal: { floor: 'F0', x: 1, y: 11 },
  legs: [
    {
      kind: 'walk',
      floor: 'F1',
      points: [
        [18, 2],
        [7.62, 2],
      ],
      length: 10.38,
      seconds: 8.7,
    },
    {
      kind: 'stairs',
      vertical: 'st1',
      floor: 'F1',
      to: 'F0',
      points: [
        [7.62, 2],
        [7.32, 2],
        [2, 2],
        [1.7, 2],
      ],
      z: [0, 0, -3.5, -3.5],
      length: 5.92,
      seconds: 9.9,
      capacity: null,
    },
    {
      kind: 'walk',
      floor: 'F0',
      points: [
        [1.7, 2],
        [1, 11],
      ],
      length: 9.03,
      seconds: 7.5,
    },
  ],
  length: 25.33,
  seconds: 26.1,
  profile: 'person',
}

const ELEVATIONS = { F0: 0, F1: 3.5 }

describe('journeys on the map being edited (ADR-0065)', () => {
  it('draw this floor’s legs plain, the others faded, each point at its height', () => {
    const ends = [
      { floor: 'F1', point: [18, 2] as [number, number] },
      { floor: 'F0', point: [1, 11] as [number, number] },
    ]
    const scene = journeyScene(BASE, ends, DOWN, ELEVATIONS)

    expect(scene.primitives.map((p) => [p.id, p.style.opacity])).toEqual([
      ['route-0', 0.9],
      ['route-1', 0.9], // the stairs, from this floor
      ['route-2', 0.35], // downstairs
      ['route-end-0', 1],
      ['route-end-1', 0.35],
    ])
    const z = scene.primitives.map((p) => p.properties.z)
    expect(z).toEqual([
      [0, 0],
      [0, 0, -3.5, -3.5],
      [-3.5, -3.5], // the ground floor, 3.5 m below this one
      [0, 0],
      [-3.5, -3.5], // the end, downstairs
    ])
    expect(journeyScene(BASE, ends.slice(0, 1), null, ELEVATIONS).primitives).toHaveLength(1)
  })

  it('say how long a journey is, what it takes and each leg', () => {
    expect(describeJourney(DOWN)).toBe('25.3 m, 26 s, 1 change of floor')
    expect(DOWN.legs.map((leg) => describeLeg(leg))).toEqual([
      'Walk 10.4 m on F1',
      'Stairs st1 down to F0',
      'Walk 9.0 m on F0',
    ])
    expect(legTime(DOWN.legs[1]!)).toBe('10 s')
    expect(describeLeg(DOWN.legs[1]!, (f) => (f === 'F0' ? 'Ground' : f))).toBe(
      'Stairs st1 down to Ground',
    )
    expect(describeJourney({ ...DOWN, legs: DOWN.legs.slice(0, 1), seconds: 95 })).toBe(
      '25.3 m, 1 min 35 s, on this floor',
    )
    expect(describeJourney(null)).toBe('No way between these points.')
  })

  it('writes lengths as the person’s language does', () => {
    setLocale('it', false)
    expect(describeLeg(DOWN.legs[0]!)).toBe('A piedi 10,4 m su F1')
    expect(describeJourney(DOWN)).toMatch(/^25,3 m, 26 s, /)
  })

  afterEach(() => setLocale('en', false))
})

describe('routes as a profile of the map (ADR-0066)', () => {
  const manifest = {
    profiles: [
      { id: 'agv', name: 'Tugger', width: 0.8, length: 1.2 },
      { id: 'cart', width: 1, length: 2, clearance: 0.25 },
      { id: 'wheelchair', name: 'Rolling', kind: 'person', max_slope: 0.06 },
    ],
  }

  it('lists the built-in profiles and the map’s, its own over them', () => {
    const found = profilesOf(manifest)

    expect(found.map((p) => [p.id, p.name, p.kind])).toEqual([
      ['person', 'Person', 'person'],
      ['wheelchair', 'Rolling', 'person'],
      ['agv', 'Tugger', 'vehicle'],
      ['cart', null, 'vehicle'],
    ])
    expect(profilesOf(null).map((p) => p.id)).toEqual(['person', 'wheelchair'])
  })

  it('draws a vehicle’s band under its line: its width and its margins', () => {
    const [person, , agv, cart] = profilesOf(manifest)
    expect(bandOf(person)).toBeNull()
    expect(bandOf(agv)).toBeCloseTo(1.0) // 0.1 a side, when it does not say
    expect(bandOf(cart)).toBeCloseTo(1.5)

    const scene = journeyScene(BASE, [], DOWN, ELEVATIONS, 1.0)
    const bands = scene.primitives.filter((p) => p.kind === 'route-band')
    expect(bands.map((p) => p.id)).toEqual(['route-band-0', 'route-band-2']) // not the stairs
    expect(bands.every((p) => p.type === 'polyline' && p.width === 1.0)).toBe(true)
    expect(journeyScene(BASE, [], DOWN, ELEVATIONS).primitives.map((p) => p.kind)).not.toContain(
      'route-band',
    )
  })

  it('says a vehicle drives, and why one does not take a vertical', () => {
    expect(describeLeg(DOWN.legs[0]!, undefined, true)).toBe('Drive 10.4 m on F1')
    expect(refusalText('door')).toBe('a door is too narrow')
    expect(refusalText('stairs')).toBe('takes no stairs')
  })

  it('says why not in the interface’s language', () => {
    setLocale('it', false)
    expect(refusalText('car')).toBe('la cabina è troppo piccola')
    expect(refusalText('steep')).toBe('pendenza troppo forte')
  })

  afterEach(() => setLocale('en', false))
})
