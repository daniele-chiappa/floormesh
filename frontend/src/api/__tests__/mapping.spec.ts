import { afterEach, describe, expect, it, vi } from 'vitest'

import { draftJourney } from '../mapping'

describe('the editor’s journeys (ADR-0065)', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('ask the draft for one, between floors, leaving out what it says; none is null', async () => {
    const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () =>
      Response.json({ detail: 'no way between these points' }, { status: 404 }),
    )
    vi.stubGlobal('fetch', fetch)

    const found = await draftJourney(
      'tower',
      { floor: 'F1', x: 18, y: 2 },
      { floor: 'F0', x: 1, y: 11 },
      ['stairs', 'elevators'],
    )

    expect(found).toBeNull()
    const url = new URL(fetch.mock.calls[0]![0], 'http://localhost')
    expect(url.pathname).toBe('/api/maps/tower/route')
    expect(url.searchParams.get('from')).toBe('F1:18,2')
    expect(url.searchParams.get('to')).toBe('F0:1,11')
    expect(url.searchParams.get('version')).toBe('draft')
    expect(url.searchParams.getAll('avoid')).toEqual(['stairs', 'elevators'])
  })
})
