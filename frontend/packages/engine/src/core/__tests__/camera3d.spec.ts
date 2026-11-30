import { describe, expect, it } from 'vitest'

import {
  distanceFor,
  ease,
  lerpCamera,
  heading,
  oblique,
  scaleOf,
  straightDown,
  topDown,
  visibleHeightAt,
} from '../camera3d'

describe('the 3D camera', () => {
  it('starts from the top-down camera that shows what the 2D view showed', () => {
    const camera = topDown({ x: 30, y: 15 }, 40, 0, 45)

    expect(visibleHeightAt(camera.position[2], 45)).toBeCloseTo(40)
    expect(camera.target).toEqual([30, 15, 0])
    expect(camera.position[0]).toBe(30)
    expect(camera.position[1]).toBeLessThan(15) // a hair south: north stays up
    expect(scaleOf(camera, 800)).toBeCloseTo(20, 3) // 800 px for 40 m
    expect(distanceFor(visibleHeightAt(12))).toBeCloseTo(12)
  })

  it('leans from the south to an oblique view, and back to top-down, at the same distance', () => {
    const above = topDown({ x: 10, y: 10 }, 20, 3)
    const leaning = oblique(above, Math.PI / 4)
    const distance = (c: typeof above) =>
      Math.hypot(...(c.position.map((v, i) => v - c.target[i]!) as [number, number, number]))

    expect(leaning.target).toEqual([10, 10, 3])
    expect(leaning.position[1]).toBeLessThan(10) // south of the target, looking north
    expect(leaning.position[2]).toBeGreaterThan(3)
    expect(distance(leaning)).toBeCloseTo(distance(above))
    const back = straightDown(leaning)
    expect(back.position[0]).toBeCloseTo(10)
    expect(back.position[2] - 3).toBeCloseTo(distance(above), 3)
  })

  it('moves smoothly between cameras', () => {
    const a = topDown({ x: 0, y: 0 }, 10)
    const b = oblique(a)
    const half = lerpCamera(a, b, 0.5)

    expect(half.position[1]).toBeCloseTo((a.position[1] + b.position[1]) / 2)
    expect(lerpCamera(a, b, 0)).toEqual(a)
    expect(lerpCamera(a, b, 1)).toEqual(b)
    expect(ease(0)).toBe(0)
    expect(ease(1)).toBe(1)
    expect(ease(0.5)).toBe(0.5)
    expect(ease(2)).toBe(1)
  })
})

describe('a turned view in 3D (ADR-0059)', () => {
  it('looks down turned as the 2D view, leans from the bottom of the screen and comes back', () => {
    const turn = Math.PI / 2 // the site's +x up on the screen
    const above = topDown({ x: 10, y: 10 }, 20, 0, 45, turn)
    const leaning = oblique(above, Math.PI / 4)
    const back = straightDown(leaning)

    expect(heading(above)).toBeCloseTo(turn)
    // Leaning from the bottom of the turned screen: from the site's -x.
    expect(leaning.position[0]).toBeLessThan(10)
    expect(leaning.position[1]).toBeCloseTo(10)
    expect(heading(back)).toBeCloseTo(turn)
    expect(heading(straightDown(leaning, 0))).toBeCloseTo(0)
  })
})
