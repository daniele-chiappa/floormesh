/**
 * Iteration 17: large drawings, quick and bounded. A large drawing builds in a process of
 * its own while a live view goes on, and its scene goes out gzipped, with an ETag that
 * spares it the next time (criteria 6 and 9); the editor's new zones avoid the zone ids of
 * other published maps (criterion 11). The same shapes as before (criterion 1) are tested
 * in `backend/tests/mapping/test_import_reference.py`, the limits (5) in `test_jobs.py`
 * and `test_map_jobs_api.py`, builds done once (7) in `test_map_jobs_api.py`, upgrades (8)
 * in `test_upgrade_api.py`; the measures (2 to 4) are in docs/performance.md.
 */
import { expect, test, type Page } from '@playwright/test'

import { api, RUN, signIn } from './support'

const HEADERS = { 'X-FloorMesh-Request': '1' }

/** A plan of `lines` short lines on a few layers, as DXF R12 writes it: no blocks. */
function largePlan(lines: number): string {
  const parts = ['0\nSECTION\n2\nENTITIES\n']
  for (let n = 0; n < lines; n++) {
    const x = (n % 500) * 2
    const y = Math.floor(n / 500) * 2
    parts.push(`0\nLINE\n8\nL${n % 7}\n10\n${x}\n20\n${y}\n11\n${x + 1.5}\n21\n${y + 0.5}\n`)
  }
  parts.push('0\nENDSEC\n0\nEOF\n')
  return parts.join('')
}

/** A map of one floor drawn from `file` as `type`, its draft; its slug and floor. */
async function aMap(page: Page, name: string, file: string, data: string, type: string) {
  const slug = `i17-${name}-${RUN}`
  const floor = `f${name[0]}${RUN}`
  const made = await api(page.request, 'POST', '/api/maps', { slug, title: slug })
  expect(made.status(), await made.text()).toBe(201)
  const upload = await page.request.put(`/api/maps/${slug}/draft/files/${file}`, {
    headers: { ...HEADERS, 'content-type': type },
    data,
  })
  expect(upload.ok(), await upload.text()).toBeTruthy()
  const manifest = `site: ${slug}
floors:
  - id: ${floor}
    sources:
      - file: ${file}
        units: m
layer_rules:
  - { match: "^floor$", generator: floor }
  - { match: ".*", generator: passthrough }
`
  const saved = await page.request.put(`/api/maps/${slug}/draft/manifest`, {
    headers: { ...HEADERS, 'content-type': 'application/yaml' },
    data: manifest,
  })
  expect(saved.ok(), await saved.text()).toBeTruthy()
  return { slug, floor }
}

test('iteration 17 criteria 6 and 9: a large drawing builds while a live view goes on, its scene goes out gzipped', async ({
  browser,
  page,
}) => {
  test.setTimeout(300_000)
  await signIn(page, 'admin', '/maps')
  const { slug, floor } = await aMap(
    page,
    'large',
    'maps/plan.dxf',
    largePlan(200_000),
    'application/dxf',
  )

  // A live view, open meanwhile: its messages keep coming, five a second.
  const live = await (await browser.newContext()).newPage()
  await signIn(live, 'admin', '/maps')
  const frames: number[] = []
  const opened = live.waitForEvent('websocket', (ws) => ws.url().endsWith('/ws'))
  await live.goto('/v/logistics-agv')
  const socket = await opened
  socket.on('framereceived', () => frames.push(Date.now()))
  await socket.waitForEvent('framereceived', (f) => String(f.payload).includes('"snapshot"'))
  // The build starts once the messages come as they go on: the first after a snapshot
  // takes about half a second, build or not, and that is the subscription's start.
  const snapshot = Date.now()
  await expect
    .poll(() => frames.filter((t) => t > snapshot).length >= 3 && Date.now() - snapshot >= 1_000)
    .toBe(true)

  const started = Date.now()
  const built = await api(page.request, 'POST', `/api/maps/${slug}/draft/build`)
  const ended = Date.now()
  expect(built.status(), await built.text()).toBe(200)
  expect(ended - started).toBeGreaterThan(2_000) // a build worth the name
  const during = [started, ...frames.filter((t) => t > started && t < ended), ended]
  const longest = Math.max(...during.slice(1).map((t, i) => t - during[i]!))
  expect(longest, 'the longest wait for a live message while the drawing built').toBeLessThan(1_000)

  // As stored: gzipped to who takes it, then not sent again to who has it.
  const url = `/api/maps/${slug}/floors/${floor}/scene.json?version=draft`
  const scene = await page.request.get(url, { headers: { 'Accept-Encoding': 'gzip' } })
  expect(scene.status()).toBe(200)
  expect(scene.headers()['content-encoding']).toBe('gzip')
  expect(((await scene.json()) as { primitives: unknown[] }).primitives).toHaveLength(200_000)
  const again = await page.request.get(url, { headers: { 'If-None-Match': scene.headers().etag! } })
  expect(again.status()).toBe(304)

  await live.context().close()
  await api(page.request, 'DELETE', `/api/maps/${slug}`)
})

const SVG = `<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" viewBox="0 0 40 20">
  <g inkscape:groupmode="layer" inkscape:label="floor"><rect width="40" height="20"/></g>
</svg>`

test('iteration 17 criterion 11: a zone drawn in the editor avoids the ids of other maps’ zones', async ({
  page,
}) => {
  test.setTimeout(180_000)
  page.on('dialog', (dialog) => void dialog.accept())
  await signIn(page, 'admin', '/maps')
  // Another map, published with the zone a new zone of this one would be given first.
  const taken = async (map: string) =>
    ((await (await page.request.get(`/api/maps/${map}/draft/taken`)).json()) as { zones: string[] })
      .zones
  const other = await aMap(page, 'other', 'maps/hall.svg', SVG, 'image/svg+xml')
  const mine = await aMap(page, 'mine', 'maps/hall.svg', SVG, 'image/svg+xml')
  if (!(await taken(mine.slug)).includes('zone-storage-1')) {
    const zone = {
      type: 'Feature',
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [30, 2],
            [38, 2],
            [38, 8],
            [30, 8],
            [30, 2],
          ],
        ],
      },
      properties: {
        id: 'zone-storage-1',
        layer: 'zone:storage',
        generator: 'zone',
        type: 'storage',
      },
    }
    const sketch = await page.request.put(
      `/api/maps/${other.slug}/draft/floors/${other.floor}/sketch`,
      {
        headers: HEADERS,
        data: { type: 'FeatureCollection', features: [zone] },
      },
    )
    expect(sketch.ok(), await sketch.text()).toBeTruthy()
    const published = await api(page.request, 'POST', `/api/maps/${other.slug}/publish`)
    expect(published.status(), await published.text()).toBe(200)
  }
  const elsewhere = await taken(mine.slug)
  expect(elsewhere).toContain('zone-storage-1')

  await page.goto(`/maps/${mine.slug}/edit/${mine.floor}`)
  await expect(page.locator('.stage canvas')).toBeVisible()
  await expect(page.locator('.status')).toHaveText('All changes saved', { timeout: 30_000 })
  await expect(
    page.getByRole('toolbar', { name: 'Tools' }).getByRole('button').first(),
  ).toBeEnabled()
  await page.keyboard.press('r')
  await page.selectOption('select[name=preset]', 'zone:storage')
  await page.locator('select[name=preset]').blur()
  const stage = (await page.locator('.stage').boundingBox())!
  await page.mouse.move(stage.x + stage.width * 0.3, stage.y + stage.height * 0.3)
  await page.mouse.down()
  await page.mouse.move(stage.x + stage.width * 0.6, stage.y + stage.height * 0.6, { steps: 6 })
  await page.mouse.up()
  await expect(page.locator('.status')).toHaveText('All changes saved', { timeout: 15_000 })

  const sketch = (await (
    await page.request.get(`/api/maps/${mine.slug}/draft/floors/${mine.floor}/sketch`)
  ).json()) as { features: { properties: { id: string } }[] }
  const [drawn] = sketch.features.map((f) => f.properties.id)
  let first = 1
  while (elsewhere.includes(`zone-storage-${first}`)) first++
  expect(drawn).toBe(`zone-storage-${first}`)

  for (const map of [mine.slug, other.slug]) await api(page.request, 'DELETE', `/api/maps/${map}`)
})
