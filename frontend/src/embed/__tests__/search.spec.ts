import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { SearchHit, SearchResults } from '@floormesh/contracts'
import { configure } from '../connection'
import '../index'
import type { FloorMeshMap } from '../map'
import { WAIT_MS, type FloorMeshSearch } from '../search'

const FLOORMESH = 'https://floormesh.example.com'

function hit(provider: SearchHit['provider'], label: string, extra: Partial<SearchHit> = {}) {
  const located = provider !== 'entities'
  return {
    provider,
    label,
    detail: null,
    map: located ? 'hall' : null,
    floor: 'B1',
    code: located ? label : null,
    entity: located ? null : label,
    ...extra,
  } satisfies SearchHit
}

const FOUND: SearchResults = {
  query: 'a',
  hits: [
    hit('locations', 'A-11', { detail: 'A · bay 1, level 1, slot 1' }),
    hit('articles', 'SKU-7', { code: 'A-11' }),
    hit('articles', 'SKU-7', { code: 'A-21' }),
    hit('entities', 'agv-a1', { detail: 'agv · moving' }),
  ],
  more: [],
  problems: ['articles: the integration wms-find timed out'],
}

function element<T extends HTMLElement>(name: string, attributes: Record<string, string>): T {
  const created = document.createElement(name) as T
  for (const [key, value] of Object.entries(attributes)) created.setAttribute(key, value)
  document.body.append(created)
  return created
}

function buttons(search: FloorMeshSearch): HTMLButtonElement[] {
  return [...search.shadowRoot!.querySelectorAll('button')]
}

describe('<floormesh-search>', () => {
  let fetch: ReturnType<typeof vi.fn<(url: string) => Promise<Response>>>

  beforeEach(() => {
    vi.useFakeTimers()
    configure({ server: FLOORMESH })
    fetch = vi.fn<(url: string) => Promise<Response>>(async () => Response.json(FOUND))
    vi.stubGlobal('fetch', fetch)
  })
  afterEach(() => {
    document.body.innerHTML = ''
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('searches the view as one types, and lists what it found', async () => {
    const search = element<FloorMeshSearch>('floormesh-search', { view: 'stock' })
    const results = vi.fn<(event: Event) => void>()
    search.addEventListener('floormesh-search-results', results)
    const input = search.shadowRoot!.querySelector('input')!
    input.value = 'a-1'
    input.dispatchEvent(new Event('input'))
    await vi.advanceTimersByTimeAsync(WAIT_MS)

    expect(fetch).toHaveBeenCalledOnce()
    expect(fetch.mock.calls[0]![0]).toBe(`${FLOORMESH}/api/views/stock/search?q=a-1`)
    const text = search.shadowRoot!.textContent!
    for (const part of ['Locations', 'Articles', 'On the map', 'timed out', 'SKU-7 in 2']) {
      expect(text).toContain(part)
    }
    expect(buttons(search).map((b) => b.textContent)).toEqual([
      'A-11',
      'Show all',
      'A-11',
      'A-21',
      'agv-a1',
    ])
    expect((results.mock.calls[0]![0] as CustomEvent).detail.results).toEqual(FOUND)
  })

  it('shows what is picked on the map of the same view', async () => {
    const map = element<FloorMeshMap>('floormesh-map', { view: 'stock' })
    const highlight = vi.spyOn(map, 'highlight').mockImplementation(() => {})
    const select = vi.spyOn(map, 'select').mockImplementation(() => {})
    const search = element<FloorMeshSearch>('floormesh-search', { view: 'stock' })
    const picked = vi.fn<(event: Event) => void>()
    search.addEventListener('floormesh-search-select', picked)
    await search.search('a')

    const [location, all, , , entity] = buttons(search)
    location!.click()
    all!.click()
    entity!.click()
    expect(highlight.mock.calls.map(([subject]) => subject)).toEqual([
      { locations: [{ map: 'hall', code: 'A-11', floor: 'B1' }] },
      {
        locations: [
          { map: 'hall', code: 'A-11', floor: 'B1' },
          { map: 'hall', code: 'A-21', floor: 'B1' },
        ],
      },
    ])
    expect(select).toHaveBeenCalledExactlyOnceWith('agv-a1')
    expect(picked).toHaveBeenCalledTimes(3)
  })

  it('says what is missing or wrong', async () => {
    const search = element<FloorMeshSearch>('floormesh-search', {})
    expect(await search.search('a')).toBeNull()
    expect(search.shadowRoot!.textContent).toContain('Which view?')

    search.setAttribute('view', 'stock')
    fetch.mockResolvedValueOnce(Response.json({ detail: 'not found' }, { status: 404 }))
    expect(await search.search('a')).toBeNull()
    expect(search.shadowRoot!.textContent).toContain('not found')

    fetch.mockResolvedValueOnce(Response.json({ query: 'zz', hits: [], more: [], problems: [] }))
    await search.search('zz')
    expect(search.shadowRoot!.textContent).toContain('Nothing found for “zz”')
  })
})
