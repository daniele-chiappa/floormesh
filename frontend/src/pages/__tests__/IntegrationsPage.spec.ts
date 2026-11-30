import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { declarationsOf } from '@/__tests__/style-rules'
import { setLocale } from '@/i18n'
import IntegrationsPage from '../IntegrationsPage.vue'
import source from '../IntegrationsPage.vue?raw'

function json(body: unknown, init: ResponseInit = {}): Response {
  return Response.json(body, init)
}

describe('IntegrationsPage', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    setLocale('en', false)
  })

  it("tries the definition as written, with its parameters' samples", async () => {
    const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>((url) =>
      Promise.resolve(
        url === '/api/integrations'
          ? json([])
          : json({
              integration: 'bench-status',
              outcome: 'ok',
              status: 200,
              values: { state: 'testing' },
              error: null,
              duration_ms: 12.5,
              answer: { state: 'testing' },
            }),
      ),
    )
    vi.stubGlobal('fetch', fetch)
    const page = mount(IntegrationsPage)
    await flushPromises()

    await page
      .find('textarea')
      .setValue(
        (page.find('textarea').element as HTMLTextAreaElement).value.replace(
          '  - id: bench',
          '  - id: rack',
        ),
      )
    await page.find('input[name=param-rack]').setValue('42')
    await page.find('input[name=entity]').setValue('bench-07')
    await page.find('button[name=try]').trigger('click')
    await flushPromises()

    const [url, init] = fetch.mock.lastCall!
    expect(url).toBe('/api/integrations/try')
    const body = JSON.parse(init!.body as string) as {
      definition: { id: string }
      values: unknown
      entity: string
    }
    expect(body.definition.id).toBe('bench-status')
    // JSON when it reads as JSON; the sample of `bench`, no longer a parameter, stays unsent.
    expect(body.values).toEqual({ rack: 42 })
    expect(body.entity).toBe('bench-07')
    expect(page.find('.result').text()).toContain('ok · HTTP 200 · 12.5 ms')
    expect(page.find('.result dd').text()).toBe('"testing"')
  })

  it('says what stops a definition from being saved', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn<(url: string) => Promise<Response>>((url) =>
        Promise.resolve(
          url === '/api/integrations/check'
            ? json({ valid: false, problems: ['secrets.token: environment variable X not set'] })
            : json([]),
        ),
      ),
    )
    const page = mount(IntegrationsPage)
    await flushPromises()

    await page.find('button[name=save]').trigger('click')
    await flushPromises()

    expect(page.find('.problems').text()).toBe('secrets.token: environment variable X not set')
  })

  it('speaks Italian', async () => {
    setLocale('it', false)
    const saved = {
      definition: {
        id: 'bench-status',
        title: null,
        method: 'GET',
        url: 'https://bench-api.example.com/status',
        allowed_hosts: ['bench-api.example.com'],
        params: [],
      },
      revision: 3,
      created_at: '2026-11-26T08:00:00Z',
      updated_at: '2026-11-26T08:00:00Z',
    }
    const call = {
      at: '2026-11-26T09:00:00Z',
      by: 'admin',
      method: 'GET',
      target: 'https://bench-api.example.com/status',
      outcome: 'timed_out',
      status: null,
      duration_ms: 1500.5,
      error: null,
    }
    vi.stubGlobal(
      'fetch',
      vi.fn<(url: string) => Promise<Response>>((url) =>
        Promise.resolve(
          url === '/api/integrations'
            ? json([saved])
            : url === '/api/integrations/bench-status'
              ? json(saved, { headers: { ETag: '"3"' } })
              : url === '/api/integrations/bench-status/log'
                ? json([call])
                : json({
                    integration: 'bench-status',
                    outcome: 'failed',
                    status: 500,
                    values: {},
                    error: null,
                    duration_ms: 12.5,
                    answer: 'Internal Server Error',
                  }),
        ),
      ),
    )
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const page = mount(IntegrationsPage)
    await flushPromises()

    expect(page.get('h1').text()).toBe('Integrazioni')
    expect(page.get('button[name=new]').text()).toBe('Nuova integrazione')
    expect(page.get('h2').text()).toBe('Una nuova integrazione')
    expect(page.get('textarea').attributes('aria-label')).toBe("L'integrazione, in YAML")
    expect(page.get('input[name=entity]').attributes('placeholder')).toBe('nessuna')
    expect(page.get('label[title]').attributes('title')).toBe(
      "L'id di un'entità, per {entity.…} nei modelli",
    )

    await page.get('button[name=try]').trigger('click')
    await flushPromises()
    expect(page.get('.result p').text()).toBe('non riuscita · HTTP 500 · 12,5 ms')
    // The answer scrolls in its own box, which the keyboard reaches (WCAG 2.1.1).
    const answer = page.get('.result pre')
    expect([answer.attributes('tabindex'), answer.attributes('aria-label')]).toEqual([
      '0',
      'La risposta',
    ])

    await page.get('textarea').setValue('only words')
    await page.get('button[name=save]').trigger('click')
    await flushPromises()
    expect(page.get('.problems').text()).toBe('La definizione non si legge come un oggetto YAML.')

    await page.get('aside li button').trigger('click')
    await flushPromises()
    expect(page.findAll('.calls td').map((td) => td.text())).toEqual([
      expect.any(String),
      'admin',
      'GET https://bench-api.example.com/status',
      'tempo scaduto',
      '1500,5 ms',
      '',
    ])
    await page.get('button[name=delete]').trigger('click')
    expect(confirm).toHaveBeenCalledWith("Rimuovere l'integrazione bench-status?")
    confirm.mockRestore()
  })

  it('keeps its targets 24 px tall and fits a screen 320 px wide (WCAG 2.5.8, 1.4.10)', () => {
    expect(declarationsOf(source, 'button')['min-height']).toBe('24px')
    // As wide as their column, padding and border included.
    for (const wide of ['textarea', 'aside li button', '.samples input']) {
      expect({ [wide]: declarationsOf(source, wide)['box-sizing'] }).toEqual({
        [wide]: 'border-box',
      })
    }
    expect(declarationsOf(source, '.integrations')['overflow-wrap']).toBe('anywhere')
    expect(
      declarationsOf(source, '.integrations', '(max-width: 720px)')['grid-template-columns'],
    ).toBe('minmax(0, 1fr)')
    const narrow = (selector: string) => declarationsOf(source, selector, '(max-width: 480px)')
    expect(narrow('.samples')['flex-direction']).toBe('column')
    expect(narrow('.samples input').width).toBe('100%')
    expect(narrow('.calls').display).toBe('block')
    expect(narrow('.calls tr')).toMatchObject({ display: 'flex', 'flex-wrap': 'wrap' })
  })
})
