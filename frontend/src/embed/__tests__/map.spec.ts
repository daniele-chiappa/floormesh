import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { configure } from '../connection'
import '../index'
import type { FloorMeshMap } from '../map'

const FLOORMESH = 'https://floormesh.example.com'

function frameOf(map: FloorMeshMap): HTMLIFrameElement {
  return map.shadowRoot!.querySelector('iframe')!
}

/** A message from the framed view (or from somewhere else). */
function fromView(map: FloorMeshMap, data: object, origin = FLOORMESH, source?: Window): void {
  const event = new MessageEvent('message', {
    data: { v: 1, ...data },
    origin,
    source: source ?? frameOf(map).contentWindow,
  })
  window.dispatchEvent(event)
}

async function mapOf(attributes: Record<string, string>): Promise<FloorMeshMap> {
  const map = document.createElement('floormesh-map') as FloorMeshMap
  for (const [name, value] of Object.entries(attributes)) map.setAttribute(name, value)
  document.body.append(map)
  await vi.advanceTimersByTimeAsync(1)
  return map
}

describe('<floormesh-map>', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    configure({ server: FLOORMESH, token: () => 'eyJ.a.b' })
  })
  afterEach(() => {
    document.body.innerHTML = ''
    vi.useRealTimers()
  })

  it('frames the view, signs the page in once when it asks, and tells it to use that session', async () => {
    const exchanged = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(() =>
      Promise.resolve(
        Response.json({
          user: { username: 'ada' },
          expires_at: new Date(Date.now() + 10 * 60_000).toISOString(),
          renewed: false,
        }),
      ),
    )
    vi.stubGlobal('fetch', exchanged)
    const map = await mapOf({ view: 'logistics-agv' })
    const told = vi.spyOn(frameOf(map).contentWindow!, 'postMessage')

    expect(frameOf(map).src).toBe(`${FLOORMESH}/v/logistics-agv?embed=1&lang=en`)
    expect(frameOf(map).referrerPolicy).toBe('origin')
    fromView(map, { type: 'floormesh:auth-required' })
    await vi.advanceTimersByTimeAsync(1)
    fromView(map, { type: 'floormesh:auth-required' }) // asked again: the same session
    await vi.advanceTimersByTimeAsync(1)

    expect(exchanged).toHaveBeenCalledOnce()
    const [url, init] = exchanged.mock.calls[0]!
    expect(url).toBe(`${FLOORMESH}/api/auth/token-exchange`)
    expect((init!.headers as Record<string, string>).Authorization).toBe('Bearer eyJ.a.b')
    expect(told).toHaveBeenCalledWith({ type: 'floormesh:session', v: 1 }, FLOORMESH)
    expect(told.mock.calls.some(([m]) => (m as { type: string }).type === 'floormesh:token')).toBe(
      false,
    )
    vi.unstubAllGlobals()
  })

  it('says so when the token is refused', async () => {
    vi.stubGlobal('fetch', () =>
      Promise.resolve(
        Response.json({ detail: 'the token was exchanged already' }, { status: 401 }),
      ),
    )
    const map = await mapOf({ view: 'logistics-agv' })
    const failed = vi.fn<(event: Event) => void>()
    map.addEventListener('floormesh-error', failed)
    fromView(map, { type: 'floormesh:auth-required' })
    await vi.advanceTimersByTimeAsync(1)
    expect((failed.mock.calls[0]![0] as CustomEvent).detail).toMatchObject({
      code: 'token_refused',
      message: 'the token was exchanged already',
    })
    vi.unstubAllGlobals()
  })

  it('keeps commands until the view is ready, its attributes first', async () => {
    const map = await mapOf({ view: 'logistics-agv', follow: 'agv-02' })
    const told = vi.spyOn(frameOf(map).contentWindow!, 'postMessage')
    const ready = vi.fn<(event: Event) => void>()
    map.addEventListener('floormesh-ready', ready)

    map.highlight({ entity: 'agv-03' }, { color: '#e5534b' })
    expect(told).not.toHaveBeenCalled()
    fromView(map, { type: 'floormesh:ready', view: 'logistics-agv' })
    map.fit()

    expect(told.mock.calls.map(([message]) => message)).toEqual([
      { type: 'floormesh:follow', v: 1, entity: 'agv-02' },
      {
        type: 'floormesh:highlight',
        v: 1,
        entity: 'agv-03',
        place: null,
        locations: null,
        duration_ms: 5000,
        color: '#e5534b',
      },
      { type: 'floormesh:fit', v: 1 },
    ])
    expect(ready).toHaveBeenCalledOnce()
    map.setAttribute('select', 'agv-01')
    expect(told).toHaveBeenLastCalledWith(
      { type: 'floormesh:select', v: 1, entity: 'agv-01', open: true },
      FLOORMESH,
    )
  })

  it('asks the view to draw its walls as the attribute or the host says, a mode or nothing', async () => {
    const map = await mapOf({ view: 'plant', walls: 'low' })
    const told = vi.spyOn(frameOf(map).contentWindow!, 'postMessage')

    fromView(map, { type: 'floormesh:ready', view: 'plant' })
    map.setAttribute('walls', 'sideways') // no mode: nothing to tell
    map.setWalls('high')

    expect(told.mock.calls.map(([message]) => message)).toEqual([
      { type: 'floormesh:walls', v: 1, mode: 'low' },
      { type: 'floormesh:walls', v: 1, mode: 'high' },
    ])
  })

  it("tells the page what happens on the map, and ignores other windows' messages", async () => {
    const map = await mapOf({ view: 'logistics-agv' })
    const picks: unknown[] = []
    map.addEventListener('floormesh-pick', (event) => picks.push((event as CustomEvent).detail))

    fromView(map, { type: 'floormesh:pick', entity: 'agv-01', link: null })
    fromView(map, { type: 'floormesh:pick', entity: 'evil', link: null }, 'https://evil.example')
    fromView(map, { type: 'floormesh:pick', entity: 'other', link: null }, FLOORMESH, window)

    expect(picks).toEqual([{ type: 'floormesh:pick', v: 1, entity: 'agv-01', link: null }])
  })

  it('asks the view to search, rings locations, and tells of what was found', async () => {
    const map = await mapOf({ view: 'stock' })
    const told = vi.spyOn(frameOf(map).contentWindow!, 'postMessage')
    const found = vi.fn<(event: Event) => void>()
    map.addEventListener('floormesh-search-results', found)
    fromView(map, { type: 'floormesh:ready', view: 'stock' })

    map.search('SKU-7')
    map.search('A-1', { show: false })
    map.highlight({ locations: [{ code: 'A-1' }, { code: 'B-2', map: 'hall', floor: 'B1' }] })
    expect(told.mock.calls.map(([message]) => message)).toEqual([
      { type: 'floormesh:search', v: 1, query: 'SKU-7', show: true },
      { type: 'floormesh:search', v: 1, query: 'A-1', show: false },
      {
        type: 'floormesh:highlight',
        v: 1,
        entity: null,
        place: null,
        locations: [
          { code: 'A-1', map: null, floor: null },
          { code: 'B-2', map: 'hall', floor: 'B1' },
        ],
        duration_ms: 5000,
        color: null,
      },
    ])
    const results = { query: 'SKU-7', hits: [], more: [], problems: [] }
    fromView(map, { type: 'floormesh:search-results', results })
    expect((found.mock.calls[0]![0] as CustomEvent).detail.results).toEqual(results)
  })

  it('opens the view again when FloorMesh is configured anew', async () => {
    const map = await mapOf({ view: 'logistics-agv' })
    configure({ server: 'https://maps.example.com/' })
    await vi.advanceTimersByTimeAsync(1)
    expect(frameOf(map).src).toBe('https://maps.example.com/v/logistics-agv?embed=1&lang=en')
  })

  it("opens the view in its page's language", async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.resolve(Response.json({}))),
    )
    const map = await mapOf({ view: 'logistics-agv', lang: 'it-IT' })
    expect(frameOf(map).src).toBe(`${FLOORMESH}/v/logistics-agv?embed=1&lang=it`)
    map.setAttribute('lang', 'en')
    await vi.advanceTimersByTimeAsync(1)
    expect(frameOf(map).src).toBe(`${FLOORMESH}/v/logistics-agv?embed=1&lang=en`)
  })
})
