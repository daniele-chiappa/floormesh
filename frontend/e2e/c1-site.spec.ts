import { expect, test } from '@playwright/test'

import { signIn } from './support'

test('criterion 1: the demo site comes from a DXF and an SVG, recognized by layer names @smoke', async ({
  page,
}) => {
  await signIn(page, 'admin', '/maps/demo-plant')
  const response = await page.request.get('/api/maps/demo-plant/floors/A1/scene.json')
  expect(response.ok()).toBeTruthy()
  const scene = (await response.json()) as {
    primitives: { kind: string; layer: string; id: string; properties: { type?: string } }[]
  }
  const kinds = new Set(scene.primitives.map((p) => p.kind))
  const layers = new Set(scene.primitives.map((p) => p.layer))

  expect([...kinds]).toEqual(expect.arrayContaining(['floor', 'wall', 'rack', 'zone']))
  expect([...layers]).toEqual(expect.arrayContaining(['A-WALL', 'RACKS', 'FLOOR'])) // from the DXF
  expect([...layers]).toEqual(expect.arrayContaining(['zone:danger', 'zone:picking'])) // from the SVG
  const danger = scene.primitives.find((p) => p.kind === 'zone' && p.properties.type === 'danger')
  expect(danger?.id).toBe('press-area')

  await expect(page.locator('main')).toContainText('published (v')
  await expect(page.locator('.scene-preview canvas')).toBeVisible()
})
