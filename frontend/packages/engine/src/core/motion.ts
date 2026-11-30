/**
 * Smooth movement from positions that arrive at 1-10 Hz, drawn at 60 fps.
 *
 * Each entity keeps its last few positions, stamped with the source's time
 * (`ts_source`), and is drawn a little in the past (`delay`), interpolating
 * between the two positions around that moment. The source's clock need not
 * agree with the browser's: each entity estimates its own offset from the
 * earliest-arriving samples, so a device whose clock is off is still smooth.
 *
 * Between two positions on different floors (stairs, an elevator: ADR-0065) it moves on
 * the absolute height, when the floors' elevations are known: the pose is on the floor of
 * the position nearer in time, `z` above it.
 */

import { lerp, lerpAngle } from './coords'

export interface Pose {
  x: number
  y: number
  z: number
  /** Radians; `null` when the source does not report a heading. */
  theta: number | null
  floor: string
}

interface Sample {
  /** Source time, ms since the epoch. */
  t: number
  pose: Pose
}

export const DEFAULT_DELAY = 250

/** A floor's elevation, metres, when known. */
export type Elevations = (floor: string) => number | undefined
const MAX_SAMPLES = 8
const OFFSET_WINDOW = 20

export class MotionBuffer {
  private samples: Sample[] = []
  private offsets: number[] = []

  /** Add a position measured at `sourceTime`, received at `localTime` (both ms). Stale ones are ignored. */
  push(sourceTime: number, localTime: number, pose: Pose): boolean {
    const last = this.samples[this.samples.length - 1]
    if (last && sourceTime <= last.t) return false
    this.samples.push({ t: sourceTime, pose })
    if (this.samples.length > MAX_SAMPLES) this.samples.shift()
    this.offsets.push(localTime - sourceTime)
    if (this.offsets.length > OFFSET_WINDOW) this.offsets.shift()
    return true
  }

  /** Browser time minus source time, from the fastest recent sample. */
  get offset(): number {
    return this.offsets.length ? Math.min(...this.offsets) : 0
  }

  get latest(): Pose | null {
    return this.samples[this.samples.length - 1]?.pose ?? null
  }

  /** Where to draw the entity at browser time `localTime`. */
  at(localTime: number, delay = DEFAULT_DELAY, elevations?: Elevations): Pose | null {
    const samples = this.samples
    const first = samples[0]
    const last = samples[samples.length - 1]
    if (!first || !last) return null
    const t = localTime - this.offset - delay
    if (t <= first.t) return first.pose
    if (t >= last.t) return last.pose
    for (let i = samples.length - 1; i > 0; i--) {
      const before = samples[i - 1]!
      const after = samples[i]!
      if (t >= before.t) {
        const f = (t - before.t) / (after.t - before.t)
        if (before.pose.floor === after.pose.floor) return interpolate(before.pose, after.pose, f)
        return between(before.pose, after.pose, f, elevations)
      }
    }
    return last.pose
  }
}

/**
 * Between two poses on different floors: in plan as on one floor, on the floor of the one
 * nearer (`f` under or over a half), and on the absolute height when both elevations are
 * known; otherwise at the nearer one's `z`.
 */
export function between(a: Pose, b: Pose, f: number, elevations?: Elevations): Pose {
  const near = f < 0.5 ? a : b
  const pose = { ...interpolate(a, b, f), floor: near.floor, z: near.z }
  const [below, above] = [elevations?.(a.floor), elevations?.(b.floor)]
  if (below === undefined || above === undefined) return pose
  const height = lerp(below + a.z, above + b.z, f)
  return { ...pose, z: height - (near === a ? below : above) }
}

export function interpolate(a: Pose, b: Pose, f: number): Pose {
  return {
    x: lerp(a.x, b.x, f),
    y: lerp(a.y, b.y, f),
    z: lerp(a.z, b.z, f),
    theta: a.theta === null || b.theta === null ? b.theta : lerpAngle(a.theta, b.theta, f),
    floor: b.floor,
  }
}
