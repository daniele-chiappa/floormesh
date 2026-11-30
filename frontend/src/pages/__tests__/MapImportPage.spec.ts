import { flushPromises, mount } from '@vue/test-utils'
import { load } from 'js-yaml'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import type { DrawingAnalysis, DrawingEstimate } from '@floormesh/contracts'

import MapImportPage from '../MapImportPage.vue'

const analysis: DrawingAnalysis = {
  file: 'maps/plant.dxf',
  version: 'AC1032',
  units: 'mm',
  extents: { min: [0, 0], max: [80_000, 40_000] },
  layers: [
    {
      name: 'WALLS',
      color: 1,
      state: 'shown',
      entities: { LINE: 4 },
      references: 0,
      extents: { min: [0, 0], max: [80_000, 40_000] },
    },
    {
      name: 'RACKS',
      color: 30,
      state: 'shown',
      entities: { LINE: 7_560 },
      references: 120,
      extents: { min: [5_000, 5_000], max: [60_000, 35_000] },
    },
    {
      name: 'FURN',
      color: 40,
      state: 'off',
      entities: { LWPOLYLINE: 30 },
      references: 30,
      extents: null,
    },
    { name: 'TEXT', color: 7, state: 'shown', entities: { TEXT: 1 }, references: 0, extents: null },
  ],
  blocks: [
    { name: 'scaffale 2700', references: 120, entities: 63, size: [2700, 1100] },
    { name: 'muletto', references: 12, entities: 3, size: [2200, 1350] },
  ],
  warnings: [],
}

const estimate: DrawingEstimate = {
  shapes: 125,
  skipped: { block_dropped: 12, layer_excluded: 1, layer_off: 30 },
  primitives: 121,
  vertices: 484,
  scene_bytes: 48_000,
  warnings: [],
}

const draft = {
  version: {
    number: 1,
    status: 'draft',
    floors: ['A'],
    source_hash: null,
    build_warnings: [],
    revision: 1,
    created_at: '2026-10-19T10:00:00Z',
    published_at: null,
  },
  manifest: {
    site: 'hall',
    floors: [{ id: 'A', sources: [] }],
    layer_rules: [{ match: '(?i)^walls$', generator: 'wall' }],
  },
  files: [
    { path: 'maps/plant.dxf', size: 68_820, content_type: 'application/dxf', sha256: 'a' },
    { path: 'maps/layout.svg', size: 1_000, content_type: 'image/svg+xml', sha256: 'b' },
  ],
  etag: '1.1',
}

describe('the import assistant', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('takes a drawing from its file to a built draft without YAML', async () => {
    const sent: Record<string, string> = {}
    const fetch = vi.fn<(url: string, init?: RequestInit) => Response>((url, init) => {
      const method = init?.method ?? 'GET'
      if (url.endsWith('/analysis')) return Response.json(analysis)
      if (url.endsWith('/draft/estimate')) {
        sent.estimate = String(init?.body)
        return Response.json(estimate)
      }
      if (url.endsWith('/draft/manifest') && method === 'PUT') {
        sent.manifest = String(init?.body)
        return Response.json({ ...draft, etag: '1.2' })
      }
      if (url.endsWith('/draft/build')) {
        return Response.json({
          source_hash: 'x',
          floors: [
            {
              floor: 'A',
              primitives: { shape: 121 },
              zones: [],
              warnings: [],
              layers: {},
              skipped: estimate.skipped,
            },
          ],
        })
      }
      if (url.includes('/scene.json')) return Response.json({ detail: 'no scene' }, { status: 404 })
      if (url.endsWith('/draft')) return Response.json(draft)
      return Response.json({ slug: 'hall', title: 'Hall', access: 'write' })
    })
    vi.stubGlobal('fetch', (url: string, init?: RequestInit) => Promise.resolve(fetch(url, init)))
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/maps/:slug/import', name: 'map-import', component: MapImportPage },
        { path: '/maps/:slug', name: 'map', component: { template: '<p />' } },
        { path: '/maps/:slug/edit/:floor', name: 'map-edit', component: { template: '<p />' } },
      ],
    })
    await router.push('/maps/hall/import?file=maps/plant.dxf')
    const page = mount(MapImportPage, {
      global: { plugins: [router], stubs: { ScenePreview: true } },
    })
    await flushPromises()

    expect(page.findAll('select[name=drawing] option').map((o) => o.text())).toEqual([
      'maps/plant.dxf', // only drawings CAD makes
    ])
    await page.find('button.primary').trigger('click')
    await flushPromises()

    const rows = page.findAll('table.layers tbody tr')
    expect(rows.map((r) => r.attributes('data-layer'))).toEqual(['RACKS', 'FURN', 'WALLS', 'TEXT'])
    expect(page.find('tr[data-layer=FURN] input').attributes('disabled')).toBeDefined()
    await page.find('tr[data-layer=TEXT] input').setValue(false)
    await page.find('tr[data-block=muletto] select').setValue('drop')
    await page.find('tr[data-block="scaffale 2700"] select').setValue('footprint')
    const estimateButton = page.findAll('button').find((b) => b.text() === 'Estimate')!
    await estimateButton.trigger('click')
    await flushPromises()

    expect(JSON.parse(sent.estimate!)).toEqual({
      file: 'maps/plant.dxf',
      units: 'mm',
      skip_hidden: true,
      layers: { exclude: ['(?i)^TEXT$'] },
      blocks: [
        { match: '(?i)^muletto$', action: 'drop' },
        { match: '(?i)^scaffale 2700$', action: 'footprint' },
      ],
      merge: true,
      simplify: 0.005,
      min_size: 0.03,
    })
    expect(page.find('.estimate .verdict').text()).toContain('within what the editor draws')
    // The manifest has no rule for other layers: the assistant offers one.
    expect((page.find('input[name=draw-every-layer]').element as HTMLInputElement).checked).toBe(
      true,
    )

    const write = page.findAll('button').find((b) => b.text() === 'Write to the draft and build')!
    await write.trigger('click')
    await flushPromises()

    const written = load(sent.manifest!) as {
      floors: { sources: unknown[] }[]
      layer_rules: unknown[]
    }
    expect(written.floors[0]!.sources).toEqual([JSON.parse(sent.estimate!)])
    expect(written.layer_rules).toEqual([
      { match: '(?i)^walls$', generator: 'wall' },
      { match: '.*', generator: 'passthrough' },
    ])
    expect(page.text()).toContain('Written and built')
    expect(page.text()).toContain('121 primitives')
  })

  /** The page on the plant's drawing, read; `answers` says what the server does besides. */
  async function readPage(answers: (url: string, method: string) => Response | null) {
    const calls: string[] = []
    vi.stubGlobal('fetch', (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      calls.push(`${method} ${url}`)
      const answer = answers(url, method)
      if (answer) return Promise.resolve(answer)
      if (url.endsWith('/analysis')) return Promise.resolve(Response.json(analysis))
      if (url.endsWith('/draft/manifest') && method === 'PUT')
        return Promise.resolve(Response.json({ ...draft, etag: '1.2' }))
      if (url.includes('/scene.json')) return Promise.resolve(Response.json({}, { status: 404 }))
      if (url.endsWith('/draft')) return Promise.resolve(Response.json(draft))
      return Promise.resolve(Response.json({ slug: 'hall', title: 'Hall', access: 'write' }))
    })
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/maps/:slug/import', name: 'map-import', component: MapImportPage },
        { path: '/maps/:slug', name: 'map', component: { template: '<p />' } },
        { path: '/maps/:slug/edit/:floor', name: 'map-edit', component: { template: '<p />' } },
      ],
    })
    await router.push('/maps/hall/import?file=maps/plant.dxf&floor=A&read=1')
    const page = mount(MapImportPage, {
      global: { plugins: [router], stubs: { ScenePreview: true } },
    })
    await flushPromises() // opened, and read at once
    return { page, calls }
  }

  const built = {
    source_hash: 'x',
    floors: [
      { floor: 'A', primitives: { shape: 4 }, zones: [], warnings: [], layers: {}, skipped: {} },
    ],
  }
  const button = (page: Awaited<ReturnType<typeof readPage>>['page'], text: string) =>
    page.findAll('button').find((b) => b.text() === text)!

  it('says why the build failed under its button, and which step to look at', async () => {
    const { page } = await readPage((url) =>
      url.endsWith('/draft/build')
        ? Response.json({ detail: "layer 'WALLS': no rule draws it" }, { status: 422 })
        : null,
    )
    expect(page.find('table.layers').exists()).toBe(true) // read without asking

    await button(page, 'Write to the draft and build').trigger('click')
    await flushPromises()

    const said = page.get('section[aria-labelledby=import-write-title] [role=alert]')
    expect(said.text()).toContain("layer 'WALLS': no rule draws it")
    expect(said.get('a').attributes('href')).toBe('#import-keep')
    expect(said.get('a').text()).toBe('Look at what to keep')
  })

  it('publishes from where it built, after the checks', async () => {
    vi.stubGlobal('confirm', () => true)
    const { page, calls } = await readPage((url) =>
      url.endsWith('/draft/build')
        ? Response.json(built)
        : url.endsWith('/draft/check')
          ? Response.json({ issues: [], ok: true })
          : url.endsWith('/publish')
            ? Response.json({ slug: 'hall', title: 'Hall', access: 'write' })
            : null,
    )
    await button(page, 'Write to the draft and build').trigger('click')
    await flushPromises()
    expect(page.text()).toContain('Open in the editor')

    await page.get('button[name=publish]').trigger('click')
    await flushPromises()

    expect(calls).toContain('POST /api/maps/hall/draft/check')
    expect(calls).toContain('POST /api/maps/hall/publish')
    expect(page.text()).toContain('Published.')
    expect(page.find('button[name=publish]').exists()).toBe(false)
  })
})
