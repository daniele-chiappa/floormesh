/**
 * Keeping the frame rate (ADR-0019): the pixel ratio follows the frame times,
 * and far away the models give way to their flat icons.
 */

/** A frame budget: 60 fps. */
export const BUDGET_MS = 1000 / 60

export interface AdaptiveOptions {
  /** The best pixel ratio (the screen's). */
  max: number
  /** The lowest it may go. */
  min?: number
  /** Frames averaged before deciding. */
  window?: number
}

/**
 * Lowers the pixel ratio by steps when frames take longer than 1.25 budgets
 * on average, and raises it back when they take less than 0.6 of one: the
 * gap between the two keeps it from swinging.
 */
export class AdaptiveResolution {
  private samples: number[] = []
  private current: number
  private readonly min: number
  private readonly max: number
  private readonly size: number

  constructor(options: AdaptiveOptions) {
    this.max = options.max
    this.min = Math.min(options.min ?? 1, options.max)
    this.size = options.window ?? 60
    this.current = options.max
  }

  get ratio(): number {
    return this.current
  }

  /** One frame took `ms`; returns the pixel ratio to draw the next ones with. */
  frame(ms: number): number {
    this.samples.push(ms)
    if (this.samples.length < this.size) return this.current
    const average = this.samples.reduce((a, b) => a + b, 0) / this.samples.length
    this.samples = []
    const step = 0.25
    if (average > BUDGET_MS * 1.25 && this.current > this.min) {
      this.current = Math.max(this.min, round(this.current - step))
    } else if (average < BUDGET_MS * 0.6 && this.current < this.max) {
      this.current = Math.min(this.max, round(this.current + step))
    }
    return this.current
  }
}

function round(value: number): number {
  return Math.round(value * 100) / 100
}

/** Pixels per metre below which models give way to their icons, and above which they return. */
export const LOD_FAR = 3
export const LOD_NEAR = 4

/** Whether to draw flat icons instead of models, at `scale` pixels per metre (with hysteresis). */
export function iconsFromAfar(scale: number, now: boolean): boolean {
  return now ? scale < LOD_NEAR : scale < LOD_FAR
}
