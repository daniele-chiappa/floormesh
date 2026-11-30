/**
 * Iteration 9 (windows, places, shop-floor devices, alarms and sirens, walking
 * routes): the plan's acceptance criteria, on the demo and on entities the
 * test publishes on MQTT. What is drawn is read from the engine (`inspect()`,
 * `project()`); pixels are not compared.
 */
import {
  expect,
  test,
  type Browser,
  type CDPSession,
  type Locator,
  type Page,
} from '@playwright/test'
import type { MqttClient } from 'mqtt'

import {
  api,
  broker,
  closeContextsAfterEach,
  outsideBreaks,
  panelIds,
  RUN,
  signIn,
} from './support'

closeContextsAfterEach()

interface EngineHandle {
  project(id: string): { x: number; y: number } | null
  pickAt(x: number, y: number): void
  inspect(): { selected: string | null; highlighted: string | null }
  view: { center: { x: number; y: number } }
}

function stage(page: Page): Locator {
  return page.locator('.live-map .stage')
}

type Stage = { engine: EngineHandle }

/** Where an entity is drawn on the map (its popup's anchor), or `null`. */
function projected(page: Page, id: string): Promise<{ x: number; y: number } | null> {
  return stage(page).evaluate((el, id) => (el as unknown as Stage).engine.project(id), id)
}

/** The entity ringed because its window is hovered. */
function highlighted(page: Page): Promise<string | null> {
  return stage(page).evaluate((el) => (el as unknown as Stage).engine.inspect().highlighted)
}

/** Move the map by `dx` metres. */
function pan(page: Page, dx: number): Promise<void> {
  return stage(page).evaluate((el, dx) => {
    const view = (el as unknown as Stage).engine.view
    view.center = { x: view.center.x + dx, y: view.center.y }
  }, dx)
}

/** Click an entity where it is drawn; under a window, as the map would take the click. */
async function clickEntity(page: Page, id: string): Promise<void> {
  const box = (await stage(page).boundingBox())!
  await expect.poll(() => projected(page, id)).not.toBeNull()
  const point = (await projected(page, id))!
  const at = { x: box.x + point.x, y: box.y + point.y + 2 }
  const onMap = await page.evaluate(
    ({ x, y }) => document.elementFromPoint(x, y)?.tagName === 'CANVAS',
    at,
  )
  if (onMap) await page.mouse.click(at.x, at.y)
  else
    await stage(page).evaluate((el, { x, y }) => (el as unknown as Stage).engine.pickAt(x, y), {
      x: point.x,
      y: point.y + 2,
    })
}

/** Pick a moving entity where it is drawn now, in the page: no time for it to move away. */
async function pickEntity(page: Page, id: string): Promise<void> {
  await expect.poll(() => projected(page, id)).not.toBeNull()
  await stage(page).evaluate((el, id) => {
    const engine = (el as unknown as Stage).engine
    const at = engine.project(id)!
    engine.pickAt(at.x, at.y + 2)
  }, id)
}

async function sizeOf(locator: Locator): Promise<{ width: number; height: number }> {
  const box = (await locator.boundingBox())!
  return { width: Math.round(box.width), height: Math.round(box.height) }
}

async function boxOf(locator: Locator): Promise<{ x: number; y: number }> {
  const box = (await locator.boundingBox())!
  return { x: Math.round(box.x), y: Math.round(box.y) }
}

/** Drag a window by its header to `to` (page pixels), in steps. */
async function dragHeader(
  page: Page,
  window: Locator,
  to: { x: number; y: number },
): Promise<void> {
  const grip = (await window.locator('.bar .title').boundingBox())!
  const from = { x: grip.x + 10, y: grip.y + grip.height / 2 }
  await page.mouse.move(from.x, from.y)
  await page.mouse.down()
  await page.mouse.move((from.x + to.x) / 2, (from.y + to.y) / 2, { steps: 5 })
  await page.mouse.move(to.x, to.y, { steps: 5 })
  await page.mouse.up()
}

/**
 * A view of AGVs of the test's own, published on MQTT (the demo's open their
 * danger popups now and then, and would take the current popup), and a
 * viewer looking at it.
 */
async function windowsView(
  browser: Browser,
  name: string,
  count: number,
  view: Record<string, unknown> = {},
): Promise<{
  page: Page
  admin: Page
  slug: string
  ids: string[]
  mqtt: MqttClient
  publish(id: string, body: Record<string, unknown>): Promise<unknown>
  remove(id: string): Promise<unknown>
  cleanup(): Promise<void>
}> {
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'admin', '/')
  const slug = `i9-${name}-${RUN}`
  const tag = `e2e-${name}-${RUN}`
  const ids = Array.from({ length: count }, (_, i) => `e2e-${name}-${i}-${RUN}`)
  const created = await api(admin.request, 'POST', '/api/views', {
    id: slug,
    title: 'Windows',
    maps: ['demo-plant'],
    floors: ['A1'],
    filters: { kinds: ['agv'], tags_any: [tag] },
    visibility: 'workspace',
    ...view,
  })
  expect(created.status(), await created.text()).toBe(201)
  const mqtt = await broker()
  const topic = (id: string) => `floormesh/demo-plant/entities/agv/${id}`
  const publish = (id: string, body: Record<string, unknown>) =>
    mqtt.publishAsync(topic(id), JSON.stringify(body), { qos: 1 })
  const remove = (id: string) => mqtt.publishAsync(topic(id), '', { qos: 1 })
  for (const [i, id] of ids.entries()) {
    await publish(id, { x: 20 + 6 * i, y: 20, status: 'idle', battery: 80 - i, tags: [tag] })
  }
  const page = await (await browser.newContext()).newPage()
  await signIn(page, 'viewer', `/v/${slug}`)
  await expect.poll(() => panelIds(page)).toContain(ids.at(-1))
  return {
    page,
    admin,
    slug,
    ids,
    mqtt,
    publish,
    remove,
    async cleanup() {
      for (const id of ids) await remove(id)
      await mqtt.endAsync()
      await api(admin.request, 'DELETE', `/api/views/${slug}`)
    },
  }
}

test.describe('iteration 9', () => {
  // Maps and views of runs cut short would clash with this one's (zone ids are unique).
  test.beforeAll(async ({ browser }) => {
    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin', '/')
    for (const kind of ['views', 'maps'] as const) {
      const listed = (await (await api(admin.request, 'GET', `/api/${kind}`)).json()) as {
        slug: string
      }[]
      for (const { slug } of listed.filter((l) => l.slug.startsWith('i9-'))) {
        await api(admin.request, 'DELETE', `/api/${kind}/${slug}`)
      }
    }
    await admin.context().close()
  })

  test('criterion 1: a popup detached stays where it is put, live, and Esc closes only the current one', async ({
    browser,
  }) => {
    const site = await windowsView(browser, 'win', 2)
    const { page, publish } = site
    const [first, second] = site.ids as [string, string]
    try {
      // The popup opens on its entity, and is detached into a window of its own.
      await clickEntity(page, first)
      const current = page.locator('.entity-popup.popup')
      await expect(current).toHaveAttribute('data-entity', first)
      await expect(current).not.toHaveClass(/floating/)
      await current.locator('button[name=detach]').click()
      const kept = page.locator(`.entity-window.kept[data-entity="${first}"]`)
      await expect(kept).toHaveClass(/floating/)
      await expect(current).toHaveCount(0)

      // Dragged by its header, it goes where it is put.
      const before = await boxOf(kept)
      const size = await sizeOf(kept)
      const title = kept.locator('.bar .title')
      const grip = (await title.boundingBox())!
      const from = { x: grip.x + 10, y: grip.y + grip.height / 2 }
      await page.mouse.move(from.x, from.y)
      await page.mouse.down()
      await page.mouse.move(from.x - 75, from.y + 60, { steps: 5 })
      await page.mouse.move(from.x - 150, from.y + 120, { steps: 5 })
      await page.mouse.up()
      const placed = await boxOf(kept)
      expect(await sizeOf(kept)).toEqual(size) // and stays the size it was
      expect(Math.abs(placed.x - (before.x - 150))).toBeLessThanOrEqual(2)
      expect(Math.abs(placed.y - (before.y + 120))).toBeLessThanOrEqual(2)

      // The map moves and so does the entity: the window stays, and shows what is new.
      const drawnBefore = await projected(page, first)
      await pan(page, 3)
      await publish(first, { x: 23, y: 21, battery: 42 })
      await expect(kept).toContainText('42 %')
      expect(await projected(page, first)).not.toEqual(drawnBefore)
      expect(await boxOf(kept)).toEqual(placed)

      // Hovering it rings its entity; Locate brings the entity to the middle of the map.
      await kept.hover()
      await expect.poll(() => highlighted(page)).toBe(first)
      await page.mouse.move(5, 400)
      await expect.poll(() => highlighted(page)).toBeNull()
      await kept.locator('button[name=locate]').click()
      const middle = (await stage(page).boundingBox())!
      const located = (await projected(page, first))!
      expect(Math.abs(located.x - middle.width / 2)).toBeLessThan(20)
      expect(Math.abs(located.y - middle.height / 2)).toBeLessThan(20)

      // Another click opens another popup; Esc closes that one only.
      await clickEntity(page, second)
      await expect(current).toHaveAttribute('data-entity', second)
      await page.keyboard.press('Escape')
      await expect(current).toHaveCount(0)
      await expect(kept).toBeVisible()

      // Clicked again, an entity with a window of its own raises it instead.
      await clickEntity(page, first)
      await expect(current).toHaveCount(0)

      // Popups may open in a window already, and the browser remembers it.
      await page.selectOption('select[name=popup-mode]', 'floating')
      await clickEntity(page, second)
      await expect(current).toHaveClass(/floating/)
      await expect(current).toHaveAttribute('data-entity', second)
      await page.reload()
      await expect(page.locator('select[name=popup-mode]')).toHaveValue('floating')
      await page.selectOption('select[name=popup-mode]', 'anchored')

      // The window kept is open again after the reload (the layout stays, criterion 2)...
      await expect(kept).toBeVisible()
      await expect(kept).toContainText('42 %')
      await expect(current).toHaveCount(0)

      // ...and one whose entity leaves the view says so, and keeps what it showed.
      await site.remove(first)
      await expect(kept).toHaveClass(/gone/)
      await expect(kept).toContainText('No longer in the view')
      await expect(kept).toContainText('42 %')
      await kept.locator('button.close').click()
      await expect(kept).toHaveCount(0)
    } finally {
      await site.cleanup()
    }
  })

  test('criterion 2: windows docked at the right, in a column or as tabs, stay so after a reload', async ({
    browser,
  }) => {
    const site = await windowsView(browser, 'dock', 3)
    const { page, ids } = site
    try {
      const map = (await page.locator('.live-map .map').boundingBox())!
      const right = page.locator('.dock-area[data-area=right]')
      const docked = page.locator('.entity-window.docked[data-area=right]')

      // Three popups detached, and dragged to the right edge of the map one by one.
      for (const [i, id] of ids.entries()) {
        await clickEntity(page, id)
        await page.locator('.entity-popup.popup button[name=detach]').click()
        const kept = page.locator(`.entity-window.kept[data-entity="${id}"]`)
        // At the right edge first, then below the windows there: each goes last.
        const to = { x: map.x + map.width - 12, y: map.y + (i ? map.height - 60 : 120) }
        const grip = (await kept.locator('.bar .title').boundingBox())!
        await page.mouse.move(grip.x + 10, grip.y + grip.height / 2)
        await page.mouse.down()
        await page.mouse.move(to.x - 60, to.y, { steps: 5 })
        await page.mouse.move(to.x, to.y, { steps: 5 })
        await expect(page.locator('.drop-preview')).toBeVisible() // where it will go
        await page.mouse.up()
        await expect(kept).toHaveAttribute('data-area', 'right')
      }
      await expect(right).toHaveAttribute('data-mode', 'column')
      await expect(docked).toHaveCount(3)
      const column = await Promise.all(
        ids.map((id) => boxOf(docked.and(page.locator(`[data-entity="${id}"]`)))),
      )
      expect(new Set(column.map((b) => b.x)).size).toBe(1) // one above the other
      expect(column.map((b) => b.y)).toEqual(column.map((b) => b.y).sort((a, b) => a - b))
      const floor = (await stage(page).boundingBox())!
      expect(floor.x + floor.width).toBeLessThanOrEqual((await right.boundingBox())!.x + 1)

      // Hovering a docked window rings its entity.
      await docked.first().hover()
      await expect.poll(() => highlighted(page)).toBe(ids[0])

      // One collapses to its header.
      const middle = docked.and(page.locator(`[data-entity="${ids[1]}"]`))
      await middle.locator('button[name=collapse]').click()
      await expect.poll(async () => (await sizeOf(middle)).height).toBeLessThan(30)

      // As tabs, one at a time.
      await right.locator('button[name=area-tabs]').click()
      await expect(right).toHaveAttribute('data-mode', 'tabs')
      await expect(right.locator('.tab')).toHaveCount(3)
      await expect(page.locator('.entity-window.docked:visible')).toHaveCount(1)
      await right.locator('.tab', { hasText: ids[0]! }).click()
      await expect(page.locator('.entity-window.docked:visible')).toHaveAttribute(
        'data-entity',
        ids[0]!,
      )

      // The layout stays after a reload.
      await page.reload()
      await expect(page.locator('.live-map .toolbar .status')).toHaveText('live')
      await expect(right).toHaveAttribute('data-mode', 'tabs')
      await expect(right.locator('.tab')).toHaveCount(3)
      await expect(page.locator('.entity-window.docked:visible')).toHaveAttribute(
        'data-entity',
        ids[0]!,
      )
      await expect(page.locator('.entity-window.docked:visible')).toContainText(ids[0]!)

      // Dragged out of its area, a window floats again; the area goes when it is empty.
      await right.locator('button[name=area-column]').click()
      for (const id of ids) {
        const w = page.locator(`.entity-window[data-entity="${id}"]`)
        await dragHeader(page, w, { x: map.x + map.width / 2, y: map.y + map.height / 2 })
        await expect(w).toHaveClass(/floating/)
      }
      await expect(right).toHaveCount(0)
    } finally {
      await site.cleanup()
    }
  })

  test('criterion 3: a view opens with its default layout, through share links and embeds too @smoke', async ({
    browser,
  }) => {
    const docked = (id: string) => ({
      entity: id,
      template: 'popup',
      tool: null,
      dock: 'right',
      rect: null,
      collapsed: false,
      active: false,
    })
    const ids = [0, 1, 2].map((i) => `e2e-room-${i}-${RUN}`)
    const site = await windowsView(browser, 'room', 3, {
      visibility: 'public',
      layout: { areas: { right: { mode: 'tabs' } }, windows: [docked(ids[0]!), docked(ids[1]!)] },
    })
    const { page, admin, slug } = site
    try {
      // A viewer without a layout of their own: the view's.
      const right = page.locator('.dock-area[data-area=right]')
      await expect(right).toHaveAttribute('data-mode', 'tabs')
      await expect(right.locator('.tab')).toHaveCount(2)
      await expect(page.locator('.entity-window.docked:visible')).toContainText(ids[0]!)

      // Their own changes stay theirs; Default layout brings the view's back.
      await page.locator('.entity-window.docked:visible button.close').click()
      await expect(right.locator('.tab')).toHaveCount(1)
      await page.reload()
      await expect(right.locator('.tab')).toHaveCount(1)
      await page.click('button[name=layout-reset]')
      await expect(right.locator('.tab')).toHaveCount(2)
      await expect(page.locator('button[name=layout-save]')).toHaveCount(0) // they may only read it

      // Its admin lays it out otherwise and saves that as the view's default.
      await admin.goto(`/v/${slug}`)
      await expect(admin.locator('.live-map .toolbar .status')).toHaveText('live')
      const theirs = admin.locator('.dock-area[data-area=right]')
      await expect(theirs.locator('.tab')).toHaveCount(2)
      await theirs.locator('button[name=area-column]').click()
      await clickEntity(admin, ids[2]!)
      await admin.locator('.entity-popup.popup button[name=detach]').click()
      await admin.click('button[name=layout-save]')
      await expect(admin.locator('.layout-note')).toContainText('these 3 windows')
      const saved = (await (await api(admin.request, 'GET', `/api/views/${slug}`)).json()) as {
        spec: { layout: { areas: { right: { mode: string } }; windows: { entity: string }[] } }
      }
      expect(saved.spec.layout.areas.right.mode).toBe('column')
      expect(saved.spec.layout.windows.map((w) => w.entity)).toEqual(ids)

      // A share link and an embed open with the new default.
      const created = await api(admin.request, 'POST', `/api/views/${slug}/shares`, {
        label: 'e2e',
        embed: true,
      })
      expect(created.status(), await created.text()).toBe(201)
      const { path } = (await created.json()) as { path: string }
      const wall = await (await browser.newContext()).newPage()
      await wall.goto(path)
      await expect(wall.locator('.toolbar .status')).toHaveText('live')
      await expect(wall.locator('.side-panel')).toHaveCount(0)
      const shown = wall.locator('.dock-area[data-area=right]')
      await expect(shown).toHaveAttribute('data-mode', 'column')
      await expect(wall.locator('.entity-window.docked')).toHaveCount(2)
      await expect(wall.locator(`.entity-window.floating[data-entity="${ids[2]}"]`)).toBeVisible()
      await expect(wall.locator('.entity-window.docked').first()).toContainText(ids[0]!)
    } finally {
      await site.cleanup()
    }
  })

  test('criterion 4: a department with work centres nested in the editor; its tree, counts and filter in the view', async ({
    browser,
  }) => {
    const MAP = `i9-plant-${RUN}`
    const FLOOR = `P${RUN}`.toUpperCase()
    const VIEW = `i9-places-${RUN}`
    const square = (id: string, x0: number, y0: number, x1: number, y1: number, extra = {}) => ({
      type: 'Feature',
      geometry: {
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
      },
      properties: { layer: 'zone:storage', generator: 'zone', type: 'storage', id, ...extra },
    })
    const editor = await (await browser.newContext()).newPage()
    await signIn(editor, 'editor', '/')
    const created = await api(editor.request, 'POST', '/api/maps', {
      slug: MAP,
      title: `Places ${RUN}`,
      visibility: 'workspace',
    })
    expect(created.status(), await created.text()).toBe(201)
    const mqtt = await broker()
    const agv = `e2e-place-agv-${RUN}`
    const fork = `e2e-place-fork-${RUN}`
    try {
      const manifest = await editor.request.fetch(`/api/maps/${MAP}/draft/manifest`, {
        method: 'PUT',
        headers: { 'X-FloorMesh-Request': '1', 'content-type': 'application/yaml' },
        data: `floors:\n  - {id: ${FLOOR}, name: Production, elevation: 0}\n`,
      })
      expect(manifest.ok(), await manifest.text()).toBe(true)
      const sketch = {
        type: 'FeatureCollection',
        features: [
          square('hall', 0, 0, 40, 20, { level: 'department', name: 'Assembly hall' }),
          square('cell-1', 2, 2, 12, 12, { level: 'work_centre', name: 'Cell 1' }),
          square('cell-2', 20, 2, 30, 12, { level: 'work_centre', name: 'Cell 2' }),
          square('porch', 36, 15, 46, 25, { level: 'work_unit', name: 'Porch', parent: 'hall' }),
        ],
      }
      const put = await editor.request.fetch(`/api/maps/${MAP}/draft/floors/${FLOOR}/sketch`, {
        method: 'PUT',
        headers: { 'X-FloorMesh-Request': '1', 'content-type': 'application/json' },
        data: JSON.stringify(sketch),
      })
      expect(put.ok(), await put.text()).toBe(true)

      // The editor shows the tree the server built, and warns of the porch outside the hall.
      await editor.goto(`/maps/${MAP}/edit/${FLOOR}`)
      const tree = editor.locator('section.places li')
      await expect(tree).toHaveText([
        /Assembly hall\s*department/,
        /Cell 1\s*work_centre/,
        /Cell 2\s*work_centre/,
        /Porch\s*work_unit/,
      ])
      await expect(editor.locator('section.warnings')).toContainText(
        "zone 'porch' reaches outside its parent 'hall'",
      )
      const padding = (id: string) =>
        tree.and(editor.locator(`[data-place="${id}"]`)).evaluate((el) => el.style.paddingLeft)
      expect([await padding('hall'), await padding('cell-1')]).toEqual(['0px', '14px'])

      // A work centre becomes a work unit of the other, from its properties.
      await tree.and(editor.locator('[data-place="cell-2"]')).locator('button').click()
      await expect(editor.locator('input[name=prop-level]')).toHaveValue('work_centre')
      await editor.fill('input[name=prop-level]', 'Work unit')
      await editor.locator('input[name=prop-level]').blur()
      await editor.fill('input[name=prop-parent]', 'cell-1')
      await editor.locator('input[name=prop-parent]').blur()
      await expect(editor.locator('.status')).toHaveText('All changes saved', { timeout: 15_000 })
      await expect(tree.and(editor.locator('[data-place="cell-2"]'))).toContainText('work_unit')
      await expect.poll(() => padding('cell-2'), { timeout: 15_000 }).toBe('28px') // under Cell 1 now
      const published = await api(editor.request, 'POST', `/api/maps/${MAP}/publish`)
      expect(published.status(), await published.text()).toBe(200)

      // A view of the hall: the porch, outside it, is part of it all the same.
      const view = await api(editor.request, 'POST', '/api/views', {
        id: VIEW,
        title: 'Assembly',
        maps: [MAP],
        filters: { zones: ['hall'] },
        visibility: 'workspace',
      })
      expect(view.status(), await view.text()).toBe(201)
      const topic = (kind: string, id: string) => `floormesh/demo-plant/entities/${kind}/${id}`
      await mqtt.publishAsync(topic('agv', agv), JSON.stringify({ x: 5, y: 5, floor: FLOOR }), {
        qos: 1,
      })
      await mqtt.publishAsync(
        topic('forklift', fork),
        JSON.stringify({ x: 44, y: 23, floor: FLOOR }),
        { qos: 1 },
      )
      const page = await (await browser.newContext()).newPage()
      await signIn(page, 'viewer', `/v/${VIEW}`)
      await expect.poll(async () => (await panelIds(page)).sort()).toEqual([agv, fork].sort())

      await page.click('button[name=places]')
      const panel = page.locator('.entity-window[data-tool=places]')
      await expect(panel).toHaveAttribute('data-area', 'right')
      const row = (id: string) => panel.locator(`[data-place="${id}"]`)
      await expect(row('hall')).toContainText('1 agv · 1 forklift')
      await expect(row('cell-1')).toContainText('1 agv')
      await expect(row('cell-2')).toContainText('empty')
      await expect(row('porch')).toContainText('1 forklift')

      // A click shows the place on the map.
      await row('porch').locator('button.name').click()
      await expect
        .poll(() =>
          stage(page).evaluate((el) => {
            const center = (el as unknown as Stage).engine.view.center
            return [Math.round(center.x), Math.round(center.y)]
          }),
        )
        .toEqual([41, 20])
    } finally {
      await mqtt.publishAsync(`floormesh/demo-plant/entities/agv/${agv}`, '', { qos: 1 })
      await mqtt.publishAsync(`floormesh/demo-plant/entities/forklift/${fork}`, '', { qos: 1 })
      await mqtt.endAsync()
      const admin = await (await browser.newContext()).newPage()
      await signIn(admin, 'admin', '/')
      await api(admin.request, 'DELETE', `/api/views/${VIEW}`)
      await api(admin.request, 'DELETE', `/api/maps/${MAP}`)
    }
  })

  test("criterion 6, carts: an operator runs a widget's actions from its window; viewers see the result, without buttons @smoke", async ({
    browser,
  }) => {
    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin', '/')
    const VIEW = `i9-carts-${RUN}`
    const created = await api(admin.request, 'POST', '/api/views', {
      id: VIEW,
      title: 'Carts',
      maps: ['demo-plant'],
      filters: { kinds: ['cart'] },
      visibility: 'workspace',
    })
    expect(created.status(), await created.text()).toBe(201)
    const CART = 'cart-01'
    let original: unknown
    try {
      const operator = await (await browser.newContext()).newPage()
      await signIn(operator, 'operator', `/v/${VIEW}`)
      await expect.poll(() => panelIds(operator)).toContain(CART)
      const viewer = await (await browser.newContext()).newPage()
      await signIn(viewer, 'viewer', `/v/${VIEW}`)
      await expect.poll(() => panelIds(viewer)).toContain(CART)
      original = await operator.locator('.live-map .stage').evaluate(
        (el, id) =>
          (
            el as unknown as {
              engine: { entity(id: string): { attributes: Record<string, unknown> } }
            }
          ).engine.entity(id).attributes.load,
        CART,
      )

      await clickEntity(operator, CART)
      const window = operator.locator('.entity-popup.popup')
      await expect(window).toHaveAttribute('data-entity', CART)
      if (original === 'full') {
        await window.locator('button[name=action-emptied]').click()
        await expect(operator.locator('.toast')).toContainText('Emptied: done')
      }
      await expect(window).toContainText('Load: empty')
      await window.locator('button[name=action-loaded]').click()
      await expect(operator.locator('.toast')).toContainText('Loaded: done')
      await expect(window).toContainText('Load: full')
      await expect(window.locator('button[name=action-emptied]')).toBeVisible() // its `when`
      await expect(window.locator('button[name=action-loaded]')).toHaveCount(0)

      // A field to fill: the note.
      await window.locator('button[name=action-note]').click()
      await window.locator('input[name=action-note]').fill(`checked ${RUN}`)
      await window.locator('button[name=action-run]').click()
      await expect(window).toContainText(`checked ${RUN}`)

      // The viewer sees it all, and may do none of it.
      await clickEntity(viewer, CART)
      const theirs = viewer.locator('.entity-popup.popup')
      await expect(theirs).toContainText('Load: full')
      await expect(theirs).toContainText(`checked ${RUN}`)
      await expect(theirs.locator('.widget-actions')).toHaveCount(0)
      const refused = await api(
        viewer.request,
        'POST',
        `/api/views/${VIEW}/entities/${CART}/actions/emptied`,
        { fields: {} },
      )
      expect(refused.status()).toBe(403)
    } finally {
      const operator = await (await browser.newContext()).newPage()
      await signIn(operator, 'operator', '/')
      if (original !== 'full') {
        await api(operator.request, 'POST', `/api/views/${VIEW}/entities/${CART}/actions/emptied`, {
          fields: {},
        })
      }
      await api(admin.request, 'DELETE', `/api/views/${VIEW}`)
    }
  })

  test("criterion 6, commands: an AGV stopped and resumed from its window; a device's answer, or its silence", async ({
    browser,
  }) => {
    test.setTimeout(300_000)
    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin', '/')
    const VIEW = `i9-commands-${RUN}`
    const MQTT_AGV = `e2e-cmd-${RUN}`
    const created = await api(admin.request, 'POST', '/api/views', {
      id: VIEW,
      title: 'Commands',
      maps: ['demo-plant'],
      filters: { kinds: ['agv'], where: `id == 'agv-01' or id == '${MQTT_AGV}'` },
      visibility: 'workspace',
    })
    expect(created.status(), await created.text()).toBe(201)
    const mqtt = await broker()
    const commands: { topic: string; body: Record<string, unknown> }[] = []
    mqtt.on('message', (topic, payload) => {
      if (!topic.endsWith('/reply')) commands.push({ topic, body: JSON.parse(payload.toString()) })
    })
    await mqtt.subscribeAsync('floormesh/demo-plant/commands/#', { qos: 1 })
    const status = (page: Page, id: string) =>
      stage(page).evaluate(
        (el, id) =>
          (
            el as unknown as { engine: { entity(id: string): { status: string } | undefined } }
          ).engine.entity(id)?.status,
        id,
      )
    try {
      const page = await (await browser.newContext()).newPage()
      page.on('dialog', (dialog) => void dialog.accept()) // "Stop this vehicle where it is?"
      await signIn(page, 'operator', `/v/${VIEW}`)
      await expect.poll(() => panelIds(page)).toContain('agv-01')

      // The simulated AGV stops where it is, and goes on when resumed.
      await pickEntity(page, 'agv-01')
      await expect(page.locator('.entity-popup.popup')).toHaveAttribute('data-entity', 'agv-01')
      // It follows the AGV until the pointer is over it: never "stable" for Playwright, and a
      // click at where it was can miss it (it goes below the AGV near the toolbar). The click
      // goes to the button itself, as in i11 and i14.
      await page.locator('.entity-popup.popup button[name=detach]').dispatchEvent('click')
      const agv = page.locator('.entity-window.kept[data-entity="agv-01"]')
      await agv.locator('button[name=action-stop]').click()
      await expect(page.locator('.toast')).toContainText('Stop: done')
      await expect.poll(() => status(page, 'agv-01')).toBe('stopped')
      const at = await projected(page, 'agv-01')
      await page.waitForTimeout(2000)
      expect(await projected(page, 'agv-01')).toEqual(at)
      await agv.locator('button[name=action-resume]').click()
      await expect(page.locator('.toast')).toContainText('Resume: done')
      await expect.poll(() => status(page, 'agv-01')).toBe('moving')

      // An AGV on MQTT: the command goes to its topic, and its answer comes back.
      await mqtt.publishAsync(
        `floormesh/demo-plant/entities/agv/${MQTT_AGV}`,
        JSON.stringify({ x: 20, y: 20, status: 'moving' }),
        { qos: 1 },
      )
      await expect.poll(() => panelIds(page)).toContain(MQTT_AGV)
      await clickEntity(page, MQTT_AGV)
      await expect(page.locator('.entity-popup.popup')).toHaveAttribute('data-entity', MQTT_AGV)
      await page.locator('.entity-popup.popup button[name=detach]').click()
      const other = page.locator(`.entity-window.kept[data-entity="${MQTT_AGV}"]`)
      await other.locator('button[name=action-stop]').click()
      await expect.poll(() => commands.length).toBe(1)
      const [sent] = commands
      expect(sent!.topic).toBe(`floormesh/demo-plant/commands/agv/${MQTT_AGV}`)
      expect(sent!.body).toMatchObject({ command: 'stop', entity: MQTT_AGV, args: {} })
      await mqtt.publishAsync(
        `${sent!.topic}/reply`,
        JSON.stringify({ id: sent!.body.id, outcome: 'done', message: 'braking' }),
        { qos: 1 },
      )
      await expect(page.locator('.toast')).toContainText('Stop: done (braking)')

      // A device that does not answer: the window says so, after the connector's timeout.
      await other.locator('button[name=action-stop]').click()
      await expect(page.locator('.toast')).toContainText('Stop: no answer from the device', {
        timeout: 25_000,
      })
    } finally {
      await mqtt.publishAsync(`floormesh/demo-plant/entities/agv/${MQTT_AGV}`, '', { qos: 1 })
      await mqtt.endAsync()
      const operator = await (await browser.newContext()).newPage()
      await signIn(operator, 'operator', '/')
      await api(operator.request, 'POST', `/api/views/${VIEW}/entities/agv-01/actions/resume`, {
        fields: {},
      })
      await api(admin.request, 'DELETE', `/api/views/${VIEW}`)
    }
  })

  test('criteria 5 and 6, the workbench: fed on MQTT, run from its window, summed up by place', async ({
    browser,
  }) => {
    test.setTimeout(360_000)
    const MAP = `i9-bench-${RUN}`
    const FLOOR = `B${RUN}`.toUpperCase()
    const VIEW = `i9-benches-${RUN}`
    const COUNTER = `e2e-cnt-${RUN}`
    const BENCH = `wb-${RUN}`
    const square = (id: string, x0: number, x1: number, extra = {}) => ({
      type: 'Feature',
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [x0, 0],
            [x1, 0],
            [x1, 20],
            [x0, 20],
            [x0, 0],
          ],
        ],
      },
      properties: { layer: 'zone:storage', generator: 'zone', type: 'storage', id, ...extra },
    })
    const editor = await (await browser.newContext()).newPage()
    await signIn(editor, 'editor', '/')
    const headers = { 'X-FloorMesh-Request': '1' }
    expect(
      (
        await api(editor.request, 'POST', '/api/maps', {
          slug: MAP,
          title: `Benches ${RUN}`,
          visibility: 'workspace',
        })
      ).status(),
    ).toBe(201)
    const mqtt = await broker()
    const counter = (count: number) =>
      mqtt.publishAsync(
        `floormesh/demo-plant/entities/counter/${COUNTER}`,
        JSON.stringify({ status: 'running', count }),
        { qos: 1 },
      )
    try {
      await editor.request.fetch(`/api/maps/${MAP}/draft/manifest`, {
        method: 'PUT',
        headers: { ...headers, 'content-type': 'application/yaml' },
        data: `floors:\n  - {id: ${FLOOR}, name: Assembly, elevation: 0}\n`,
      })
      const sketch = {
        type: 'FeatureCollection',
        features: [
          square('dept', 0, 40, { level: 'department', name: 'Assembly' }),
          square('cell', 2, 12, { level: 'work_centre', name: 'Cell 1' }),
          {
            type: 'Feature',
            geometry: { type: 'Point', coordinates: [6, 10] },
            properties: {
              layer: 'fixtures',
              generator: 'fixture',
              widget: 'workbench',
              id: BENCH,
              sources: `counter:${COUNTER}`,
            },
          },
        ],
      }
      const put = await editor.request.fetch(`/api/maps/${MAP}/draft/floors/${FLOOR}/sketch`, {
        method: 'PUT',
        headers: { ...headers, 'content-type': 'application/json' },
        data: JSON.stringify(sketch),
      })
      expect(put.ok(), await put.text()).toBe(true)
      expect((await api(editor.request, 'POST', `/api/maps/${MAP}/publish`)).status()).toBe(200)
      expect(
        (
          await api(editor.request, 'POST', '/api/views', {
            id: VIEW,
            title: 'Benches',
            maps: [MAP],
            visibility: 'workspace',
          })
        ).status(),
      ).toBe(201)
      // Neither in a break of the demo's calendar nor into one: no work is measured then
      // (criterion 8), and the bench's rate would have too little to go by. Nor across the
      // start of a shift: the place's pieces made in the shift would begin again there.
      const planner = await (await browser.newContext()).newPage()
      await signIn(planner, 'planner', '/')
      await outsideBreaks(planner.request, VIEW, 6 * 60_000)

      // The bench is on the map, offline until its counter reports.
      const operator = await (await browser.newContext()).newPage()
      acceptDialogs(operator)
      await signIn(operator, 'operator', `/v/${VIEW}`)
      await expect.poll(() => panelIds(operator)).toContain(BENCH)
      const firstReading = Date.now()
      await counter(0)
      await clickEntity(operator, BENCH)
      const window = operator.locator('.entity-popup.popup')
      await expect(window).toContainText('running') // its counter's status
      await window.locator('button[name=detach]').click()
      const bench = operator.locator(`.entity-window.kept[data-entity="${BENCH}"]`)

      // An order set up and started from its window.
      await bench.locator('button[name=action-setup]').click()
      await bench.locator('input[name=action-order]').fill(`PO-${RUN}`)
      await bench.locator('input[name=action-target]').fill('50')
      await bench.locator('button[name=action-run]').click()
      await expect(bench).toContainText(`PO-${RUN}`)
      await bench.locator('button[name=action-start]').click()
      await expect(bench).toContainText('Phaserunning')
      const started = Date.now()

      // Viewers see it, and may not run it.
      const viewer = await (await browser.newContext()).newPage()
      await signIn(viewer, 'viewer', `/v/${VIEW}`)
      await expect.poll(() => panelIds(viewer)).toContain(BENCH)
      await clickEntity(viewer, BENCH)
      await expect(viewer.locator('.entity-popup.popup')).toContainText(`PO-${RUN}`)
      await expect(viewer.locator('.entity-popup.popup .widget-actions')).toHaveCount(0)

      // A piece every 5 s for a minute and more: 720 an hour.
      for (let count = 1; count <= 15; count++) {
        await new Promise((resolve) => setTimeout(resolve, 5000))
        await counter(count)
      }
      const lastPiece = Date.now()
      await expect(bench).toContainText('15 good')
      await operator.click('button[name=places]')
      const places = operator.locator('.entity-window[data-tool=places]')
      await expect(places.locator('[data-place=cell]')).toContainText('1 workbench')
      await expect(places.locator('[data-place=dept] .metrics')).toContainText(/made 15/)
      const { places: now } = (await (
        await api(operator.request, 'GET', `/api/views/${VIEW}/places`)
      ).json()) as { places: { id: string; shift: string | null; stop: string | null }[] }
      const dept = now.find((p) => p.id === 'dept')!
      expect(dept.shift).not.toBeNull()
      expect(dept.stop, 'a break began while the pieces were counted').toBeNull()
      // 15 pieces over the time since the bench counts them: from its counter's first
      // reading, or from its start at the latest. On a busy machine the steps before the
      // first piece take minutes, and the rate is below the 720 an hour of the pieces alone.
      const hour = 3_600_000
      const lowest = ((15 * hour) / (Date.now() + 30_000 - firstReading)) * 0.8
      const highest = ((15 * hour) / (lastPiece - started)) * 1.25
      const rateIn = async (shown: Locator, pattern: RegExp) =>
        Number((await shown.textContent())?.match(pattern)?.[1] ?? Number.NaN)
      const cell = places.locator('[data-place=cell] .metrics')
      for (const [shown, pattern] of [
        [bench, /Last 15 min\s*([\d.]+) an hour/],
        [cell, /rate ([\d.]+)/],
      ] as const) {
        await expect.poll(() => rateIn(shown, pattern), { timeout: 30_000 }).toBeGreaterThan(lowest)
        expect(await rateIn(shown, pattern)).toBeLessThan(highest)
      }
      await expect(bench).toContainText(/Against the shift\s*1×/)
    } finally {
      await mqtt.publishAsync(`floormesh/demo-plant/entities/counter/${COUNTER}`, '', { qos: 1 })
      await mqtt.endAsync()
      const admin = await (await browser.newContext()).newPage()
      await signIn(admin, 'admin', '/')
      await api(admin.request, 'DELETE', `/api/views/${VIEW}`)
      await api(admin.request, 'DELETE', `/api/maps/${MAP}`)
    }
  })

  test('criterion 9: badges at a time clock: it lights, the timeline says who (unnamed), the department counts who is in', async ({
    browser,
  }) => {
    test.setTimeout(300_000)
    const MAP = `i9-gate-${RUN}`
    const FLOOR = `G${RUN}`.toUpperCase()
    const VIEW = `i9-gate-${RUN}`
    const READER = `e2e-rdr-${RUN}`
    const CLOCK = `tc-${RUN}`
    const editor = await (await browser.newContext()).newPage()
    await signIn(editor, 'editor', '/')
    const headers = { 'X-FloorMesh-Request': '1' }
    expect(
      (
        await api(editor.request, 'POST', '/api/maps', {
          slug: MAP,
          title: `Gate ${RUN}`,
          visibility: 'workspace',
        })
      ).status(),
    ).toBe(201)
    const mqtt = await broker()
    let second = 0
    const badge = (person: string, fields: Record<string, unknown> = {}) =>
      mqtt.publishAsync(
        `floormesh/demo-plant/entities/badge_reader/${READER}`,
        JSON.stringify({
          status: 'ok',
          badge: person,
          direction: 'in',
          result: 'ok',
          reason: null,
          at: `2026-09-29T08:00:${String(++second).padStart(2, '0')}Z`,
          ...fields,
        }),
        { qos: 1 },
      )
    try {
      await editor.request.fetch(`/api/maps/${MAP}/draft/manifest`, {
        method: 'PUT',
        headers: { ...headers, 'content-type': 'application/yaml' },
        data: `floors:\n  - {id: ${FLOOR}, name: Entrance, elevation: 0}\n`,
      })
      const sketch = {
        type: 'FeatureCollection',
        features: [
          {
            type: 'Feature',
            geometry: {
              type: 'Polygon',
              coordinates: [
                [
                  [0, 0],
                  [30, 0],
                  [30, 20],
                  [0, 20],
                  [0, 0],
                ],
              ],
            },
            properties: {
              layer: 'zone:storage',
              generator: 'zone',
              type: 'storage',
              id: `plant-${RUN}`,
              level: 'department',
              name: 'Plant',
            },
          },
          {
            type: 'Feature',
            geometry: { type: 'Point', coordinates: [4, 4] },
            properties: {
              layer: 'fixtures',
              generator: 'fixture',
              widget: 'time-clock',
              id: CLOCK,
              sources: `reader:${READER}`,
            },
          },
        ],
      }
      const put = await editor.request.fetch(`/api/maps/${MAP}/draft/floors/${FLOOR}/sketch`, {
        method: 'PUT',
        headers: { ...headers, 'content-type': 'application/json' },
        data: JSON.stringify(sketch),
      })
      expect(put.ok(), await put.text()).toBe(true)
      expect((await api(editor.request, 'POST', `/api/maps/${MAP}/publish`)).status()).toBe(200)
      expect(
        (
          await api(editor.request, 'POST', '/api/views', {
            id: VIEW,
            title: 'Entrance',
            maps: [MAP],
            visibility: 'workspace',
          })
        ).status(),
      ).toBe(201)

      const page = await (await browser.newContext()).newPage()
      await signIn(page, 'viewer', `/v/${VIEW}`)
      await expect.poll(() => panelIds(page)).toContain(CLOCK)
      const events = () =>
        stage(page).evaluate(
          (el, id) =>
            (
              el as unknown as {
                engine: { entity(id: string): { widget: { events: string[] } } | undefined }
              }
            ).engine.entity(id)?.widget.events ?? [],
          CLOCK,
        )

      // A badge in: the clock lights up; its window names nobody.
      const started = Date.now() - 5000
      await badge(`badge-a-${RUN}`)
      await expect.poll(events).toContain('in')
      await clickEntity(page, CLOCK)
      const popup = page.locator('.entity-popup.popup')
      await expect(popup).toContainText(/person-[0-9a-f]+ · in · ok/)
      await expect(popup).not.toContainText(`badge-a-${RUN}`)

      // Two more: the department counts three people in (fewer are never counted).
      await page.click('button[name=places]')
      const dept = page.locator(`.entity-window[data-tool=places] [data-place="plant-${RUN}"]`)
      await expect(dept).not.toContainText('clocked in')
      await badge(`badge-b-${RUN}`)
      await badge(`badge-c-${RUN}`)
      await expect(dept).toContainText('3 clocked in')

      // A badge refused: the clock warns.
      await badge(`badge-x-${RUN}`, { result: 'rejected', reason: 'expired' })
      await expect.poll(events).toContain('rejected')
      await expect(popup).toContainText('rejected (expired)')

      // And the timeline says it all, unnamed (replaying from just before the badges).
      await page.goto(`/v/${VIEW}?at=${new Date(started).toISOString()}`)
      await expect(page.locator('.live-map .toolbar .status')).toHaveText('replay')
      const markers = page.locator('.replay-bar .marker[aria-label*="at ' + CLOCK + '"]')
      await expect.poll(() => markers.count(), { timeout: 30_000 }).toBeGreaterThan(0)
      const labels = (
        await markers.evaluateAll((els) => els.map((e) => e.getAttribute('aria-label')))
      ).join('\n')
      expect(labels).toMatch(/person-[0-9a-f]+ clocked in at/)
      expect(labels).toMatch(/rejected at .* \(expired\)/)
      expect(labels).not.toContain(`badge-a-${RUN}`)
    } finally {
      await mqtt.publishAsync(`floormesh/demo-plant/entities/badge_reader/${READER}`, '', {
        qos: 1,
      })
      await mqtt.endAsync()
      const admin = await (await browser.newContext()).newPage()
      await signIn(admin, 'admin', '/')
      await api(admin.request, 'DELETE', `/api/views/${VIEW}`)
      await api(admin.request, 'DELETE', `/api/maps/${MAP}`)
    }
  })

  test('criterion 11: an alarm taken in charge is seen by others at once; shelved, it is silent; without the permission, refused', async ({
    browser,
  }) => {
    const site = await windowsView(browser, 'alarm', 1)
    const { page: viewer, admin, publish } = site
    const [agv] = site.ids as [string]
    const rule = `i9-stuck-${RUN}`
    const created = await api(admin.request, 'POST', '/api/alarm-rules', {
      id: rule,
      title: 'An AGV out of battery',
      priority: 'medium', // no siren, and a tone in the page
      kinds: ['agv'],
      where: `id == '${agv}'`,
      when: 'attributes.battery < 10',
      message: '{id} has {attributes.battery}% left',
    })
    expect(created.status(), await created.text()).toBe(201)
    const operator = await (await browser.newContext()).newPage()
    try {
      await signIn(operator, 'operator', `/v/${site.slug}`)
      await expect.poll(() => panelIds(operator)).toContain(agv)
      await publish(agv, { x: 20, y: 20, status: 'idle', battery: 5 })

      // Both see it waiting, in the bar.
      for (const page of [viewer, operator]) {
        const bar = page.locator('.alarm-bar')
        await expect(bar).toBeVisible({ timeout: 5000 })
        await expect(bar.locator('.count[data-priority=medium]')).toHaveText('1 medium')
        await expect(bar).toContainText(`${agv} has 5% left`)
      }

      // The viewer may not take it in charge; the server says so too.
      await viewer.locator('.alarm-bar button[name=open-alarms]').click()
      const seen = viewer.locator('.entity-window[data-tool=alarms] [data-alarm]')
      await expect(seen).toHaveCount(1)
      await expect(seen.locator('button[name=acknowledge]')).toHaveCount(0)
      const id = (await seen.getAttribute('data-alarm'))!
      const refused = await api(
        viewer.request,
        'POST',
        `/api/views/${site.slug}/alarms/${id}/acknowledge`,
        { note: null },
      )
      expect(refused.status()).toBe(403)

      // The operator shelves it: silent for everyone, then back.
      await operator.locator('.live-map .toolbar button[name=alarms]').click()
      const mine = operator.locator(`.entity-window[data-tool=alarms] [data-alarm="${id}"]`)
      await mine.locator('button[name=shelve]').click()
      await mine.locator('select[name=shelve-for]').selectOption('15m')
      await expect(mine).toContainText('shelved until')
      await expect(viewer.locator('.alarm-bar')).toHaveCount(0, { timeout: 2000 })
      await mine.locator('button[name=unshelve]').click()
      await expect(viewer.locator('.alarm-bar')).toBeVisible({ timeout: 2000 })

      // Taken in charge with a note: the viewer sees who, and why, within a second or so.
      await mine.locator('button[name=acknowledge]').click()
      await mine.locator('input[name=note]').fill('changing the battery')
      await mine.locator('button[name=confirm-acknowledge]').click()
      await expect(mine).toContainText('acknowledged by Operator')
      await expect(seen).toContainText('acknowledged by Operator', { timeout: 2000 })
      await expect(seen).toContainText('changing the battery')
      await expect(viewer.locator('.alarm-bar')).toHaveCount(0)

      // Its journal tells the story.
      await mine.locator('button[name=details]').click()
      await expect(mine.locator('.journal li')).toHaveText([
        /raised/,
        /escalated/,
        /notified control-room/, // the demo's MQTT channel, at level 1
        /shelved by Operator/,
        /unshelved by Operator/,
        /acknowledged by Operator: changing the battery/,
      ])

      // The battery changed: it returns, and closes.
      await publish(agv, { x: 20, y: 20, status: 'idle', battery: 90 })
      await expect(seen).toHaveCount(0, { timeout: 5000 })
    } finally {
      await api(admin.request, 'DELETE', `/api/alarm-rules/${rule}`)
      await operator.context().close()
      await site.cleanup()
    }
  })

  test('criterion 14: alarms on the timeline, in the replay and in the analysis @smoke', async ({
    browser,
  }) => {
    const site = await windowsView(browser, 'past', 1)
    const { page, admin, publish } = site
    const [agv] = site.ids as [string]
    const rule = `i9-past-${RUN}`
    const created = await api(admin.request, 'POST', '/api/alarm-rules', {
      id: rule,
      title: 'Battery out (past)',
      priority: 'medium',
      kinds: ['agv'],
      where: `id == '${agv}'`,
      when: 'attributes.battery < 10',
      message: '{id} ran out',
    })
    expect(created.status(), await created.text()).toBe(201)
    try {
      await publish(agv, { x: 20, y: 20, status: 'idle', battery: 3 })
      await expect(page.locator('.alarm-bar')).toBeVisible({ timeout: 5000 })
      const raised = Date.now()
      await page.waitForTimeout(3000)
      await publish(agv, { x: 20, y: 20, status: 'idle', battery: 95 })
      await expect(page.locator('.alarm-bar')).toHaveCount(0, { timeout: 5000 })
      await page.waitForTimeout(2000) // the history is written every second or so

      // Replaying just after it was raised: marked on the timeline, open in the panel.
      await page.goto(`/v/${site.slug}?at=${new Date(raised + 1500).toISOString()}`)
      await expect(page.locator('.live-map .toolbar .status')).toHaveText('replay')
      const markers = page.locator('.replay-bar .marker[aria-label*="medium alarm"]')
      await expect.poll(() => markers.count(), { timeout: 30_000 }).toBeGreaterThan(0)
      await expect(markers.first()).toHaveAttribute('aria-label', new RegExp(`${agv} ran out`))
      await page.locator('.live-map .toolbar button[name=alarms]').click()
      const then = page.locator('.entity-window[data-tool=alarms] [data-alarm]')
      await expect(then).toHaveCount(1)
      await expect(then).toContainText('Battery out (past)')
      await expect(then.locator('button[name=acknowledge]')).toHaveCount(0) // the past is read only

      // The Analysis tab counts it, under its rule.
      await page.click('button[name=tab-analysis]')
      await page.locator('.analysis .quick button', { hasText: '1 h' }).click()
      const row = page.locator(`.analysis tr[data-rule="${rule}"]`)
      await expect(row).toBeVisible({ timeout: 30_000 })
      await expect(row.locator('td').nth(1)).toHaveText('1') // raised
      await expect(row.locator('td').nth(2)).toHaveText('0') // nobody took it
    } finally {
      await api(admin.request, 'DELETE', `/api/alarm-rules/${rule}`)
      await site.cleanup()
    }
  })

  test('criterion 20: twelve windows open, live, cost no frames against one', async ({
    browser,
  }) => {
    test.setTimeout(360_000) // the shared browser draws in software: a few frames a second
    const site = await windowsView(browser, 'frames', 12)
    const { page, publish, ids } = site
    const at = (i: number) => 20 + 3.5 * i // all of them on the floor
    // Measured while every AGV moves four times a second, as busy ones do: the map and
    // the windows follow. They are opened while the AGVs stand still, to click them.
    const measured = async () => {
      let tick = 0
      const moving = setInterval(() => {
        tick++
        for (const [i, id] of ids.entries()) {
          void publish(id, { x: at(i) + (tick % 8) * 0.25, y: 20, battery: 80 - ((tick + i) % 40) })
        }
      }, 250)
      try {
        await page.waitForTimeout(1000)
        const cdp = await page.context().newCDPSession(page)
        await cdp.send('Performance.enable')
        const before = await busy(cdp)
        const seen = await frames(page)
        const after = await busy(cdp)
        await cdp.detach()
        // Main-thread time a second in scripts, style and layout (the map's drawing aside).
        return {
          ...seen,
          busy: Math.round(((after.work - before.work) / (after.at - before.at)) * 1000),
        }
      } finally {
        clearInterval(moving)
        await page.waitForTimeout(500)
      }
    }
    const open = async (id: string) => {
      await clickEntity(page, id)
      const current = page.locator('.entity-popup.popup')
      await expect(current).toHaveAttribute('data-entity', id)
      await current.locator('button[name=detach]').click()
      await expect(page.locator(`.entity-window.kept[data-entity="${id}"]`)).toBeVisible()
    }
    try {
      for (const [i, id] of ids.entries()) await publish(id, { x: at(i), y: 20 })
      for (const id of ids) await expect.poll(() => projected(page, id)).not.toBeNull()
      await open(ids[0]!)
      const one = await measured()
      for (const id of ids.slice(1)) await open(id)
      await expect(page.locator('.entity-window.kept')).toHaveCount(12)
      const twelve = await measured()
      console.log(`frames: one window ${JSON.stringify(one)}, twelve ${JSON.stringify(twelve)}`)
      // The shared browser draws the map in software, a few frames a second, fewer when
      // other jobs share its CPU (once 9.1 against 13.6, while the main thread's time
      // went from 23 to 29 ms a second): frames only tell that nothing stalls. What
      // windows cost is main-thread time: eleven more, live, take less than 5% of it
      // (1 ms a frame at 50 Hz).
      expect(twelve.slowest).toBeLessThan(1000) // no frame waits a second
      expect(twelve.busy - one.busy).toBeLessThan(50)
    } finally {
      await site.cleanup()
    }
  })
})

/** The main thread's time so far in scripts, style and layout (s), and when (s). */
async function busy(cdp: CDPSession): Promise<{ work: number; at: number }> {
  const { metrics } = (await cdp.send('Performance.getMetrics')) as {
    metrics: { name: string; value: number }[]
  }
  const value = (name: string) => metrics.find((m) => m.name === name)?.value ?? 0
  return {
    work: value('ScriptDuration') + value('RecalcStyleDuration') + value('LayoutDuration'),
    at: value('Timestamp'),
  }
}

/**
 * The page's frames over a few seconds: how many a second, and the 95th percentile of
 * the time between two (ms), as `requestAnimationFrame` sees them.
 */
async function frames(page: Page, ms = 4000): Promise<{ fps: number; slowest: number }> {
  return page.evaluate(
    (ms) =>
      new Promise<{ fps: number; slowest: number }>((resolve) => {
        const times: number[] = []
        const step = (at: number) => {
          times.push(at)
          if (at - times[0]! < ms) requestAnimationFrame(step)
          else {
            const gaps = times.slice(1).map((t, i) => t - times[i]!)
            gaps.sort((a, b) => a - b)
            resolve({
              fps: Math.round((gaps.length / (at - times[0]!)) * 1000 * 10) / 10,
              slowest: Math.round(gaps[Math.floor(gaps.length * 0.95)]! * 10) / 10,
            })
          }
        }
        requestAnimationFrame(step)
      }),
    ms,
  )
}

/** Accept the questions actions ask before they run. */
function acceptDialogs(page: Page): void {
  page.on('dialog', (dialog) => void dialog.accept())
}
