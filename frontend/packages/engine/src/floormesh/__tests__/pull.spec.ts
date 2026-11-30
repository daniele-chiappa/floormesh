import { describe, expect, it } from 'vitest'

import type { SketchFeature } from '@floormesh/contracts'
import { commands, History, SketchModel } from '../editor'
import { pulledTop, steppedHeight, topCatches, type BuiltWall } from '../editor/pull'

/** A wall along `points` (closed when the last is the first), its properties `more`. */
function wall(id: string, points: number[][], more: Record<string, unknown> = {}): SketchFeature {
  const closed = points.length > 3 && points[0]!.join() === points[points.length - 1]!.join()
  return {
    type: 'Feature',
    geometry: closed
      ? { type: 'Polygon', coordinates: [points] }
      : { type: 'LineString', coordinates: points },
    properties: { layer: 'walls', generator: 'wall', id, ...more },
  } as SketchFeature
}

const ROOM = [
  [0, 0],
  [10, 0],
  [10, 6],
  [0, 6],
  [0, 0],
]
/** As built: its own height, else 3 m; never up to the floor above. */
const built = (item: { properties: Record<string, unknown> }): BuiltWall => ({
  height: typeof item.properties.height === 'number' ? item.properties.height : 3,
  upToStorey: false,
})

describe('a wall’s top pulled in 3D (iteration 19)', () => {
  it('goes by 5 cm, never lower than 10 cm', () => {
    expect(steppedHeight(2.437)).toBeCloseTo(2.45)
    expect(steppedHeight(0.02)).toBe(0.1)
  })

  it('is caught by the floor above, the wall, its other segments and the walls it meets', () => {
    const document = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        wall('room', ROOM, { heights: [null, 4.5, null, null] }),
        wall(
          'p',
          [
            [5, 0.2],
            [5, 5.8],
          ],
          { height: 2.6 },
        ), // a partition against the south
        wall(
          'far',
          [
            [20, 0],
            [30, 0],
          ],
          { height: 5 },
        ), // meets nothing
      ],
    })
    const room = document.get('room')!
    const catches = topCatches(document, room, 0, false, built, 4.2)

    expect(catches).toEqual([
      { top: 4.2, what: 'floor above' },
      { top: 3, what: 'the wall' },
      { top: 4.5, what: 'segment 2' },
      { top: 2.6, what: 'p' },
    ])
    // The whole wall: its own height and segments are what moves.
    expect(topCatches(document, room, 0, true, built, null).map((c) => c.what)).toEqual(['p'])
  })

  it('says the segment’s height, none when it is the wall’s; the wall’s one with Shift', () => {
    const room = SketchModel.from({
      type: 'FeatureCollection',
      features: [wall('room', ROOM, { heights: [null, 4.5, null, null], to_storey: true })],
    }).get('room')!
    const own: BuiltWall = { height: 3, upToStorey: true }

    expect(pulledTop(room, 0, 2.4, false, own)).toEqual({ heights: [2.4, 4.5, null, null] })
    expect(pulledTop(room, 1, 3, false, own)).toEqual({ heights: undefined }) // none of its own
    expect(pulledTop(room, 2, 2.4, true, own)).toEqual({
      height: 2.4,
      heights: undefined,
      to_storey: false,
    })
  })

  it('given up, leaves nothing to undo or redo', () => {
    const document = SketchModel.from({ type: 'FeatureCollection', features: [wall('w', ROOM)] })
    const history = new History(document)
    const pull = (height: number) =>
      history.execute(commands.setProperties(document, ['w'], { height }, 'pull-1'))

    pull(3.5)
    pull(4)
    expect(history.discard('pull-1')).toBe(true)
    expect(document.get('w')!.properties).not.toHaveProperty('height')
    expect([history.canUndo, history.canRedo]).toEqual([false, false])
    pull(4)
    history.seal()
    expect(history.discard('pull-1')).toBe(false) // done: undo is for that
  })
})
