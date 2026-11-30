import { describe, expect, it } from 'vitest'

import type { EditorItem } from '@floormesh/engine/editor'
import type { SketchDocument } from '@floormesh/contracts'
import { copyToFloor } from '../copy-floor'

const column: EditorItem = {
  id: 'col-1',
  geometry: {
    type: 'Polygon',
    coordinates: [
      [
        [0, 0],
        [0.5, 0],
        [0.5, 0.5],
        [0, 0.5],
        [0, 0],
      ],
    ],
  },
  properties: { layer: 'walls', generator: 'wall', id: 'col-1', mode: 'solid', height: 4 },
}

describe('copying to another floor', () => {
  it('appends copies with ids of their own, keeping what is there', () => {
    const target: SketchDocument = {
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [1, 1] },
          properties: { layer: 'fixtures', id: 'col-1-l1' },
        },
      ],
    }

    const { sketch, ids } = copyToFloor([column, column], target, 'L1')

    expect(ids).toEqual(['col-1-l1-2', 'col-1-l1-3'])
    expect(sketch.features!).toHaveLength(3)
    expect(sketch.features![1]!.properties).toMatchObject({
      id: 'col-1-l1-2',
      height: 4,
      mode: 'solid',
    })
    expect(sketch.features![1]!.geometry).toEqual(column.geometry)
    expect(target.features!).toHaveLength(1) // the target is not changed in place
  })

  it('does not stack suffixes when copying copies', () => {
    const copy = { ...column, id: 'col-1-l1', properties: { ...column.properties, id: 'col-1-l1' } }
    const { ids } = copyToFloor([copy], { type: 'FeatureCollection', features: [] }, 'L1')
    expect(ids).toEqual(['col-1-l1'])
  })
})
