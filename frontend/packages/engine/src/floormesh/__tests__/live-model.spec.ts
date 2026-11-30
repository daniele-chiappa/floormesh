import { describe, expect, it } from 'vitest'

import { EntityModel } from '../entities'
import { MotionBuffer } from '../../core/motion'
import { encodeStyle, HAS_COLOR, MAX_PARTS, Palette, parseColor } from '../palette'
import { entity } from './fixtures'

const T0 = Date.parse('2026-09-26T12:00:00Z')
const at = (ms: number) => new Date(T0 + ms).toISOString()

describe('motion', () => {
  const pose = (x: number, theta: number | null = 0) => ({ x, y: 0, z: 0, theta, floor: 'A1' })

  it('draws in the past, between the two positions around that moment', () => {
    const motion = new MotionBuffer()
    motion.push(T0, T0 + 50, pose(0))
    motion.push(T0 + 200, T0 + 250, pose(2))

    // offset 50 ms, delay 100 ms: at local T0 + 250, draw source time T0 + 100.
    expect(motion.at(T0 + 250, 100)!.x).toBeCloseTo(1)
    expect(motion.at(T0 + 10_000, 100)!.x).toBe(2) // holds the last position
    expect(motion.at(T0, 100)!.x).toBe(0)
  })

  it('ignores stale positions', () => {
    const motion = new MotionBuffer()
    motion.push(T0, T0, pose(0))
    expect(motion.push(T0, T0, pose(9))).toBe(false)
    expect(motion.latest!.x).toBe(0)
  })

  it('goes from floor to floor on the absolute height, on the floor of the nearer position', () => {
    // Down the stairs: 20 cm above the ground floor's level, on the first floor's stairs
    // (3.5 m up), then on the ground floor.
    const motion = new MotionBuffer()
    motion.push(T0, T0, { ...pose(0), z: -3.3, floor: 'A2' })
    motion.push(T0 + 100, T0 + 100, { ...pose(1), z: 0, floor: 'A1' })
    const elevations = (floor: string) => ({ A1: 0, A2: 3.5 })[floor]

    const early = motion.at(T0 + 25, 0, elevations)!
    expect([early.floor, early.x, early.z]).toEqual(['A2', 0.25, expect.closeTo(-3.35)])
    const late = motion.at(T0 + 75, 0, elevations)!
    expect([late.floor, late.x, late.z]).toEqual(['A1', 0.75, expect.closeTo(0.05)])
    // Elevations not known: in plan as ever, at the nearer position's height.
    const blind = motion.at(T0 + 25, 0)!
    expect([blind.floor, blind.x, blind.z]).toEqual(['A2', 0.25, -3.3])
  })

  it('estimates each source clock from its fastest sample', () => {
    const motion = new MotionBuffer()
    motion.push(T0, T0 + 5000, pose(0)) // this device's clock is 5 s behind
    motion.push(T0 + 100, T0 + 5300, pose(1)) // this one arrived late
    expect(motion.offset).toBe(5000)
  })

  it('keeps an unknown heading unknown', () => {
    const motion = new MotionBuffer()
    motion.push(T0, T0, pose(0, null))
    motion.push(T0 + 100, T0 + 100, pose(1, null))
    expect(motion.at(T0 + 50, 0)!.theta).toBeNull()
  })
})

describe('entity model', () => {
  it('follows snapshots, deltas and removals', () => {
    const model = new EntityModel()
    const first = model.applySnapshot(
      { entities: [entity('a', 0, 0, at(0)), entity('b', 1, 1, at(0))] },
      T0,
    )
    const delta = model.applyDelta(
      { entities: [entity('a', 1, 0, at(100)), entity('c', 5, 5, at(100))] },
      T0 + 100,
    )
    const again = model.applySnapshot({ entities: [entity('a', 2, 0, at(200))] }, T0 + 200)
    const removed = model.applyRemoved({ ids: ['a', 'zzz'] })

    expect(first).toEqual({ added: ['a', 'b'], updated: [], removed: [] })
    expect(delta).toEqual({ added: ['c'], updated: ['a'], removed: [] })
    expect(again.removed.sort()).toEqual(['b', 'c'])
    expect(again.updated).toEqual(['a'])
    expect(removed.removed).toEqual(['a'])
    expect(model.entities.size).toBe(0)
  })

  it('keeps the movement history of entities a new snapshot keeps', () => {
    const model = new EntityModel()
    model.applySnapshot({ entities: [entity('a', 0, 0, at(0))] }, T0)
    model.applySnapshot({ entities: [entity('a', 2, 0, at(200))] }, T0 + 200)

    const motion = model.entities.get('a')!.motion
    expect(motion.at(T0 + 100, 0)!.x).toBeCloseTo(1)
  })
})

describe('palette', () => {
  it('encodes colour and effect into one texel', () => {
    expect(parseColor('#ef9f27')).toEqual([239, 159, 39])
    expect(parseColor('#abc')).toEqual([170, 187, 204])
    expect(parseColor('red')).toBeNull()
    expect(encodeStyle(undefined)).toEqual([0, 0, 0, 0])
    expect(encodeStyle({ color: '#e24b4a', effect: 'blink' })).toEqual([226, 75, 74, HAS_COLOR + 1])
    expect(encodeStyle({ color: null, effect: 'pulse' })).toEqual([0, 0, 0, 2])
    expect(encodeStyle({ color: null, effect: 'none' })).toEqual([0, 0, 0, 0])
  })

  it('writes an instance row, moves rows and grows', () => {
    const palette = new Palette(2)
    const names = ['body', 'beacon', 'fork', 'battery']
    expect(palette.set(1, { battery: { color: '#ef9f27', effect: null } }, names)).toBe(true)
    expect(palette.set(1, { battery: { color: '#ef9f27', effect: null } }, names)).toBe(false)
    const battery = (1 * MAX_PARTS + 3) * 4
    expect(Array.from(palette.data.slice(battery, battery + 4))).toEqual([239, 159, 39, HAS_COLOR])

    palette.move(1, 0)
    expect(Array.from(palette.data.slice(3 * 4, 3 * 4 + 4))).toEqual([239, 159, 39, HAS_COLOR])
    expect(palette.data[battery + 3]).toBe(0)

    expect(palette.reserve(5)).toBe(true)
    expect(palette.capacity).toBe(8)
    expect(palette.data.length).toBe(8 * MAX_PARTS * 4)
    expect(Array.from(palette.data.slice(3 * 4, 3 * 4 + 4))).toEqual([239, 159, 39, HAS_COLOR])
  })
})
