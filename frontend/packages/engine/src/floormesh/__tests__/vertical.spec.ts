import { describe as suite, expect, it } from 'vitest'

import type { SketchFeature } from '@floormesh/contracts'
import { SketchModel } from '../editor'
import type { EditorItem } from '../editor/document'
import { describe, heightOnRay, openingCatches, valueAt, verticalHandles } from '../editor/vertical'

const item = (
  properties: Record<string, unknown>,
  geometry: EditorItem['geometry'],
): EditorItem => ({
  id: 'x',
  geometry,
  properties: { layer: 'l', ...properties },
})
const line: EditorItem['geometry'] = {
  type: 'LineString',
  coordinates: [
    [0, 0],
    [10, 0],
  ],
}
const square: EditorItem['geometry'] = {
  type: 'Polygon',
  coordinates: [
    [
      [0, 0],
      [4, 0],
      [4, 2],
      [0, 2],
      [0, 0],
    ],
  ],
}

suite('vertical handles', () => {
  it('stand above a fixture, and at the top and base of walls and racks', () => {
    const [camera] = verticalHandles(
      item({ generator: 'fixture', z: 2.5 }, { type: 'Point', coordinates: [3, 4] }),
    )
    // Above the object, which stays under the pointer to be moved.
    expect(camera).toMatchObject({ property: 'z', at: [3, 4, 3], value: 2.5, lift: 0.5 })

    const [top, base] = verticalHandles(item({ generator: 'wall', height: 4, base_z: 0.5 }, line))
    expect(top).toMatchObject({ property: 'height', at: [5, 0, 4.5], value: 4, from: 0.5 })
    expect(base).toMatchObject({ property: 'base_z', at: [5, 0, 0.5], value: 0.5 })
    // Where it is built: up to the floor above, which dragging it leaves (iteration 19).
    const [storey] = verticalHandles(item({ generator: 'wall', to_storey: true }, line), {
      height: 4.2,
      upToStorey: true,
    })
    expect(storey).toMatchObject({ at: [5, 0, 4.2], value: 4.2, patch: { to_storey: false } })

    const [levels] = verticalHandles(
      item({ generator: 'rack', levels: 3, level_height: 1.2 }, square),
    )
    expect(levels).toMatchObject({ property: 'levels', value: 3, unit: 1.2 })
    expect(levels!.at[2]).toBeCloseTo(3.6)
    expect(verticalHandles(item({ generator: 'wall' }, line))[0]!.value).toBe(3) // the default
    // Levels of their own heights are typed, not dragged: the base alone (ADR-0040).
    expect(
      verticalHandles(item({ generator: 'rack', level_heights: [1.5, 1.2] }, square)).map(
        (h) => h.property,
      ),
    ).toEqual(['base_z'])
    expect(verticalHandles(item({ generator: 'zone' }, square))).toEqual([])
  })

  it('turn the height pointed at into a value', () => {
    const [top, base] = verticalHandles(item({ generator: 'wall', height: 3, base_z: 1 }, line))
    expect(valueAt(top!, 5.5)).toBe(4.5) // measured from the base
    expect(valueAt(top!, 0.5)).toBe(0.1) // never flat
    expect(valueAt(base!, -2)).toBe(0) // never below the floor
    const [z] = verticalHandles(
      item({ generator: 'fixture', z: 1 }, { type: 'Point', coordinates: [3, 4] }),
    )
    expect(valueAt(z!, 2.72)).toBe(2.2) // the handle stands 0.5 m above the fixture
    const [levels] = verticalHandles(
      item({ generator: 'rack', levels: 2, level_height: 1.5 }, square),
    )
    expect(valueAt(levels!, 5.4)).toBe(4)
    expect(valueAt(levels!, 0.2)).toBe(1)
    expect(describe(top!)).toBe('height 3.00 m')
    expect(describe(levels!)).toBe('2 levels')
  })

  it('stand at an opening’s head, and at a window’s sill, which leaves the head where it is', () => {
    const jambs: EditorItem['geometry'] = {
      type: 'LineString',
      coordinates: [
        [2, 0],
        [3.2, 0],
      ],
    }
    const [head, sill] = verticalHandles(item({ generator: 'window' }, jambs))
    expect(head).toMatchObject({ property: 'height', at: [2.6, 0, 2.2], value: 1.2, from: 1 })
    expect(sill).toMatchObject({ property: 'sill', at: [2.6, 0, 1], value: 1, keep: 2.2 })
    expect(valueAt(head!, 2.62)).toBe(1.6) // from the sill
    expect(valueAt(sill!, 0.42)).toBe(0.4)
    expect(valueAt(sill!, 3)).toBe(2.15) // 5 cm under the head it keeps
    expect(valueAt(sill!, -1)).toBe(0)
    expect(describe(sill!)).toBe('sill 1.00 m')
    // A door has no sill, unless it says one.
    expect(verticalHandles(item({ generator: 'door' }, jambs)).map((h) => h.at[2])).toEqual([2.1])
    expect(
      verticalHandles(item({ generator: 'gate', sill: 0.5 }, jambs)).map((h) => h.property),
    ).toEqual(['height', 'sill'])
  })

  it('catch an opening’s head and sill at its wall’s top and the other openings on it', () => {
    const feature = (id: string, coordinates: number[][], properties: object): SketchFeature =>
      ({
        type: 'Feature',
        geometry: { type: 'LineString', coordinates },
        properties: { layer: 'l', id, ...properties },
      }) as unknown as SketchFeature
    const document = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        feature(
          'w',
          [
            [0, 0],
            [10, 0],
            [10, 10],
          ],
          { generator: 'wall' },
        ),
        feature(
          'v',
          [
            [0, 5],
            [0, 9],
          ],
          { generator: 'wall' },
        ),
        feature(
          'a',
          [
            [10, 4],
            [10, 5.2],
          ],
          { generator: 'window', wall: 'w' },
        ),
        feature(
          'b',
          [
            [10, 6],
            [10, 7],
          ],
          { generator: 'door', wall: 'w' },
        ),
        feature(
          'c',
          [
            [10, 8],
            [10, 9],
          ],
          { generator: 'window', wall: 'w', sill: 0.9, height: 1.2 },
        ),
        feature(
          'd',
          [
            [2, 0],
            [3, 0],
          ],
          { generator: 'door', wall: 'w', height: 2.1 },
        ),
        feature(
          'e',
          [
            [0, 6],
            [0, 7],
          ],
          { generator: 'window', wall: 'v', sill: 0.5 },
        ),
        feature(
          'f',
          [
            [20, 0],
            [21, 0],
          ],
          { generator: 'door' },
        ),
      ],
    })
    // Each segment of `w` its own top: 3 m, then 4 m.
    const top = (_wall: EditorItem, segment: number) => 3 + segment

    expect(openingCatches(document, document.get('a')!, top)).toEqual({
      heads: [4, 2.1],
      sills: [0, 0.9],
      max: 4,
    })
    expect(openingCatches(document, document.get('d')!, top).max).toBe(3)
    expect(openingCatches(document, document.get('f')!, top)).toEqual({
      heads: [],
      sills: [0],
      max: null,
    })
  })

  it('read heights on a vertical plane facing the ray', () => {
    // From 10 m south, 2 m up, looking north and up 45°: 10 m further it is 12 m up.
    const ray = {
      origin: [0, -10, 2] as [number, number, number],
      direction: [0, Math.SQRT1_2, Math.SQRT1_2] as [number, number, number],
    }
    expect(heightOnRay(ray, [0, 0])).toBeCloseTo(12)
    expect(heightOnRay(ray, [3, 0])).toBeCloseTo(12) // any point of that plane
    expect(heightOnRay({ origin: [0, 0, 10], direction: [0, 0, -1] }, [0, 0])).toBeNull()
    expect(heightOnRay(ray, [0, -20])).toBeNull() // behind
  })
})
