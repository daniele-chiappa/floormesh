/**
 * Iteration 27 (the whole interface in Italian): an operator, whose browser speaks Italian,
 * finds a cart in a live view, opens its window, and takes in charge the alarm it raises;
 * the view speaks Italian throughout and has no serious accessibility violation with its
 * windows open. The test has a view of its own, with a cart of its own (MQTT) and a rule
 * on it, and removes them at the end.
 */
import { expect, test } from '@playwright/test'

import { api, broker, closeContextsAfterEach, panelIds, RUN, signIn, violations } from './support'

closeContextsAfterEach()

test('iteration 27: an operator in Italian finds a cart, opens its window and takes its alarm in charge', async ({
  browser,
}) => {
  test.setTimeout(180_000)
  const view = `i27-operatore-${RUN}`
  const tag = `e2e-i27-${RUN}`
  const cart = `carrello-${RUN}`
  const rule = `i27-pieno-${RUN}`
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'admin', '/')
  const created = await api(admin.request, 'POST', '/api/views', {
    id: view,
    title: 'Carrelli del reparto',
    maps: ['demo-plant'],
    floors: ['A1'],
    filters: { kinds: ['cart'], tags_any: [tag] },
    visibility: 'workspace',
  })
  expect(created.status(), await created.text()).toBe(201)
  const ruled = await api(admin.request, 'POST', '/api/alarm-rules', {
    id: rule,
    title: 'Carrello pieno',
    priority: 'medium', // no siren, a tone in the page
    kinds: ['cart'],
    where: `id == '${cart}'`,
    when: "attributes.load == 'full'",
    message: '{id} è pieno: portalo allo scarico',
  })
  expect(ruled.status(), await ruled.text()).toBe(201)
  const mqtt = await broker()
  const topic = `floormesh/demo-plant/entities/cart/${cart}`
  const publish = (load: string) =>
    mqtt.publishAsync(topic, JSON.stringify({ x: 22, y: 18, load, tags: [tag] }), { qos: 1 })
  await publish('empty')

  const page = await (await browser.newContext({ locale: 'it-IT' })).newPage()
  try {
    await signIn(page, 'operator', `/v/${view}`)
    // No language of their own: the browser's (another test may have left one).
    expect((await api(page.request, 'PUT', '/api/auth/me/locale', { locale: null })).ok()).toBe(
      true,
    )
    await page.reload()
    await expect(page.locator('.live-map .status[data-status]')).toHaveText('dal vivo')
    await expect.poll(() => panelIds(page)).toContain(cart)

    // Found by a part of its name: its window opens, in Italian.
    const search = page.locator('.live-map .toolbar button[name=search]')
    await expect(search).toHaveAccessibleName(/^Cerca/)
    await search.click()
    await page.locator('.search-panel input[name=search]').fill(`carrello-${RUN}`)
    const hit = page.locator(`section[data-provider=entities] li[data-entity="${cart}"] button`)
    await hit.click()
    const window = page.locator(`.entity-window[data-entity="${cart}"]`)
    await expect(window).toBeVisible()
    await expect(window.getByRole('button', { name: 'Chiudi' })).toBeVisible()
    await expect(window.getByRole('button', { name: 'Mostra sulla mappa' })).toBeVisible()
    await expect(
      window.getByRole('button', { name: 'Seguila, da un piano all’altro' }),
    ).toBeVisible()

    // Full: the alarm waits, in the bar, in Italian.
    await publish('full')
    const bar = page.locator('.alarm-bar')
    await expect(bar).toBeVisible({ timeout: 10_000 })
    await expect(bar.locator('.count[data-priority=medium]')).toHaveText('1 media')
    await expect(bar).toContainText(`${cart} è pieno: portalo allo scarico`)

    // Taken in charge from the alarms' window, with a note.
    await bar.getByRole('button', { name: 'Allarmi' }).click()
    const alarm = page.locator('.entity-window[data-tool=alarms] [data-alarm]')
    await expect(alarm).toHaveCount(1)
    await expect(alarm).toContainText('non preso in carico')
    await alarm.getByRole('button', { name: 'Prendi in carico' }).click()
    await alarm.getByRole('textbox', { name: 'Nota' }).fill('lo porto allo scarico')
    await alarm.locator('button[name=confirm-acknowledge]').click()
    await expect(alarm).toContainText('preso in carico da Operator')
    await expect(alarm).toContainText('lo porto allo scarico')
    await expect(bar).toHaveCount(0)

    // The view, its windows open, has no serious accessibility violation.
    expect(await violations(page, undefined, ['canvas']), 'the live view').toEqual([])
  } finally {
    await api(admin.request, 'DELETE', `/api/alarm-rules/${rule}`)
    await mqtt.publishAsync(topic, '', { qos: 1 })
    await mqtt.endAsync()
    await api(admin.request, 'DELETE', `/api/views/${view}`)
  }
})
