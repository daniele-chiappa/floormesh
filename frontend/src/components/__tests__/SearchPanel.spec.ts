import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { SearchHit, SearchResults } from '@floormesh/contracts'
import { declarationsOf } from '@/__tests__/style-rules'
import { setLocale } from '@/i18n'
import SearchPanel from '../SearchPanel.vue'
import source from '../SearchPanel.vue?raw'

function hit(provider: SearchHit['provider'], label: string, extra: Partial<SearchHit> = {}) {
  return {
    provider,
    label,
    detail: null,
    map: provider === 'entities' ? null : 'hall',
    floor: 'B1',
    code: provider === 'entities' ? null : label,
    entity: provider === 'entities' ? label : null,
    ...extra,
  } satisfies SearchHit
}

const FOUND: SearchResults = {
  query: 'a-1',
  hits: [
    hit('locations', 'A-11', { detail: 'A · bay 1, level 1, slot 1' }),
    hit('articles', 'SKU-7', { code: 'A-11', detail: '12 pc' }),
    hit('articles', 'SKU-7', { code: 'A-21', floor: 'B2' }),
    hit('articles', 'SKU-70', { code: 'A-22' }),
    hit('entities', 'agv-a1', { detail: 'agv · moving' }),
  ],
  more: ['locations'],
  problems: ['articles: the integration wms-find timed out'],
}

function mountPanel(answer: SearchResults = FOUND) {
  const fetch = vi.fn<(url: string) => Promise<Response>>(async () => Response.json(answer))
  vi.stubGlobal('fetch', fetch)
  const wrapper = mount(SearchPanel, {
    props: {
      target: { view: 'stock' },
      search: { entities: true, locations: true, articles: null },
      wait: 0,
    },
  })
  return { wrapper, fetch }
}

async function type(wrapper: ReturnType<typeof mountPanel>['wrapper'], text: string) {
  await wrapper.get('input[name=search]').setValue(text)
  await new Promise((resolve) => setTimeout(resolve, 0))
  await flushPromises()
}

describe('the search panel', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    setLocale('en', false)
  })

  it('asks the view as one types, and lists what it found by provider', async () => {
    const { wrapper, fetch } = mountPanel()
    expect(wrapper.get('input').attributes('placeholder')).toBe('Location code, id or name…')
    await type(wrapper, ' a-1 ')

    expect(fetch.mock.calls.map(([url]) => url)).toEqual(['/api/views/stock/search?q=a-1&limit=20'])
    const sections = wrapper.findAll('section').map((s) => s.attributes('data-provider'))
    expect(sections).toEqual(['locations', 'articles', 'entities'])
    expect(wrapper.get('[data-provider=locations]').text()).toContain('type more of the code')
    const articles = wrapper.findAll('[data-article]')
    expect(articles.map((a) => a.attributes('data-article'))).toEqual(['SKU-7', 'SKU-70'])
    expect(articles[0]!.text()).toContain('in 2 locations')
    expect(wrapper.get('[role=alert]').text()).toContain('timed out')
  })

  it('shows one hit, or every location holding an article', async () => {
    const { wrapper } = mountPanel()
    await type(wrapper, 'a-1')

    await wrapper.get('[data-provider=locations] button').trigger('click')
    await wrapper.get('[data-article=SKU-7] button[name=show-all]').trigger('click')
    await wrapper.get('[data-entity=agv-a1] button').trigger('click')
    const emitted = wrapper.emitted<[SearchHit[]]>('show')!
    const shown = emitted.map(([hits]) => hits.map((h) => h.code ?? h.entity))
    expect(shown).toEqual([['A-11'], ['A-11', 'A-21'], ['agv-a1']])
    expect(wrapper.find('[data-article=SKU-70] button[name=show-all]').exists()).toBe(false)
  })

  it('says when nothing is found, and forgets results when cleared', async () => {
    const { wrapper } = mountPanel({ query: 'zz', hits: [], more: [], problems: [] })
    await type(wrapper, 'zz')
    expect(wrapper.get('[data-nothing]').text()).toContain('Nothing found for “zz”')
    await type(wrapper, '')
    expect(wrapper.find('[data-nothing]').exists()).toBe(false)
  })

  it('speaks Italian', async () => {
    setLocale('it', false)
    const { wrapper } = mountPanel()
    const input = wrapper.get('input')
    expect(input.attributes('placeholder')).toBe('Codice ubicazione, id o nome…')
    expect(input.attributes('aria-label')).toBe('Cerca nella vista')
    await type(wrapper, 'a-1')

    expect(wrapper.findAll('h4').map((h) => h.text())).toEqual([
      'Ubicazioni',
      'Articoli',
      'Sulla mappa',
    ])
    expect(wrapper.get('[data-provider=locations]').text()).toContain(
      'Ce ne sono altre: scrivi più caratteri del codice.',
    )
    const [sku7, sku70] = wrapper.findAll('[data-article]')
    expect(sku7!.text()).toContain('in 2 ubicazioni')
    expect(sku7!.get('button[name=show-all]').text()).toBe('Mostra tutte')
    expect(sku70!.text()).toContain('in 1 ubicazione')

    const empty = mountPanel({ query: 'zz', hits: [], more: [], problems: [] }).wrapper
    await type(empty, 'zz')
    expect(empty.get('[data-nothing]').text()).toBe('Nessun risultato per «zz».')
  })
})

describe('a hit', () => {
  it('is a target of 24 px at least', () => {
    expect(declarationsOf(source, '.hit')['min-height']).toBe('24px')
  })
})
