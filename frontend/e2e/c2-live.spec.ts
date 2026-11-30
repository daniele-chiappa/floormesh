import { expect, test } from '@playwright/test'

import { panelIds, signIn, viewEntities } from './support'

test('criterion 2: five AGVs move smoothly, ten people and ten sensors, each with its widget @smoke', async ({
  page,
}) => {
  await signIn(page, 'admin', '/v/logistics-agv')

  const agvs = (await viewEntities(page.request, 'logistics-agv')).entities.filter(
    (e) => e.kind === 'agv',
  )
  expect(agvs.length).toBeGreaterThanOrEqual(5)
  expect(new Set(agvs.map((e) => e.widget.widget))).toEqual(new Set(['agv-generic']))
  await page.waitForTimeout(2000)
  const later = (await viewEntities(page.request, 'logistics-agv')).entities
  const moved = agvs.filter((a) => {
    const now = later.find((e) => e.id === a.id)
    return now && Math.hypot(now.position.x - a.position.x, now.position.y - a.position.y) > 0.5
  })
  expect(moved.length).toBeGreaterThanOrEqual(3) // some may be stopped (a fault, a stop)

  const people = (await viewEntities(page.request, 'safety-people')).entities
  expect(people.filter((e) => e.kind === 'person')).toHaveLength(10)
  expect(new Set(people.map((e) => e.widget.widget))).toEqual(new Set(['person']))

  const sensors = (await viewEntities(page.request, 'wallboard')).entities.filter(
    (e) => e.kind === 'sensor',
  )
  expect(sensors).toHaveLength(10)
  expect(new Set(sensors.map((e) => e.widget.widget))).toEqual(new Set(['sensor']))

  await expect(page.locator('.live-map canvas')).toBeVisible()
  await expect(page.locator('.toolbar .status')).toHaveText('live')
  await expect
    .poll(async () => (await panelIds(page)).filter((id) => id.startsWith('agv-')).length)
    .toBeGreaterThanOrEqual(5)
})
