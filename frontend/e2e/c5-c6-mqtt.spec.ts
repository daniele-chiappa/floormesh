import { expect, test } from '@playwright/test'

import { autoOpen, broker, eventually, panelIds, RUN, signIn, viewEntities } from './support'

test('criterion 5: a message published by hand on MQTT creates and moves an entity @smoke', async ({
  page,
}) => {
  const mqtt = await broker()
  const id = `e2e-fork-${RUN}`
  const topic = `floormesh/demo-plant/entities/forklift/${id}`
  try {
    await signIn(page, 'viewer', '/v/logistics-agv')
    await mqtt.publishAsync(
      topic,
      JSON.stringify({ x: 20, y: 12, status: 'moving', tags: ['line-3'] }),
      { qos: 1 },
    )
    await expect.poll(() => panelIds(page)).toContain(id)

    await mqtt.publishAsync(topic, JSON.stringify({ x: 22.5, y: 12 }), { qos: 1 })
    await expect
      .poll(
        async () =>
          (await viewEntities(page.request, 'logistics-agv')).entities.find((e) => e.id === id)
            ?.position.x,
      )
      .toBe(22.5)
  } finally {
    await mqtt.publishAsync(topic, '', { qos: 1 }) // an empty message removes it
    await mqtt.endAsync()
  }
  await expect.poll(() => panelIds(page)).not.toContain(id)
})

test('criterion 6: an AGV entering the danger zone pulses, opens the danger popup, and is announced on MQTT; next to a popup opened by hand, in a window of its own @smoke', async ({
  page,
}) => {
  await autoOpen(page.context())
  const mqtt = await broker()
  const id = `e2e-danger-${RUN}`
  const topic = `floormesh/demo-plant/entities/agv/${id}`
  const other = `e2e-near-${RUN}`
  const otherTopic = `floormesh/demo-plant/entities/agv/${other}`
  const alerts: { topic: string; payload: Record<string, unknown> }[] = []
  mqtt.on('message', (at, payload) =>
    alerts.push({ topic: at, payload: JSON.parse(payload.toString()) }),
  )
  await mqtt.subscribeAsync('floormesh/demo-plant/alerts/#', { qos: 1 })
  try {
    await signIn(page, 'viewer', '/v/logistics-agv')
    const outside = { x: 20, y: 20, status: 'moving', battery: 80, tags: ['line-3'] }
    await mqtt.publishAsync(topic, JSON.stringify(outside), { qos: 1 })
    await expect.poll(() => panelIds(page)).toContain(id)

    // Into the press area (a zone:danger of the demo map).
    await mqtt.publishAsync(topic, JSON.stringify({ x: 30, y: 6 }), { qos: 1 })
    const popup = page.locator('.entity-popup.popup', { hasText: `${id} entered a danger zone` })
    await expect(popup).toBeVisible()

    const inside = (await viewEntities(page.request, 'logistics-agv')).entities.find(
      (e) => e.id === id,
    )!
    expect(inside.widget.events).toContain('danger-zone')
    expect(inside.widget.parts.beacon?.effect).toBe('pulse')

    const alert = await eventually(
      async () => alerts.find((a) => a.topic.endsWith(`/press-area/${id}`)),
      10_000,
      200,
    )
    expect(alert.payload).toMatchObject({
      event: 'zone.entered',
      entity: id,
      kind: 'agv',
      zone: 'press-area',
    })

    // The pulse lasts 10 s; then the beacon goes back to normal and the popup closes.
    await eventually(async () => {
      const now = (await viewEntities(page.request, 'logistics-agv')).entities.find(
        (e) => e.id === id,
      )
      return now && !now.widget.events.includes('danger-zone')
    }, 20_000)
    await expect(popup).toHaveCount(0)

    // A popup opened by hand stays: the next danger popup opens next to it, in a window of
    // its own, and goes when its event is over.
    await mqtt.publishAsync(otherTopic, JSON.stringify(outside), { qos: 1 })
    await expect.poll(() => panelIds(page)).toContain(other)
    await page
      .locator('.side-panel .list li', { has: page.locator('.id', { hasText: id }) })
      .click()
    const mine = page.locator(`.entity-popup.popup[data-entity="${id}"]`)
    await expect(mine).toBeVisible()
    await mqtt.publishAsync(otherTopic, JSON.stringify({ x: 30, y: 6 }), { qos: 1 })
    const aside = page.locator(`.entity-window.by-itself[data-entity="${other}"]`)
    await expect(aside).toContainText(`${other} entered a danger zone`)
    await expect(mine).toBeVisible()
    await expect(aside).toHaveCount(0, { timeout: 30_000 }) // the pulse is over
    await expect(mine).toBeVisible()

    // Told not to, the browser opens none, and remembers it.
    await page.uncheck('input[name=auto-open]')
    await mqtt.publishAsync(otherTopic, JSON.stringify({ x: 20, y: 20 }), { qos: 1 })
    await mqtt.publishAsync(otherTopic, JSON.stringify({ x: 30, y: 6 }), { qos: 1 })
    await eventually(async () => {
      const now = (await viewEntities(page.request, 'logistics-agv')).entities.find(
        (e) => e.id === other,
      )
      return now?.widget.events.includes('danger-zone')
    }, 20_000)
    await page.waitForTimeout(1500) // the live view's next messages
    await expect(page.locator(`.entity-window[data-entity="${other}"]`)).toHaveCount(0)
    expect(await page.evaluate(() => localStorage.getItem('floormesh.auto-open'))).toBe('off')
  } finally {
    await mqtt.publishAsync(topic, '', { qos: 1 })
    await mqtt.publishAsync(otherTopic, '', { qos: 1 })
    await mqtt.endAsync()
  }
})
