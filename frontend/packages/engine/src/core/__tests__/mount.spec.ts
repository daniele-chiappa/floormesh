import { describe, expect, it } from 'vitest'

import { mountOn, mountProperties } from '../editor/mount'

describe('fixtures on surfaces', () => {
  it('face away from the wall they are on, at the height of the point', () => {
    // A wall facing north (its normal is +y): the camera looks north, into the room.
    const north = mountOn({ point: [5, 0.15, 2.8], normal: [0, 1, 0] })
    expect(north).toEqual({ point: [5, 0.15], z: 2.8, mount: 'wall', rotation: 90 })
    // A wall facing west: 180°.
    expect(mountOn({ point: [20, 4, 3], normal: [-1, 0, 0] }).rotation).toBe(180)
    expect(mountProperties(north)).toEqual({ z: 2.8, mount: 'wall', rotation: 90 })
  })

  it('hang from ceilings and stand on floors and tops', () => {
    expect(mountOn({ point: [3, 3, 4.5], normal: [0, 0, -1] })).toEqual({
      point: [3, 3],
      z: 4.5,
      mount: 'ceiling',
    })
    const onRack = mountOn({ point: [8, 4.6, 3], normal: [0, 0, 1] })
    expect(onRack).toMatchObject({ z: 3, mount: 'floor' })
    expect(mountProperties(onRack)).toEqual({ z: 3, mount: undefined }) // `mount` removed
  })
})
