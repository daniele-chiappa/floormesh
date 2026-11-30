import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { RoomsResult, SketchFeature } from '@floormesh/contracts'
import { commands, History, RoomsUpkeep, SketchModel, type AskRooms } from '../editor'

type Coordinates = number[][]

function feature(id: string, coordinates: Coordinates, properties: Record<string, unknown>) {
  const closed =
    coordinates.length > 3 && coordinates[0]!.join() === coordinates[coordinates.length - 1]!.join()
  return {
    type: 'Feature',
    geometry: closed
      ? { type: 'Polygon', coordinates: [coordinates] }
      : { type: 'LineString', coordinates },
    properties: { id, ...properties },
  } as unknown as SketchFeature
}

const SQUARE = [
  [0, 0],
  [10, 0],
  [10, 6],
  [0, 6],
  [0, 0],
]
const wall = (id: string, coordinates: Coordinates, extra: Record<string, unknown> = {}) =>
  feature(id, coordinates, { layer: 'walls', generator: 'wall', building: 'b1', ...extra })
const room = (id: string, number: string, coordinates: Coordinates = SQUARE) =>
  feature(id, coordinates, {
    layer: 'rooms',
    generator: 'zone',
    type: 'room',
    building: 'b1',
    number,
  })

/** A building of 10 by 6 m, its wall round it, and a fence of no building far away. */
function site(): { document: SketchModel; history: History } {
  const document = SketchModel.from({
    type: 'FeatureCollection',
    features: [
      feature('b1', SQUARE, { layer: 'buildings', generator: 'building', number: '1' }),
      wall('outer', SQUARE),
      feature(
        'fence',
        [
          [50, 0],
          [60, 0],
        ],
        { layer: 'walls', generator: 'wall' },
      ),
    ],
  })
  return { document, history: new History(document) }
}

const partition = (x: number) =>
  wall('inner', [
    [x, 0],
    [x, 6],
  ])

/** Two rooms either side of the partition at `x`, as the backend would part them. */
function parted(x: number, removed: string[] = []): RoomsResult {
  const left = [
    [0, 0],
    [x, 0],
    [x, 6],
    [0, 6],
    [0, 0],
  ]
  const right = [
    [x, 0],
    [10, 0],
    [10, 6],
    [x, 6],
    [x, 0],
  ]
  return {
    closed: true,
    rooms: [room('room-1-01', '1.01', left), room('room-1-02', '1.02', right)],
    removed,
    building: feature('b1', SQUARE, { layer: 'buildings', generator: 'building', number: '1' }),
  }
}

function add(document: SketchModel, item: SketchFeature): commands.Command {
  const id = String(item.properties.id)
  return new commands.Add([{ id, geometry: item.geometry, properties: item.properties }])
}

/** An answer the test gives when it wants. */
function deferred(): { ask: AskRooms; asked: string[][]; answer: (r: RoomsResult) => void } {
  const asked: string[][] = []
  let resolve: (r: RoomsResult) => void = () => {}
  const ask: AskRooms = (_building, features) => {
    asked.push(features.map((f) => String(f.properties.id)))
    return new Promise((done) => (resolve = done))
  }
  return { ask, asked, answer: (r) => resolve(r) }
}

describe('a building’s rooms kept up to date (ADR-0062)', () => {
  beforeEach(() => void vi.useFakeTimers())
  afterEach(() => void vi.useRealTimers())

  const quiet = () => vi.advanceTimersByTimeAsync(1000)

  it('works a building out after a step on its walls, and folds the rooms into it', async () => {
    const { document, history } = site()
    const asks: string[][] = []
    const keeper = new RoomsUpkeep(history, (building, features) => {
      asks.push([building, ...features.map((f) => String(f.properties.id))])
      return Promise.resolve(parted(5))
    })

    history.execute(add(document, partition(5)))
    await quiet()

    expect(asks).toEqual([['b1', 'b1', 'outer', 'inner']]) // the fence is too far to matter
    expect(document.ids()).toContain('room-1-02')
    expect(history.undoLabels).toEqual(['Add']) // one step: the partition and its rooms
    history.undo()
    expect(document.ids()).toEqual(['b1', 'outer', 'fence'])
    history.redo()
    expect(document.ids()).toEqual(['b1', 'outer', 'fence', 'inner', 'room-1-01', 'room-1-02'])
    await quiet()
    expect(asks).toHaveLength(1) // undoing and redoing ask nothing
    keeper.dispose()
  })

  it('asks again when the walls changed while it was asking', async () => {
    const { document, history } = site()
    const { ask, asked, answer } = deferred()
    const keeper = new RoomsUpkeep(history, ask)

    history.execute(add(document, partition(5)))
    await quiet()
    history.execute(commands.translate(document, ['inner'], 1, 0))
    answer(parted(5)) // too late: the partition moved
    await quiet()
    expect(document.get('room-1-01')).toBeUndefined()
    expect(asked).toHaveLength(2)

    answer(parted(6))
    await quiet()
    expect(document.get('room-1-01')!.geometry.coordinates).toEqual([
      [
        [0, 0],
        [6, 0],
        [6, 6],
        [0, 6],
        [0, 0],
      ],
    ])
    expect(history.undoLabels).toEqual(['Move', 'Add'])
    keeper.dispose()
  })

  it('makes an answer coming after other steps a step of its own', async () => {
    const { document, history } = site()
    const { ask, answer } = deferred()
    const keeper = new RoomsUpkeep(history, ask)

    history.execute(add(document, partition(5)))
    await quiet()
    history.execute(commands.translate(document, ['fence'], 0, 5)) // nothing to do with b1
    answer(parted(5))
    await quiet()

    expect(history.undoLabels).toEqual(['Rooms', 'Move', 'Add'])
    keeper.dispose()
  })

  it('gives an answer up when the step is undone meanwhile', async () => {
    const { document, history } = site()
    const { ask, answer } = deferred()
    const keeper = new RoomsUpkeep(history, ask)

    history.execute(add(document, partition(5)))
    await quiet()
    history.undo()
    answer(parted(5))
    await quiet()

    expect(document.ids()).toEqual(['b1', 'outer', 'fence'])
    expect(history.canRedo).toBe(true)
    keeper.dispose()
  })

  it('keeps the rooms that stay, removes those gone, and leaves no step when nothing changes', async () => {
    const { document, history } = site()
    history.execute(add(document, room('room-1-01', '1.01')))
    history.execute(add(document, room('room-1-09', '1.09')))
    let next = parted(5, ['room-1-09'])
    const keeper = new RoomsUpkeep(history, () => Promise.resolve(next))

    history.execute(add(document, partition(5)))
    await quiet()
    expect(document.ids().filter((id) => id.startsWith('room-'))).toEqual([
      'room-1-01',
      'room-1-02',
    ])

    next = parted(5)
    history.execute(
      commands.setProperties(document, ['outer'], { thickness: 0.3 }) as commands.Command,
    )
    await quiet()
    expect(history.undoLabels[0]).not.toBe('Rooms')
    expect(history.undoLabels).toHaveLength(4)
    keeper.dispose()
  })

  it('waits for a drag to be released before it asks', async () => {
    const { document, history } = site()
    history.execute(add(document, partition(5)))
    const ask = vi.fn<AskRooms>(() => Promise.resolve(parted(5.5)))
    const keeper = new RoomsUpkeep(history, ask)

    history.execute(commands.translate(document, ['inner'], 0.5, 0, 'drag'))
    await quiet()
    expect(ask).not.toHaveBeenCalled()
    history.seal()
    await quiet()
    expect(ask).toHaveBeenCalledOnce()
    expect(document.get('room-1-02')).toBeDefined()
    keeper.dispose()
  })

  it('gives a room another id when the one the backend chose is another’s', async () => {
    const { document, history } = site()
    history.execute(
      add(
        document,
        feature('room-1-01', SQUARE, {
          layer: 'rooms',
          generator: 'zone',
          type: 'room',
          building: 'b2',
        }),
      ),
    )
    const keeper = new RoomsUpkeep(history, () => Promise.resolve(parted(5)))

    history.execute(add(document, partition(5)))
    await quiet()

    expect(document.get('room-1-01')!.properties.building).toBe('b2') // untouched
    expect(document.ids()).toContain('room-1-01-1')
    keeper.dispose()
  })
})
