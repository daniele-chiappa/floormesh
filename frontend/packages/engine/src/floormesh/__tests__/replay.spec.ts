import { describe, expect, it } from 'vitest'

import type { LiveEntity, LiveLink, ReplayChange, ReplayChunk, Track } from '@floormesh/contracts'

import type { Pose } from '../../core/motion'
import { ReplaySource, type ReplayState, type ReplayTarget } from '../replay'
import { entity } from './fixtures'

const T0 = Date.parse('2026-09-28T10:00:00Z')
const iso = (ms: number) => new Date(ms).toISOString()

class Target implements ReplayTarget {
  snapshots: { entities: LiveEntity[]; links?: LiveLink[] }[] = []
  deltas: { entities: LiveEntity[]; links?: LiveLink[] }[] = []
  removals: { ids: string[]; links?: string[] }[] = []
  moves: { id: string; time: number; pose: Pose }[] = []
  scale = 1
  applySnapshot(message: { entities: LiveEntity[]; links?: LiveLink[] }) {
    this.snapshots.push(message)
  }
  applyDelta(message: { entities: LiveEntity[]; links?: LiveLink[] }) {
    this.deltas.push(message)
  }
  applyRemoved(message: { ids: string[]; links?: string[] }) {
    this.removals.push(message)
  }
  movePositions(moves: readonly { id: string; time: number; pose: Pose }[]) {
    this.moves.push(...moves)
  }
  setTimeScale(scale: number) {
    this.scale = scale
  }
}

function track(points: [number, number][]): Track {
  return {
    t: points.map(([t]) => t),
    x: points.map(([, x]) => x),
    y: points.map(() => 1),
    z: points.map(() => 0),
    theta: points.map(() => null),
    floor: points.map(() => 'A1'),
  }
}

function change(ms: number, fields: Partial<ReplayChange>): ReplayChange {
  return {
    ts: iso(ms),
    entity: null,
    removed: null,
    persons: null,
    links: [],
    removed_links: [],
    ...fields,
  }
}

function chunk(since: number, until: number, fields: Partial<ReplayChunk> = {}): ReplayChunk {
  return {
    since: iso(since),
    until: iso(until),
    start: {
      at: iso(since),
      entities: [entity('agv-1', 0, 1, iso(since))],
      persons: null,
      links: [],
    },
    changes: [],
    tracks: {},
    events: [],
    truncated: false,
    ...fields,
  }
}

function setup(chunks: (since: number, until: number) => ReplayChunk, limit = T0 + 3_600_000) {
  const clock = { now: 1_000_000 }
  const target = new Target()
  const asked: [number, number][] = []
  const states: ReplayState[] = []
  const source = new ReplaySource(
    target,
    async (since, until) => {
      asked.push([since.getTime(), until.getTime()])
      return chunks(since.getTime(), until.getTime())
    },
    { state: (s) => states.push(s) },
    { clock: () => clock.now, limit: () => limit },
  )
  return { clock, target, asked, states, source }
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0))

describe('ReplaySource', () => {
  it('seeks to the view as it was, stamped with the time it plays at', async () => {
    const { source, target, clock, asked, states } = setup((s, u) => chunk(s, u))
    await source.seek(T0)

    expect(asked).toEqual([[T0, T0 + 60_000]]) // a minute of the past at 1×
    expect(target.snapshots[0]).toEqual({ entities: [] }) // movement from before goes
    const [shown] = target.snapshots[1]!.entities
    expect(shown!.id).toBe('agv-1')
    expect(Date.parse(shown!.position.ts_source)).toBe(clock.now)
    expect(source.state).toBe('paused')
    expect(states).toEqual(['loading', 'paused'])
    expect(source.time).toBe(T0)
  })

  it('plays changes and positions at their time, faster at a higher speed', async () => {
    const { source, target, clock } = setup((s, u) =>
      chunk(s, u, {
        changes: [
          change(T0 + 5_000, { entity: entity('agv-2', 3, 3, iso(T0 + 5_000)) }),
          change(T0 + 20_000, { removed: 'agv-1' }),
        ],
        tracks: {
          'agv-1': track([
            [1, 1],
            [2, 2],
            [3, 3],
            [30, 4],
          ]),
        },
      }),
    )
    await source.seek(T0)
    source.setSpeed(10)
    expect(target.scale).toBe(10) // trails keep their length in the past's time
    source.play()
    const started = clock.now

    clock.now += 600 // 6 s of the past at 10×
    source.tick()
    expect(source.time).toBe(T0 + 6_000)
    const [appeared] = target.deltas[0]!.entities
    expect(appeared!.id).toBe('agv-2')
    expect(Date.parse(appeared!.position.ts_source)).toBe(started + 500) // 5 s / 10
    expect(target.moves.map((m) => [m.pose.x, m.time - started])).toEqual([
      [1, 100],
      [2, 200],
      [3, 300],
    ])
    expect(target.removals).toEqual([])

    clock.now += 1_500 // 21 s
    source.tick()
    expect(target.removals).toEqual([{ ids: ['agv-1'], links: [] }])
  })

  it('keeps fewer positions at high speed, but always the last one due', async () => {
    const points: [number, number][] = Array.from({ length: 30 }, (_, i) => [i + 1, i + 1])
    const { source, target, clock } = setup((s, u) =>
      chunk(s, u, { tracks: { 'agv-1': track(points) } }),
    )
    await source.seek(T0)
    source.setSpeed(60)
    source.play()
    clock.now += 500 // 30 s of the past: one position every 6 s, and the last
    source.tick()

    expect(target.moves.map((m) => m.pose.x)).toEqual([1, 7, 13, 19, 25, 30])
  })

  it('fetches the next chunk while one plays, and goes on into it', async () => {
    const { source, target, clock, asked } = setup((s, u) =>
      chunk(s, u, {
        changes: s > T0 ? [change(s + 1_000, { entity: entity('agv-9', 9, 9, iso(s)) })] : [],
      }),
    )
    await source.seek(T0)
    source.play()
    clock.now += 35_000
    source.tick()
    expect(asked).toEqual([
      [T0, T0 + 60_000],
      [T0 + 60_000, T0 + 120_000],
    ])
    clock.now += 26_000 // past the first chunk's end
    source.tick()
    await settle()
    expect(source.state).toBe('playing')
    clock.now += 1_000
    source.tick()
    expect(target.deltas.flatMap((d) => d.entities.map((e) => e.id))).toContain('agv-9')
  })

  it('asks for the next chunk at once when it goes faster, twice as long as the one playing', async () => {
    const { source, asked } = setup((s, u) => chunk(s, u))
    await source.seek(T0)
    source.setSpeed(60)
    expect(asked).toEqual([
      [T0, T0 + 60_000],
      [T0 + 60_000, T0 + 180_000], // 2 minutes, not yet the 15 that 60× wants
    ])
    source.setSpeed(10) // slower: nothing more
    expect(asked).toHaveLength(2)
  })

  it('doubles the chunks after a jump in speed, up to what the speed wants', async () => {
    const { source, clock, asked } = setup((s, u) => chunk(s, u))
    await source.seek(T0)
    source.setSpeed(60)
    source.play()
    for (let i = 0; i < 40; i++) {
      clock.now += 1_000 // a second of the browser: a minute of the past
      source.tick()
      await settle()
    }
    const minutes = asked.map(([since, until]) => (until - since) / 60_000)
    expect(minutes.slice(0, 6)).toEqual([1, 2, 4, 8, 15, 15])
    expect(source.state).toBe('playing')
  })

  it('stays paused when paused while the next chunk is on its way', async () => {
    const target = new Target()
    const clock = { now: 1_000_000 }
    const pending: (() => void)[] = []
    const slow = new ReplaySource(
      target,
      (since, until) =>
        new Promise((resolve) => {
          pending.push(() => resolve(chunk(since.getTime(), until.getTime())))
        }),
      {},
      { clock: () => clock.now, limit: () => T0 + 3_600_000 },
    )
    const seeking = slow.seek(T0)
    pending[0]!()
    await seeking
    slow.play()
    clock.now += 35_000
    slow.tick() // halfway: the next chunk is asked for
    clock.now += 30_000
    slow.tick() // the first one played: waiting for the next
    expect(slow.state).toBe('loading')
    slow.pause()
    expect(slow.state).toBe('paused')
    pending[1]!()
    await settle()
    expect(slow.state).toBe('paused') // it does not go on by itself
    const time = slow.time
    clock.now += 10_000
    slow.tick()
    expect(slow.time).toBe(time)
    slow.play()
    expect(slow.state).toBe('playing')
    expect(pending).toHaveLength(2) // and nothing was asked twice
  })

  it('ends at the limit, and seeks to an instant again', async () => {
    const limit = T0 + 10_000
    const { source, clock, states } = setup((s, u) => chunk(s, u), limit)
    await source.seek(T0)
    source.play()
    clock.now += 12_000
    source.tick()

    expect(source.state).toBe('ended')
    expect(source.time).toBe(limit)
    source.play() // nothing more to play
    expect(source.state).toBe('ended')
    await source.seek(T0 + 2_000)
    expect(source.time).toBe(T0 + 2_000)
    expect(states[states.length - 1]).toBe('paused')
  })

  it('forgets a seek overtaken by another one', async () => {
    const target = new Target()
    const pending: (() => void)[] = []
    const slow = new ReplaySource(
      target,
      (since, until) =>
        new Promise((resolve) => {
          pending.push(() => resolve(chunk(since.getTime(), until.getTime())))
        }),
    )
    const first = slow.seek(T0)
    const second = slow.seek(T0 + 5_000)
    pending[1]!() // the later answers first
    await second
    pending[0]!() // then the earlier one, overtaken: nothing of it is drawn
    await first
    expect(slow.time).toBe(T0 + 5_000)
    expect(target.snapshots.filter((s) => s.entities.length)).toHaveLength(1)
    const last = target.snapshots[target.snapshots.length - 1]!
    expect(last.entities[0]!.position.ts_source).not.toBe(iso(T0))
  })
})
