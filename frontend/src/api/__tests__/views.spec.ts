import { afterEach, describe, expect, it, vi } from 'vitest'

import { entityIdsOfMap } from '../views'

function view(slug: string, maps: string[]) {
  return { slug, spec: { maps } }
}

describe('entityIdsOfMap', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('gathers the entities of every view of the map, in one query', async () => {
    const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async (url) =>
      url === '/api/views'
        ? Response.json([
            view('doors', ['hall']), // doors only: no devices
            view('elsewhere', ['yard']),
            view('everything', ['hall', 'yard']),
          ])
        : Response.json({
            data: {
              v0: { live: { entities: [{ id: 'door-1' }] } },
              v1: { live: { entities: [{ id: 'door-1' }, { id: 'contact-1' }] } },
            },
          }),
    )
    vi.stubGlobal('fetch', fetch)

    expect(await entityIdsOfMap('hall')).toEqual(['contact-1', 'door-1'])
    expect(fetch).toHaveBeenCalledTimes(2)
    const body = JSON.parse(String(fetch.mock.calls[1]![1]!.body)) as {
      query: string
      variables: Record<string, string>
    }
    expect(body.variables).toEqual({ v0: 'doors', v1: 'everything' })
    expect(body.query).toContain('v1: view(slug: $v1)')
  })

  it('suggests nothing when no view shows the map', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json([view('elsewhere', ['yard'])])),
    )
    expect(await entityIdsOfMap('hall')).toEqual([])
  })
})
