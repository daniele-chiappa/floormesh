import { readFileSync } from 'node:fs'

import { expect, test } from '@playwright/test'

import { api, closeContextsAfterEach, RUN, signIn } from './support'

closeContextsAfterEach()

const MAP = `e2e-${RUN}`
const FLOOR = `E${RUN}`.toUpperCase()
const VIEWS = [`${MAP}-vehicles`, `${MAP}-people`]
const SVG = readFileSync(new URL('./fixtures/second-site.svg', import.meta.url), 'utf8').replaceAll(
  '{run}',
  RUN,
)

test.afterAll(async ({ browser }) => {
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'admin', '/')
  for (const view of VIEWS) await api(admin.request, 'DELETE', `/api/views/${view}`)
  await api(admin.request, 'DELETE', `/api/maps/${MAP}`)
})

test('criterion 7: an editor builds a second map from an SVG and two views; the draft stays hidden until published @smoke', async ({
  browser,
}) => {
  const editor = await (await browser.newContext()).newPage()
  editor.on('dialog', (dialog) => void dialog.accept())
  // The guided creation: a title, its address, who sees it, and the drawing to start from.
  await signIn(editor, 'editor', '/maps')
  await editor.getByRole('link', { name: 'New map' }).click()
  await editor.fill('input[name=title]', `E2E ${RUN}`)
  await editor.getByRole('button', { name: 'change' }).click()
  await editor.fill('input[name=slug]', MAP)
  await editor.check('input[name=visibility][value=workspace]')
  await editor.check('input[name=start][value=cad]')
  await editor.setInputFiles('input[name=drawing]', {
    name: 'second-site.svg',
    mimeType: 'image/svg+xml',
    buffer: Buffer.from(SVG),
  })
  await editor.getByRole('button', { name: 'Create and add the drawing' }).click()
  await editor.waitForURL(`**/maps/${MAP}`)

  // An SVG is a source as it is: the map's page has it, for the manifest to start from.
  await expect(editor.locator('td', { hasText: 'maps/second-site.svg' })).toBeVisible()
  await editor.getByText('Advanced: the site manifest').click() // the YAML, under Advanced
  await editor.fill('input[name=floor]', FLOOR)
  await editor.getByRole('button', { name: 'Start from the files' }).click()
  await editor.getByRole('button', { name: 'Save manifest' }).click()
  await expect(editor.getByText('Manifest saved.')).toBeVisible()
  await editor.getByRole('button', { name: 'Build and preview' }).click()
  const report = editor.locator('table.report')
  await expect(report).toContainText('rack')
  await expect(report).toContainText(`${RUN}-dock`)
  await expect(editor.locator('.scene-preview canvas')).toBeVisible()

  // The draft is invisible to everyone else.
  const viewer = await (await browser.newContext()).newPage()
  await signIn(viewer, 'viewer', `/maps/${MAP}`)
  await expect(viewer.getByText('Nothing published yet')).toBeVisible()
  await expect(viewer.getByText('Drawings and files')).toHaveCount(0)
  expect(
    (
      await viewer.request.get(`/api/maps/${MAP}/floors/${FLOOR}/scene.json?version=draft`)
    ).status(),
  ).toBe(403)
  expect((await viewer.request.get(`/api/maps/${MAP}/floors/${FLOOR}/scene.json`)).status()).toBe(
    404,
  )

  await editor.getByRole('button', { name: 'Publish' }).click()
  await expect(editor.getByText('Published.')).toBeVisible()
  expect((await viewer.request.get(`/api/maps/${MAP}/floors/${FLOOR}/scene.json`)).status()).toBe(
    200,
  )

  // Two views on the new map: the address is made of the title, kinds are picked from the
  // widget library.
  for (const [id, kinds, persons] of [
    [VIEWS[0]!, ['agv', 'forklift'], 'hidden'],
    [VIEWS[1]!, ['person'], 'anonymized'],
  ] as const) {
    await editor.goto('/views/new')
    await editor.fill('input[name=title]', id)
    await expect(editor.locator('.address code')).toHaveText(`/v/${id}`)
    await editor.check('input[name=visibility][value=workspace]')
    await editor.check(`input[name=persons][value=${persons}]`)
    await editor.check(`input[name=map-${MAP}]`)
    await editor.locator('[data-section=entities] > summary').click()
    for (const kind of kinds) await editor.check(`input[name=kind][value=${kind}]`)
    await expect(editor.getByText('The definition is valid.')).toBeVisible()
    await editor.getByRole('button', { name: 'Create view' }).click()
    await editor.waitForURL(`**/views/${id}/edit`)
  }

  await viewer.goto('/views')
  for (const id of VIEWS) await expect(viewer.locator('main table')).toContainText(id)
  await viewer.goto(`/v/${VIEWS[0]}`)
  await expect(viewer.locator('.toolbar .status')).toHaveText('live')
})
