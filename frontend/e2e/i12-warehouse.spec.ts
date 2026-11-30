/**
 * Iteration 12, part W: the warehouse (ADR-0040, docs/warehouse.md). Racks cut into bays
 * and coded by a pattern, the state of storage locations on the map, the Search panel
 * and `<floormesh-search>`, a vehicle's target location.
 *
 * Criterion 2's times (the scene, a batch of 2,400 states, a delta) are the bench's
 * (scripts/bench/locations.py, docs/performance.md): the shared browser draws on the
 * CPU. Articles found through an integration are the unit suite's.
 */
import { expect, test, type APIRequestContext, type Locator, type Page } from '@playwright/test'

import { api, closeContextsAfterEach, INTRANET, RUN, signIn, watchSignIn } from './support'

closeContextsAfterEach()

const HEADERS = { 'X-FloorMesh-Request': '1' }
const WAREHOUSE = 'demo-warehouse'
/** An article no simulated stock holds: `I12-…`. */
const ARTICLE = `I12-${RUN}`.toUpperCase()

interface Located {
  code: string
  bay: number | null
  level: number | null
  side: number | null
}
interface StateEntry {
  code: string
  occupancy?: string | null
  items?: { article: string; description?: string | null; qty?: number | null }[]
  attributes?: Record<string, unknown>
}
interface Inspection {
  locations: { cells: number; coloured: Record<string, number> } | null
  highlightedLocations: { marks: string[]; ringed: number }
}

const inspect = (stage: Locator) =>
  stage.evaluate((el) => (el as unknown as { engine: { inspect(): Inspection } }).engine.inspect())

/** What the stage's engine rings now: `map:code` each. */
const marks = async (stage: Locator) => (await inspect(stage)).highlightedLocations.marks

async function locations(request: APIRequestContext, map: string, query: string) {
  const response = await request.get(`/api/maps/${map}/locations?${query}`)
  expect(response.ok(), await response.text()).toBe(true)
  return (await response.json()) as { locations: Located[]; total: number }
}

/** The first location whose code starts with `prefix`. */
async function first(request: APIRequestContext, prefix: string): Promise<string> {
  const found = await locations(request, WAREHOUSE, `prefix=${prefix}&limit=1`)
  expect(found.locations).toHaveLength(1)
  return found.locations[0]!.code
}

// --- criterion 1: a rack's row, coded by a pattern ------------------------------------------

const MAP = `i12-racks-${RUN}`
const FLOOR = `R${RUN}`.toUpperCase()

/** A 40 × 20 m hall and one double-sided row of pallet racks, 27 m long: ten bays of
 * 2.7 m, six levels, aisle 1 on its first side and 2 on its second, one code by hand. */
function hall(rack: Record<string, unknown>) {
  const box = (x0: number, y0: number, x1: number, y1: number) => ({
    type: 'Polygon',
    coordinates: [
      [
        [x0, y0],
        [x1, y0],
        [x1, y1],
        [x0, y1],
        [x0, y0],
      ],
    ],
  })
  return {
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        geometry: box(0, 0, 40, 20),
        properties: { layer: 'floor', generator: 'floor', id: 'hall' },
      },
      {
        type: 'Feature',
        geometry: box(4, 8, 31, 10.4),
        properties: {
          layer: 'racks',
          generator: 'rack',
          id: 'row-1',
          levels: 6,
          bay_width: 2.7,
          double_sided: true,
          code_pattern: '{aisle:02}-{column:02}-{level:A}',
          aisle: '1',
          aisle_b: '2',
          codes: '3/2/1/1=DOCK-7',
          ...rack,
        },
      },
    ],
  }
}

async function putSketch(request: APIRequestContext, rack: Record<string, unknown> = {}) {
  const put = await request.fetch(`/api/maps/${MAP}/draft/floors/${FLOOR}/sketch`, {
    method: 'PUT',
    headers: { ...HEADERS, 'content-type': 'application/json' },
    data: JSON.stringify(hall(rack)),
  })
  expect(put.ok(), await put.text()).toBe(true)
}

/** Where the published map's slot at bay/level/side is, by its code. */
async function codeAt(request: APIRequestContext, bay: number, level: number, side: number) {
  const all = await locations(request, MAP, 'limit=500')
  return all.locations.find((l) => l.bay === bay && l.level === level && l.side === side)?.code
}

test.describe('iteration 12: the warehouse', () => {
  test.afterAll(async ({ browser }) => {
    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin', '/')
    await api(admin.request, 'DELETE', `/api/maps/${MAP}`)
  })

  test('criterion 1: a double-sided row of 10 bays × 6 levels coded by its pattern, a code by hand surviving a new numbering, a code given twice stopping the publication; A1’s racks as they were', async ({
    page,
  }) => {
    test.setTimeout(180_000)
    page.on('dialog', (dialog) => void dialog.accept())
    await signIn(page, 'editor', '/')
    const created = await api(page.request, 'POST', '/api/maps', {
      slug: MAP,
      title: `Racks ${RUN}`,
      visibility: 'workspace',
    })
    expect(created.status(), await created.text()).toBe(201)
    const manifest = await page.request.fetch(`/api/maps/${MAP}/draft/manifest`, {
      method: 'PUT',
      headers: { ...HEADERS, 'content-type': 'application/yaml' },
      data: `floors:\n  - {id: ${FLOOR}, name: Racks, elevation: 0}\n`,
    })
    expect(manifest.ok(), await manifest.text()).toBe(true)
    await putSketch(page.request)

    // The rack's codes in the editor: 10 bays × 6 levels × 2 sides, one set by hand.
    await page.goto(`/maps/${MAP}/edit/${FLOOR}`)
    const stage = page.locator('.editor-page .stage')
    await expect(stage.locator('canvas')).toBeVisible()
    const saved = () =>
      expect(page.locator('.status')).toHaveText('All changes saved', { timeout: 15_000 })
    await saved()
    const box = (await stage.boundingBox())!
    const at = await stage.evaluate((el) =>
      (
        el as unknown as { engine: { screenOf(x: number, y: number): { x: number; y: number } } }
      ).engine.screenOf(17.5, 9.2),
    )
    await page.mouse.click(box.x + at.x, box.y + at.y)
    await expect(page.locator('input[name=prop-id]')).toHaveValue('row-1')
    const codes = page.locator('.rack-codes')
    await expect(codes.locator('.muted').first()).toHaveText(/120 locations\s+· 1 set by hand/)
    await expect(codes.locator('td[data-position="1/1/1/1"]')).toHaveText('01-01-A')
    await expect(codes.locator('td[data-position="3/2/1/1"]')).toHaveText('DOCK-7')
    await codes.locator('button[name=codes-side-2]').click()
    await expect(codes.locator('td[data-position="10/6/1/2"]')).toHaveText('02-10-F')
    await codes.locator('button[name=codes-side-1]').click()

    // The same code by hand on a second slot: red here, an error of the draft's check,
    // and the map is not published.
    await codes.locator('td[data-position="4/2/1/1"]').click()
    await codes.locator('input[name=code-value]').fill('DOCK-7')
    await codes.locator('button[name=code-set]').click()
    await expect(codes.locator('td.twice')).toHaveCount(2)
    await saved()
    const check = await api(page.request, 'POST', `/api/maps/${MAP}/draft/check`)
    const found = (await check.json()) as {
      ok: boolean
      issues: { code: string; message: string }[]
    }
    expect(found.ok).toBe(false)
    expect(found.issues.filter((i) => i.code === 'code-taken').map((i) => i.message)).toEqual([
      expect.stringContaining("'DOCK-7'"),
    ])
    expect((await api(page.request, 'POST', `/api/maps/${MAP}/publish`)).ok()).toBe(false)

    // Given back to the pattern, it is published, its codes as the pattern makes them.
    await codes.locator('button[name=code-reset]').click()
    await expect(codes.locator('td.twice')).toHaveCount(0)
    await expect(codes.locator('td[data-position="4/2/1/1"]')).toHaveText('01-04-B')
    await saved()
    const published = await api(page.request, 'POST', `/api/maps/${MAP}/publish`)
    expect(published.status(), await published.text()).toBe(200)
    expect((await locations(page.request, MAP, 'limit=1')).total).toBe(120)
    expect(await codeAt(page.request, 1, 1, 1)).toBe('01-01-A')
    expect(await codeAt(page.request, 3, 2, 1)).toBe('DOCK-7')
    expect(await codeAt(page.request, 7, 4, 2)).toBe('02-07-D')

    // Numbered from the row's end: the pattern's codes move, the one by hand stays.
    await putSketch(page.request, { numbering: 'reverse' })
    expect((await api(page.request, 'POST', `/api/maps/${MAP}/publish`)).status()).toBe(200)
    expect(await codeAt(page.request, 1, 1, 1)).toBe('01-10-A')
    expect(await codeAt(page.request, 3, 2, 1)).toBe('DOCK-7')

    // The demo's hall A1: its racks are drawn as before, with no bays and no locations.
    expect((await locations(page.request, 'demo-plant', 'limit=1')).total).toBe(0)
    const scene = (await (
      await page.request.get('/api/maps/demo-plant/floors/A1/scene.json')
    ).json()) as {
      primitives: { kind: string; properties: Record<string, unknown> }[]
    }
    const racks = scene.primitives.filter((p) => p.kind === 'rack')
    expect(racks.length).toBeGreaterThan(0)
    expect(racks.filter((p) => 'structure' in p.properties)).toEqual([])
  })

  // --- criteria 2, 3 and 4: on the map ------------------------------------------------------

  test.describe('the demo warehouse', () => {
    test.describe.configure({ mode: 'serial' })
    let writer = ''
    let tokenId = ''
    let codes: string[] = []
    const before: StateEntry[] = []

    test.beforeAll(async ({ browser }) => {
      const admin = await (await browser.newContext()).newPage()
      await signIn(admin, 'admin', '/')
      // A warehouse system's token, writing the state of the demo's locations.
      const made = await api(admin.request, 'POST', '/api/tokens', {
        name: `I12 WMS ${RUN}`,
        includes_all: true,
        permissions: ['locations:write'],
      })
      expect(made.status(), await made.text()).toBe(201)
      const body = (await made.json()) as { token: { id: string }; secret: string }
      ;[writer, tokenId] = [body.secret, body.token.id]
      // Three locations in three aisles, and their state as the simulated stock left it.
      codes = [
        await first(admin.request, '03A-04-'),
        await first(admin.request, '06B-02-'),
        await first(admin.request, '08A-09-'),
      ]
      for (const code of codes) {
        const state = await admin.request.get(`/api/maps/${WAREHOUSE}/location-states/${code}`)
        if (state.ok()) {
          const kept = (await state.json()) as StateEntry
          before.push({
            code,
            occupancy: kept.occupancy,
            items: kept.items,
            attributes: kept.attributes,
          })
        }
      }
      await admin.context().close()
    })

    test.afterAll(async ({ browser }) => {
      // As the simulated stock left them (it goes on from there).
      if (before.length) await writeStates((await browser.newContext()).request, writer, before)
      const admin = await (await browser.newContext()).newPage()
      await signIn(admin, 'admin', '/')
      if (tokenId) await api(admin.request, 'DELETE', `/api/tokens/${tokenId}`)
    })

    async function writeStates(request: APIRequestContext, token: string, states: StateEntry[]) {
      const written = await request.post(`/api/maps/${WAREHOUSE}/location-states`, {
        headers: { Authorization: `Bearer ${token}` },
        data: { states },
      })
      expect(written.status(), await written.text()).toBe(200)
      const told = (await written.json()) as { unknown: string[]; stale: string[] }
      expect([told.unknown, told.stale]).toEqual([[], []])
    }

    async function openWarehouse(page: Page): Promise<Locator> {
      await signIn(page, 'viewer', '/v/warehouse')
      await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
      const stage = page.locator('.live-map .stage')
      await expect
        .poll(async () => (await inspect(stage)).locations?.cells ?? 0, { timeout: 30_000 })
        .toBeGreaterThan(300)
      return stage
    }

    async function search(page: Page, query: string): Promise<void> {
      const input = page.locator('.search-panel input[name=search]')
      if (!(await input.isVisible())) await page.click('button[name=search]')
      await input.fill(query)
    }

    test('criteria 2 and 3: the locations coloured by their state, a change reaching the window of one found by its code, an article’s locations, an entity the view does not show not found @smoke', async ({
      page,
      request,
    }) => {
      test.setTimeout(150_000)
      const stage = await openWarehouse(page)
      // Coloured by what the simulated warehouse system says.
      const coloured = (await inspect(stage)).locations!.coloured
      expect(
        Object.entries(coloured).filter(([state, n]) => state !== 'unknown' && n > 0).length,
      ).toBeGreaterThan(0)

      // A code found: its cell ringed, its window open.
      const [code, second, third] = codes as [string, string, string]
      await search(page, code)
      await page.locator(`section[data-provider=locations] li[data-code="${code}"] button`).click()
      await expect.poll(() => marks(stage)).toEqual([`${WAREHOUSE}:${code}`])
      const window = page.locator('section.location-panel')
      await expect(window).toHaveAttribute('data-codes', new RegExp(`(^| )${code}( |$)`))

      // The warehouse system says what it holds now: the window shows it as it comes.
      await writeStates(request, writer, [
        {
          code,
          occupancy: 'partial',
          items: [{ article: ARTICLE, description: 'Acceptance pallets', qty: 42 }],
        },
      ])
      const row = window.locator(`article[data-code="${code}"]`)
      await expect(row.locator('.occupancy')).toHaveText('partial')
      await expect(row.locator('.items')).toContainText(ARTICLE)
      await expect(row.locator('.items .qty')).toHaveText('42')

      // An article: each location holding it, all of them shown at once.
      await writeStates(request, writer, [
        { code: second, occupancy: 'full', items: [{ article: ARTICLE, qty: 80 }] },
        { code: third, occupancy: 'partial', items: [{ article: ARTICLE, qty: 7 }] },
      ])
      await search(page, ARTICLE)
      const article = page.locator(`.article[data-article="${ARTICLE}"]`)
      await expect(article.locator('li[data-code]')).toHaveCount(3)
      await article.locator('button[name=show-all]').click()
      await expect
        .poll(async () => (await marks(stage)).sort())
        .toEqual(codes.map((c) => `${WAREHOUSE}:${c}`).sort())

      // A bench of the production hall: this view does not show it, so it is not found.
      await search(page, 'wb-a1')
      await expect(page.locator('.search-panel [data-nothing]')).toBeVisible()
    })

    test('criterion 4: a vehicle’s window shows the location it heads for, and shows it on the map', async ({
      page,
    }) => {
      const stage = await openWarehouse(page)
      await search(page, 'wh-agv-01')
      await page
        .locator('section[data-provider=entities] li[data-entity="wh-agv-01"] button')
        .click()
      const target = page.locator('[data-location]').first()
      await expect(target).toBeVisible()
      await target.locator('button').click()
      await expect
        .poll(async () => (await inspect(stage)).highlightedLocations)
        .toMatchObject({ marks: [expect.stringMatching(new RegExp(`^${WAREHOUSE}:`))] })
      expect((await inspect(stage)).highlightedLocations.ringed).toBeGreaterThan(0)
    })

    test('criterion 3: from an intranet page, <floormesh-search> and the search command show what they find on its map', async ({
      page,
    }) => {
      const watched = await watchSignIn(page)
      await page.goto(`${INTRANET}/?map=warehouse`)
      await page.click('#sign-in button[type=submit]')
      await expect(page.locator('#map-status')).toHaveText('Live.')
      expect(watched.exchanges).toEqual(['page']) // once, for the map and the components
      expect(await watched.errors()).toEqual([])
      const stage = page.frameLocator('floormesh-map iframe').locator('.live-map .stage')

      // Typed in the component, picked: the map rings it.
      const [code] = codes as [string]
      await page.locator('#search input').fill(code)
      await page.locator('#search li button', { hasText: code }).first().click()
      await expect.poll(() => marks(stage)).toEqual([`${WAREHOUSE}:${code}`])

      // The page asks the map itself: it hears what was found, and the map shows it.
      const heard = page.evaluate(
        () =>
          new Promise<number>((resolve) => {
            const map = document.querySelector('#map')!
            map.addEventListener(
              'floormesh-search-results',
              (event) => {
                const { results } = (event as CustomEvent<{ results: { hits: unknown[] } }>).detail
                resolve(results.hits.length)
              },
              { once: true },
            )
          }),
      )
      await page.evaluate(
        (article) =>
          (document.querySelector('#map') as unknown as { search(q: string): void }).search(
            article,
          ),
        ARTICLE,
      )
      expect(await heard).toBe(3)
      await expect.poll(async () => (await marks(stage)).length).toBe(3)
    })
  })
})
