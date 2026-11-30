import { describe, expect, it } from 'vitest'

import { bindingOffsets } from '../bindings'

describe('bindings in 3D', () => {
  it('move parts by their position bindings, by part index', () => {
    const parts = ['body', 'beacon', 'fork', 'battery']

    expect([...bindingOffsets({ 'nodes.fork.position.y': 0.4 }, parts)]).toEqual([[2, [0, 0.4, 0]]])
    expect([
      ...bindingOffsets({ 'nodes.fork.position.y': 0.4, 'nodes.fork.position.x': -0.1 }, parts),
    ]).toEqual([[2, [-0.1, 0.4, 0]]])
  })

  it('leave out what they cannot draw', () => {
    const parts = ['body', 'fork']

    expect(
      bindingOffsets(
        {
          'nodes.fork.rotation.y': 1, // rotations are not drawn
          'nodes.mast.position.y': 1, // not a part
          'nodes.fork.position.z': 'high', // not a number
          'nodes.body.position.x': null,
        },
        parts,
      ).size,
    ).toBe(0)
  })
})
