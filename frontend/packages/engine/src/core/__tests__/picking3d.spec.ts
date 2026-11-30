import { describe, expect, it } from 'vitest'

import { hitSolid, pickSolid, type Ray, type Solid } from '../picking'

const box = (id: string, x: number, y: number, theta = 0, z = 0): Solid => ({
  id,
  x,
  y,
  z,
  theta,
  min: [-0.6, -0.4, 0],
  max: [0.6, 0.4, 0.4],
})

function from(origin: Ray['origin'], to: Ray['origin']): Ray {
  const d = [to[0] - origin[0], to[1] - origin[1], to[2] - origin[2]]
  const length = Math.hypot(d[0]!, d[1]!, d[2]!)
  return { origin, direction: d.map((v) => v / length) as Ray['direction'] }
}

describe('picking in 3D', () => {
  it('finds the box a ray enters first, from any angle', () => {
    const solids = [box('near', 5, 0), box('far', 10, 0)]

    // Looking east along the floor at 20 cm: both are in line, the nearer wins.
    expect(pickSolid(solids, from([0, 0, 0.2], [20, 0, 0.2]))).toBe('near')
    // From above, straight down on the far one.
    expect(pickSolid(solids, from([10, 0, 30], [10, 0, 0]))).toBe('far')
    // Just above their tops: nothing.
    expect(pickSolid(solids, from([0, 0, 0.5], [20, 0, 0.5]))).toBeNull()
  })

  it('turns boxes with their heading, and stands them on their floor', () => {
    // A box 1.2 m long along its heading, turned to face north: 0.8 m wide east-west.
    const turned = [box('turned', 0, 0, Math.PI / 2)]
    expect(pickSolid(turned, from([0.5, 0, 10], [0.5, 0, 0]))).toBeNull() // outside 0.4 half-width
    expect(pickSolid(turned, from([0, 0.5, 10], [0, 0.5, 0]))).toBe('turned') // inside 0.6

    const upstairs = [box('upstairs', 0, 0, 0, 8)]
    expect(pickSolid(upstairs, from([-5, 0, 0.2], [5, 0, 0.2]))).toBeNull()
    expect(pickSolid(upstairs, from([-5, 0, 8.2], [5, 0, 8.2]))).toBe('upstairs')
  })

  it('grows boxes by a tolerance, and ignores what is behind the ray', () => {
    const solids = [box('small', 0, 0)]
    expect(pickSolid(solids, from([0, 0.45, 10], [0, 0.45, 0]))).toBeNull()
    expect(pickSolid(solids, from([0, 0.45, 10], [0, 0.45, 0]), 0.1)).toBe('small')
    expect(pickSolid(solids, from([0, 0, -1], [0, 0, -5]))).toBeNull() // looking away
  })

  it('says where the ray enters the box: how high a model is grabbed', () => {
    // Straight down from 10 m onto a box 0.4 m high: it enters its top, 9.6 m below.
    const hit = hitSolid([box('crate', 0, 0)], from([0, 0, 10], [0, 0, 0]))
    expect(hit?.id).toBe('crate')
    expect(hit?.distance).toBeCloseTo(9.6)
    // Level with its middle, from the west: its side, 4.4 m away.
    expect(hitSolid([box('crate', 5, 0)], from([0, 0, 0.2], [9, 0, 0.2]))?.distance).toBeCloseTo(
      4.4,
    )
  })
})
