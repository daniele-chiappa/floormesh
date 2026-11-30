import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

import HomePage from '../HomePage.vue'

function mockFetch(response: Response | Error): void {
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string) => {
      if (url !== '/health') return Promise.resolve(new Response(null, { status: 401 }))
      return response instanceof Error ? Promise.reject(response) : Promise.resolve(response)
    }),
  )
}

const mountHome = () => mount(HomePage, { global: { stubs: { RouterLink: RouterLinkStub } } })

describe('HomePage', () => {
  beforeEach(() => setActivePinia(createPinia()))
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('shows the backend version when the health check succeeds', async () => {
    mockFetch(Response.json({ status: 'ok', version: '1.2.3' }))

    const wrapper = mountHome()
    await flushPromises()

    expect(wrapper.get('[role="status"]').text()).toBe('Server online · v1.2.3')
  })

  it('reports an unreachable backend on HTTP errors', async () => {
    mockFetch(new Response(null, { status: 502 }))

    const wrapper = mountHome()
    await flushPromises()

    expect(wrapper.get('[role="status"]').text()).toContain('HTTP 502')
  })
})

describe('HomePage when signed in', () => {
  beforeEach(() => setActivePinia(createPinia()))
  afterEach(() => vi.unstubAllGlobals())

  it('lists the views the user can read', async () => {
    const view = {
      slug: 'wallboard',
      title: 'Plant wallboard',
      visibility: 'public',
      access: 'read',
    }
    const me = {
      id: '1',
      username: 'viewer',
      display_name: 'Viewer',
      email: null,
      is_admin: false,
      can_create_maps: false,
      can_create_views: false,
      teams: [],
    }
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) =>
        Promise.resolve(
          url === '/health'
            ? Response.json({ status: 'ok', version: '1' })
            : url === '/api/auth/session'
              ? Response.json({ user: me })
              : url === '/api/views'
                ? Response.json([view])
                : url === '/api/maps'
                  ? Response.json([])
                  : Response.json({ login_field: 'username', providers: ['local'] }),
        ),
      ),
    )

    const wrapper = mountHome()
    await flushPromises()

    expect(wrapper.get('.views').text()).toContain('Plant wallboard')
    expect(wrapper.getComponent(RouterLinkStub).props('to')).toEqual({
      name: 'view',
      params: { viewId: 'wallboard' },
    })
  })
})

describe('HomePage for whoever builds', () => {
  beforeEach(() => setActivePinia(createPinia()))
  afterEach(() => vi.unstubAllGlobals())

  const version = (number: number, floors = ['G']) => ({
    number,
    status: 'draft',
    floors,
    source_hash: null,
    build_warnings: [],
    revision: 1,
    created_at: '2026-11-20T08:00:00Z',
    published_at: null,
  })
  const map = (
    slug: string,
    access: string,
    published: number | null,
    draft: number | null,
    at: string,
  ) => ({
    id: slug,
    slug,
    title: slug.toUpperCase(),
    visibility: 'workspace',
    access,
    published: published === null ? null : { ...version(published), status: 'published' },
    draft: draft === null ? null : version(draft),
    created_at: at,
    updated_at: at,
  })

  function serve(me: object) {
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) =>
        Promise.resolve(
          url === '/health'
            ? Response.json({ status: 'ok', version: '1' })
            : url === '/api/auth/session'
              ? Response.json({ user: me })
              : url === '/api/views'
                ? Response.json([])
                : url === '/api/maps'
                  ? Response.json([
                      map('ahead', 'write', 2, 3, '2026-11-22T10:00:00Z'),
                      map('new', 'admin', null, 1, '2026-11-23T10:00:00Z'),
                      map('even', 'write', 4, 4, '2026-11-23T11:00:00Z'), // nothing new to publish
                      map('theirs', 'read', 1, 2, '2026-11-23T12:00:00Z'), // not the person's to edit
                    ])
                  : Response.json({ login_field: 'username', providers: ['local'] }),
        ),
      ),
    )
  }

  const builder = {
    id: '2',
    username: 'editor',
    display_name: 'Editor',
    email: null,
    is_admin: false,
    can_create_maps: true,
    can_create_views: true,
    can_manage_connectors: false,
    teams: [],
  }

  it('offers what to make, and the drafts viewers do not see yet, the latest first', async () => {
    serve(builder)
    const wrapper = mountHome()
    await flushPromises()

    const actions = wrapper.findAll('.actions a').map((a) => a.text())
    expect(actions).toEqual(['Create a map', 'Create a view']) // no connectors to manage
    const rows = wrapper.findAll('.drafts li')
    expect(rows.map((r) => r.find('a').text())).toEqual(['NEW', 'AHEAD'])
    expect(rows[0]!.text()).toContain('draft v1 · never published')
    expect(rows[1]!.text()).toContain('draft v3 · published v2')
    const open = wrapper
      .findAllComponents(RouterLinkStub)
      .find((link) => link.text() === 'Open in the editor')!
    expect(open.props('to')).toEqual({ name: 'map-edit', params: { slug: 'new', floor: 'G' } })
  })

  it('offers to connect a device to whoever manages connectors', async () => {
    serve({ ...builder, can_manage_connectors: true })
    const wrapper = mountHome()
    await flushPromises()

    expect(wrapper.findAll('.actions a').map((a) => a.text())).toContain('Connect a device')
  })
})
