import { describe, expect, it } from 'vitest'

import type { SketchFeature } from '@floormesh/contracts'
import { chordsOf, curved, curvedValues, segmentAlong } from '../editor/arcs'
import { heightsOf, tallerOf } from '../editor/heights'
import { commands, cutWall, sketchPrimitives, SketchModel } from '../editor'

const QUARTER = Math.tan(Math.PI / 8)

/** A wall along `points` (closed when the last is the first), its properties `more`. */
function wall(points: number[][], more: Record<string, unknown> = {}): SketchFeature {
  const closed = points.length > 3 && points[0]!.join() === points[points.length - 1]!.join()
  return {
    type: 'Feature',
    geometry: closed
      ? { type: 'Polygon', coordinates: [points] }
      : { type: 'LineString', coordinates: points },
    properties: { layer: 'walls', generator: 'wall', id: 'w', ...more },
  } as SketchFeature
}

const L = [
  [0, 0],
  [10, 0],
  [10, 5],
]
const ROOM = [
  [0, 0],
  [10, 0],
  [10, 6],
  [0, 6],
  [0, 0],
]

const model = (...features: SketchFeature[]) =>
  SketchModel.from({ type: 'FeatureCollection', features })

describe('walls’ segments of their own heights (iteration 19)', () => {
  it('are one a segment, each none or metres, else none', () => {
    const heights = (h: unknown) => heightsOf(model(wall(L, { heights: h })).get('w')!)

    expect(heights([null, 4.5])).toEqual([null, 4.5])
    expect(heights([null, null])).toBeNull() // none says its own
    expect(heights([4.5])).toBeNull()
    expect(heights([0, 3])).toBeNull()
    expect(heights([true, 3])).toBeNull()
    expect(heightsOf(model(wall(ROOM, { heights: [3, 3, 4.5, 3] })).get('w')!)).toHaveLength(4)
  })

  it('stand for each chord of an arc, as it is drawn', () => {
    const tops = curvedValues([3, 6], L as [number, number][], [0, QUARTER], false)

    expect(tops).toHaveLength(curved(L as [number, number][], [0, QUARTER], false).length - 1)
    expect(tops[0]).toBe(3)
    expect(new Set(tops.slice(1))).toEqual(new Set([6]))
  })

  it('belong to the segment a run lies along, an arc’s chords and all', () => {
    const arc = model(wall(L, { bulges: [0, QUARTER] })).get('w')!
    const chords = chordsOf(arc)

    expect(chords.map((c) => c.length)).toEqual([1, 18]) // its 17 points between, 18 chords
    expect(
      segmentAlong(arc, [
        [2, 0],
        [4, 0],
      ]),
    ).toBe(0)
    expect(segmentAlong(arc, chords[1]![5]!)).toBe(1)
    expect(
      segmentAlong(arc, [
        [2, 1],
        [4, 1],
      ]),
    ).toBeNull()
  })

  it('stay with their segment when a vertex is put in it, the taller kept when one goes', () => {
    const document = model(wall(L, { heights: [null, 4.5] }))
    const added = commands.insertVertex(document, 'w', { ring: 0, index: 2 }, [10, 2])!

    expect(added.after[0]!.properties.heights).toEqual([null, 4.5, 4.5])
    expect(tallerOf(null, 4.5, 3)).toBe(4.5)
    expect(tallerOf(null, 2.5, 3)).toBeNull() // the wall's, the taller
    const removed = commands.removeVertex(document, 'w', { ring: 0, index: 1 }, 3)!
    expect(removed.after[0]!.properties.heights).toEqual([4.5])
    const low = commands.removeVertex(model(wall(L, { heights: [null, 2.5] })), 'w', {
      ring: 0,
      index: 1,
    })!
    expect(low.after[0]!.properties).not.toHaveProperty('heights') // the wall's: none of its own
    const first = commands.removeVertex(document, 'w', { ring: 0, index: 0 }, 3)!
    expect(first.after[0]!.properties.heights).toEqual([4.5]) // the first segment gone
  })

  it('are cut with the wall: each part of the segment cut as high as it was', () => {
    const open = model(
      wall(
        [
          [0, 0],
          [10, 0],
          [10, 5],
          [0, 5],
        ],
        { heights: [3, 4.5, 2] },
      ),
    )
    cutWall(open, 'w', [10, 2], 'w2')!.apply(open)

    expect(open.get('w')!.properties.heights).toEqual([3, 4.5])
    expect(open.get('w2')!.properties.heights).toEqual([4.5, 2])
    const closed = model(wall(ROOM, { heights: [null, null, 4.5, null] }))
    cutWall(closed, 'w', [5, 6], 'w2')!.apply(closed)
    expect(closed.get('w')!.properties.heights).toEqual([4.5, null, null, null, 4.5])
  })

  it('make each run of a wall as high as its segment, one meeting no other too', () => {
    // An extrusion's height; a line's (a wall alone, as drawn before) in its properties.
    const heights = (feature: SketchFeature) =>
      Object.fromEntries(
        sketchPrimitives(model(feature), 'A1').map((p) => [
          p.id,
          p.type === 'extrusion' ? p.height : p.properties.height,
        ]),
      )

    expect(heights(wall(L, { heights: [2, null] }))).toEqual({ w: 2, 'w:r2': 3 })
    const room = heights(wall(ROOM, { building: 'b1', side: 'inside', heights: [3, 4.5, 3, 3] }))
    expect(Object.values(room).sort()).toEqual([3, 3, 3, 4.5])
    expect(heights(wall(L))).toEqual({ w: 3 }) // as before: a line `height` high
  })
})
