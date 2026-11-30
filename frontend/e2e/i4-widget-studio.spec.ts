/**
 * Iteration 4 (the widget studio): acceptance criteria of the plan.
 *
 * The widget of criterion 1 draws a kind of its own (`trolley-<run>`), not
 * `cart`: the demo's carts already have a system widget, and replacing a
 * system widget is criterion 3.
 */
import { expect, test, type Page } from '@playwright/test'

import {
  api,
  broker,
  closeContextsAfterEach,
  eventually,
  PASSWORD,
  RUN,
  signIn,
  viewEntities,
} from './support'

closeContextsAfterEach()

const WIDGET = `trolley-${RUN}`
const KIND = WIDGET
const ENTITY = `${WIDGET}-1`
const VIEW = `i4-all-${RUN}`
const TOPIC = `floormesh/demo-plant/entities/${KIND}/${ENTITY}`

// What criterion 1 leaves if it fails, even by its timeout, when its pages are closed
// and its own `finally` cannot reach the server: an entity with no 3D model on the demo
// map would fail the tests after it (a retry in CI runs with another RUN).
test.afterAll(async ({ playwright }, testInfo) => {
  const mqtt = await broker()
  await mqtt.publishAsync(TOPIC, '', { qos: 1 }) // an empty message removes the entity
  await mqtt.endAsync()
  const admin = await playwright.request.newContext({
    baseURL: testInfo.project.use.baseURL,
    extraHTTPHeaders: { 'X-FloorMesh-Request': '1' },
  })
  await admin.post('/api/auth/login', { data: { identifier: 'admin', password: PASSWORD } })
  await admin.delete(`/api/widgets/${WIDGET}`)
  await admin.delete(`/api/views/${VIEW}`)
  await admin.dispose()
})

const ICON = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60">
  <rect x="0" y="0" width="100" height="60" fill="#8a8f98"/>
  <rect x="15" y="12" width="70" height="36" fill="#c9ccd1"/>
</svg>`

async function openPopup(page: Page, id: string): Promise<string> {
  const popup = page.locator(`.entity-popup.popup[data-entity="${id}"]`)
  await page.keyboard.press('Escape')
  // The demo's danger popups may take the current popup's place: click again then.
  await expect(async () => {
    if (!(await popup.isVisible())) {
      await page.locator('.side-panel .list li', { hasText: id }).first().click({ force: true })
    }
    await expect(popup).toBeVisible({ timeout: 5000 })
  }).toPass({ timeout: 30_000 })
  return (await popup.textContent()) ?? ''
}

/** Wait for the viewer's popup of the entity to say `text`, without reloading the page. */
async function popupSays(page: Page, text: string): Promise<void> {
  await eventually(async () => (await openPopup(page, ENTITY)).includes(text), 20_000, 500)
}

async function drawnBy(page: Page): Promise<string | undefined> {
  const found = (await viewEntities(page.request, VIEW)).entities.find((e) => e.id === ENTITY)
  return found?.widget.widget
}

test('iteration 4, criteria 1 and 2: a designer makes a widget, publishes it, changes it and rolls it back; viewers see it live', async ({
  browser,
}) => {
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'admin', '/')
  const created = await api(admin.request, 'POST', '/api/views', {
    id: VIEW,
    title: 'Everything',
    maps: ['demo-plant'],
    visibility: 'workspace',
  })
  expect(created.status()).toBe(201)
  const mqtt = await broker()
  await mqtt.publishAsync(TOPIC, JSON.stringify({ x: 20, y: 12, status: 'full' }), { qos: 1 })
  const viewer = await (await browser.newContext()).newPage()
  const designer = await (
    await browser.newContext({ viewport: { width: 1400, height: 1000 } })
  ).newPage()
  try {
    const frames: string[] = []
    viewer.on('websocket', (socket) =>
      socket.on('framereceived', (f) => frames.push(String(f.payload))),
    )
    await signIn(viewer, 'viewer', `/v/${VIEW}`)
    await expect(viewer.locator('.live-map .status[data-status]')).toHaveText('live')
    await eventually(async () => (await drawnBy(viewer)) === 'generic', 10_000, 300)

    // Criterion 1: from scratch, in the studio.
    await signIn(designer, 'designer', '/widgets')
    await designer.getByRole('button', { name: 'New widget' }).click()
    await designer.fill('input[name=new-id]', WIDGET)
    await designer.fill('input[name=new-name]', 'Trolley')
    await designer.fill('input[name=new-kind]', KIND)
    await designer.getByRole('button', { name: 'Create' }).click()
    await expect(designer.locator('.notice')).toContainText('created')
    await designer.locator('.actions a', { hasText: 'Edit' }).click()
    await designer.waitForURL(`**/widgets/${WIDGET}/edit`)

    // An icon with two parts, tagged by clicking its shapes.
    await designer.getByRole('tab', { name: 'Icon & parts' }).click()
    await designer.setInputFiles('input[name=icon-file]', {
      name: 'trolley.svg',
      mimeType: 'image/svg+xml',
      buffer: Buffer.from(ICON),
    })
    await designer.locator('[data-shape="0"]').click({ position: { x: 60, y: 6 } })
    await designer.fill('input[name=shape-new-part]', 'body')
    await designer.press('input[name=shape-new-part]', 'Enter')
    await designer.locator('[data-shape="1"]').click()
    await designer.fill('input[name=shape-new-part]', 'lid')
    await designer.press('input[name=shape-new-part]', 'Enter')
    await expect(designer.locator('[aria-label="Selected shape"]')).toContainText('lid')

    // Templates: the popup, and one for entering a zone.
    await designer.getByRole('tab', { name: 'Templates & files' }).click()
    for (const [name, text] of [
      ['popup', '<h3>{{id}}</h3><p>A trolley, first version</p>'],
      ['popup-zone', '<p>{{id}} entered a zone</p>'],
    ] as const) {
      await designer.fill('input[name=new-template]', name)
      await designer.getByRole('button', { name: 'New template' }).click()
      await designer.fill('textarea[name=template-text]', text)
    }
    await expect(designer.locator('.rendered')).toContainText('preview entered a zone')

    // The popup, and moving by hand.
    await designer.getByRole('tab', { name: 'Definition' }).click()
    await designer.selectOption('select[name=popup]', 'popup.html')
    await designer.check('input[name=movable]')

    // A state that colours the lid, an event with its own popup.
    await designer.getByRole('tab', { name: 'States & events' }).click()
    await designer.getByRole('button', { name: 'Add a state' }).click()
    const state = designer.locator('[data-state]').last()
    await state.locator('input[name=state-when]').fill("status == 'full'")
    await state.locator('input[name=state-when]').press('Tab')
    await state.locator('input[name=state-id]').fill('full')
    await state.locator('input[name=state-id]').press('Tab')
    await designer.locator('input[aria-label="full: colour of lid"]').fill('#e24b4a')
    await designer.getByRole('button', { name: 'Add an event' }).click()
    const event = designer.locator('[data-event]').last()
    await event.locator('select[name=event-open]').selectOption('popup')
    await event
      .locator('select')
      .filter({ hasText: 'popup-zone.html' })
      .selectOption('popup-zone.html')

    await designer.getByRole('button', { name: 'Save' }).click()
    await expect(designer.locator('.notice')).toHaveText('Saved.')
    await expect(designer.locator('[aria-label="Draft problems"]')).toHaveCount(0)

    // Tried in the simulator.
    await designer.fill('input[name=sim-status]', 'full')
    await expect(designer.locator('[data-outcome=states]')).toHaveText('full')
    await designer.locator('[data-fire="zone.entered#0"]').click()
    await expect(designer.locator('[data-outcome=popup]')).toContainText('popup-zone.html')
    await expect(designer.locator('[data-outcome=popup]')).toContainText('opens by itself')

    // A draft changes nothing for anyone.
    expect(await drawnBy(viewer)).toBe('generic')
    expect(await openPopup(viewer, ENTITY)).not.toContain('A trolley')

    // Published: the viewer's entity changes look without reloading the page.
    await designer.getByRole('button', { name: 'Publish' }).click()
    await expect(designer.locator('.notice')).toContainText('Published as version 1')
    await eventually(async () => (await drawnBy(viewer)) === WIDGET, 10_000, 300)
    const entity = (await viewEntities(viewer.request, VIEW)).entities.find((e) => e.id === ENTITY)!
    expect(entity.widget.states).toEqual(['full'])
    expect(entity.widget.parts).toEqual({ lid: { color: '#e24b4a', effect: null } })
    await popupSays(viewer, 'A trolley, first version')
    expect(frames.some((f) => f.includes('"type":"widgets"'))).toBe(true)

    // Criterion 2: the next draft stays a draft; publishing it shows; a rollback undoes it.
    await designer.getByRole('tab', { name: 'Templates & files' }).click()
    await designer.locator('[data-template="popup.html"]').click()
    await designer.fill(
      'textarea[name=template-text]',
      '<h3>{{id}}</h3><p>A trolley, second version</p>',
    )
    await designer.getByRole('button', { name: 'Save' }).click()
    await expect(designer.locator('.notice')).toHaveText('Saved.')
    await designer.waitForTimeout(1500)
    expect(await openPopup(viewer, ENTITY)).toContain('first version')
    await designer.getByRole('button', { name: 'Publish' }).click()
    await expect(designer.locator('.notice')).toContainText('Published as version 2')
    await popupSays(viewer, 'second version')

    await designer.goto('/widgets')
    await designer.locator(`li[data-widget="${WIDGET}"]`).click()
    await designer.locator('[data-version="1"] button', { hasText: 'Roll back' }).click()
    await expect(designer.locator('.notice')).toContainText('back to version 1')
    await popupSays(viewer, 'first version')
    expect(await viewer.evaluate(() => performance.getEntriesByType('navigation').length)).toBe(1)
  } finally {
    await api(designer.request, 'DELETE', `/api/widgets/${WIDGET}`)
    await mqtt.publishAsync(TOPIC, '', { qos: 1 })
    await mqtt.endAsync()
    await api(admin.request, 'DELETE', `/api/views/${VIEW}`)
  }
})

test('iteration 4, criteria 3, 4 and 5: system widgets are cloned, unsafe files refused, and only designers change widgets @smoke', async ({
  browser,
}) => {
  const designer = await (await browser.newContext()).newPage()
  await signIn(designer, 'designer', '/widgets')

  // Criterion 3: a system widget is read only; its clone with the same id replaces it.
  await designer.locator('li[data-widget="switch"]').click()
  await expect(designer.locator('.origin')).toContainText('System widget')
  await expect(designer.locator('.actions a', { hasText: 'Edit' })).toHaveCount(0)
  expect((await api(designer.request, 'GET', '/api/widgets/switch/draft')).status()).toBe(409)
  try {
    await designer.getByRole('button', { name: 'Replace with my own' }).click()
    await expect(designer.locator('.notice')).toContainText('publish its draft')
    const draft = await (await api(designer.request, 'GET', '/api/widgets/switch/draft')).json()
    const renamed = await designer.request.put('/api/widgets/switch/draft/spec', {
      headers: { 'X-FloorMesh-Request': '1', 'content-type': 'application/json' },
      data: JSON.stringify({ ...draft.spec, name: `Our switch ${RUN}` }),
    })
    expect(renamed.status()).toBe(200)
    await designer.getByRole('button', { name: 'Publish draft' }).click()
    await expect(designer.locator('.notice')).toContainText('published')
    const served = await (await api(designer.request, 'GET', '/api/widgets/switch')).json()
    expect(served.name).toBe(`Our switch ${RUN}`)
    await expect(designer.locator('li[data-widget="switch"] .badge')).toHaveText('replaces system')
  } finally {
    await api(designer.request, 'DELETE', '/api/widgets/switch')
  }
  const restored = await (await api(designer.request, 'GET', '/api/widgets/switch')).json()
  expect(restored.name).toBe('Network switch')

  // Criterion 4: unsafe or inconsistent files are refused with clear messages.
  const id = `unsafe-${RUN}`
  expect((await api(designer.request, 'POST', '/api/widgets', { id })).status()).toBe(201)
  try {
    await designer.goto(`/widgets/${id}/edit`)
    await designer.getByRole('tab', { name: 'Icon & parts' }).click()
    await designer.setInputFiles('input[name=icon-file]', {
      name: 'icon.svg',
      mimeType: 'image/svg+xml',
      buffer: Buffer.from(ICON.replace('<rect', '<script>alert(1)</script><rect')),
    })
    await designer.getByRole('button', { name: 'Save' }).click()
    await expect(designer.locator('.error')).toContainText('<script> elements are not allowed')

    await designer.goto(`/widgets/${id}/edit`)
    await designer.fill('input[name=new-part]', 'lid')
    await designer.getByRole('button', { name: 'Add', exact: true }).last().click()
    await designer.getByRole('button', { name: 'Save' }).click()
    await expect(designer.locator('[aria-label="Draft problems"]')).toContainText(
      'declared part(s) lid are not in any icon',
    )
    await expect(designer.getByRole('button', { name: 'Publish' })).toBeDisabled()
    const huge = await designer.request.put(`/api/widgets/${id}/draft/files/model.glb`, {
      headers: { 'X-FloorMesh-Request': '1', 'content-type': 'application/octet-stream' },
      data: Buffer.alloc(5 * 1024 * 1024 + 1),
    })
    expect(huge.status()).toBe(413)
  } finally {
    await api(designer.request, 'DELETE', `/api/widgets/${id}`)
  }

  // Criterion 5: without widgets:manage, the catalog is read only and writes are refused.
  for (const user of ['viewer', 'editor']) {
    const page = await (await browser.newContext()).newPage()
    await signIn(page, user, '/widgets')
    await page.locator('li[data-widget="cart"]').click()
    await expect(page.locator('.detail h2')).toHaveText('Picking cart')
    await expect(page.getByRole('button', { name: 'New widget' })).toHaveCount(0)
    await expect(page.locator('.actions')).toHaveCount(0)
    expect((await api(page.request, 'POST', '/api/widgets', { id: `x-${RUN}` })).status()).toBe(403)
    expect((await api(page.request, 'POST', '/api/widgets/cart/publish')).status()).toBe(403)
  }
})
