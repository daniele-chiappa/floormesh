/**
 * Where an entity has been lately, from the positions it was drawn at: each point on its
 * floor, `z` above it, so that a trail goes up the stairs it climbed (ADR-0065).
 */

export interface TrailPoint {
  t: number
  x: number
  y: number
  z: number
  floor: string
}

/** Metres an entity must move before a new trail point is kept. */
export const MIN_STEP = 0.05

/**
 * The points kept, oldest first, in typed arrays from `start` to `end`. Every trail
 * is read through several times a second to draw it, and points made one at a time
 * as objects end up all over the heap: walking through them is several times slower
 * than through numbers side by side.
 */
export class Trail {
  /** Site metres. */
  xs: Float64Array = new Float64Array(64)
  ys: Float64Array = new Float64Array(64)
  /** Metres above the point's floor. */
  zs: Float64Array = new Float64Array(64)
  /** Milliseconds. */
  ts: Float64Array = new Float64Array(64)
  /** The points' floors, as indices into `floorIds`. */
  fs: Uint16Array = new Uint16Array(64)
  readonly floorIds: string[] = []
  start = 0
  end = 0

  get length(): number {
    return this.end - this.start
  }

  /** Record the drawn position at `t` (ms), `z` above `floor`; keep only the last `seconds`.
   * A point on another floor is always kept. */
  record(t: number, x: number, y: number, seconds: number, z = 0, floor = ''): void {
    const last = this.end - 1
    let f = this.floorIds.indexOf(floor)
    if (f < 0) f = this.floorIds.push(floor) - 1
    if (
      this.end === this.start ||
      f !== this.fs[last] ||
      Math.hypot(x - this.xs[last]!, y - this.ys[last]!, z - this.zs[last]!) >= MIN_STEP
    ) {
      this.push(t, x, y, z, f)
    }
    const cutoff = t - seconds * 1000
    while (this.start < this.end - 1 && this.ts[this.start]! < cutoff) this.start++
    if (seconds <= 0) this.clear()
  }

  /** The points kept, as objects. */
  points(): TrailPoint[] {
    const points: TrailPoint[] = []
    for (let i = this.start; i < this.end; i++) {
      const floor = this.floorIds[this.fs[i]!]!
      points.push({ t: this.ts[i]!, x: this.xs[i]!, y: this.ys[i]!, z: this.zs[i]!, floor })
    }
    return points
  }

  clear(): void {
    this.start = 0
    this.end = 0
  }

  /** The floor of the point at index `i` (from `start` to `end`). */
  floorAt(i: number): string {
    return this.floorIds[this.fs[i]!]!
  }

  private push(t: number, x: number, y: number, z: number, f: number): void {
    if (this.end === this.xs.length) {
      // Full at the end: the points kept move to the front, with twice the room if they
      // fill more than half of it.
      const kept = this.end - this.start
      const size = kept * 2 > this.xs.length ? this.xs.length * 2 : this.xs.length
      this.xs = moved(this.xs, this.start, this.end, size)
      this.ys = moved(this.ys, this.start, this.end, size)
      this.zs = moved(this.zs, this.start, this.end, size)
      this.ts = moved(this.ts, this.start, this.end, size)
      this.fs = moved(this.fs, this.start, this.end, size)
      this.start = 0
      this.end = kept
    }
    this.xs[this.end] = x
    this.ys[this.end] = y
    this.zs[this.end] = z
    this.ts[this.end] = t
    this.fs[this.end] = f
    this.end++
  }
}

/** `values` from `start` to `end`, at the front of an array of `size`. */
function moved<T extends Float64Array | Uint16Array>(
  values: T,
  start: number,
  end: number,
  size: number,
): T {
  if (size === values.length) return values.copyWithin(0, start, end) as T
  const grown = new (values.constructor as new (size: number) => T)(size)
  grown.set(values.subarray(start, end))
  return grown
}
