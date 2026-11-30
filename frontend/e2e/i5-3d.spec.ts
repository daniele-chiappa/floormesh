/**
 * Iteration 5 (3D): acceptance criteria of the plan.
 *
 * The map's engine is read with `inspect()` (development builds hang it on the
 * map's stage): what is drawn, with which meshes, on which floors. Pixels are
 * not compared: the shared browser renders WebGL2 on the CPU (SwiftShader).
 * Criterion 5's frame budget on a real WebGPU browser is checked by hand with
 * `/lab/engine.html?view=logistics-agv&mode=3d&synthetic=500`; here, the
 * WebGL2 fallback draws everything.
 */
import { expect, test, type Page } from '@playwright/test'

import {
  api,
  autoOpen,
  broker,
  closeContextsAfterEach,
  eventually,
  panelIds,
  RUN,
  signIn,
  to3d,
  viewEntities,
} from './support'

closeContextsAfterEach()

interface Inspection {
  backend: string
  mode: '2d' | '3d'
  floor: string | null
  floorsShown: string
  loadedFloors: string[]
  primitives: Record<string, number>
  racksWithShelves: number
  entities: Record<
    string,
    { mesh: string | null; floor: string | null; base: number; height: number }
  >
}

const VIEW = `i5-3d-${RUN}`
const AGV = `i5-agv-${RUN}`
const TOPIC = `floormesh/demo-plant/entities/agv/${AGV}`

async function inspect(page: Page): Promise<Inspection> {
  return page
    .locator('.live-map .stage')
    .evaluate((el) => (el as unknown as { engine: { inspect(): Inspection } }).engine.inspect())
}

/** Where an entity is drawn on the page (its popup's anchor). */
async function onScreen(page: Page, id: string): Promise<{ x: number; y: number } | null> {
  return page.locator('.live-map .stage').evaluate((el, id) => {
    const engine = (
      el as unknown as { engine: { project(id: string): { x: number; y: number } | null } }
    ).engine
    const point = engine.project(id)
    const rect = el.getBoundingClientRect()
    return point && { x: rect.left + point.x, y: rect.top + point.y }
  }, id)
}

/** Where an entity is on screen, once no window covers it: the demo's AGVs entering the
 * danger zone open theirs by themselves, and they stay where they open (Esc closes the
 * current one). */
async function clearOf(page: Page, id: string): Promise<{ x: number; y: number }> {
  return eventually(
    async () => {
      const at = await onScreen(page, id)
      if (!at) return null
      const under = await page.evaluate(
        ([x, y]) => document.elementFromPoint(x!, y!)?.tagName,
        [at.x, at.y + 4],
      )
      if (under === 'CANVAS') return at
      await page.keyboard.press('Escape')
      return null
    },
    20_000,
    300,
  )
}

async function open(page: Page, user: string, view: string): Promise<void> {
  await signIn(page, user, `/v/${view}`)
  await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
}

test.describe('iteration 5', () => {
  test.beforeAll(async ({ browser }) => {
    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin', '/')
    const created = await api(admin.request, 'POST', '/api/views', {
      id: VIEW,
      title: 'Fleet in 3D',
      maps: ['demo-plant'],
      visibility: 'workspace',
      mode: '3d',
      filters: { kinds: ['agv'] },
    })
    expect(created.status()).toBe(201)
    await admin.context().close()
  })

  test.afterAll(async ({ browser }) => {
    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin', '/')
    await api(admin.request, 'DELETE', `/api/views/${VIEW}`)
    await admin.context().close()
  })

  test('criteria 1, 5 and 6: the view opens in 3D, with volumes and models, and the same entities @smoke', async ({
    page,
  }) => {
    const mqtt = await broker()
    try {
      // An AGV in error with a low battery: an orange battery and a blinking beacon, as in 2D.
      await mqtt.publishAsync(
        TOPIC,
        JSON.stringify({ x: 20, y: 20, status: 'error', battery: 12, tags: ['line-3'] }),
        { qos: 1 },
      )
      await open(page, 'viewer', VIEW)
      await expect(page.locator('button[name=mode-3d]')).toHaveAttribute('aria-pressed', 'true')
      const seen = await eventually(
        async () => {
          const state = await inspect(page)
          return state.entities[AGV] ? state : null
        },
        15_000,
        300,
      )

      expect(seen.mode).toBe('3d')
      expect(seen.backend).toBe('webgl') // the WebGL2 fallback draws everything (criterion 5)
      expect(seen.primitives).toMatchObject({ floor: 1, rack: 8, zone: 5 })
      expect(seen.primitives.wall).toBeGreaterThanOrEqual(13)
      expect(seen.racksWithShelves).toBe(8)
      const agv = seen.entities[AGV]!
      expect(agv.mesh).toBe('3d:agv-generic/fallback')
      expect(agv.height).toBeGreaterThan(0.3)
      const resolved = (await viewEntities(page.request, VIEW)).entities.find((e) => e.id === AGV)!
      expect(resolved.widget.parts.battery).toEqual({ color: '#ef9f27', effect: null })
      expect(resolved.widget.parts.beacon?.effect).toBe('blink')

      // Criterion 6: the same stream as in 2D, filtered by the server: AGVs only.
      const kinds = new Set((await viewEntities(page.request, VIEW)).entities.map((e) => e.kind))
      expect([...kinds]).toEqual(['agv'])
      expect(Object.keys(seen.entities).every((id) => id.startsWith('agv') || id === AGV)).toBe(
        true,
      )
      expect(await panelIds(page)).not.toContain('person-01')
    } finally {
      await mqtt.publishAsync(TOPIC, '', { qos: 1 })
      await mqtt.endAsync()
    }
  })

  test('criteria 2 and 3: switching without reloading, popups and auto-open in 3D, the camera saved', async ({
    page,
    browser,
  }) => {
    await autoOpen(page.context())
    const mqtt = await broker()
    try {
      await mqtt.publishAsync(
        TOPIC,
        JSON.stringify({ x: 20, y: 20, status: 'moving', battery: 80 }),
        {
          qos: 1,
        },
      )
      await open(page, 'viewer', VIEW)
      await eventually(async () => (await inspect(page)).entities[AGV], 15_000, 300)

      await page.click('button[name=mode-2d]')
      await eventually(async () => (await inspect(page)).mode === '2d', 5_000, 200)
      expect((await inspect(page)).entities[AGV]?.mesh).toBe('2d:agv-generic/icon.svg')
      await to3d(page)
      await eventually(
        async () => (await inspect(page)).entities[AGV]?.mesh === '3d:agv-generic/fallback',
        5_000,
        200,
      )

      // A click on the AGV in 3D opens the same popup as in 2D: once the camera has moved
      // (where the AGV is on the screen stays put), and again if the click came too early,
      // as on a busy runner (CI 865).
      const popup = page.locator(`.entity-popup[data-entity="${AGV}"]`)
      await eventually(
        async () => {
          const at = await clearOf(page, AGV)
          await page.waitForTimeout(300)
          const still = await clearOf(page, AGV)
          if (Math.hypot(still.x - at.x, still.y - at.y) > 1) return false
          await page.mouse.click(still.x, still.y + 4)
          return popup.waitFor({ state: 'visible', timeout: 3_000 }).then(
            () => true,
            () => false,
          )
        },
        20_000,
        300,
      )
      await expect(popup).toContainText(AGV)
      await page.keyboard.press('Escape')

      // Into the danger zone: its popup opens by itself, in 3D too.
      await mqtt.publishAsync(TOPIC, JSON.stringify({ x: 30, y: 6 }), { qos: 1 })
      await expect(
        page.locator('.entity-popup.popup', { hasText: `${AGV} entered a danger zone` }),
      ).toBeVisible({ timeout: 15_000 })
      expect(await page.evaluate(() => performance.getEntriesByType('navigation').length)).toBe(1)
    } finally {
      await mqtt.publishAsync(TOPIC, '', { qos: 1 })
      await mqtt.endAsync()
    }

    // The view's 3D camera: picked in the view editor, used when the view opens.
    const admin = await (
      await browser.newContext({ viewport: { width: 1280, height: 900 } })
    ).newPage()
    await signIn(admin, 'admin', `/views/${VIEW}/edit`)
    await admin.locator('[data-section=opening] > summary').click()
    await expect(admin.locator('.scene-preview canvas')).toBeVisible()
    await admin.waitForTimeout(1500)
    await admin.getByRole('button', { name: 'Use this camera' }).click()
    await expect(admin.locator('.actions .muted')).toContainText('3D, from')
    await admin.getByRole('button', { name: 'Save', exact: true }).click()
    await eventually(
      async () =>
        (await (await api(admin.request, 'GET', `/api/views/${VIEW}`)).json()).spec.camera
          ?.position,
      10_000,
      300,
    )
    const saved = (await (await api(admin.request, 'GET', `/api/views/${VIEW}`)).json()).spec.camera
    const viewer = await (await browser.newContext()).newPage()
    await open(viewer, 'viewer', VIEW)
    const camera = await eventually(
      async () =>
        viewer.locator('.live-map .stage').evaluate((el) => {
          const engine = (el as unknown as { engine: { camera3D(): { position: number[] } } })
            .engine
          return engine.camera3D()
        }),
      10_000,
      300,
    )
    await viewer.waitForTimeout(1000)
    const now = await viewer.locator('.live-map .stage').evaluate((el) => {
      const engine = (el as unknown as { engine: { camera3D(): { position: number[] } } }).engine
      return engine.camera3D()
    })
    expect(camera).toBeTruthy()
    for (let i = 0; i < 3; i++) expect(now.position[i]).toBeCloseTo(saved.position[i], 0)
  })

  test('criterion 4: a map on two floors, pulled apart, with its entities on the right floors @smoke', async ({
    page,
  }) => {
    const map = `i5-tower-${RUN}`
    const [lower, upper] = [`g-${RUN}`, `l1-${RUN}`]
    const view = `${map}-view`
    await signIn(page, 'admin', '/')
    const svg = (extra: string) =>
      Buffer.from(
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" viewBox="0 0 30 20">' +
          '<g inkscape:groupmode="layer" inkscape:label="floor"><rect width="30" height="20"/></g>' +
          '<g inkscape:groupmode="layer" inkscape:label="walls"><polyline points="0,0 30,0 30,20 0,20 0,0" fill="none"/></g>' +
          extra +
          '</svg>',
      )
    const headers = { 'X-FloorMesh-Request': '1' }
    expect(
      (
        await api(page.request, 'POST', '/api/maps', {
          slug: map,
          title: 'Tower',
          visibility: 'workspace',
        })
      ).status(),
    ).toBe(201)
    for (const [name, extra] of [
      ['lower', ''],
      [
        'upper',
        `<g inkscape:groupmode="layer" inkscape:label="zone:danger"><rect x="18" y="8" width="6" height="6" data-id="i5-danger-${RUN}"/></g>`,
      ],
    ] as const) {
      const upload = await page.request.put(`/api/maps/${map}/draft/files/maps/${name}.svg`, {
        headers: { ...headers, 'content-type': 'image/svg+xml' },
        data: svg(extra),
      })
      expect(upload.status()).toBe(200)
    }
    const manifest = `
floors:
  - {id: ${lower}, name: Ground, elevation: 0, sources: [{file: maps/lower.svg, units: m}]}
  - {id: ${upper}, name: Level 1, elevation: 4, sources: [{file: maps/upper.svg, units: m}]}
layer_rules:
  - {match: "^floor$", generator: floor}
  - {match: "^walls$", generator: wall, params: {height: 3.5, thickness: 0.3}}
  - {match: "^zone[:_-](?P<type>\\\\w+)$", generator: zone}
`
    const put = await page.request.put(`/api/maps/${map}/draft/manifest`, {
      headers: { ...headers, 'content-type': 'application/yaml' },
      data: manifest,
    })
    expect(put.status(), await put.text()).toBe(200)
    expect((await api(page.request, 'POST', `/api/maps/${map}/publish`)).status()).toBe(200)
    expect(
      (
        await api(page.request, 'POST', '/api/views', {
          id: view,
          title: 'Tower',
          maps: [map],
          visibility: 'workspace',
          mode: '3d',
        })
      ).status(),
    ).toBe(201)
    const mqtt = await broker()
    const below = `i5-fork-g-${RUN}`
    const above = `i5-fork-l1-${RUN}`
    try {
      await mqtt.publishAsync(
        `floormesh/demo-plant/entities/forklift/${below}`,
        JSON.stringify({ x: 10, y: 10, floor: lower }),
        { qos: 1 },
      )
      await mqtt.publishAsync(
        `floormesh/demo-plant/entities/forklift/${above}`,
        JSON.stringify({ x: 20, y: 11, floor: upper }),
        { qos: 1 },
      )
      await page.goto(`/v/${view}`)
      await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
      await page.selectOption('select[name=floor-display]', 'exploded')
      const state = await eventually(
        async () => {
          const now = await inspect(page)
          return now.entities[below] && now.entities[above] ? now : null
        },
        15_000,
        300,
      )

      expect(state.floorsShown).toBe('exploded')
      expect(new Set(state.loadedFloors)).toEqual(new Set([lower, upper]))
      expect(state.entities[below]!.floor).toBe(lower)
      expect(state.entities[above]!.floor).toBe(upper)
      expect(state.entities[above]!.base).toBeGreaterThan(state.entities[below]!.base + 4)
      expect(state.primitives.floor).toBe(2)

      await page.selectOption('select[name=floor-display]', 'current')
      await eventually(async () => !(await inspect(page)).entities[above], 5_000, 200)
    } finally {
      for (const id of [below, above]) {
        await mqtt.publishAsync(`floormesh/demo-plant/entities/forklift/${id}`, '', { qos: 1 })
      }
      await mqtt.endAsync()
      await api(page.request, 'DELETE', `/api/views/${view}`)
      await api(page.request, 'DELETE', `/api/maps/${map}`)
    }
  })
})
