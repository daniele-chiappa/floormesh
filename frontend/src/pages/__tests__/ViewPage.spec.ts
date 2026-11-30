import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import { ApiError } from '@/api/http'
import { fetchView, listViews, updateView } from '@/api/views'
import { setLocale } from '@/i18n'
import ViewPage from '@/pages/ViewPage.vue'
import ViewsPage from '@/pages/ViewsPage.vue'
import { useSession } from '@/stores/session'
import type { CurrentUser, ViewInfo } from '@floormesh/contracts'

vi.mock('@/api/views', () => ({
  fetchView: vi.fn<() => Promise<unknown>>(),
  fetchViewScene: vi.fn<() => Promise<unknown>>(),
  listViews: vi.fn<() => Promise<unknown>>(),
  updateView: vi.fn<() => Promise<unknown>>(),
}))
vi.mock('@/api/agent', () => ({ fetchViewAgentStatus: vi.fn<() => Promise<unknown>>() }))

const VIEW = {
  id: 'v1',
  slug: 'wallboard',
  title: 'Wallboard',
  visibility: 'public',
  access: 'admin',
  revision: 3,
  spec: {
    id: 'wallboard',
    title: 'Wallboard',
    maps: ['demo', 'yard'],
    floors: [],
    layers: { show: [], hide: [] },
    camera: null,
    mode: '2d',
    walls: null,
    filters: { kinds: [] },
    locations: null,
    search: null,
    agent: false,
    layout: { windows: [] },
    privacy: { persons: 'aggregated', min_count: 3 },
  },
  created_at: '2026-11-20T10:00:00Z',
  updated_at: '2026-11-20T10:00:00Z',
} as unknown as ViewInfo

/** What the map's windows would make of the default layout. */
let made = { windows: 3, people: 1 }

const LiveMapStub = {
  name: 'LiveMap',
  props: ['target'],
  methods: {
    layoutForView: () => ({
      layout: { windows: Array.from({ length: made.windows }, () => ({})) },
      people: made.people,
    }),
    resetLayout: () => undefined,
    openAgent: () => undefined,
  },
  template: '<div class="live-map-stub" />',
}

async function open(path = '/v/wallboard') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/v/:viewId', name: 'view', component: ViewPage },
      { path: '/views/:slug/edit', name: 'view-edit', component: { template: '<p />' } },
      { path: '/login', name: 'login', component: { template: '<p />' } },
    ],
  })
  await router.push(path)
  await router.isReady()
  const wrapper = mount(ViewPage, {
    global: { plugins: [router], stubs: { LiveMap: LiveMapStub } },
  })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  setActivePinia(createPinia())
  made = { windows: 3, people: 1 }
  vi.mocked(fetchView).mockResolvedValue(VIEW)
  vi.mocked(updateView).mockResolvedValue(VIEW)
})
afterEach(() => setLocale('en', false))

describe('the view page', () => {
  it('says who sees the view and what the person may do, and saves the default layout', async () => {
    const wrapper = await open()
    expect(wrapper.get('h1').text()).toBe('Wallboard')
    expect(wrapper.get('.meta').text()).toBe('Public · You manage it')
    expect(wrapper.get('button[name=layout-reset]').text()).toBe('Default layout')
    expect(wrapper.get('button[name=layout-save]').attributes('title')).toBe(
      'The view opens with these windows, for viewers without a layout of their own',
    )
    expect(wrapper.get('a.edit').text()).toBe('Edit and share')

    await wrapper.get('button[name=layout-save]').trigger('click')
    await flushPromises()
    expect(updateView).toHaveBeenCalledWith('wallboard', expect.anything(), 3)
    expect(wrapper.get('.layout-note').text()).toBe(
      'The view now opens with these 3 windows (not the 1 of people: they are never pinned).',
    )

    made = { windows: 1, people: 0 }
    await wrapper.get('button[name=layout-save]').trigger('click')
    await flushPromises()
    expect(wrapper.get('.layout-note').text()).toBe('The view now opens with this window.')

    vi.mocked(updateView).mockRejectedValueOnce(new Error('the view changed'))
    await wrapper.get('button[name=layout-save]').trigger('click')
    await flushPromises()
    expect(wrapper.get('.layout-note').text()).toBe('Not saved: the view changed')
  })

  it('says why a view does not open', async () => {
    vi.mocked(fetchView).mockRejectedValueOnce(new ApiError(404, 'not found'))
    expect((await open()).get('[role=alert]').text()).toBe(
      'This view does not exist, or you cannot see it.',
    )
    vi.mocked(fetchView).mockRejectedValueOnce(new ApiError(500, 'boom'))
    expect((await open()).get('[role=alert]').text()).toBe('Cannot open the view: boom')
    // Framed in a page FloorMesh does not trust, nobody signed in.
    expect((await open('/v/wallboard?embed=1')).get('[role=alert]').text()).toBe(
      'Open this view from a page FloorMesh trusts, or sign in.',
    )
  })

  it('speaks Italian', async () => {
    setLocale('it', false)
    const wrapper = await open()
    expect(wrapper.get('.meta').text()).toBe('Pubblica · La gestisci')
    expect(wrapper.get('button[name=layout-reset]').text()).toBe('Disposizione predefinita')
    expect(wrapper.get('button[name=layout-save]').text()).toBe(
      'Salva come disposizione predefinita',
    )
    expect(wrapper.get('a.edit').text()).toBe('Modifica e condividi')

    await wrapper.get('button[name=layout-save]').trigger('click')
    await flushPromises()
    expect(wrapper.get('.layout-note').text()).toBe(
      'Ora la vista si apre con queste 3 finestre (senza quelle delle persone, che non si fissano mai: 1).',
    )
    made = { windows: 1, people: 0 }
    await wrapper.get('button[name=layout-save]').trigger('click')
    await flushPromises()
    expect(wrapper.get('.layout-note').text()).toBe('Ora la vista si apre con questa finestra.')

    vi.mocked(fetchView).mockRejectedValueOnce(new ApiError(404, 'not found'))
    expect((await open()).get('[role=alert]').text()).toBe(
      'Questa vista non esiste, o non puoi vederla.',
    )
    expect((await open('/v/wallboard?embed=1')).get('[role=alert]').text()).toBe(
      'Apri questa vista da una pagina di cui FloorMesh si fida, oppure accedi.',
    )
  })
})

describe('the views', () => {
  async function list() {
    vi.mocked(listViews).mockResolvedValue([
      VIEW,
      { ...VIEW, slug: 'safety', title: 'Safety', visibility: 'workspace', access: 'read' },
    ])
    useSession().user = { can_create_views: true } as CurrentUser
    const wrapper = mount(ViewsPage, { global: { stubs: { RouterLink: RouterLinkStub } } })
    await flushPromises()
    return {
      wrapper,
      heads: wrapper.findAll('th').map((th) => th.text()),
      rows: wrapper.findAll('tbody tr').map((r) => r.findAll('td').map((d) => d.text())),
    }
  }

  it('say who sees each view, how it shows people and what the person may do', async () => {
    const { wrapper, heads, rows } = await list()
    expect(heads).toEqual(['View', 'Maps', 'People', 'Visibility', 'Your access', ''])
    expect(rows[0]).toEqual([
      'Wallboard · wallboard',
      'demo, yard',
      'aggregated',
      'Public',
      'You manage it',
      'Edit',
    ])
    expect(rows[1]!.slice(2)).toEqual(['aggregated', 'Everyone signed in', 'You read it', ''])
    expect(wrapper.get('button.primary').text()).toBe('New view')
  })

  it('speak Italian', async () => {
    setLocale('it', false)
    const { wrapper, heads, rows } = await list()
    expect(heads).toEqual(['Vista', 'Mappe', 'Persone', 'Visibilità', 'Il tuo accesso', ''])
    expect(rows[0]!.slice(2)).toEqual(['solo quante sono', 'Pubblica', 'La gestisci', 'Modifica'])
    expect(rows[1]!.slice(3, 5)).toEqual(['Tutti quelli che entrano', 'La leggi'])
    expect(wrapper.get('button.primary').text()).toBe('Nuova vista')

    vi.mocked(listViews).mockResolvedValue([])
    const empty = mount(ViewsPage, { global: { stubs: { RouterLink: RouterLinkStub } } })
    await flushPromises()
    expect(empty.get('tbody td').text()).toBe('Nessuna vista che puoi leggere.')
  })
})
