import { describe, expect, it } from 'vitest'

import { offsetPath, signedArea } from '../editor/geometry'

describe('a path moved sideways', () => {
  it('moves a line to its left or its right, each edge parallel', () => {
    expect(
      offsetPath(
        [
          [0, 0],
          [10, 0],
        ],
        0.1,
      ),
    ).toEqual([
      [0, 0.1],
      [10, 0.1],
    ])
    expect(
      offsetPath(
        [
          [0, 0],
          [10, 0],
        ],
        -0.1,
      ),
    ).toEqual([
      [0, -0.1],
      [10, -0.1],
    ])
  })

  it('mitres the corners of a bent line', () => {
    const [start, corner, end] = offsetPath(
      [
        [0, 0],
        [10, 0],
        [10, 10],
      ],
      1,
    )

    expect(start).toEqual([0, 1])
    expect(corner![0]).toBeCloseTo(9)
    expect(corner![1]).toBeCloseTo(1)
    expect(end![0]).toBeCloseTo(9)
    expect(end![1]).toBeCloseTo(10)
  })

  it('shrinks a counter-clockwise ring to its left, and keeps it closed', () => {
    const square = [
      [0, 0],
      [10, 0],
      [10, 10],
      [0, 10],
      [0, 0],
    ] as const

    const inside = offsetPath(square, 1, true)

    expect(inside).toHaveLength(5)
    expect(inside[0]).toEqual(inside[4])
    expect(inside[0]![0]).toBeCloseTo(1)
    expect(inside[0]![1]).toBeCloseTo(1)
    expect(signedArea(inside)).toBeCloseTo(64)
    expect(signedArea(offsetPath(square, -1, true))).toBeCloseTo(144)
  })

  it('cuts back the mitre of a sharp corner', () => {
    const [, tip] = offsetPath(
      [
        [0, 0],
        [10, 0],
        [0, 0.5],
      ],
      0.2,
    )

    expect(Math.hypot(tip![0] - 10, tip![1])).toBeLessThanOrEqual(0.2 * 4 + 1e-9)
  })
})
