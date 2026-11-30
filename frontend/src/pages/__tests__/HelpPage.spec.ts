import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import { setLocale } from '@/i18n'

import HelpPage from '../HelpPage.vue'

const VIEWS = `# Maps, views and share links

Views are saved ([maps.md](maps.md)); see [the code](../backend/floormesh/views.py).

## Who sees a view

Teams.

## Share links

A link, as [ADR-0035](adr/0035-embedding.md) says.
`

function serve(url: string): Response {
  if (url.endsWith('/api/help'))
    return Response.json({
      guides: [
        { name: 'maps', title: 'Maps', kind: 'guide' },
        { name: 'views', title: 'Maps, views and share links', kind: 'guide' },
        { name: 'adr/0035-embedding', title: 'ADR-0035: Embedding', kind: 'decision' },
      ],
    })
  if (url.endsWith('/api/help/views'))
    return Response.json({
      name: 'views',
      title: 'Maps, views and share links',
      kind: 'guide',
      markdown: VIEWS,
    })
  if (url.endsWith('/api/help/maps'))
    return Response.json({
      name: 'maps',
      title: 'Maps',
      kind: 'guide',
      markdown: '# Maps\n\nFloors.\n',
    })
  return Response.json({ detail: 'no guide' }, { status: 404 })
}

async function page(path: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/help/:guide*', name: 'help', component: HelpPage }],
  })
  await router.push(path)
  const wrapper = mount(HelpPage, { attachTo: document.body, global: { plugins: [router] } })
  await flushPromises()
  return { wrapper, router }
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.stubGlobal(
    'fetch',
    vi.fn<(url: string) => Promise<Response>>((url) => Promise.resolve(serve(url))),
  )
  Element.prototype.scrollIntoView = vi.fn<() => void>()
})
afterEach(() => {
  vi.unstubAllGlobals()
  setLocale('en', false)
  document.body.innerHTML = ''
})

describe('the help', () => {
  it('lists the guides, then the decisions apart', async () => {
    const { wrapper } = await page('/help')
    expect(wrapper.get('h1').text()).toBe('Guides')
    expect(wrapper.findAll('[data-guides] a').map((a) => [a.text(), a.attributes('href')])).toEqual(
      [
        ['Maps', '/help/maps'],
        ['Maps, views and share links', '/help/views'],
      ],
    )
    expect(wrapper.findAll('[data-decisions] a').map((a) => a.attributes('href'))).toEqual([
      '/help/adr/0035-embedding',
    ])
    expect(wrapper.find('[data-in-english]').exists()).toBe(false)
  })

  it('shows a guide at the section its address names, its links kept in the help', async () => {
    const { wrapper, router } = await page('/help/views#share-links')
    const article = wrapper.get('article[data-guide=views]')
    expect(article.attributes('lang')).toBe('en')
    const section = wrapper.get('h2#share-links')
    expect(section.element.scrollIntoView).toHaveBeenCalled()
    expect(document.activeElement).toBe(section.element)
    expect(wrapper.findAll('nav a').map((a) => a.text())).toEqual([
      'Who sees a view',
      'Share links',
    ])
    expect(article.findAll('a').map((a) => a.attributes('href'))).toEqual([
      '/help/maps',
      '/help/adr/0035-embedding',
    ])
    expect(article.get('.unlinked').text()).toBe('the code')

    await article.get('a[href="/help/maps"]').trigger('click', { button: 0 })
    await flushPromises()
    expect(router.currentRoute.value.fullPath).toBe('/help/maps')
    expect(wrapper.get('article[data-guide=maps] h1').text()).toBe('Maps')
  })

  it('says when a guide is not there', async () => {
    const { wrapper } = await page('/help/nothing')
    expect(wrapper.get('[role=alert]').text()).toBe('There is no guide nothing.')
  })

  it('speaks Italian around guides in English', async () => {
    setLocale('it', false)
    const { wrapper } = await page('/help')
    expect(wrapper.get('h1').text()).toBe('Guide')
    expect(wrapper.get('[data-in-english]').text()).toBe('Le guide sono in inglese.')
    expect(wrapper.get('summary').text()).toBe('Decisioni')
    expect(wrapper.get('[data-guides] a').attributes('lang')).toBe('en')
  })
})
