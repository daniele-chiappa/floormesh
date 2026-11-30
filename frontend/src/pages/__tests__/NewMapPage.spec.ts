import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import NewMapPage from '@/pages/NewMapPage.vue'
import { useSession } from '@/stores/session'
import type { CurrentUser } from '@floormesh/contracts'

const editor: CurrentUser = {
  id: '1',
  username: 'editor',
  display_name: 'Editor',
  email: null,
  is_admin: false,
  can_create_maps: true,
  can_create_views: true,
  can_manage_alarms: false,
  can_manage_connectors: false,
  can_manage_integrations: false,
  can_manage_people: false,
  password_change_required: false,
  has_password: true,
  locale: null,
  agent: false,
  teams: [],
}

interface Call {
  method: string
  url: string
  body: unknown
}

/** The server: the maps already there, and what it was asked. */
function serve(existing: string[], refuse?: number) {
  const calls: Call[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      const body = typeof init?.body === 'string' ? init.body : init?.body
      calls.push({ method, url, body })
      if (url === '/api/maps' && method === 'GET') {
        return Response.json(existing.map((slug) => ({ slug, title: slug })))
      }
      if (url === '/api/maps' && method === 'POST') {
        if (refuse) return Response.json({ detail: 'taken' }, { status: refuse })
        const { slug, title } = JSON.parse(String(body)) as { slug: string; title: string }
        return Response.json({ slug, title }, { status: 201 })
      }
      return Response.json({ etag: 'e1' })
    }),
  )
  return calls
}

async function page(user: CurrentUser = editor) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: ['map-new', 'maps', 'map', 'map-edit', 'map-import'].map((name) => ({
      path: {
        'map-new': '/maps/new',
        maps: '/maps',
        map: '/maps/:slug',
        'map-edit': '/maps/:slug/edit/:floor',
        'map-import': '/maps/:slug/import',
      }[name]!,
      name,
      component: { template: '<p />' },
    })),
  })
  useSession().user = user
  await router.push('/maps/new')
  const wrapper = mount(NewMapPage, { global: { plugins: [router] } })
  await flushPromises()
  return { wrapper, router }
}

beforeEach(() => setActivePinia(createPinia()))
afterEach(() => vi.unstubAllGlobals())

describe('a new map', () => {
  it('makes its address from the title, the first one free', async () => {
    serve(['magazzino-nord'])
    const { wrapper } = await page()
    await wrapper.get('input[name=title]').setValue('Magazzino Nord')
    expect(wrapper.get('.address code').text()).toBe('/maps/magazzino-nord-2')
    await wrapper.get('input[name=title]').setValue('New')
    expect(wrapper.get('.address code').text()).toBe('/maps/new-2') // the page's own address
  })

  it('drawn: a ground floor of the size given, then the editor on it', async () => {
    const calls = serve([])
    const { wrapper, router } = await page()
    await wrapper.get('input[name=title]').setValue('Hall A')
    await wrapper.get('input[name=width]').setValue(40)
    await wrapper.get('input[name=depth]').setValue(25)
    expect(wrapper.get('button[type=submit]').text()).toContain('Create and draw')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    const created = calls.find((c) => c.method === 'POST')!
    expect(JSON.parse(String(created.body))).toEqual({
      slug: 'hall-a',
      title: 'Hall A',
      visibility: 'private',
    })
    const manifest = calls.find((c) => c.url.endsWith('/draft/manifest'))!
    expect(String(manifest.body)).toContain('id: hall-a-g')
    expect(String(manifest.body)).toContain('name: Ground floor')
    const sketch = calls.find((c) => c.url.endsWith('/sketch'))!
    expect(sketch.url).toBe('/api/maps/hall-a/draft/floors/hall-a-g/sketch')
    expect(String(sketch.body)).toContain('[40,25]')
    expect(router.currentRoute.value.fullPath).toBe('/maps/hall-a/edit/hall-a-g')
  })

  it('from a DXF: uploaded, then read in the import, the floor named', async () => {
    const calls = serve([])
    const { wrapper, router } = await page()
    await wrapper.get('input[name=title]').setValue('Plant')
    await wrapper.get('input[name=visibility][value=workspace]').setValue(true)
    await wrapper.get('input[name=start][value=cad]').setValue(true)
    expect(wrapper.get('button[type=submit]').text()).toContain('Create and import the drawing')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('[role=alert]').text()).toBe('Choose the drawing to import.')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)

    const input = wrapper.get('input[name=drawing]')
    const drawing = new File(['0\nEOF\n'], 'Plant plan (2008).dxf')
    Object.defineProperty(input.element, 'files', { value: [drawing] })
    await input.trigger('change')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(JSON.parse(String(calls.find((c) => c.method === 'POST')!.body)).visibility).toBe(
      'workspace',
    )
    const upload = calls.find((c) => c.url.includes('/draft/files/'))!
    expect(upload.url).toBe('/api/maps/plant/draft/files/maps/Plant-plan-2008-.dxf')
    expect(router.currentRoute.value.name).toBe('map-import')
    expect(router.currentRoute.value.query).toEqual({
      file: 'maps/Plant-plan-2008-.dxf',
      floor: 'plant-g',
      name: 'Ground floor',
      read: '1',
    })
  })

  it('says when the address is taken, and which one is free', async () => {
    serve([], 409)
    const { wrapper } = await page()
    await wrapper.get('input[name=title]').setValue('Hall')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect((wrapper.get('input[name=slug]').element as HTMLInputElement).value).toBe('hall-2')
    expect(wrapper.get('[role=alert]').text()).toBe(
      'hall is another map’s address; hall-2 is free.',
    )
  })

  it('refuses an address the server would not take', async () => {
    const calls = serve([])
    const { wrapper } = await page()
    await wrapper.get('input[name=title]').setValue('Hall')
    await wrapper.get('button[name=change-address]').trigger('click')
    await wrapper.get('input[name=slug]').setValue('Hall B')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('input[name=slug]').attributes('aria-invalid')).toBe('true')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('offers the agent only where it runs, and opens it on the map', async () => {
    serve([])
    expect((await page()).wrapper.find('input[name=start][value=agent]').exists()).toBe(false)

    const { wrapper, router } = await page({ ...editor, agent: true })
    await wrapper.get('input[name=title]').setValue('Yard')
    await wrapper.get('input[name=start][value=agent]').setValue(true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(router.currentRoute.value.fullPath).toBe('/maps/yard?agent=1')
  })
})
