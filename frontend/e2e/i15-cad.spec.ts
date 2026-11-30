/**
 * Iteration 15, from a CAD plan to the map (ADR-0057, ADR-0059): the example plan of the
 * demo (`examples/sites/demo-plant/cad/maps/c1-plan.dxf`, written by
 * `tools/generate_cad.py`) imported with the assistant, traced in the editor, and the
 * demo's CAD halls turned north up. `fixtures/rooms.dxf` (written with ezdxf): two rooms
 * 10 by 6 m in loose lines, one stopping 3 cm short of each corner, one 10 cm.
 *
 * Covered elsewhere: what each import rule leaves out, exactly (criteria 1 and 2,
 * tests/mapping/test_dxf_dwg_importers.py and test_demo_cad.py); simplifying within its
 * tolerance (3, Hypothesis there too); a 36 MB analysis under 15 s and the estimate against
 * the build (4, measured on the company's plan and exact by construction); a turned view
 * keeping the site's coordinates (6, packages/engine camera tests); a wall's face on a line
 * (7, convert.spec.ts); the plan of 200,000 primitives (10, scripts/bench/drawing*.py and
 * docs/performance.md); the company's plan (11, on the development stack only).
 */
import { readFileSync } from 'node:fs'

import { expect, test, type Page } from '@playwright/test'

import { api, closeContextsAfterEach, eventually, RUN, signIn } from './support'

closeContextsAfterEach()

const PLAN = readFileSync(
  new URL('../../examples/sites/demo-plant/cad/maps/c1-plan.dxf', import.meta.url),
)
const ROOMS = readFileSync(new URL('./fixtures/rooms.dxf', import.meta.url))

interface Feature {
  geometry: { type: string; coordinates: unknown }
  properties: Record<string, unknown> & { id: string; layer: string }
}

/** A new map of the admin's with `file` uploaded to its draft. */
async function mapWith(page: Page, slug: string, path: string, data: Buffer): Promise<void> {
  const made = await api(page.request, 'POST', '/api/maps', { slug, title: slug })
  expect(made.status(), await made.text()).toBe(201)
  const upload = await page.request.put(`/api/maps/${slug}/draft/files/${path}`, {
    headers: { 'X-FloorMesh-Request': '1', 'content-type': 'application/dxf' },
    data,
  })
  expect(upload.ok(), await upload.text()).toBeTruthy()
}

/** Set a draft's manifest from YAML text. */
async function manifest(page: Page, slug: string, yaml: string): Promise<void> {
  const saved = await page.request.put(`/api/maps/${slug}/draft/manifest`, {
    headers: { 'X-FloorMesh-Request': '1', 'content-type': 'application/yaml' },
    data: yaml,
  })
  expect(saved.ok(), await saved.text()).toBeTruthy()
}

async function sketch(page: Page, slug: string, floor: string): Promise<Feature[]> {
  const answer = await page.request.get(`/api/maps/${slug}/draft/floors/${floor}/sketch`)
  expect(answer.ok()).toBeTruthy()
  return ((await answer.json()) as { features: Feature[] }).features
}

/** The editor's stage, and where a site point is on the screen. */
function editorStage(page: Page) {
  const stage = page.locator('.editor-page .stage')
  const at = async ([x, y]: [number, number]) => {
    const box = (await stage.boundingBox())!
    const point = await stage.evaluate(
      (el, p) =>
        (
          el as unknown as { engine: { screenOf(x: number, y: number): { x: number; y: number } } }
        ).engine.screenOf(p[0]!, p[1]!),
      [x, y],
    )
    return { x: box.x + point.x, y: box.y + point.y }
  }
  /** Zoom to `scale` px/m around a site point: snaps reach as far as 8 pixels. */
  const zoom = (center: [number, number], scale: number) =>
    stage.evaluate(
      (el, [x, y, s]) => {
        const view = (
          el as unknown as {
            engine: { view: { center: { x: number; y: number }; scale: number } }
          }
        ).engine.view
        view.center = { x: x!, y: y! }
        view.scale = s!
      },
      [center[0], center[1], scale],
    )
  return { stage, at, zoom }
}

/** The measures drawn by the editor's overlay. */
function labels(page: Page): Promise<string[]> {
  return page
    .locator('.fm-editor-measure')
    .evaluateAll((els) =>
      els.filter((e) => (e as HTMLElement).offsetParent !== null).map((e) => e.textContent ?? ''),
    )
}

async function openEditor(page: Page, slug: string, floor: string): Promise<void> {
  await page.goto(`/maps/${slug}/edit/${floor}`)
  await page.locator('.editor-page .stage canvas').first().waitFor()
  await expect(page.locator('.editor-page .status')).toHaveAttribute('data-state', 'saved', {
    timeout: 60_000,
  })
  await expect(page.locator('aside.layers')).toContainText('Drawings')
}

test('iteration 15 criteria 1, 2 and 5: the assistant turns the example plan into a built draft, without YAML @smoke', async ({
  page,
}) => {
  test.setTimeout(240_000)
  const slug = `i15-import-${RUN}`
  await signIn(page, 'admin', '/maps')
  await mapWith(page, slug, 'maps/c1-plan.dxf', PLAN)

  await page.goto(`/maps/${slug}/import?file=${encodeURIComponent('maps/c1-plan.dxf')}`)
  await page.getByRole('button', { name: 'Read the drawing' }).click()
  const layers = page.locator('table.layers')
  await expect(layers).toBeVisible({ timeout: 60_000 })
  // What CAD hides, as CAD says: a layer turned off, one frozen.
  await expect(layers.locator('tr[data-layer=FURNITURE]')).toContainText('off')
  await expect(layers.locator('tr[data-layer=OLD-LAYOUT]')).toContainText('frozen')
  await expect(page.locator('tr[data-block=RACK-2700]')).toContainText('160')
  await expect(page.locator('select[name=units]')).toHaveValue('mm')

  await page.fill('input[name=floor]', 'C1')
  await page.locator('input[name=skip-hidden]').check()
  for (const layer of ['A-ANNO', 'A-ANNO-TEXT', 'A-DIMS'])
    await page.getByLabel(`Keep ${layer}`, { exact: true }).uncheck()
  await page.getByLabel('What RACK-2700 becomes').selectOption('footprint')
  await page.getByLabel('What FORKLIFT becomes').selectOption('drop')
  // Drag across the overview's left part (the halls), then make the crop exact.
  const overview = page.locator('svg.drawing-overview')
  await overview.scrollIntoViewIfNeeded()
  const box = (await overview.boundingBox())!
  await page.mouse.move(box.x + 2, box.y + 2)
  await page.mouse.down()
  await page.mouse.move(box.x + box.width * 0.4, box.y + box.height - 2, { steps: 6 })
  await page.mouse.up()
  for (const [name, value] of [
    ['crop-min-x', '-5000'],
    ['crop-min-y', '-5000'],
    ['crop-max-x', '135000'],
    ['crop-max-y', '45000'],
  ] as const) {
    await page.fill(`input[name=${name}]`, value)
    await page.locator(`input[name=${name}]`).dispatchEvent('change')
  }

  // The estimate is among the other choices, open by themselves for a heavy drawing.
  await page.locator('details.others').evaluate((d) => ((d as HTMLDetailsElement).open = true))
  await page.getByRole('button', { name: 'Estimate' }).click()
  const estimate = page.locator('dl.estimate')
  await expect(estimate).toBeVisible({ timeout: 120_000 })
  const told = Number((await estimate.locator('dd').first().innerText()).replace(/,/g, ''))
  await expect(estimate).toContainText('6 on layers turned off')
  await expect(estimate).toContainText('8 on frozen layers')
  await expect(estimate).toContainText('4 blocks dropped')
  await expect(estimate).toContainText('1 outside the crop')

  // A rule drawing every layer as it is: offered when the manifest has none yet.
  const every = page.locator('input[name=draw-every-layer]')
  if (await every.count()) await every.check()
  await page.getByRole('button', { name: 'Write to the draft and build' }).click()
  const built = page.getByText(/primitives; left out:/)
  await expect(built).toBeVisible({ timeout: 120_000 })
  expect(Number((await built.innerText()).split(' ')[0])).toBe(told) // the estimate is the build

  const draft = (await (await page.request.get(`/api/maps/${slug}/draft`)).json()) as {
    manifest: {
      floors: { id: string; sources: Record<string, unknown>[] }[]
      layer_rules: Record<string, unknown>[]
    }
  }
  expect(draft.manifest.layer_rules).toContainEqual(
    expect.objectContaining({ match: '.*', generator: 'passthrough' }),
  )
  const [source] = draft.manifest.floors.find((f) => f.id === 'C1')!.sources
  expect(source).toMatchObject({
    file: 'maps/c1-plan.dxf',
    units: 'mm',
    skip_hidden: true,
    crop: [
      [-5000, -5000],
      [135000, 45000],
    ],
  })
  expect(source!.blocks).toEqual(
    expect.arrayContaining([
      { match: '(?i)^FORKLIFT$', action: 'drop' },
      { match: '(?i)^RACK-2700$', action: 'footprint' },
    ]),
  )
  const scene = (await (
    await page.request.get(`/api/maps/${slug}/floors/C1/scene.json?version=draft`)
  ).json()) as { primitives: { layer: string }[] }
  expect(scene.primitives.filter((p) => p.layer === 'RACKS')).toHaveLength(160)
  await api(page.request, 'DELETE', `/api/maps/${slug}`)
})

test('iteration 15 criterion 6: the CAD halls turn north up, the compass says so, and the browser remembers', async ({
  page,
}) => {
  await signIn(page, 'viewer', '/v/cad-halls')
  const compass = page.locator('.compass')
  await expect(compass).toHaveAttribute('aria-label', 'North points -25° from up')

  await page.locator('button[name=orient-north]').click()
  await expect(compass).toHaveAttribute('aria-label', 'North points 0° from up')
  await page.reload()
  await expect(page.locator('button[name=orient-north]')).toHaveAttribute('aria-pressed', 'true')
  await expect(compass).toHaveAttribute('aria-label', 'North points 0° from up')
  await page.locator('button[name=orient-drawing]').click()
  await expect(compass).toHaveAttribute('aria-label', 'North points -25° from up')
})

const TRACED = (slug: string) => `
site: ${slug}
floors:
  - id: C1
    sources:
      - file: maps/c1-plan.dxf
        units: mm
        skip_hidden: true
        layers: { exclude: ["(?i)^a-anno", "(?i)^a-dims$"] }
        blocks: [{ match: "(?i)^rack-", action: footprint }, { match: "(?i)^forklift$", action: drop }]
        crop: [[-5000, -5000], [135000, 45000]]
layer_rules:
  - { match: ".*", generator: passthrough }
`

test('iteration 15 criteria 7 and 9: the racks of the plan converted in one step, undone and redone; one repeated 1 x 12 at 2.8 m', async ({
  page,
}) => {
  test.setTimeout(240_000)
  const slug = `i15-trace-${RUN}`
  await signIn(page, 'admin', '/maps')
  await mapWith(page, slug, 'maps/c1-plan.dxf', PLAN)
  await manifest(page, slug, TRACED(slug))
  await openEditor(page, slug, 'C1')
  const { at, zoom } = editorStage(page)

  // A box from left to right over hall A's racks picks what lies wholly inside it.
  const from = await at([6, 33.5])
  const to = await at([64, 11.5])
  await page.mouse.move(from.x, from.y)
  await page.mouse.down()
  await page.mouse.move(to.x, to.y, { steps: 8 })
  await page.mouse.up()
  const panel = page.locator('section.drawing')
  await expect(panel).toContainText('160 elements') // the racks alone lie wholly inside
  await page.selectOption('select[name=convert-target]', 'rack')
  await panel.locator('button[name=convert]').click()
  await eventually(async () => (await sketch(page, slug, 'C1')).length === 160)
  /** Whether the floor hides `n` elements of the plan. */
  const hides = (n: number) => async () => {
    const draft = (await (await page.request.get(`/api/maps/${slug}/draft`)).json()) as {
      manifest: { floors: { suppress?: string[] }[] }
    }
    return (draft.manifest.floors[0]!.suppress?.length ?? 0) === n
  }
  await eventually(hides(160))
  await page.keyboard.press('Control+z')
  await eventually(hides(0)) // the originals shown again
  await page.keyboard.press('Control+Shift+z')
  await eventually(hides(160))
  const converted = new Set((await sketch(page, slug, 'C1')).map((f) => f.properties.id))

  // One rack of the first row, repeated eleven times further east: twelve, 2.8 m apart.
  await page.keyboard.press('Escape')
  await zoom([12, 13], 40)
  const rack = await at([9.35, 12.4])
  await page.mouse.click(rack.x, rack.y)
  const arrange = page.locator('section.arrange')
  await expect(arrange).toBeVisible()
  await arrange.locator('input[name=series-columns]').fill('12')
  await arrange.locator('input[name=series-column-step]').fill('2.8')
  await arrange.locator('input[name=series-angle]').fill('0')
  await arrange.locator('button[name=make-series]').click()
  const features = await eventually(async () => {
    const all = await sketch(page, slug, 'C1')
    return all.length === 160 + 11 && all
  })
  // The copies, with ids of their own: in the first row, from the rack's west edge at 8 m.
  const corners = features
    .filter((f) => !converted.has(f.properties.id))
    .map((f) => {
      const ring = (f.geometry.coordinates as number[][][])[0]!
      return [Math.min(...ring.map((p) => p[0]!)), Math.min(...ring.map((p) => p[1]!))]
    })
  expect(corners.sort((a, b) => a[0]! - b[0]!)).toEqual(
    Array.from({ length: 11 }, (_, k) => [Math.round((8 + 2.8 * (k + 1)) * 1e6) / 1e6, 12]),
  )
  await api(page.request, 'DELETE', `/api/maps/${slug}`)
})

test('iteration 15 criterion 9: measuring snaps to the foot of a perpendicular and where a sketch line crosses the plan', async ({
  page,
}) => {
  test.setTimeout(180_000)
  const slug = `i15-snap-${RUN}`
  await signIn(page, 'admin', '/maps')
  await mapWith(page, slug, 'maps/c1-plan.dxf', PLAN)
  await manifest(page, slug, TRACED(slug))
  await openEditor(page, slug, 'C1')
  const { stage, at, zoom } = editorStage(page)
  const click = async (point: [number, number]) => {
    const p = await at(point)
    await page.mouse.click(p.x, p.y)
  }
  const hover = async (point: [number, number]) => {
    const p = await at(point)
    await page.mouse.move(p.x, p.y, { steps: 3 })
  }

  // Zoomed in to trace, snaps reach 8 px (0.27 m): from inside hall A straight down to its
  // south wall's inner face (y 0.3), 5.70 m at 270°.
  await zoom([58, 3], 30)
  await page.getByRole('button', { name: 'Measure' }).click()
  await click([50, 6])
  await hover([50.12, 0.42])
  await expect.poll(() => labels(page)).toContain('5.70 m · 270.0°')
  await page.keyboard.press('Escape')

  // A line of the sketch across the wall: the measure ends where it crosses the inner face.
  await stage.evaluate((el) =>
    (
      el as unknown as {
        editor: { place(kind: string, geometry: unknown): string | null }
      }
    ).editor.place('line', {
      type: 'LineString',
      coordinates: [
        [66, 5],
        [66, -2],
      ],
    }),
  )
  await click([61, 6])
  await hover([66.1, 0.4])
  // To (66, 0.3): 5 m east, 5.7 m south.
  await expect.poll(() => labels(page)).toContain('7.58 m · 311.3°')
  await page.keyboard.press('Escape')
  await api(page.request, 'DELETE', `/api/maps/${slug}`)
})

test('iteration 15 criterion 8: a room closed by lines with 3 cm gaps is filled; with 10 cm gaps it is not closed', async ({
  page,
}) => {
  test.setTimeout(180_000)
  const slug = `i15-fill-${RUN}`
  await signIn(page, 'admin', '/maps')
  await mapWith(page, slug, 'maps/rooms.dxf', ROOMS)
  await manifest(
    page,
    slug,
    `
site: ${slug}
floors:
  - id: A
    sources: [{ file: maps/rooms.dxf, units: m }]
layer_rules:
  - { match: ".*", generator: passthrough }
`,
  )
  await openEditor(page, slug, 'A')
  const { at } = editorStage(page)
  const fill = page.locator('section.fill')
  const fillAt = async (point: [number, number]): Promise<void> => {
    const p = await at(point)
    const answer = page.waitForResponse((r) => r.url().endsWith('/fill'))
    await page.mouse.click(p.x, p.y)
    await answer
  }

  await page.getByRole('button', { name: 'Fill area' }).click()
  await fillAt([4, 3]) // room A, gaps of 3 cm at its corners
  await expect(fill.locator('.found')).toHaveText('Area 60.00 m²')
  await fill.locator('select[name=fill-as]').selectOption('zone:storage')
  await fill.locator('button[name=fill-keep]').click()
  const [zone] = await eventually(async () => {
    const all = await sketch(page, slug, 'A')
    return all.length === 1 && all
  })
  const ring = (zone!.geometry.coordinates as number[][][])[0]!
  for (const [x, y] of ring) {
    // Within a centimetre of the room's corners.
    expect(Math.min(Math.abs(x!), Math.abs(x! - 10))).toBeLessThan(0.01)
    expect(Math.min(Math.abs(y!), Math.abs(y! - 6))).toBeLessThan(0.01)
  }
  expect(zone!.properties.layer).toBe('zone:storage')

  await fillAt([18, 3]) // room B, gaps of 10 cm
  await expect(fill.locator('.message')).toHaveText(
    'the area is not closed: a gap wider than 5 cm lets it out',
  )
  await api(page.request, 'DELETE', `/api/maps/${slug}`)
})
