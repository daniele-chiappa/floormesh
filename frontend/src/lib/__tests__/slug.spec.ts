import { describe, expect, it } from 'vitest'

import { freeSlug, SLUG, slugOf } from '@/lib/slug'

describe('an id from a title', () => {
  it('keeps letters and digits, in lower case, words joined by hyphens', () => {
    expect(slugOf('Magazzino Nord')).toBe('magazzino-nord')
    expect(slugOf('Hall A – Storage (2026)')).toBe('hall-a-storage-2026')
    expect(slugOf('  --Già fatto, perché? ')).toBe('gia-fatto-perche')
  })

  it('falls back when the title has nothing to make one of', () => {
    expect(slugOf('—')).toBe('map')
    expect(slugOf('倉庫', 'view')).toBe('view')
  })

  it('is short, never ends with a hyphen, and is what the server takes', () => {
    const long = slugOf('a very long title '.repeat(10))
    expect(long.length).toBeLessThanOrEqual(64)
    expect(long.endsWith('-')).toBe(false)
    for (const title of ['Magazzino Nord', 'Ü-Bahn 3', '42']) expect(slugOf(title)).toMatch(SLUG)
  })

  it('takes the first number free when the id is taken', () => {
    expect(freeSlug('hall', new Set())).toBe('hall')
    expect(freeSlug('hall', new Set(['hall', 'hall-2']))).toBe('hall-3')
    const taken = slugOf('x'.repeat(80))
    expect(freeSlug(taken, new Set([taken])).length).toBeLessThanOrEqual(64)
  })
})
