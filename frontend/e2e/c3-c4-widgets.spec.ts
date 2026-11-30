import { expect, test } from '@playwright/test'

import { broker, eventually, RUN, signIn, viewEntities, type LiveEntity } from './support'

test('criterion 3: a click on an entity opens its popup, filled from the template @smoke', async ({
  page,
}) => {
  await signIn(page, 'viewer', '/v/logistics-agv')
  const popup = page.locator('.entity-popup.popup')
  // The demo's danger popups may take the current popup's place: click again then.
  await expect(async () => {
    await page.locator('.side-panel .list li', { hasText: 'agv-01' }).click()
    await expect(popup).toHaveAttribute('data-entity', 'agv-01', { timeout: 2000 })
    await expect(popup).toContainText('Battery', { timeout: 2000 })
    await expect(popup).toContainText('%', { timeout: 2000 })
  }).toPass({ timeout: 30_000 })
  // The popup follows its AGV, redrawn as it moves: it never stands still for a click.
  await popup.getByRole('button', { name: 'Close' }).dispatchEvent('click')
  await expect(popup).toHaveCount(0)
  await page.locator('.side-panel .list li', { hasText: 'agv-02' }).click()
  await page.keyboard.press('Escape')
  await expect(popup).toHaveCount(0)
})

test('criterion 4: a low battery recolours only the battery; an AGV in error blinks and has its own popup @smoke', async ({
  page,
}) => {
  // An AGV of our own, over MQTT, so that the test does not wait for the simulator's cycles.
  const mqtt = await broker()
  const id = `e2e-agv-${RUN}`
  const topic = `floormesh/demo-plant/entities/agv/${id}`
  const agv = async (): Promise<LiveEntity | undefined> =>
    (await viewEntities(page.request, 'logistics-agv')).entities.find((e) => e.id === id)
  try {
    await signIn(page, 'admin', '/v/logistics-agv')
    await mqtt.publishAsync(
      topic,
      JSON.stringify({
        x: 12,
        y: 20,
        status: 'moving',
        battery: 15,
        load: false,
        tags: ['line-3'],
      }),
      { qos: 1 },
    )
    const low = await eventually(async () => {
      const found = await agv()
      return found?.widget.states.includes('low-battery') ? found : null
    }, 20_000)
    expect(low.widget.states).toEqual(['low-battery'])
    expect(Object.keys(low.widget.parts)).toEqual(['battery'])
    expect(low.widget.parts.battery?.color).toBe('#ef9f27')

    await mqtt.publishAsync(topic, JSON.stringify({ status: 'error' }), { qos: 1 })
    const faulty = await eventually(async () => {
      const found = await agv()
      return found?.widget.states.includes('error') ? found : null
    }, 20_000)
    expect(faulty.widget.parts.beacon).toEqual({ color: '#e24b4a', effect: 'blink' })
    expect(faulty.widget.parts.body?.color).toBe('#791f1f')
    expect(faulty.widget.parts.battery?.color).toBe('#ef9f27') // both states apply
    expect(faulty.widget.templates.popup).toBe('popup-error.html')
    // The demo's danger popups may take the current popup's place: click again then.
    await expect(async () => {
      await page.locator('.side-panel .list li', { hasText: id }).click()
      await expect(page.locator('.entity-popup.popup')).toContainText(`${id}: fault`, {
        timeout: 2000,
      })
    }).toPass({ timeout: 30_000 })
  } finally {
    await mqtt.publishAsync(topic, '', { qos: 1 })
    await mqtt.endAsync()
  }
})
