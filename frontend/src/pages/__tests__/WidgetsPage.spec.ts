import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import { setLocale } from '@/i18n'
import WidgetsPage from '@/pages/WidgetsPage.vue'
import type {
  WidgetCatalog,
  WidgetInfo,
  WidgetUsage,
  WidgetVersionInfo,
} from '@floormesh/contracts'

/** An AGV's widget, replacing the system one: a state, an event, moved by hand. */
function agv(): WidgetInfo {
  const match = { kind: 'agv', tags_any: [], where: null }
  const look = { view2d: null, view3d: null, line: null, templates: null }
  return {
    id: 'agv',
    version: '0.1.0',
    name: 'AGV',
    match,
    parts: ['body'],
    spec: {
      id: 'agv',
      type: 'entity',
      version: '0.1.0',
      name: 'AGV',
      match,
      attributes_schema: {},
      parts: ['body'],
      base: {
        view2d: {
          icon: 'icon.svg',
          size: [1.2, 0.8],
          rotate: true,
          trail: null,
          opacity: null,
          badge: null,
          size_from: null,
          route_from: null,
        },
        view3d: null,
        templates: { popup: 'popup.html' },
        line: null,
        parts: { body: { color: '#888888', effect: null } },
      },
      states: [
        {
          ...look,
          id: 'error',
          priority: 10,
          when: "status == 'error'",
          severity: null,
          parts: { body: { color: '#e24b4a', effect: 'pulse' } },
          view2d: {
            icon: null,
            size: null,
            rotate: null,
            trail: null,
            opacity: 0.5,
            badge: null,
            size_from: null,
            route_from: null,
          },
        },
      ],
      events: [
        {
          ...look,
          parts: null,
          id: 'zone.entered#0',
          on: 'zone.entered',
          when: null,
          duration: 'until_cleared',
          until: 'zone.exited',
          auto_open: 'popup',
          severity: null,
        },
      ],
      relations: [],
      endpoints: [],
      history: null,
      actions: [],
      metrics: [],
      totals: [],
      meter: null,
      aas: null,
      station: null,
      presence: null,
      probes: [],
      oee: null,
      interaction: {
        draggable: true,
        rotatable: true,
        snap: 0.5,
        within: ['aisle', 'dock'],
        floors: ['g'],
        create: false,
      },
    },
    meshes: {},
    assets: {},
  } as unknown as WidgetInfo
}

const CATALOG: WidgetCatalog = {
  can_manage: true,
  widgets: [
    {
      id: 'agv',
      name: 'AGV',
      kind: 'agv',
      type: 'entity',
      system: true,
      custom: true,
      published: 2,
      draft: 3,
      updated_at: null,
    },
  ],
}

const USAGE: WidgetUsage = {
  maps: [
    { map: 'plant', floors: ['g', '1'], fixtures: 1 },
    { map: 'hall', floors: ['g'], fixtures: 3 },
  ],
  views: ['ops'],
  entities: 2,
  hidden: 1,
}

const version = (number: number, status: string): WidgetVersionInfo => ({
  number,
  status,
  revision: 1,
  created_at: '2026-11-20T10:00:00Z',
  published_at: status === 'draft' ? null : '2026-11-20T10:00:00Z',
})

/** The server: the widget above, and what it was asked. */
function serve() {
  const calls: string[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      calls.push(`${method} ${url}`)
      if (url === '/api/widgets') return Response.json([agv()])
      if (url === '/api/widgets/catalog') return Response.json(CATALOG)
      if (url === '/api/widgets/agv/usage') return Response.json(USAGE)
      if (url === '/api/widgets/agv/versions') {
        return Response.json([version(1, 'archived'), version(2, 'published'), version(3, 'draft')])
      }
      if (url === '/api/widgets/agv/draft') return Response.json({ problems: [] })
      return Response.json({})
    }),
  )
  return calls
}

async function page() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: ['/widgets', '/widgets/:id/edit', '/maps/:slug', '/v/:id'].map((path) => ({
      path,
      component: { template: '<p />' },
    })),
  })
  await router.push('/widgets')
  const wrapper = mount(WidgetsPage, { global: { plugins: [router] } })
  await flushPromises()
  return wrapper
}

const usage = (wrapper: Awaited<ReturnType<typeof page>>) =>
  wrapper.findAll('.usage li').map((li) => li.text())

afterEach(() => {
  setLocale('en', false)
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('the widget catalog', () => {
  it('says what a widget draws and where it is used, in English as before', async () => {
    serve()
    const wrapper = await page()
    const detail = wrapper.get('section.detail')

    expect(detail.get('header .muted').text()).toBe('agv · version 0.1.0 · published v2 · draft v3')
    expect(wrapper.get('.origin').text()).toBe(
      'Defined here, replacing the system widget of the same id',
    )
    expect(detail.text()).toContain('Draws kind agv.')
    expect(detail.text()).toContain('Size 1.2 × 0.8 m · turns with its heading')
    expect(detail.text()).toContain('body: #e24b4a pulse, opacity 0.5')
    expect(detail.text()).toContain('until zone.exited')
    expect(wrapper.get('.interaction').text()).toBe(
      'People with entities:move may drag them, turn them, only in zones of type aisle or dock, only on floor g, on a 0.5 m grid.',
    )
    expect(usage(wrapper)).toEqual([
      'Map plant: 1 fixture on g, 1',
      'Map hall: 3 fixtures on g',
      'View ops',
      '2 live entities drawn now',
      'and 1 map or view you cannot see',
    ])
    expect(wrapper.get('.usage a').attributes('href')).toBe('/maps/plant')
    expect(wrapper.get('li[data-widget=agv] .badge').text()).toBe('replaces system')
  })

  it('tells what an action did', async () => {
    const calls = serve()
    const wrapper = await page()
    await wrapper.get('[data-version="1"] button').trigger('click')
    await flushPromises()

    expect(calls).toContain('POST /api/widgets/agv/rollback')
    expect(wrapper.get('.notice').text()).toBe('agv is back to version 1.')
  })

  it('speaks Italian, with plurals', async () => {
    setLocale('it', false)
    serve()
    const wrapper = await page()
    const detail = wrapper.get('section.detail')

    expect(wrapper.get('h1').text()).toBe('Widget')
    expect(detail.get('header .muted').text()).toBe(
      'agv · versione 0.1.0 · v2 pubblicata · bozza v3',
    )
    expect(wrapper.get('.origin').text()).toBe(
      'Definito qui, al posto del widget di sistema con lo stesso id',
    )
    expect(detail.text()).toContain('Disegna le entità di tipo agv.')
    expect(detail.text()).toContain('Dimensioni 1,2 × 0,8 m · ruota secondo la sua direzione')
    expect(detail.text()).toContain('opacità 0,5')
    expect(detail.text()).toContain('fino a zone.exited')
    expect(wrapper.get('.interaction').text()).toBe(
      'Chi ha il permesso entities:move può trascinarle, ruotarle, solo in zone di tipo aisle o dock, solo sul piano g, su una griglia di 0,5 m.',
    )
    expect(usage(wrapper)).toEqual([
      'Mappa plant: 1 oggetto su g, 1',
      'Mappa hall: 3 oggetti su g',
      'Vista ops',
      '2 entità dal vivo disegnate ora',
      'e 1 mappa o vista che non puoi vedere',
    ])
    expect(wrapper.findAll('.actions button').map((b) => b.text())).toEqual([
      'Pubblica la bozza',
      'Clona',
      'Elimina',
    ])
    expect(wrapper.get('[data-version="1"]').text()).toContain('archiviata')
    expect(wrapper.get('[data-version="1"] button').text()).toBe('Pubblica di nuovo')
    expect(wrapper.findAll('li[data-widget=agv] .badge').map((b) => b.text())).toEqual([
      'sostituisce quello di sistema',
      'bozza',
    ])

    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await wrapper.get('.actions button.danger').trigger('click')
    expect(confirm).toHaveBeenCalledWith(
      'Eliminare la tua versione di agv? Torna il widget di sistema.',
    )
  })
})
