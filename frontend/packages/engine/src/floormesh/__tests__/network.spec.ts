import { describe, expect, it } from 'vitest'

import type { SketchFeature } from '@floormesh/contracts'
import {
  attachedTo,
  commands,
  cutWall,
  EditorController,
  makeBuilding,
  SketchModel,
  withFollowers,
  type ToolInput,
} from '../editor'

function wall(
  id: string,
  coordinates: number[][],
  extra: Record<string, unknown> = {},
): SketchFeature {
  const closed = coordinates.length > 2 && extra.closed === true
  delete extra.closed
  return {
    type: 'Feature',
    geometry: closed
      ? { type: 'Polygon', coordinates: [[...coordinates, coordinates[0]]] }
      : { type: 'LineString', coordinates },
    properties: { layer: 'walls', generator: 'wall', id, ...extra },
  } as unknown as SketchFeature
}

/** A room of four walls, a partition at a T on the bottom one. */
function room(): SketchModel {
  return SketchModel.from({
    type: 'FeatureCollection',
    features: [
      wall('s', [
        [0, 0],
        [10, 0],
      ]),
      wall('e', [
        [10, 0],
        [10, 6],
      ]),
      wall('n', [
        [10, 6],
        [0, 6],
      ]),
      wall('w', [
        [0, 6],
        [0, 0],
      ]),
      wall('p', [
        [4, 0],
        [4, 6],
      ]),
    ],
  })
}

const coordinates = (document: SketchModel, id: string) =>
  document.get(id)!.geometry.coordinates as unknown as number[][]

function apply(document: SketchModel, command: { apply(d: SketchModel): void } | null): void {
  command!.apply(document)
}

describe('walls that go with a wall', () => {
  it('finds the walls standing at a T on a wall', () => {
    const document = room()

    expect(attachedTo(document, document.get('s')!)).toEqual([
      { wall: 'p', end: 0, host: 's', segment: 0, t: 0.4 },
    ])
  })

  it('stretches the neighbours of a wall moved, and keeps a T on it', () => {
    const document = room()
    apply(document, withFollowers(document, commands.translate(document, ['s'], 0, -2)))

    expect(coordinates(document, 's')).toEqual([
      [0, -2],
      [10, -2],
    ])
    expect(coordinates(document, 'e')[0]).toEqual([10, -2]) // its corner went along
    expect(coordinates(document, 'w')[1]).toEqual([0, -2])
    expect(coordinates(document, 'p')[0]).toEqual([4, -2]) // still at the T
  })

  it('keeps a T where it was along a wall stretched', () => {
    const document = room()
    apply(
      document,
      withFollowers(document, commands.setVertex(document, 's', { ring: 0, index: 1 }, [20, 0])),
    )

    expect(coordinates(document, 'p')[0]).toEqual([8, 0]) // 40% along, as before
    expect(coordinates(document, 'e')[0]).toEqual([20, 0])
  })

  it('slides a wall’s end along the wall it stands on, and lets it go with Alt', () => {
    const document = room()
    const editor = new EditorController({ document, scale: () => 20, create: () => null })
    editor.selection.set(['p'])
    const input = (point: [number, number], alt = false): ToolInput => ({
      point,
      shift: false,
      alt,
      mod: false,
      time: 0,
    })
    editor.down(input([4, 0]))
    editor.move(input([6, 1.5]))
    editor.up(input([6, 1.5]))
    expect(coordinates(document, 'p')[0]).toEqual([6, 0])

    editor.down(input([6, 0]))
    editor.move(input([6, 1.5], true))
    editor.up(input([6, 1.5], true))
    expect(coordinates(document, 'p')[0]).toEqual([6, 1.5])
  })
})

describe('a wall cut in two', () => {
  it('cuts a line where it is clicked: the first part keeps its id', () => {
    const document = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        wall(
          'l',
          [
            [0, 0],
            [10, 0],
            [10, 10],
          ],
          { thickness: 0.3, building: 'b1', bulges: [0, 1] },
        ),
      ],
    })
    apply(document, cutWall(document, 'l', [3, 0.1], 'walls-9'))

    expect(coordinates(document, 'l')).toEqual([
      [0, 0],
      [3, 0],
    ])
    expect(document.get('l')!.properties).not.toHaveProperty('bulges')
    expect(coordinates(document, 'walls-9')).toEqual([
      [3, 0],
      [10, 0],
      [10, 10],
    ])
    expect(document.get('walls-9')!.properties).toMatchObject({
      id: 'walls-9',
      thickness: 0.3,
      building: 'b1',
      bulges: [0, 1],
    })
  })

  it('cuts an arc on the arc, each part an arc of its own', () => {
    const document = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        wall(
          'a',
          [
            [0, 0],
            [10, 0],
          ],
          { bulges: [1] },
        ),
      ], // half a circle below
    })
    apply(document, cutWall(document, 'a', [5, -5.3], 'walls-2'))
    const quarter = Math.round(Math.tan(Math.PI / 8) * 1e6) / 1e6

    expect(coordinates(document, 'a')[1]).toEqual([5, -5])
    expect(document.get('a')!.properties.bulges).toEqual([quarter])
    expect(document.get('walls-2')!.properties.bulges).toEqual([quarter])
  })

  it('opens a closed wall where it is cut, its side kept', () => {
    const document = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        wall(
          'r',
          [
            [0, 0],
            [10, 0],
            [10, 6],
            [0, 6],
          ],
          { closed: true, side: 'inside' },
        ),
      ],
    })
    apply(document, cutWall(document, 'r', [5, 0], 'walls-2'))

    expect(document.get('r')!.geometry).toEqual({
      type: 'LineString',
      coordinates: [
        [5, 0],
        [10, 0],
        [10, 6],
        [0, 6],
        [0, 0],
        [5, 0],
      ],
    })
    expect(document.get('r')!.properties.side).toBe('left') // counter-clockwise: inside left
  })
})

describe('walls made a building', () => {
  it('makes the walls closing a ring a building, its floor out to their outer face', () => {
    const document = room()
    document.remove('p')
    const made = makeBuilding(document, ['s', 'e', 'n', 'w'], 'building-1', 1)
    if (!('command' in made)) throw new Error(made.problem)
    made.command.apply(document)

    expect(document.get('building-1')!.geometry.coordinates).toEqual([
      [
        [-0.1, -0.1],
        [10.1, -0.1],
        [10.1, 6.1],
        [-0.1, 6.1],
        [-0.1, -0.1],
      ],
    ])
    expect(['s', 'e', 'n', 'w'].map((id) => document.get(id)!.properties.building)).toEqual([
      'building-1',
      'building-1',
      'building-1',
      'building-1',
    ])
  })

  it('says why not when the walls close no ring, or are a building’s', () => {
    const document = room()

    expect(makeBuilding(document, ['s', 'e'], 'b', 1)).toEqual({
      problem: 'These walls do not close one ring.',
    })
    const made = makeBuilding(document, ['s', 'e', 'n', 'w'], 'b', 1)
    if ('command' in made) made.command.apply(document)
    expect(makeBuilding(document, ['s'], 'c', 2)).toEqual({
      problem: 'Some of these walls are a building’s already.',
    })
  })
})
