import { describe, expect, it } from 'vitest'

import {
  MITRE_LIMIT,
  PIECE_FLOATS,
  type StripPath,
  writeSegment,
  writeStrip,
  writeVertical,
} from '../strips'

/** A path of these points, `start` points in (after as many of no interest). */
function path(points: { x: number; y: number }[], start = 0): StripPath {
  const xs = new Float64Array(start + points.length)
  const ys = new Float64Array(start + points.length)
  points.forEach((p, i) => {
    xs[start + i] = p.x
    ys[start + i] = p.y
  })
  return { xs, ys, start, end: start + points.length }
}

/** The vertices written, as site points [x, y] (the world z is −y), heights apart. */
function vertices(out: Float32Array, end: number): [number, number][] {
  const found: [number, number][] = []
  for (let i = 0; i < end; i += 3) found.push([out[i]!, -out[i + 2]!])
  return found
}

const near = (a: [number, number], b: [number, number]) =>
  Math.hypot(a[0] - b[0], a[1] - b[1]) < 1e-6

describe('strips', () => {
  it('draws a straight line as one piece, its width across it, at the height asked', () => {
    const out = new Float32Array(PIECE_FLOATS)
    const end = writeStrip(
      out,
      0,
      path([
        { x: 0, y: 0 },
        { x: 2, y: 0 },
      ]),
      0.5,
      0.1,
    )
    expect(end).toBe(PIECE_FLOATS)
    const points = vertices(out, end)
    for (const corner of [
      [0, 0.1],
      [0, -0.1],
      [2, 0.1],
      [2, -0.1],
    ] as [number, number][]) {
      expect(points.some((p) => near(p, corner))).toBe(true)
    }
    for (let i = 1; i < end; i += 3) expect(out[i]).toBe(0.5)
  })

  it('puts each point at its own height, given one for each: a trail up the stairs', () => {
    const out = new Float32Array(2 * PIECE_FLOATS)
    const points = path(
      [
        { x: 0, y: 0 },
        { x: 1, y: 0 },
        { x: 2, y: 0 },
      ],
      1,
    )
    const end = writeStrip(out, 0, points, [9, 0, 0.5, 1], 0.1)

    const heights: number[] = []
    for (let i = 1; i < end; i += 3) heights.push(out[i]!)
    // Each piece: its start's edges at its start's height, its end's at its end's.
    expect(heights).toEqual([0, 0, 0.5, 0.5, 0, 0.5, 0.5, 0.5, 1, 1, 0.5, 1])
  })

  it('mitres a turn: the two pieces share their edges at the corner, without overlapping', () => {
    const out = new Float32Array(2 * PIECE_FLOATS)
    const end = writeStrip(
      out,
      0,
      path([
        { x: 0, y: 0 },
        { x: 1, y: 0 },
        { x: 1, y: 1 },
      ]),
      0,
      0.1,
    )
    expect(end).toBe(2 * PIECE_FLOATS)
    const [first, second] = [vertices(out, PIECE_FLOATS), vertices(out, end).slice(6)]
    // A left turn: the inner edge meets at (0.9, 0.1), the outer one at (1.1, -0.1).
    for (const corner of [
      [0.9, 0.1],
      [1.1, -0.1],
    ] as [number, number][]) {
      expect(first.some((p) => near(p, corner))).toBe(true)
      expect(second.some((p) => near(p, corner))).toBe(true)
    }
  })

  it('cuts the mitre of a sharp turn short', () => {
    const out = new Float32Array(2 * PIECE_FLOATS)
    const end = writeStrip(
      out,
      0,
      path([
        { x: 0, y: 0 },
        { x: 1, y: 0 },
        { x: 0, y: 0.05 },
      ]),
      0,
      0.1,
    )
    // The edges at the corner: the end of the first piece and the start of the second.
    const [first, second] = [vertices(out, PIECE_FLOATS), vertices(out, end).slice(6)]
    const joint = [first[2]!, first[5]!, second[0]!, second[1]!]
    const reach = Math.max(...joint.map(([x, y]) => Math.hypot(x - 1, y)))
    expect(reach).toBeGreaterThan(0.1)
    expect(reach).toBeLessThanOrEqual(0.1 * MITRE_LIMIT + 1e-6)
  })

  it('writes from the offset given, and nothing for fewer than two points', () => {
    const out = new Float32Array(3 * PIECE_FLOATS)
    expect(writeStrip(out, 7, path([{ x: 1, y: 1 }]), 0, 0.1)).toBe(7)
    expect(writeStrip(out, 7, path([]), 0, 0.1)).toBe(7)
    const end = writeStrip(
      out,
      PIECE_FLOATS,
      path([
        { x: 0, y: 0 },
        { x: 0, y: 3 },
      ]),
      0,
      0.2,
    )
    expect(end).toBe(2 * PIECE_FLOATS)
    expect(Array.from(out.slice(0, PIECE_FLOATS)).every((v) => v === 0)).toBe(true)
  })

  it('keeps going past a point repeated', () => {
    const out = new Float32Array(2 * PIECE_FLOATS)
    const end = writeStrip(
      out,
      0,
      path([
        { x: 0, y: 0 },
        { x: 1, y: 0 },
        { x: 1, y: 0 },
      ]),
      0,
      0.1,
    )
    expect(end).toBe(2 * PIECE_FLOATS)
    expect(Array.from(out).every(Number.isFinite)).toBe(true)
  })

  it('skips points closer than the step to the last one kept, never the last point', () => {
    const points = Array.from({ length: 11 }, (_, i) => ({ x: i * 0.05, y: 0 }))
    const out = new Float32Array(10 * PIECE_FLOATS)
    // 0.5 m in steps of 5 cm, kept every 20 cm: 0, 0.2, 0.4 and the end at 0.5.
    const end = writeStrip(out, 0, path(points, 5), 0, 0.1, 0.2)
    expect(end).toBe(3 * PIECE_FLOATS)
    const xs = new Set(vertices(out, end).map(([x]) => Math.round(x * 100) / 100))
    expect([...xs].sort((a, b) => a - b)).toEqual([0, 0.2, 0.4, 0.5])
    expect(writeStrip(out, 0, path(points), 0, 0.1, 10)).toBe(PIECE_FLOATS)
  })

  it('draws a dash as one piece, and nothing for one of no length', () => {
    const out = new Float32Array(PIECE_FLOATS)
    expect(writeSegment(out, 0, 3, 3, 3, 3, 0, 0.1)).toBe(0)
    const end = writeSegment(out, 0, 0, 0, 0, 1, 0.2, 0.05)
    expect(end).toBe(PIECE_FLOATS)
    const points = vertices(out, end)
    expect(points.some((p) => near(p, [-0.05, 0]))).toBe(true)
    expect(points.some((p) => near(p, [0.05, 1]))).toBe(true)
  })
})

describe('a piece straight up', () => {
  it('is two quads crossed, from one height to the other, seen from any side', () => {
    const out = new Float32Array(4 * PIECE_FLOATS)
    const end = writeVertical(out, 0, 4, 2, 0, 4.5, 0.05)

    expect(end).toBe(2 * PIECE_FLOATS)
    const vertices = [...Array(end / 3).keys()].map((i) => [
      out[3 * i],
      out[3 * i + 1],
      out[3 * i + 2],
    ])
    // World x = site x, world y = height, world z = -site y.
    expect(new Set(vertices.map((v) => Math.round(v[1]! * 10) / 10))).toEqual(new Set([0, 4.5]))
    expect(vertices.every((v) => Math.abs(v[0]! - 4) <= 0.05 + 1e-6)).toBe(true)
    expect(vertices.every((v) => Math.abs(-v[2]! - 2) <= 0.05 + 1e-6)).toBe(true)
    expect(writeVertical(out, 0, 4, 2, 1, 1, 0.05)).toBe(0) // no height: nothing
  })
})
