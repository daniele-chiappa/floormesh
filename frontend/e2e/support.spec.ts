// The suite's own helpers that need no browser.
import { expect, test } from '@playwright/test'

import { breakAhead, type Break } from './support'

const MINUTE = 60_000
const at = (hh: number, mm: number) => Date.UTC(2026, 10, 16, hh, mm)
const BREAKS: Break[] = [
  { id: 'break', start: at(17, 0), end: at(17, 15) },
  { id: 'break', start: at(9, 0), end: at(9, 15) },
]

test.describe('the suite’s helpers', () => {
  test('a test waits out a break it would run into, the one on or the next to begin', () => {
    expect(breakAhead(BREAKS, at(8, 50), 6 * MINUTE)).toBeUndefined() // over before it
    expect(breakAhead(BREAKS, at(8, 55), 6 * MINUTE)?.start).toBe(at(9, 0)) // begins in it
    expect(breakAhead(BREAKS, at(9, 10), 6 * MINUTE)?.end).toBe(at(9, 15)) // on
    expect(breakAhead(BREAKS, at(9, 15), 6 * MINUTE)).toBeUndefined() // just over
    expect(breakAhead(BREAKS, at(16, 53), 8 * MINUTE)?.start).toBe(at(17, 0)) // the next
    expect(breakAhead([], at(9, 5), 6 * MINUTE)).toBeUndefined() // no calendar
  })

  test('a shift beginning is waited out like a break, of no length', () => {
    const begins: Break[] = [{ id: 'night begins', start: at(21, 0), end: at(21, 0) }]
    expect(breakAhead(begins, at(20, 58), 6 * MINUTE)?.id).toBe('night begins') // across it
    expect(breakAhead(begins, at(20, 50), 6 * MINUTE)).toBeUndefined() // over before it
    expect(breakAhead(begins, at(21, 0), 6 * MINUTE)).toBeUndefined() // in the new one
  })
})
