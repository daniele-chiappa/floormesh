import { describe, expect, it } from 'vitest'

import type { SketchFeature } from '@floormesh/contracts'
import { Replace, SketchModel, withFollowers } from '../editor'
import type { EditorItem } from '../editor/document'
import {
  endCatches,
  extendedEnd,
  faceCatches,
  movedSegment,
  thickened,
  type WallFaces,
} from '../editor/sides'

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

const model = (...features: SketchFeature[]) =>
  SketchModel.from({ type: 'FeatureCollection', features })

const ROOM = [
  [0, 0],
  [10, 0],
  [10, 6],
  [0, 6],
  [0, 0],
]
/** Walls on their axis, 0.2 m thick unless they say. */
const axis = (item: EditorItem): WallFaces => {
  const t = typeof item.properties.thickness === 'number' ? item.properties.thickness : 0.2
  return { thickness: t, offsets: [t / 2, t / 2] }
}
const coordinates = (g: unknown) => (g as { coordinates: unknown }).coordinates

describe('a wall’s side and end faces pulled in 3D (iteration 19)', () => {
  it('move a straight segment, the segments beside it keeping their direction', () => {
    const room = model(wall('r', ROOM)).get('r')!
    // The east segment, walking north: its right is the east, out of the room.
    expect(coordinates(movedSegment(room, 1, -1))).toEqual([
      [
        [0, 0],
        [11, 0],
        [11, 6],
        [0, 6],
        [0, 0],
      ],
    ])
    const bent = model(
      wall('b', [
        [0, 0],
        [10, 0],
        [12, 5],
      ]),
    ).get('b')!
    expect(coordinates(movedSegment(bent, 0, 1))).toEqual([
      [0, 1], // an open end: across
      [10.4, 1], // along the segment after it
      [12, 5],
    ])
    expect(movedSegment(bent, 0, 6)).toBeNull() // past its far end: folded
    const arc = model(
      wall(
        'a',
        [
          [0, 0],
          [10, 0],
          [10, 5],
        ],
        { bulges: [0.4, 0] },
      ),
    ).get('a')!
    expect(movedSegment(arc, 0, 1)).toBeNull()
  })

  it('make a wall thicker on the face pulled, its other face standing', () => {
    const line = model(
      wall('w', [
        [0, 0],
        [10, 0],
      ]),
    ).get('w')!
    const onAxis = thickened(line, 'left', 0.1, axis(line))!
    expect(onAxis.thickness).toBe(0.3)
    expect(coordinates(onAxis.geometry)).toEqual([
      [0, 0.05],
      [10, 0.05],
    ]) // its right face still at -0.1
    const onFace = { thickness: 0.2, offsets: [0.2, 0] as const } // the wall on the left
    expect(thickened(line, 'left', 0.1, onFace)!.geometry).toBe(line.geometry)
    expect(coordinates(thickened(line, 'right', 0.1, onFace)!.geometry)).toEqual([
      [0, -0.1],
      [10, -0.1],
    ])
    expect(thickened(line, 'left', -0.2, axis(line))).toBeNull() // no thickness left
  })

  it('draw an open end out or back along its segment', () => {
    const line = model(
      wall('w', [
        [0, 0],
        [10, 0],
      ]),
    ).get('w')!
    expect(coordinates(extendedEnd(line, 'end', 2))).toEqual([
      [0, 0],
      [12, 0],
    ])
    expect(coordinates(extendedEnd(line, 'start', 1))).toEqual([
      [-1, 0],
      [10, 0],
    ])
    expect(extendedEnd(line, 'end', -9.99)).toBeNull() // shorter than a step
  })

  it('are caught by the faces in line with them, and the walls an end meets', () => {
    const document = model(
      wall('a', [
        [0, 0],
        [5, 0],
      ]),
      wall(
        'b',
        [
          [0, 5],
          [10, 5],
        ],
        { thickness: 0.3 },
      ),
      wall('c', [
        [8, -2],
        [8, 2],
      ]),
    )
    const a = document.get('a')!
    const faces = faceCatches(document, a, 0, 'left', axis).sort((x, y) => x - y)

    expect(faces).toEqual([4.75, 5.05]) // b's faces, from a's left face at 0.1
    expect(endCatches(document, a, 'end', axis).sort((x, y) => x - y)).toEqual([2.9, 3, 3.1])
  })

  it('leave the walls at a T where they are when a face is pulled', () => {
    const document = model(
      wall('h', [
        [0, 0],
        [10, 0],
      ]),
      wall('t', [
        [4, 0],
        [4, 5],
      ]),
    )
    const h = document.get('h')!
    const longer = { ...h, geometry: extendedEnd(h, 'end', 10)! }
    const tee = (how: 'share' | 'across') => {
      const change = withFollowers(document, new Replace('Move face', [h], [longer]), how)!
      return change.after.find((item) => item.id === 't')?.geometry.coordinates[0]
    }

    expect(tee('across')).toBeUndefined() // not moved
    expect(tee('share')).toEqual([8, 0]) // its share of the longer segment
  })
})
