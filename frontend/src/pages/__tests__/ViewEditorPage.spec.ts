import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import { setLocale } from '@/i18n'
import ViewEditorPage from '@/pages/ViewEditorPage.vue'
import { useSession } from '@/stores/session'
import type { CurrentUser, ViewSpec } from '@floormesh/contracts'

const editor = {
  id: '1',
  username: 'editor',
  display_name: 'Editor',
  is_admin: false,
  can_create_views: true,
  teams: [],
} as unknown as CurrentUser

const MAPS = [
  { slug: 'hall', title: 'Hall', published: { number: 2, status: 'published', floors: ['g'] } },
  { slug: 'sketch', title: 'Sketch', published: null },
]
const WIDGETS = [
  { id: 'agv-generic', name: 'AGV', kind: 'agv', type: 'entity' },
  { id: 'forklift', name: 'Forklift', kind: 'forklift', type: 'entity' },
  { id: 'ethernet-cable', name: 'Cable', kind: 'ethernet', type: 'link' },
]
const SCENE = {
  schema_version: 1,
  site: 'hall',
  floor: { id: 'g', name: 'Ground floor', elevation: 0 },
  bounds: { min: [0, 0], max: [10, 10] },
  north: null,
  primitives: [
    ['w1', 'walls', 'wall', null],
    ['a1', 'anchors', 'anchor', null],
    ['picking', 'zone:picking', 'zone', 'Picking'],
  ].map(([id, layer, kind, name]) => ({
    id,
    floor: 'g',
    layer,
    kind,
    tags: [],
    properties: name ? { name } : {},
    type: 'polygon',
    shape: [],
    holes: [],
  })),
}

interface Call {
  method: string
  url: string
  body: unknown
}

/** The server: its maps, widgets, views and a floor's scene, and what it was asked. */
function serve(views: { slug: string; spec?: Partial<ViewSpec> }[] = []) {
  const calls: Call[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      const body = typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body
      calls.push({ method, url, body })
      if (url === '/api/maps') return Response.json(MAPS)
      if (url === '/api/widgets/catalog')
        return Response.json({ can_manage: false, widgets: WIDGETS })
      if (url === '/api/views' && method === 'GET') return Response.json(views)
      if (url.startsWith('/api/maps/hall/floors/g/scene')) return Response.json(SCENE)
      if (url.startsWith('/api/views/check')) return Response.json({ problems: [] })
      if (url.startsWith('/api/views') && method === 'POST')
        return Response.json({ slug: body.id, spec: body, revision: 1 }, { status: 201 })
      if (url === '/api/views/robots/teams')
        return Response.json({
          teams: [
            { name: 'Production', access: 'read', every: false, members: 3 },
            { name: 'Viewers', access: 'read', every: true, members: 1 },
          ],
        })
      const view = views.find((v) => url === `/api/views/${v.slug}`)
      if (view)
        return Response.json({
          slug: view.slug,
          title: view.spec?.title,
          spec: view.spec,
          revision: 3,
          access: 'write',
          visibility: 'private',
        })
      return Response.json({}, { status: 404 })
    }),
  )
  return calls
}

async function page(path = '/views/new') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/views/new', name: 'view-new', component: { template: '<p />' } },
      { path: '/views/:slug/edit', name: 'view-edit', component: { template: '<p />' } },
      { path: '/views', name: 'views', component: { template: '<p />' } },
      { path: '/v/:viewId', name: 'view', component: { template: '<p />' } },
      { path: '/maps/new', name: 'map-new', component: { template: '<p />' } },
    ],
  })
  useSession().user = editor
  await router.push(path)
  const wrapper = mount(ViewEditorPage, {
    attachTo: document.body,
    global: { plugins: [router], stubs: { ScenePreview: true, ShareLinks: true } },
  })
  await flushPromises()
  return { wrapper, router }
}

beforeEach(() => setActivePinia(createPinia()))
afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
  setLocale('en', false)
  document.body.innerHTML = ''
})

describe('a new view', () => {
  it('makes its address from the title, and offers only published maps', async () => {
    serve([{ slug: 'forklifts' }])
    const { wrapper } = await page()
    expect(wrapper.find('.address').exists()).toBe(false) // until it has a title
    await wrapper.get('input[name=title]').setValue('Forklifts')
    expect(wrapper.get('.address code').text()).toBe('/v/forklifts-2')
    await wrapper.get('input[name=title]').setValue('New')
    expect(wrapper.get('.address code').text()).toBe('/v/new-2') // the page's own address

    expect(wrapper.find('input[name=map-hall]').exists()).toBe(true)
    expect(wrapper.find('input[name=map-sketch]').exists()).toBe(false)
    expect(wrapper.get('details.unpublished').text()).toContain('one map not published yet')
    expect(wrapper.get('details.unpublished').text()).toContain('Sketch')

    await wrapper.get('button[name=change-id]').trigger('click')
    await wrapper.get('input[name=id]').setValue('Forklifts!')
    expect(wrapper.get('#id-problems').text()).toContain('lower-case letters')
    await wrapper.get('input[name=title]').setValue('Carts')
    expect((wrapper.get('input[name=id]').element as HTMLInputElement).value).toBe('Forklifts!')
  })

  it('says who sees it and how it shows people in words, counting only those it shows', async () => {
    serve()
    const { wrapper } = await page()
    const persons = wrapper.findAll('input[name=persons]')
    expect(
      persons.map((p) => p.element.closest('label')!.querySelector('.name')!.textContent),
    ).toEqual(['Do not show them', 'Without names', 'Only how many', 'With names'])
    expect(wrapper.find('input[name=min-count]').exists()).toBe(true)
    await wrapper.get('input[name=persons][value=hidden]').setValue(true)
    expect(wrapper.find('input[name=min-count]').exists()).toBe(false)
    expect(wrapper.findAll('input[name=visibility]')).toHaveLength(3)
  })

  it('says a problem next to its field once written there, or on saving', async () => {
    const calls = serve()
    const { wrapper } = await page()
    expect(wrapper.find('.problems-at').exists()).toBe(false)
    expect(wrapper.find('.problems.general').exists()).toBe(false)

    await wrapper.get('button[name=save]').trigger('click')
    await flushPromises()
    expect(wrapper.get('#title-problems').text()).toBe('Give it a title.')
    expect(wrapper.get('#maps-problems').text()).toBe('Choose at least one map.')
    expect(document.activeElement?.getAttribute('name')).toBe('title')
    expect(calls.some((c) => c.method === 'POST' && c.url.startsWith('/api/views?'))).toBe(false)
    expect(calls.some((c) => c.method === 'POST' && c.url === '/api/views')).toBe(false)

    await wrapper.get('input[name=title]').setValue('Forklifts')
    expect(wrapper.find('#title-problems').exists()).toBe(false)
  })

  it("picks kinds from the widget library, zones and layers from its maps' scenes", async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    const calls = serve()
    const { wrapper } = await page()
    await wrapper.get('input[name=title]').setValue('Robots in picking')
    await wrapper.get('input[name=map-hall]').setValue(true)
    await flushPromises()

    const kinds = wrapper.findAll('input[name=kind]')
    expect(kinds.map((k) => (k.element as HTMLInputElement).value)).toEqual(['agv', 'forklift'])
    await wrapper.get('input[name=kind][value=agv]').setValue(true)
    expect(wrapper.findAll('input[name=zone]')).toHaveLength(1)
    expect(wrapper.get('input[name=zone]').element.closest('label')!.textContent).toContain(
      'Picking',
    )
    await wrapper.get('input[name=zone][value=picking]').setValue(true)
    const layers = wrapper.findAll('input[name=layer]')
    expect(layers.map((l) => (l.element as HTMLInputElement).value)).toEqual([
      'anchors',
      'walls',
      'zone:picking',
    ])
    expect(layers.every((l) => (l.element as HTMLInputElement).checked)).toBe(true)
    await wrapper.get('input[name=layer][value=anchors]').setValue(false)
    expect(wrapper.get('[data-section=layers] .said').text()).toBe('one hidden')
    expect(wrapper.get('[data-section=entities] .said').text()).toBe('AGV · in one zone')

    await wrapper.get('button[name=save]').trigger('click')
    await flushPromises()
    const created = calls.find((c) => c.method === 'POST' && /^\/api\/views(\?|$)/.test(c.url))!
    const spec = created.body as ViewSpec
    expect(spec.id).toBe('robots-in-picking')
    expect(spec.maps).toEqual(['hall'])
    expect(spec.filters.kinds).toEqual(['agv'])
    expect(spec.filters.zones).toEqual(['picking'])
    expect(spec.layers).toEqual({ show: [], hide: ['anchors'] })
  })
})

describe('a view edited', () => {
  it('keeps under Advanced what the lists do not offer, and its id', async () => {
    serve([
      {
        slug: 'robots',
        spec: {
          id: 'robots',
          title: 'Robots',
          maps: ['hall'],
          floors: [],
          mode: '2d',
          camera: null,
          walls: { mode: 'cut', locked: false, plinth: 0.3 },
          layers: { show: [], hide: ['zone:*'] },
          filters: { kinds: ['agv', 'robot'], tags_any: ['line-3'], where: null, zones: [] },
          widget_overrides: {},
          links: { show: [], hide: [] },
          privacy: { persons: 'hidden', min_count: 3 },
          locations: false,
          search: { entities: true, locations: false, articles: null },
          replay: false,
          agent: true,
          agent_actions: true,
          layout: null,
          visibility: 'workspace',
        } as unknown as ViewSpec,
      },
    ])
    const { wrapper } = await page('/views/robots/edit')
    expect(wrapper.get('h1').text()).toBe('Edit Robots')
    expect(wrapper.find('input[name=id]').exists()).toBe(false)
    expect(wrapper.find('button[name=change-id]').exists()).toBe(false)
    expect((wrapper.get('input[name=kind][value=agv]').element as HTMLInputElement).checked).toBe(
      true,
    )
    expect((wrapper.get('input[name=kinds]').element as HTMLInputElement).value).toBe('robot')
    expect((wrapper.get('input[name=tags]').element as HTMLInputElement).value).toBe('line-3')
    const picking = wrapper.get('input[name=layer][value="zone:picking"]')
    expect((picking.element as HTMLInputElement).disabled).toBe(true) // hidden by `zone:*`
    expect((wrapper.get('input[name=hide]').element as HTMLInputElement).value).toBe('zone:*')
    expect(wrapper.get('[data-section=layers] details.advanced').attributes('open')).toBeDefined()
  })
})

describe('the view editor in Italian', () => {
  it('speaks Italian', async () => {
    setLocale('it', false)
    serve()
    const { wrapper } = await page()
    expect(wrapper.get('h1').text()).toBe('Nuova vista')
    expect(wrapper.text()).toContain('Chi la vede')
    expect(wrapper.text()).toContain('Solo quante sono')
    expect(wrapper.text()).toContain('Contale solo dove sono almeno')
    expect(wrapper.get('button[name=save]').text()).toBe('Crea la vista')
    expect(wrapper.get('[data-section=opening] .said').text()).toBe('2D · tutto il piano')
  })
})

describe('who sees a view being changed', () => {
  it('names its teams, how they see it and how many they are', async () => {
    serve([
      {
        slug: 'robots',
        spec: {
          id: 'robots',
          title: 'Robots',
          maps: ['hall'],
          floors: [],
          mode: '2d',
          camera: null,
          walls: { mode: 'cut', locked: false, plinth: 0.3 },
          layers: { show: [], hide: [] },
          filters: { kinds: [], tags_any: [], where: null, zones: [] },
          widget_overrides: {},
          links: { show: [], hide: [] },
          privacy: { persons: 'hidden', min_count: 3 },
          locations: false,
          search: { entities: true, locations: false, articles: null },
          replay: false,
          agent: false,
          agent_actions: false,
          layout: null,
          visibility: 'private',
        } as unknown as ViewSpec,
      },
    ])
    const { wrapper } = await page('/views/robots/edit')
    const teams = wrapper.findAll('[data-who] li')
    expect(teams.map((li) => li.text().replace(/\s+/g, ' '))).toEqual([
      'Production reads it (3 people)',
      'Viewers reads it (every view, one person)',
    ])
    expect(wrapper.get('[data-who]').text()).toContain('2 teams see it now:')
    expect(wrapper.get('[data-who]').text()).toContain('An administrator gives access')
    setLocale('it', false)
    await flushPromises()
    expect(wrapper.get('[data-who] li').text().replace(/\s+/g, ' ')).toBe(
      'Production la legge (3 persone)',
    )
  })
})
