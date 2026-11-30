import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { hostOrigin, onHost, parseHostMessage, signInThroughHost } from '../embed'

const INTRANET = 'https://intranet.example.com'

/** A page framing this one: a real window, so that messages can come from it. */
function framedBy(referrer: string): Window {
  const frame = document.createElement('iframe')
  document.body.append(frame)
  const parent = frame.contentWindow!
  Object.defineProperty(window, 'parent', { value: parent, configurable: true })
  Object.defineProperty(document, 'referrer', { value: referrer, configurable: true })
  return parent
}

function from(source: Window, origin: string, data: unknown): void {
  window.dispatchEvent(new MessageEvent('message', { data, origin, source }))
}

describe('the embedded client and its host', () => {
  beforeEach(() => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] }))
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    Object.defineProperty(window, 'parent', { value: window, configurable: true })
    Object.defineProperty(document, 'referrer', { value: '', configurable: true })
    document.body.innerHTML = ''
  })

  it('has a host only when framed by a trusted origin', () => {
    expect(hostOrigin([INTRANET])).toBeNull() // not framed
    framedBy(`${INTRANET}/portal`)
    expect(hostOrigin([INTRANET])).toBe(INTRANET)
    expect(hostOrigin(['https://other.example.com'])).toBeNull()
  })

  it('takes messages from its parent at that origin only', () => {
    const parent = framedBy(`${INTRANET}/portal`)
    const heard = vi.fn<(message: unknown) => void>()
    const stop = onHost(INTRANET, heard)
    const token = { type: 'floormesh:token', v: 1, token: 'eyJ.a.b' }
    from(parent, 'https://evil.example', token)
    from(window, INTRANET, token) // not the parent
    from(parent, INTRANET, { type: 'floormesh:token', v: 2, token: 'x' }) // another version
    from(parent, INTRANET, token)
    stop()
    from(parent, INTRANET, token)
    expect(heard).toHaveBeenCalledTimes(1)
  })

  it('asks for a token, exchanges it, and asks for a newer one before the session ends', async () => {
    const parent = framedBy(`${INTRANET}/portal`)
    const told = vi.spyOn(parent, 'postMessage')
    const expires = new Date(Date.now() + 10 * 60_000).toISOString()
    const fetch = vi.fn<() => Promise<Response>>(() =>
      Promise.resolve(
        Response.json({ user: { username: 'ada' }, expires_at: expires, renewed: false }),
      ),
    )
    vi.stubGlobal('fetch', fetch)
    const signedIn = vi.fn<(session: unknown) => void>()

    const stop = signInThroughHost(INTRANET, signedIn)
    expect(told).toHaveBeenLastCalledWith({ type: 'floormesh:auth-required', v: 1 }, INTRANET)
    from(parent, INTRANET, { type: 'floormesh:token', v: 1, token: 'eyJ.a.b' })
    await flushPromises()

    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('/api/auth/token-exchange')
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer eyJ.a.b')
    expect(signedIn).toHaveBeenCalledOnce()
    vi.advanceTimersByTime(8 * 60_000 - 1_000)
    expect(told).toHaveBeenCalledTimes(1)
    vi.advanceTimersByTime(2_000) // two minutes before the end
    expect(told).toHaveBeenLastCalledWith(
      { type: 'floormesh:token-expiring', expires_at: expires, v: 1 },
      INTRANET,
    )
    stop()
  })

  it('tells the host when its token is refused', async () => {
    const parent = framedBy(`${INTRANET}/portal`)
    const told = vi.spyOn(parent, 'postMessage')
    vi.stubGlobal('fetch', () =>
      Promise.resolve(Response.json({ detail: 'token refused' }, { status: 401 })),
    )
    const stop = signInThroughHost(INTRANET, vi.fn())
    from(parent, INTRANET, { type: 'floormesh:token', v: 1, token: 'eyJ.a.b' })
    await flushPromises()
    expect(told).toHaveBeenLastCalledWith(
      { type: 'floormesh:error', code: 'token_refused', message: 'token refused', v: 1 },
      INTRANET,
    )
    stop()
  })

  it("uses the host page's session when the host signed in itself, and never exchanges", async () => {
    const parent = framedBy(`${INTRANET}/portal`)
    const told = vi.spyOn(parent, 'postMessage')
    const fetch = vi.fn<(url: string) => Promise<Response>>(() =>
      Promise.resolve(Response.json({ user: { username: 'ada' } })),
    )
    vi.stubGlobal('fetch', fetch)
    const signedIn = vi.fn<(session: unknown) => void>()

    const stop = signInThroughHost(INTRANET, signedIn)
    from(parent, INTRANET, { type: 'floormesh:session', v: 1 })
    await flushPromises()

    expect(fetch.mock.calls.map(([url]) => url)).toEqual(['/api/auth/session'])
    expect(signedIn).toHaveBeenCalledExactlyOnceWith(null)
    vi.advanceTimersByTime(60 * 60_000)
    expect(told).toHaveBeenCalledTimes(1) // asked once; the host renews its session
    stop()
  })

  it('tells the host when its session does not reach the view', async () => {
    const parent = framedBy(`${INTRANET}/portal`)
    const told = vi.spyOn(parent, 'postMessage')
    vi.stubGlobal('fetch', () =>
      Promise.resolve(Response.json({ detail: 'not signed in' }, { status: 401 })),
    )
    const signedIn = vi.fn<(session: unknown) => void>()
    const stop = signInThroughHost(INTRANET, signedIn)
    from(parent, INTRANET, { type: 'floormesh:session', v: 1 })
    await flushPromises()
    expect(signedIn).not.toHaveBeenCalled()
    expect(told).toHaveBeenLastCalledWith(
      expect.objectContaining({ type: 'floormesh:error', code: 'not_signed_in', v: 1 }),
      INTRANET,
    )
    stop()
  })

  it('checks the host messages and fills in their defaults', () => {
    const v = 1
    expect(parseHostMessage({ type: 'floormesh:select', v, entity: 'agv-1' })).toEqual({
      type: 'floormesh:select',
      v,
      entity: 'agv-1',
      open: true,
    })
    expect(parseHostMessage({ type: 'floormesh:select', v })).toBeNull() // no entity
    expect(parseHostMessage({ type: 'floormesh:select', v, entity: null, open: 'no' })).toBeNull()
    expect(parseHostMessage({ type: 'floormesh:follow', v, entity: null })).toEqual({
      type: 'floormesh:follow',
      v,
      entity: null,
    })
    expect(parseHostMessage({ type: 'floormesh:highlight', v, entity: 'agv-1' })).toEqual({
      type: 'floormesh:highlight',
      v,
      entity: 'agv-1',
      place: null,
      locations: null,
      duration_ms: 5000,
      color: null,
    })
    const place = { id: 'bay-3', floor: 'ground' }
    expect(
      parseHostMessage({ type: 'floormesh:highlight', v, place, duration_ms: 3_600_000 }),
    ).toEqual({
      type: 'floormesh:highlight',
      v,
      entity: null,
      place,
      locations: null,
      duration_ms: 600_000,
      color: null,
    })
    expect(
      parseHostMessage({ type: 'floormesh:highlight', v, entity: 'a', color: '#E5534B' }),
    ).toMatchObject({ color: '#e5534b' })
    expect(
      parseHostMessage({ type: 'floormesh:highlight', v, entity: 'a', color: 'red' }),
    ).toBeNull()
    expect(parseHostMessage({ type: 'floormesh:highlight', v })).toBeNull() // neither
    expect(parseHostMessage({ type: 'floormesh:highlight', v, entity: 'a', place })).toBeNull()
    expect(parseHostMessage({ type: 'floormesh:open-window', v, tool: 'alarms' })).toEqual({
      type: 'floormesh:open-window',
      v,
      tool: 'alarms',
      entity: null,
      template: 'popup',
    })
    expect(parseHostMessage({ type: 'floormesh:open-window', v, tool: 'heatmap' })).toBeNull()
    expect(
      parseHostMessage({ type: 'floormesh:open-window', v, entity: 'sw-1', template: 'ports' }),
    ).toEqual({ type: 'floormesh:open-window', v, tool: null, entity: 'sw-1', template: 'ports' })
    const slots = [{ code: 'A-1' }, { code: 'B-2', map: 'hall', floor: 'B1' }]
    expect(parseHostMessage({ type: 'floormesh:highlight', v, locations: slots })).toMatchObject({
      entity: null,
      place: null,
      locations: [
        { code: 'A-1', map: null, floor: null },
        { code: 'B-2', map: 'hall', floor: 'B1' },
      ],
    })
    for (const locations of [[], [{ code: '' }], [{ code: 'A', map: 3 }], 'A-1']) {
      expect(parseHostMessage({ type: 'floormesh:highlight', v, locations })).toBeNull()
    }
    expect(
      parseHostMessage({ type: 'floormesh:highlight', v, entity: 'a', locations: slots }),
    ).toBeNull()
    expect(parseHostMessage({ type: 'floormesh:search', v, query: ' SKU-7 ' })).toEqual({
      type: 'floormesh:search',
      v,
      query: 'SKU-7',
      show: true,
    })
    expect(parseHostMessage({ type: 'floormesh:search', v, query: '  ' })).toBeNull()
    expect(parseHostMessage({ type: 'floormesh:search', v, query: 'x'.repeat(65) })).toBeNull()
    expect(parseHostMessage({ type: 'floormesh:search', v, query: 'a', show: 'no' })).toBeNull()
    expect(parseHostMessage({ type: 'floormesh:open-window', v, tool: 'search' })).toMatchObject({
      tool: 'search',
    })
    expect(parseHostMessage({ type: 'floormesh:fit', v })).toEqual({ type: 'floormesh:fit', v })
    expect(parseHostMessage({ type: 'floormesh:walls', v, mode: 'low' })).toEqual({
      type: 'floormesh:walls',
      v,
      mode: 'low',
    })
    expect(parseHostMessage({ type: 'floormesh:walls', v, mode: 'none' })).toBeNull()
    expect(parseHostMessage({ type: 'floormesh:walls', v })).toBeNull()
    expect(parseHostMessage({ type: 'floormesh:dance', v })).toBeNull()
    expect(parseHostMessage({ type: 'floormesh:fit', v: 2 })).toBeNull()
    expect(parseHostMessage('floormesh:fit')).toBeNull()
  })

  it('tells of the version 1 messages that are not right', () => {
    const parent = framedBy(`${INTRANET}/portal`)
    const heard = vi.fn<(message: unknown) => void>()
    const invalid = vi.fn<(type: string) => void>()
    const stop = onHost(INTRANET, heard, invalid)
    from(parent, INTRANET, { type: 'floormesh:follow', v: 1 }) // no entity
    from(parent, INTRANET, { type: 'floormesh:follow', v: 2 }) // another version: ignored
    from(parent, INTRANET, { type: 'webpack:ok', v: 1 }) // not FloorMesh's
    from(parent, INTRANET, { type: 'floormesh:fit', v: 1 })
    stop()
    expect(heard).toHaveBeenCalledOnce()
    expect(invalid).toHaveBeenCalledExactlyOnceWith('floormesh:follow')
  })
})
