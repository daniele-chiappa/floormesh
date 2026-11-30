/**
 * Iteration 2 (the 2D map editor): acceptance criteria 1-6 of the plan.
 *
 * The editor fits the floor in view as the engine does (`ViewState.fit`, 5 %
 * margins), so site points are turned into screen points the same way here.
 */
import { readFileSync } from 'node:fs'

import { expect, test, type APIRequestContext, type Browser, type Page } from '@playwright/test'

import { api, broker, closeContextsAfterEach, eventually, RUN, signIn } from './support'

closeContextsAfterEach()

const MAP = `draw-${RUN}`
const FLOOR = `${MAP}-g` // the ground floor a new map is drawn on
const VIEW = `${MAP}-view`
const ZONE = `e2e-zone-${RUN}`
const HEADERS = { 'X-FloorMesh-Request': '1' }

type Bounds = { min: [number, number]; max: [number, number] }
type Point = [number, number]

/** The screen point of a site point, for a floor fitted on `bounds`. */
async function screen(
  page: Page,
  bounds: Bounds,
  [x, y]: Point,
): Promise<{ x: number; y: number }> {
  const stage = await page.locator('.stage').evaluate((el) => {
    const rect = el.getBoundingClientRect()
    return {
      left: rect.left + el.clientLeft,
      top: rect.top + el.clientTop,
      width: el.clientWidth,
      height: el.clientHeight,
    }
  })
  const [w, h] = [bounds.max[0] - bounds.min[0], bounds.max[1] - bounds.min[1]]
  const scale = Math.min((stage.width * 0.9) / w, (stage.height * 0.9) / h)
  const [cx, cy] = [(bounds.min[0] + bounds.max[0]) / 2, (bounds.min[1] + bounds.max[1]) / 2]
  return {
    x: stage.left + stage.width / 2 + (x - cx) * scale,
    y: stage.top + stage.height / 2 - (y - cy) * scale,
  }
}

async function click(page: Page, bounds: Bounds, point: Point, options = {}): Promise<void> {
  const at = await screen(page, bounds, point)
  await page.mouse.click(at.x, at.y, options)
  await page.waitForTimeout(120)
}

async function drag(page: Page, bounds: Bounds, from: Point, to: Point): Promise<void> {
  const a = await screen(page, bounds, from)
  const b = await screen(page, bounds, to)
  await page.mouse.move(a.x, a.y)
  await page.mouse.down()
  await page.mouse.move(b.x, b.y, { steps: 6 })
  await page.mouse.up()
  await page.waitForTimeout(120)
}

/** The tool, then what it draws as: offered next to the tools that use it. */
async function drawAs(page: Page, preset: string, tool: string): Promise<void> {
  // Keys reach the tools once the editor is up: its tools' buttons are enabled then.
  await expect(
    page.getByRole('toolbar', { name: 'Tools' }).getByRole('button').first(),
  ).toBeEnabled()
  await page.keyboard.press(tool)
  await page.selectOption('select[name=preset]', preset)
  await page.locator('select[name=preset]').blur() // keys typed in fields are not shortcuts
}

async function saved(page: Page): Promise<void> {
  await expect(page.locator('.status')).toHaveText('All changes saved', { timeout: 15_000 })
}

async function openEditor(browser: Browser, user: string, map: string, floor: string) {
  const page = await (await browser.newContext()).newPage()
  page.on('dialog', (dialog) => void dialog.accept())
  await signIn(page, user, `/maps/${map}/edit/${floor}`)
  await expect(page.locator('.stage canvas')).toBeVisible()
  await saved(page)
  return page
}

async function sketchIds(page: Page, map: string, floor: string): Promise<string[]> {
  const response = await page.request.get(`/api/maps/${map}/draft/floors/${floor}/sketch`, {
    headers: HEADERS,
  })
  const sketch = (await response.json()) as { features: { properties: { id: string } }[] }
  return sketch.features.map((f) => f.properties.id)
}

async function publishedIds(page: Page, map: string, floor: string): Promise<string[]> {
  const scene = await (await page.request.get(`/api/maps/${map}/floors/${floor}/scene.json`)).json()
  return (scene as { primitives: { id: string }[] }).primitives.map((p) => p.id)
}

const DEMO_MANIFEST = readFileSync(
  new URL('../../examples/sites/demo-plant/site.yaml', import.meta.url),
  'utf8',
)

/** The demo map's draft as the example site has it: its manifest, no sketch. */
async function resetDemoDraft(request: APIRequestContext): Promise<void> {
  await request.fetch('/api/maps/demo-plant/draft/files/sketch/A1.geojson', {
    method: 'DELETE',
    headers: HEADERS,
  })
  const manifest = await request.fetch('/api/maps/demo-plant/draft/manifest', {
    method: 'PUT',
    headers: { ...HEADERS, 'content-type': 'application/yaml' },
    data: DEMO_MANIFEST,
  })
  expect(manifest.ok()).toBe(true)
}

test.afterAll(async ({ browser }) => {
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'admin', '/')
  await api(admin.request, 'DELETE', `/api/views/${VIEW}`)
  await api(admin.request, 'DELETE', `/api/maps/${MAP}`)
})

test('iteration 2, criteria 1, 3, 4 and 6: a map drawn from scratch, edited by two editors, published and live', async ({
  browser,
}) => {
  test.setTimeout(420_000) // many steps, each waiting for the autosave
  const FIT: Bounds = { min: [0, 0], max: [40, 25] }

  // Created from nothing: one floor, 40 × 25 m.
  const editor = await (await browser.newContext()).newPage()
  editor.on('dialog', (dialog) => void dialog.accept())
  await signIn(editor, 'editor', '/')
  await editor.getByRole('link', { name: 'Create a map' }).click() // from the home page
  await editor.fill('input[name=title]', `Drawn ${RUN}`)
  await editor.getByRole('button', { name: 'change' }).click()
  await editor.fill('input[name=slug]', MAP)
  await editor.check('input[name=visibility][value=workspace]')
  await editor.check('input[name=start][value=draw]')
  await editor.fill('input[name=width]', '40')
  await editor.fill('input[name=depth]', '25')
  await editor.getByRole('button', { name: 'Create and draw' }).click()
  await editor.waitForURL(`**/maps/${MAP}/edit/${FLOOR}`)
  await expect(editor.locator('.stage canvas')).toBeVisible()
  await saved(editor)

  // Walls, two racks, a danger and a picking zone, three fixtures from the library.
  await drawAs(editor, 'walls', 'l')
  for (const point of [
    [0, 12],
    [15, 12],
    [15, 0],
  ] as Point[])
    await click(editor, FIT, point)
  await editor.keyboard.press('Enter')
  await drawAs(editor, 'racks', 'r')
  await drag(editor, FIT, [20, 14], [36, 15])
  await drag(editor, FIT, [20, 18], [36, 19])
  await drawAs(editor, 'zone:danger', 'r')
  await drag(editor, FIT, [28, 2], [36, 8])
  await drawAs(editor, 'zone:picking', 'r')
  await drag(editor, FIT, [3, 15], [17, 22])
  for (const point of [
    [2, 2],
    [38, 2],
    [38, 23],
  ] as Point[]) {
    const at = await screen(editor, FIT, point)
    const stage = (await editor.locator('.stage').boundingBox())!
    await editor.locator('li[data-widget=extinguisher]').dragTo(editor.locator('.stage'), {
      targetPosition: { x: at.x - stage.x, y: at.y - stage.y },
    })
  }
  // The editor previews the floor after saving, without reloading the page.
  const preview = editor.waitForResponse((r) => r.url().endsWith(`/floors/${FLOOR}/build`))
  await saved(editor)
  expect((await preview).ok()).toBe(true)
  const drawn = await sketchIds(editor, MAP, FLOOR)
  expect(drawn).toHaveLength(9) // the floor, a wall, 2 racks, 2 zones, 3 fixtures
  expect(drawn).toEqual(expect.arrayContaining(['zone-danger-1', 'zone-picking-1', 'fixtures-3']))

  // Criterion 3: measures in metres, undo and redo.
  await editor.keyboard.press('v')
  await click(editor, FIT, [32, 5])
  await expect(editor.locator('aside.properties')).toContainText(
    'Area 48.00 m² · perimeter 28.00 m',
  )
  const dangerLayer = editor.locator('aside.layers li', { hasText: 'zone:danger' })
  await editor.keyboard.press('Delete')
  await expect(dangerLayer).toHaveCount(0)
  await editor.keyboard.press('Control+z')
  await expect(dangerLayer).toHaveCount(1)
  await editor.keyboard.press('Control+y')
  await expect(dangerLayer).toHaveCount(0)
  await editor.keyboard.press('Control+z')
  await expect(dangerLayer).toHaveCount(1)
  await saved(editor)

  // Criterion 4: someone else saves the same draft. The editor follows it (iteration 16):
  // with nothing unsaved it loads it again at once; with unsaved changes it stops and asks.
  const other = await openEditor(browser, 'admin', MAP, FLOOR)
  await drawAs(other, 'zone:office', 'r')
  await drag(other, FIT, [30, 15], [36, 20])
  await saved(other)
  await expect(editor.locator('aside.layers li', { hasText: 'zone:office' })).toHaveCount(1)
  await drawAs(editor, 'zone:storage', 'r')
  await drag(editor, FIT, [22, 21], [26, 24])
  // Before the editor's autosave, the other saves again (through the API, at once).
  const theirs = await other.request.get(`/api/maps/${MAP}/draft/floors/${FLOOR}/sketch`)
  const changed = await other.request.post(`/api/maps/${MAP}/draft/floors/${FLOOR}/edit`, {
    headers: { ...HEADERS, 'If-Match': theirs.headers().etag! },
    data: { sketch: await theirs.json(), hide: ['nothing-of-the-drawings'] },
  })
  expect(changed.ok(), await changed.text()).toBeTruthy()
  const banner = editor.locator('.conflict')
  await expect(banner).toContainText('changed this draft since you opened it')
  await banner.getByRole('button', { name: 'Reload the draft (lose my changes)' }).click()
  await saved(editor)
  await expect(editor.locator('aside.layers li', { hasText: 'zone:office' })).toHaveCount(1)
  expect(await sketchIds(editor, MAP, FLOOR)).toContain('zone-office-1') // nothing lost silently
  await other.close()

  // Published: in a view, and the zone engine uses the new zones.
  await editor.getByRole('button', { name: 'Publish' }).click()
  await editor.waitForURL(`**/maps/${MAP}`)
  expect(await publishedIds(editor, MAP, FLOOR)).toEqual(
    expect.arrayContaining(['zone-danger-1', 'zone-picking-1', 'fixtures-1']),
  )
  const created = await api(editor.request, 'POST', '/api/views', {
    id: VIEW,
    title: `Drawn ${RUN}`,
    maps: [MAP],
    visibility: 'workspace',
  })
  expect(created.status()).toBe(201)
  const viewer = await (await browser.newContext()).newPage()
  await signIn(viewer, 'viewer', `/v/${VIEW}`)
  await expect(viewer.locator('.live-map .status[data-status]')).toHaveText('live')

  const mqtt = await broker()
  const agv = `e2e-drawn-${RUN}`
  const topic = `floormesh/demo-plant/entities/agv/${agv}`
  const alerts: string[] = []
  mqtt.on('message', (at) => alerts.push(at))
  await mqtt.subscribeAsync('floormesh/demo-plant/alerts/#', { qos: 1 })
  try {
    await mqtt.publishAsync(
      topic,
      JSON.stringify({ x: 20, y: 5, floor: FLOOR, status: 'moving', tags: ['line-3'] }),
      { qos: 1 },
    )
    await mqtt.publishAsync(topic, JSON.stringify({ x: 32, y: 5, floor: FLOOR }), { qos: 1 })
    await eventually(
      async () => alerts.find((a) => a.endsWith(`/zone-danger-1/${agv}`)),
      15_000,
      200,
    )
  } finally {
    await mqtt.publishAsync(topic, '', { qos: 1 })
    await mqtt.endAsync()
  }
  // Done with it: its zone ids must not be taken for the next tests.
  await api(editor.request, 'DELETE', `/api/views/${VIEW}`)
  expect((await api(editor.request, 'DELETE', `/api/maps/${MAP}`)).status()).toBe(204)
})

test('iteration 2, criteria 2 and 6: the demo map corrected in the editor, hidden until published, rolled back @smoke', async ({
  browser,
}) => {
  const setup = await (await browser.newContext()).newPage()
  await signIn(setup, 'admin', '/')
  await resetDemoDraft(setup.request)
  const admin = await openEditor(browser, 'admin', 'demo-plant', 'A1')
  const map = (await (await admin.request.get('/api/maps/demo-plant')).json()) as {
    published: { number: number }
  }
  const original = map.published.number
  const scene = (await (
    await admin.request.get('/api/maps/demo-plant/floors/A1/scene.json')
  ).json()) as {
    bounds: Bounds
    primitives: { id: string; layer: string; kind: string; type: string; shape?: number[][] }[]
  }
  const FIT = scene.bounds
  const centre = (id: string): Point => {
    const shape = scene.primitives.find((p) => p.id === id)!.shape!
    return [
      shape.reduce((s, p) => s + p[0]!, 0) / shape.length,
      shape.reduce((s, p) => s + p[1]!, 0) / shape.length,
    ]
  }
  // A straight wall of the DXF: its footprint has 4 corners.
  const wall = scene.primitives.find(
    (p) => p.layer === 'A-WALL' && p.kind === 'wall' && p.shape?.length === 4,
  )!

  // Criterion 6: one floor of the demo builds in under a second.
  const started = Date.now()
  const build = await admin.request.post('/api/maps/demo-plant/draft/floors/A1/build', {
    headers: HEADERS,
  })
  expect(build.ok()).toBe(true)
  expect(Date.now() - started).toBeLessThan(1000)

  try {
    // Add a zone (with an id of our choosing), hide a wall of the DXF, convert the storage
    // zone to the sketch.
    await drawAs(admin, 'zone:office', 'r')
    await drag(admin, FIT, [44, 1], [48, 4])
    await admin.fill('input[name=prop-id]', ZONE)
    await admin.locator('input[name=prop-id]').press('Enter')
    await admin.locator('input[name=prop-id]').blur() // keys typed in fields are not shortcuts
    await expect(admin.locator('aside.properties')).toContainText(ZONE)
    await admin.keyboard.press('v')
    await click(admin, FIT, centre(wall.id))
    await expect(admin.locator('section.drawing')).toContainText(wall.id)
    await admin.locator('section.drawing').getByRole('button', { name: 'Hide' }).click()
    await expect(admin.locator('aside.layers')).toContainText(wall.id)
    await click(admin, FIT, centre('zone-storage-1'))
    await expect(admin.locator('section.drawing')).toContainText('zone-storage-1')
    await admin
      .locator('section.drawing')
      .getByRole('button', { name: 'Convert to sketch' })
      .click()
    await saved(admin)
    expect(await sketchIds(admin, 'demo-plant', 'A1')).toEqual(
      expect.arrayContaining([ZONE, 'zone-storage-1']),
    )

    // Viewers see none of it until it is published.
    const viewer = await (await browser.newContext()).newPage()
    await signIn(viewer, 'viewer', '/')
    const before = await publishedIds(viewer, 'demo-plant', 'A1')
    expect(before).toContain(wall.id)
    expect(before).not.toContain(ZONE)

    await admin.getByRole('button', { name: 'Publish' }).click()
    await admin.waitForURL('**/maps/demo-plant')
    const after = await publishedIds(viewer, 'demo-plant', 'A1')
    expect(after).not.toContain(wall.id)
    expect(after).toEqual(expect.arrayContaining([ZONE, 'zone-storage-1']))
  } finally {
    // Rolling back publishes the previous version again (and leaves the demo as it was).
    const rollback = await api(admin.request, 'POST', '/api/maps/demo-plant/rollback', {
      version: original,
    })
    expect([200, 409]).toContain(rollback.status()) // 409: nothing was published
    await resetDemoDraft(setup.request)
  }
  const restored = await publishedIds(admin, 'demo-plant', 'A1')
  expect(restored).toContain(wall.id)
  expect(restored).not.toContain(ZONE)
})

test('iteration 2, criterion 5: viewers cannot open the editor @smoke', async ({ page }) => {
  await signIn(page, 'viewer', '/maps/demo-plant')
  await expect(page.locator('main')).toContainText('Demo plant')
  await expect(page.getByRole('link', { name: /in the editor/ })).toHaveCount(0)

  await page.goto('/maps/demo-plant/edit/A1')
  await expect(page.getByRole('alert')).toContainText('Editing this map needs write access.')
  const sketch = { type: 'FeatureCollection', features: [] }
  for (const [method, url, data] of [
    ['GET', '/api/maps/demo-plant/draft/floors/A1/sketch', undefined],
    ['PUT', '/api/maps/demo-plant/draft/floors/A1/sketch', sketch],
    ['POST', '/api/maps/demo-plant/draft/floors/A1/build', undefined],
    ['POST', '/api/maps/demo-plant/draft/check', undefined],
  ] as const) {
    expect((await api(page.request, method, url, data)).status(), `${method} ${url}`).toBe(403)
  }
})
