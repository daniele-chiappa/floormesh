import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, CSRF_HEADER, http } from '../http'

describe('http', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('sends JSON with the CSRF header', async () => {
    const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(() =>
      Promise.resolve(Response.json({ ok: true })),
    )
    vi.stubGlobal('fetch', fetch)

    expect(await http.post('/api/x', { a: 1 })).toEqual({ ok: true })
    const [url, init] = fetch.mock.calls[0]! as [string, RequestInit]
    expect(url).toBe('/api/x')
    expect(init.body).toBe('{"a":1}')
    expect((init.headers as Record<string, string>)[CSRF_HEADER]).toBe('1')
  })

  it('keeps extra headers on requests without a body', async () => {
    const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(() =>
      Promise.resolve(Response.json({})),
    )
    vi.stubGlobal('fetch', fetch)

    await http.get('/api/share/t/floors/A1/scene.json', { 'X-Share-Password': 'pw' })
    const headers = fetch.mock.calls[0]![1]!.headers as Record<string, string>
    expect(headers['X-Share-Password']).toBe('pw')
    expect(headers[CSRF_HEADER]).toBe('1')
  })

  it('turns error responses into ApiError with the detail', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        Promise.resolve(
          Response.json(
            { detail: 'this link is password protected', password_required: true },
            { status: 401 },
          ),
        ),
      ),
    )

    const error = await http.get('/api/share/x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      status: 401,
      message: 'this link is password protected',
      passwordRequired: true,
    })
  })
})
