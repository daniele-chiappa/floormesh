import { afterEach, describe, expect, it, vi } from 'vitest'

import { addFloor, floorsOf, nextFloorId, proposedElevation } from '@/lib/floors'

const manifest = {
  floors: [
    { id: 'hall-1', name: 'First', elevation: 4, sources: [{ file: 'sketch/hall-1.geojson' }] },
    { id: 'hall-g', name: 'Ground', elevation: 0, height: 4, sources: [{ file: 'maps/a.dxf' }] },
  ],
}

afterEach(() => vi.unstubAllGlobals())

describe("a draft's floors", () => {
  it('are listed from the lowest, with their sources', () => {
    expect(floorsOf(manifest)).toEqual([
      { id: 'hall-g', name: 'Ground', elevation: 0, height: 4, sources: ['maps/a.dxf'] },
      {
        id: 'hall-1',
        name: 'First',
        elevation: 4,
        height: null,
        sources: ['sketch/hall-1.geojson'],
      },
    ])
    expect(floorsOf(null)).toEqual([])
  })

  it('get a new one named after the map, right above the top one', () => {
    expect(nextFloorId('hall', ['hall-g', 'hall-1'])).toBe('hall-2')
    expect(proposedElevation(floorsOf(manifest))).toBe(7) // 4 + a storey of 3 m
    expect(proposedElevation([])).toBe(0)
  })

  it('add one in the draft, its floor as large as the lowest one', async () => {
    const calls: { method: string; url: string; body: string }[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push({ method: init?.method ?? 'GET', url, body: String(init?.body ?? '') })
        if (url.endsWith('/draft/floors')) return Response.json({ draft: { etag: 'e2' } })
        if (url.includes('/scene'))
          return Response.json({ bounds: { min: [10, 5], max: [40, 25] } })
        return Response.json({ etag: 'e3' })
      }),
    )

    const added = await addFloor('hall', floorsOf(manifest), { name: 'Roof', elevation: 7 }, 'e1')

    expect(added.floor).toBe('hall-2')
    expect(added.draft.etag).toBe('e3')
    expect(JSON.parse(calls[0]!.body)).toEqual({
      add: [{ id: 'hall-2', name: 'Roof', elevation: 7 }],
    })
    expect(calls[1]!.url).toContain('/floors/hall-g/scene')
    const sketch = calls[calls.length - 1]!
    expect(sketch.url).toBe('/api/maps/hall/draft/floors/hall-2/sketch')
    expect(JSON.parse(sketch.body).features[0].geometry.coordinates[0]).toEqual([
      [10, 5],
      [40, 5],
      [40, 25],
      [10, 25],
      [10, 5],
    ])
  })
})
