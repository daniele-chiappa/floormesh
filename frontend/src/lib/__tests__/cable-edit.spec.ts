import { describe, expect, it } from 'vitest'

import { History } from '@floormesh/engine/editor'
import { entity } from '@floormesh/engine/fixtures'
import type { FloorScene, LinkSegment, Waypoint } from '@floormesh/contracts'
import {
  addWaypoint,
  heightAt,
  insertionIndex,
  portsOf,
  ReplaceAll,
  suggestId,
  volumeAt,
  waypointFloors,
  waypointModel,
  waypointsOf,
} from '../cable-edit'

const waypoints: Waypoint[] = [
  { at: [5, 0, 2.8], floor: null, leg: 'inherit', tray: null },
  { at: [5, 8, 2.8], floor: 'A1', leg: 'straight', tray: 'T1' },
]

describe('editing a cable', () => {
  it('holds its waypoints as an editor document, in order', () => {
    const model = waypointModel(waypoints)
    expect(model.ids()).toEqual(['wp-1', 'wp-2'])
    expect(waypointsOf(model)).toEqual(waypoints)
  })

  it('puts a point clicked on the route on the nearest leg, and undoes it', () => {
    const history = new History(waypointModel(waypoints))
    // Stops: (0, 0) → (5, 0) → (5, 8) → (10, 8): a click near the last leg.
    expect(
      insertionIndex(
        [0, 0],
        [10, 8],
        [
          [5, 0],
          [5, 8],
        ],
        [8, 8.2],
      ),
    ).toBe(2)
    expect(
      insertionIndex(
        [0, 0],
        [10, 8],
        [
          [5, 0],
          [5, 8],
        ],
        [2, 0.1],
      ),
    ).toBe(0)
    const id = addWaypoint(history, [0, 0], [10, 8], [5.1, 4], 2.8)
    expect(waypointsOf(history.document).map((w) => w.at)).toEqual([
      [5, 0, 2.8],
      [5.1, 4, 2.8],
      [5, 8, 2.8],
    ])
    expect(history.document.indexOf(id)).toBe(1)
    history.undo()
    expect(waypointsOf(history.document)).toEqual(waypoints)
    history.redo()
    expect(history.document.ids()).toHaveLength(3)

    addWaypoint(history, [0, 0], [10, 8], [9, 8], 0.5, 'A2') // a cable between floors
    const added = waypointsOf(history.document)
    expect(added[added.length - 1]).toMatchObject({ at: [9, 8, 0.5], floor: 'A2' })
  })

  it('are replaced all at once, in one entry of the history ("follow walls")', () => {
    const history = new History(waypointModel(waypoints))
    const fresh = waypointModel([{ at: [1, 2, 0], floor: null, leg: 'straight', tray: null }])
    history.execute(
      new ReplaceAll(
        fresh.ids().map((id) => fresh.get(id)!),
        'Follow walls',
      ),
    )
    expect(waypointsOf(history.document).map((w) => w.at)).toEqual([[1, 2, 0]])
    history.undo()
    expect(waypointsOf(history.document)).toEqual(waypoints)
    history.redo()
    expect(waypointsOf(history.document).map((w) => w.at)).toEqual([[1, 2, 0]])
  })

  it('go in at the height of the cable where it is clicked', () => {
    const segments = [
      {
        floor: 'A1',
        points: [
          [2, 1, 0],
          [2, 1, 3],
          [2, 5, 3],
          [18, 5, 3],
          [18, 1, 3],
          [18, 1, 0.5],
        ] as LinkSegment['points'],
        tray: null,
      },
    ]
    expect(heightAt(segments, 'A1', [10, 5.1])).toBeCloseTo(3) // along the tray
    expect(heightAt(segments, 'A1', [2, 1])).toBeCloseTo(3) // the top of the riser
    expect(heightAt(segments, 'A2', [10, 5])).toBe(0) // not on this floor
  })

  it('know the floor of each point: its own, or the one before', () => {
    const points = [...waypoints, { at: [9, 8, 0.5], floor: 'A2', leg: 'inherit', tray: null }]
    expect(waypointFloors('A0', points as Waypoint[])).toEqual(['A0', 'A1', 'A2'])
  })

  it('offers the ports an entity lists, and free ids', () => {
    const t = '2026-09-27T12:00:00Z'
    expect(
      portsOf(
        entity('sw', 0, 0, t, { attributes: { ports: { 'ge-0/0/1': 'up', 'ge-0/0/2': {} } } }),
      ),
    ).toEqual(['ge-0/0/1', 'ge-0/0/2'])
    expect(portsOf(entity('sw', 0, 0, t, { attributes: { ports: ['a', 3, 'b'] } }))).toEqual([
      'a',
      'b',
    ])
    expect(portsOf(entity('ap', 0, 0, t))).toEqual([])
    expect(suggestId('SW-A1', 'AP 05', new Set())).toBe('sw-a1-ap-05')
    expect(suggestId('SW-A1', 'AP-05', new Set(['sw-a1-ap-05', 'sw-a1-ap-05-2']))).toBe(
      'sw-a1-ap-05-3',
    )
  })

  it('finds the wall clicked, to follow it', () => {
    const scene = {
      primitives: [
        {
          id: 'tray',
          type: 'extrusion',
          kind: 'tray',
          shape: [
            [0, 0],
            [10, 0],
            [10, 1],
            [0, 1],
          ],
        },
        {
          id: 'w1',
          type: 'extrusion',
          kind: 'wall',
          shape: [
            [0, 0],
            [10, 0],
            [10, 0.2],
            [0, 0.2],
          ],
        },
        {
          id: 'zone',
          type: 'polygon',
          kind: 'zone',
          shape: [
            [0, 0],
            [10, 0],
            [10, 10],
            [0, 10],
          ],
        },
      ],
    } as unknown as FloorScene
    expect(volumeAt(scene, 5, 0.1)).toBe('w1') // trays are not walls to follow
    expect(volumeAt(scene, 5, 5)).toBeNull()
    expect(volumeAt(null, 5, 0.1)).toBeNull()
  })
})
