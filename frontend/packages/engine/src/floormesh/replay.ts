/**
 * Replays (ADR-0023): the view as it was, played into the engine from chunks
 * the server rebuilds from the history (`GET …/replay`), in place of the live
 * WebSocket.
 *
 * The replay's clock maps the past onto the browser's: at speed `s`, one
 * second of the browser's is `s` seconds of the past. Everything goes to the
 * engine stamped with that browser time, so its usual interpolation and
 * trails work at any speed (trails keep their length in the past's time).
 *
 * A chunk is the view at its start and what changed after it: entities
 * appearing, changing, leaving; links; head counts; positions as tracks. The
 * source plays one chunk while it fetches the next, and when it seeks it
 * starts again from a chunk's start.
 */

import type {
  LiveEntity,
  LiveLink,
  PersonCount,
  ReplayChange,
  ReplayChunk,
  ReplayEvent,
  Track,
} from '@floormesh/contracts'
import type { Pose } from '../core/motion'

/** What a replay drives: the engine (a subset of it). */
export interface ReplayTarget {
  applySnapshot(message: { entities: LiveEntity[]; links?: LiveLink[] }): void
  applyDelta(message: { entities: LiveEntity[]; links?: LiveLink[] }): void
  applyRemoved(message: { ids: string[]; links?: string[] }): void
  movePositions(moves: readonly { id: string; time: number; pose: Pose }[]): void
  setTimeScale(scale: number): void
}

export type FetchChunk = (since: Date, until: Date) => Promise<ReplayChunk>

export type ReplayState = 'loading' | 'playing' | 'paused' | 'ended'

export interface ReplayListener {
  /** The replay's time moved (every frame while playing). */
  time?(at: Date): void
  persons?(counts: PersonCount[] | null): void
  /** Events of a chunk just loaded, for a timeline. */
  events?(events: ReplayEvent[]): void
  state?(state: ReplayState): void
  error?(message: string): void
}

export interface ReplayOptions {
  /** The browser's clock, ms. */
  clock?: () => number
  /** How far the replay may go: now, by default (then it ends). */
  limit?: () => number
}

export const SPEEDS = [1, 2, 5, 10, 30, 60] as const
/**
 * Seconds of the past a chunk covers: a minute of the browser's time, 1 to 15 minutes, and
 * at most twice the one before it (a minute after a seek), so that after a jump in speed the
 * next chunk, made and read sooner, is there before the one playing ends.
 */
const CHUNK_SECONDS = { min: 60, max: 900 }
/** Browser ms between two positions of one entity: faster, they would crowd its buffer. */
const MIN_STEP_MS = 100

/** A chunk being played: what is left of it. */
class Loaded {
  readonly since: number
  readonly until: number
  private next = 0
  readonly tracks: { id: string; track: Track; next: number; last: number }[]

  constructor(readonly chunk: ReplayChunk) {
    this.since = Date.parse(chunk.since)
    this.until = Date.parse(chunk.until)
    this.tracks = Object.entries(chunk.tracks).flatMap(([id, track]) =>
      track ? [{ id, track, next: 0, last: -Infinity }] : [],
    )
  }

  /** Changes up to `until` (ms of the past), not handed out yet. */
  changesUntil(until: number): ReplayChange[] {
    const changes = this.chunk.changes
    const due: ReplayChange[] = []
    while (this.next < changes.length && Date.parse(changes[this.next]!.ts) <= until) {
      due.push(changes[this.next++]!)
    }
    return due
  }
}

export class ReplaySource {
  private speed: (typeof SPEEDS)[number] = 1
  private playing = false
  /** Play was asked for (and not paused since): what it does once a chunk comes. */
  private wanted = false
  /** The next chunk is on its way, the time stopped at the end of the one played. */
  private waiting = false
  private stateNow: ReplayState = 'paused'
  /** The mapping: the past at `past` was on the browser's clock at `wall`. */
  private origin = { wall: 0, past: 0 }
  private current: Loaded | null = null
  private upcoming: Promise<Loaded | null> | null = null
  private generation = 0
  private readonly clock: () => number
  private readonly limit: () => number

  constructor(
    private readonly target: ReplayTarget,
    private readonly fetchChunk: FetchChunk,
    private readonly listener: ReplayListener = {},
    options: ReplayOptions = {},
  ) {
    this.clock = options.clock ?? (() => Date.now())
    this.limit = options.limit ?? (() => Date.now())
  }

  get state(): ReplayState {
    return this.stateNow
  }

  get rate(): number {
    return this.speed
  }

  /** The replay's time now, ms of the past. */
  get time(): number {
    if (!this.playing) return this.origin.past
    return this.origin.past + (this.clock() - this.origin.wall) * this.speed
  }

  /** Go to an instant of the past (paused, or playing on). */
  async seek(at: number): Promise<void> {
    const generation = ++this.generation
    const resume = this.wanted
    this.playing = false
    this.waiting = false
    this.origin = { wall: this.clock(), past: Math.min(at, this.limit()) }
    this.setState('loading')
    this.upcoming = null
    const loaded = await this.load(this.origin.past)
    if (generation !== this.generation) return // another seek came meanwhile
    if (!loaded) return
    this.current = loaded
    this.origin = { wall: this.clock(), past: this.origin.past }
    const start = loaded.chunk.start
    this.target.applySnapshot({ entities: [] }) // their movement from before the seek must go
    this.target.applySnapshot({
      entities: start.entities.map((e) => this.stamped(e, this.origin.past)),
      links: [...start.links],
    })
    this.listener.persons?.(start.persons ? [...start.persons] : null)
    this.listener.events?.([...loaded.chunk.events])
    this.target.setTimeScale(this.speed)
    this.listener.time?.(new Date(this.origin.past))
    if (resume) this.play()
    else this.setState('paused')
  }

  play(): void {
    if (this.playing || !this.current) return
    if (this.waiting) {
      this.wanted = true
      this.setState('loading') // it goes on when the chunk comes
      return
    }
    if (this.time >= this.limit()) {
      this.setState('ended')
      return
    }
    this.origin = { wall: this.clock(), past: this.origin.past }
    this.playing = true
    this.wanted = true
    this.setState('playing')
  }

  pause(): void {
    this.wanted = false
    if (this.waiting) {
      this.setState('paused') // the chunk still comes, and waits
      return
    }
    if (!this.playing) return
    this.origin = { wall: this.clock(), past: this.time }
    this.playing = false
    this.setState('paused')
  }

  setSpeed(speed: (typeof SPEEDS)[number]): void {
    const faster = speed > this.speed
    this.origin = { wall: this.clock(), past: this.time }
    this.speed = speed
    this.target.setTimeScale(speed)
    // Faster, the chunk played ends sooner: the next one (longer) is asked for at once.
    if (faster && this.current && !this.waiting && this.current.until < this.limit()) {
      this.upcoming = this.load(this.current.until, this.current)
    }
  }

  /** Stop for good: nothing more reaches the engine. */
  stop(): void {
    this.generation++
    this.playing = false
    this.wanted = false
    this.waiting = false
    this.current = null
    this.upcoming = null
    this.target.setTimeScale(1)
  }

  /** Advance to the replay's time now; call it every frame. */
  tick(): void {
    const loaded = this.current
    if (!this.playing || !loaded) return
    let now = this.time
    const limit = this.limit()
    if (now >= limit) now = limit
    this.apply(loaded, Math.min(now, loaded.until))
    if (now >= loaded.until && now < limit) {
      this.advance(loaded, now)
      return
    }
    // One chunk ahead: the next is asked for as this one starts, and has all of it to come.
    if (!this.upcoming && loaded.until < limit) {
      this.upcoming = this.load(loaded.until, loaded)
    }
    this.listener.time?.(new Date(now))
    if (now >= limit) {
      this.origin = { wall: this.clock(), past: limit }
      this.playing = false
      this.wanted = false
      this.setState('ended')
    }
  }

  /** The chunk is played: on to the next (waiting for it, when it is not there yet). */
  private advance(played: Loaded, now: number): void {
    const generation = this.generation
    this.origin = { wall: this.clock(), past: played.until }
    this.playing = false
    this.waiting = true
    this.setState('loading')
    const next = this.upcoming ?? this.load(played.until, played)
    this.upcoming = null
    void next.then((loaded) => {
      if (generation !== this.generation) return
      this.waiting = false
      if (!loaded) return
      this.current = loaded
      this.listener.events?.([...loaded.chunk.events])
      if (!this.wanted) {
        this.origin = { wall: this.clock(), past: played.until } // paused meanwhile: stays
        return
      }
      this.origin = {
        wall: this.clock(),
        past: Math.max(played.until, Math.min(now, loaded.until)),
      }
      this.playing = true
      this.setState('playing')
    })
  }

  private async load(since: number, after: Loaded | null = null): Promise<Loaded | null> {
    const wanted = Math.min(
      CHUNK_SECONDS.max,
      Math.max(CHUNK_SECONDS.min, CHUNK_SECONDS.min * this.speed),
    )
    const grown = after ? (2 * (after.until - after.since)) / 1000 : CHUNK_SECONDS.min
    const seconds = Math.min(wanted, Math.max(CHUNK_SECONDS.min, grown))
    const until = Math.min(since + seconds * 1000, this.limit())
    try {
      return new Loaded(await this.fetchChunk(new Date(since), new Date(Math.max(since, until))))
    } catch (error) {
      this.playing = false
      this.setState('paused')
      this.listener.error?.(error instanceof Error ? error.message : String(error))
      return null
    }
  }

  /** Hand the engine what happened up to `until` (ms of the past). */
  private apply(loaded: Loaded, until: number): void {
    const entities: LiveEntity[] = []
    const gone: string[] = []
    const links: LiveLink[] = []
    const linksGone: string[] = []
    for (const change of loaded.changesUntil(until)) {
      const at = Date.parse(change.ts)
      if (change.entity) entities.push(this.stamped(change.entity, at))
      if (change.removed) gone.push(change.removed)
      if (change.persons !== undefined && change.persons !== null)
        this.listener.persons?.([...change.persons])
      links.push(...(change.links ?? []))
      linksGone.push(...(change.removed_links ?? []))
    }
    if (entities.length || links.length) this.target.applyDelta({ entities, links })
    if (gone.length || linksGone.length) this.target.applyRemoved({ ids: gone, links: linksGone })

    const moves: { id: string; time: number; pose: Pose }[] = []
    const step = MIN_STEP_MS * this.speed // ms of the past between two positions kept
    for (const entry of loaded.tracks) {
      const { track } = entry
      let pending: { at: number; i: number } | null = null
      while (entry.next < track.t.length) {
        const at = loaded.since + track.t[entry.next]! * 1000
        if (at > until) break
        if (at - entry.last >= step) {
          moves.push(this.move(entry.id, track, entry.next, at))
          entry.last = at
          pending = null
        } else pending = { at, i: entry.next }
        entry.next++
      }
      // The last position due is always kept: where the entity is now.
      if (pending) {
        moves.push(this.move(entry.id, track, pending.i, pending.at))
        entry.last = pending.at
      }
    }
    if (moves.length) this.target.movePositions(moves)
  }

  private move(id: string, track: Track, i: number, at: number) {
    return {
      id,
      time: this.wall(at),
      pose: {
        x: track.x[i]!,
        y: track.y[i]!,
        z: track.z[i]!,
        theta: track.theta[i] ?? null,
        floor: track.floor[i]!,
      },
    }
  }

  /** The browser time an instant of the past plays at. */
  private wall(past: number): number {
    return this.origin.wall + (past - this.origin.past) / this.speed
  }

  /** An entity as the engine takes it: its position stamped with the browser time it plays at. */
  private stamped(entity: LiveEntity, at: number): LiveEntity {
    return {
      ...entity,
      position: { ...entity.position, ts_source: new Date(this.wall(at)).toISOString() },
    }
  }

  private setState(state: ReplayState): void {
    if (state === this.stateNow) return
    this.stateNow = state
    this.listener.state?.(state)
  }
}
