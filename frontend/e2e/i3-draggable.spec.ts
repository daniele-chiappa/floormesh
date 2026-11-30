/**
 * Iteration 3 (entities placed and moved by hand): acceptance criteria of the
 * plan, on the demo's network view (cabinets, access points, carts, AGVs).
 *
 * Criterion 6 (manual entities survive a restart of the backend) needs a
 * restart the suite cannot do: backend/tests/api/test_entities_api.py covers it.
 */
import { expect, test, type Page } from '@playwright/test'

import {
  api,
  broker,
  closeContextsAfterEach,
  eventually,
  RUN,
  signIn,
  viewEntities,
} from './support'

closeContextsAfterEach()

const VIEW = 'network'
const BOUNDS = { min: [-0.15, -0.15], max: [60.15, 30.15] } // the demo floor's scene
const PUBLIC = `i3-public-${RUN}`
const HEADERS = { 'X-FloorMesh-Request': '1' }

type Point = [number, number]

/** The screen point of a site point in a live map fitted on the demo floor. */
async function screen(page: Page, [x, y]: Point): Promise<{ x: number; y: number }> {
  const stage = await page.locator('.live-map .stage').evaluate((el) => {
    const rect = el.getBoundingClientRect()
    return { left: rect.left, top: rect.top, width: el.clientWidth, height: el.clientHeight }
  })
  const [w, h] = [BOUNDS.max[0] - BOUNDS.min[0], BOUNDS.max[1] - BOUNDS.min[1]]
  const scale = Math.min((stage.width * 0.9) / w, (stage.height * 0.9) / h)
  const [cx, cy] = [(BOUNDS.min[0] + BOUNDS.max[0]) / 2, (BOUNDS.min[1] + BOUNDS.max[1]) / 2]
  return {
    x: stage.left + stage.width / 2 + (x - cx) * scale,
    y: stage.top + stage.height / 2 - (y - cy) * scale,
  }
}

async function drag(page: Page, from: Point, to: Point): Promise<void> {
  const a = await screen(page, from)
  const b = await screen(page, to)
  // The demo's danger popups open by the AGVs and stay a few seconds, maybe right over
  // what is dragged: close them, so the press lands on the map.
  await expect
    .poll(async () => {
      await page.keyboard.press('Escape')
      return page.evaluate(([x, y]) => document.elementFromPoint(x!, y!)?.tagName, [a.x, a.y])
    })
    .toBe('CANVAS')
  await page.mouse.move(a.x, a.y)
  await page.mouse.down()
  await page.mouse.move((a.x + b.x) / 2, (a.y + b.y) / 2, { steps: 6 })
  await page.mouse.move(b.x, b.y, { steps: 6 })
  await page.mouse.up()
}

async function openView(page: Page, user: string, view = VIEW): Promise<void> {
  await signIn(page, user, `/v/${view}`)
  await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
  await page.waitForTimeout(800) // the first frames: entities drawn where they are
}

async function positionOf(page: Page, id: string, view = VIEW): Promise<Point | null> {
  const entity = (await viewEntities(page.request, view)).entities.find((e) => e.id === id)
  return entity ? [entity.position.x, entity.position.y] : null
}

async function put(page: Page, id: string, body: Record<string, unknown>) {
  return api(page.request, 'POST', `/api/views/${VIEW}/entities/${id}/position`, body)
}

test('iteration 3, criteria 1, 8 and 9: an operator drags an access point; viewers see it, AGVs roam to it, MQTT hears of it', async ({
  browser,
}) => {
  const operator = await (await browser.newContext()).newPage()
  const viewer = await (await browser.newContext()).newPage()
  await openView(operator, 'operator')
  await openView(viewer, 'viewer')
  await expect(operator.locator('select[name=add-widget]')).toBeVisible()

  const mqtt = await broker()
  const moves: { topic: string; payload: Record<string, unknown> }[] = []
  mqtt.on('message', (topic, payload) =>
    moves.push({ topic, payload: JSON.parse(String(payload)) }),
  )
  await mqtt.subscribeAsync('floormesh/demo-plant/moves/#', { qos: 1 })
  try {
    // A place of the AGVs' loop at least 10 m from every other access point: before, the
    // AGVs passing there were on AP-01 or AP-02; once AP-05 is there, they roam to it.
    // (Drags in the shared browser take seconds: wait for whichever AGV comes by.)
    const target: Point = [20, 6]
    await drag(operator, [30, 22], target)

    const moved = await eventually(
      async () => {
        const at = await positionOf(viewer, 'AP-05')
        return at && Math.hypot(at[0] - target[0], at[1] - target[1]) < 0.6 ? at : null
      },
      5_000,
      200,
    )
    expect(moved).toBeTruthy()
    const roamed = await eventually(
      async () =>
        (await viewEntities(viewer.request, VIEW)).entities.find(
          (e) =>
            e.kind === 'agv' &&
            e.attributes.ap === 'AP-05' &&
            Math.hypot(e.position.x - target[0], e.position.y - target[1]) < 8,
        ),
      60_000,
      500,
    )
    expect(roamed.id).toMatch(/^agv-/)
    const announced = await eventually(
      async () => moves.find((m) => m.topic.endsWith('/AP-05')),
      5_000,
      200,
    )
    expect(announced.payload).toMatchObject({
      entity: 'AP-05',
      kind: 'access_point',
      moved_by: 'Operator',
    })
    const ap = (await viewEntities(viewer.request, VIEW)).entities.find((e) => e.id === 'AP-05')!
    expect(ap.attributes.moved_by).toBe('Operator')

    // The popup of an AGV says where it is connected (the ordinary one: not in a danger
    // zone, not in fault; the farthest from the danger zone).
    const shown = (await viewEntities(viewer.request, VIEW)).entities
      .filter((e) => e.kind === 'agv' && e.widget?.templates.popup === 'popup.html')
      .sort(
        (a, b) =>
          Math.hypot(b.position.x - 30, b.position.y) - Math.hypot(a.position.x - 30, a.position.y),
      )[0]!
    await viewer
      .locator('.side-panel .list li', { hasText: shown.id })
      .first()
      .click({ force: true })
    await expect(viewer.locator('.entity-popup.popup')).toContainText(/WiFi/)
  } finally {
    await put(operator, 'AP-05', { x: 30, y: 22 })
    await mqtt.endAsync()
  }
})

test('iteration 3, criteria 2 and 7: without the permission, and through share links, nothing moves', async ({
  browser,
}) => {
  const before = await (await browser.newContext()).newPage()
  await signIn(before, 'viewer', '/')
  const start = await positionOf(before, 'cart-01')
  expect(start).not.toBeNull()

  for (const user of ['viewer', 'editor', 'admin']) {
    const page = await (await browser.newContext()).newPage()
    await openView(page, user)
    await expect(page.locator('select[name=add-widget]')).toHaveCount(0)
    await drag(page, start!, [start![0] + 3, start![1]]) // pans the map instead
    expect(await positionOf(page, 'cart-01')).toEqual(start)
    expect((await put(page, 'cart-01', { x: start![0] + 3, y: start![1] })).status()).toBe(403)
    // The shared browser draws on the CPU: live maps left open slow the next pages down.
    await page.context().close()
  }

  // A share link shows entities placed by hand, never lets anyone move them.
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'admin', '/')
  const created = await api(admin.request, 'POST', '/api/views', {
    id: PUBLIC,
    title: 'Carts',
    maps: ['demo-plant'],
    visibility: 'public',
    filters: { kinds: ['cart'] },
  })
  expect(created.status()).toBe(201)
  const link = await api(admin.request, 'POST', `/api/views/${PUBLIC}/shares`, {})
  const token = ((await link.json()) as { token: string }).token
  try {
    const visitor = await (await browser.newContext()).newPage()
    await visitor.goto(`/s/${token}`)
    await expect(visitor.locator('.live-map .status[data-status]')).toHaveText('live')
    await expect(visitor.locator('.side-panel')).toContainText('cart-01')
    await expect(visitor.locator('select[name=add-widget]')).toHaveCount(0)
    const response = await visitor.request.fetch(`/api/views/${PUBLIC}/entities/cart-01/position`, {
      method: 'POST',
      headers: HEADERS,
      data: { x: 20, y: 12 },
    })
    expect(response.status()).toBe(401)
  } finally {
    await api(admin.request, 'DELETE', `/api/views/${PUBLIC}`)
  }
})

test('iteration 3, criteria 3, 4 and 5: the widget, the view and the source decide what moves where @smoke', async ({
  browser,
}) => {
  const operator = await (await browser.newContext()).newPage()
  await openView(operator, 'operator')
  const cart = (await positionOf(operator, 'cart-01'))!

  // Criterion 3: carts stay in picking and storage areas (the office is neither).
  await drag(operator, cart, [5, 27])
  await expect(operator.locator('.toast')).toContainText(
    'only in a zone of type picking or storage',
  )
  expect(await positionOf(operator, 'cart-01')).toEqual(cart)
  const refused = await put(operator, 'cart-01', { x: 5, y: 27 })
  expect(refused.status()).toBe(422)

  // Criterion 4: what the view does not show cannot be moved (people, filtered out, unknown).
  const person = (
    await viewEntities(operator.request, 'safety-people').catch(() => null)
  )?.entities.find((e) => e.kind === 'person')
  for (const id of [person?.id ?? 'person-01', 'sensor-01', `nothing-${RUN}`]) {
    expect((await put(operator, id, { x: 20, y: 12 })).status(), id).toBe(404)
  }

  // Criterion 5: AGVs are located by their connector; a pallet of a connector that accepts
  // positions from people can be placed, and stays where it was put.
  const agv = (await positionOf(operator, 'agv-02'))!
  expect((await put(operator, 'agv-02', { x: agv[0] + 2, y: agv[1] })).status()).toBe(409)
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'admin', '/')
  const everything = `i3-all-${RUN}`
  const view = await api(admin.request, 'POST', '/api/views', {
    id: everything,
    title: 'Everything',
    maps: ['demo-plant'],
    visibility: 'workspace',
  })
  expect(view.status()).toBe(201)
  const mqtt = await broker()
  const pallet = `pallet-${RUN}`
  const topic = `floormesh/demo-plant/entities/pallet/${pallet}`
  try {
    await mqtt.publishAsync(topic, JSON.stringify({ x: 40, y: 27, tags: ['draggable'] }), {
      qos: 1,
    })
    await eventually(() => positionOf(operator, pallet, everything), 10_000, 200)
    const placed = await api(
      operator.request,
      'POST',
      `/api/views/${everything}/entities/${pallet}/position`,
      { x: 42.5, y: 27 },
    )
    expect(placed.status(), await placed.text()).toBe(200)
    await operator.waitForTimeout(2500) // the connector does not bring it back
    expect(await positionOf(operator, pallet, everything)).toEqual([42.5, 27])
  } finally {
    await mqtt.publishAsync(topic, '', { qos: 1 })
    await mqtt.endAsync()
    await api(admin.request, 'DELETE', `/api/views/${everything}`)
  }
})
