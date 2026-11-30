import { describe, expect, it } from 'vitest'

import { AdaptiveResolution, BUDGET_MS, iconsFromAfar } from '../quality'

function run(adaptive: AdaptiveResolution, ms: number, frames: number): number {
  let ratio = adaptive.ratio
  for (let i = 0; i < frames; i++) ratio = adaptive.frame(ms)
  return ratio
}

describe('quality', () => {
  it('lowers the pixel ratio while frames are too slow, and raises it back when fast', () => {
    const adaptive = new AdaptiveResolution({ max: 2, min: 1, window: 10 })

    expect(run(adaptive, BUDGET_MS, 30)).toBe(2) // on budget: nothing changes
    expect(run(adaptive, BUDGET_MS * 2, 10)).toBe(1.75)
    expect(run(adaptive, BUDGET_MS * 2, 100)).toBe(1) // never below the minimum
    expect(run(adaptive, BUDGET_MS * 0.8, 50)).toBe(1) // in between: it stays
    expect(run(adaptive, BUDGET_MS * 0.3, 10)).toBe(1.25)
    expect(run(adaptive, BUDGET_MS * 0.3, 100)).toBe(2) // never above the screen's
  })

  it('switches to icons from afar, and back to models closer, with some room between', () => {
    expect(iconsFromAfar(2, false)).toBe(true)
    expect(iconsFromAfar(3.5, false)).toBe(false)
    expect(iconsFromAfar(3.5, true)).toBe(true) // stays icons until clearly closer
    expect(iconsFromAfar(5, true)).toBe(false)
  })
})
