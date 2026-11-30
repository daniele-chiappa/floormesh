import { afterEach, describe, expect, it, vi } from 'vitest'

import { setLocale } from '@/i18n'
import { fetchHealth } from '../health'

describe('the health check', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    setLocale('en', false)
  })

  it("says why it failed, in the person's language", async () => {
    vi.stubGlobal('fetch', () => Promise.resolve(new Response(null, { status: 502 })))
    await expect(fetchHealth()).rejects.toThrow('Health check failed with HTTP 502')
    setLocale('it', false)
    await expect(fetchHealth()).rejects.toThrow(
      'Controllo dello stato di salute non riuscito: HTTP 502',
    )
  })
})
