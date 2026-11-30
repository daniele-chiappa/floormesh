/**
 * Iteration 6 (the 3D editor): acceptance criteria of the plan.
 *
 * Screen points come from the engine, which development builds hang on the
 * stage (`screenOf`, `project`): a perspective camera has no simple formula.
 * The camera is put where each check needs it (`setCamera3D`), so that what
 * is clicked is in sight. Criterion 5 (the frame budget while editing) is
 * iteration 5's check on a real GPU; the shared browser draws on the CPU.
 */
import { expect, test, type Page } from '@playwright/test'

import { api, closeContextsAfterEach, RUN, signIn, to3d, viewEntities } from './support'

closeContextsAfterEach()

const MAP = `edit3d-${RUN}`
const FLOOR = `E${RUN}`.toUpperCase()
const UPPER = `U${RUN}`.toUpperCase()
const HEADERS = { 'X-FloorMesh-Request': '1' }

type Vec3 = [number, number, number]
interface Camera {
  position: Vec3
  target: Vec3
  fov: number
}
interface Feature {
  geometry: { type: string; coordinates: number[] }
  properties: Record<string, unknown> & { id: string }
}
interface Primitive {
  id: string
  type: string
  height?: number
  properties: Record<string, unknown>
  transform?: { translation: Vec3; theta: number }
}

function polygon(ring: [number, number][], properties: Record<string, unknown>) {
  const coordinates = [[...ring, ring[0]]]
  return { type: 'Feature', geometry: { type: 'Polygon', coordinates }, properties }
}

function line(points: [number, number][], properties: Record<string, unknown>) {
  return { type: 'Feature', geometry: { type: 'LineString', coordinates: points }, properties }
}

/** A 20 × 12 m hall: a south and an east wall, 3 m high and 0.2 m thick, and a 2-level rack. */
const GROUND = {
  type: 'FeatureCollection',
  features: [
    polygon(
      [
        [0, 0],
        [20, 0],
        [20, 12],
        [0, 12],
      ],
      { layer: 'floor', generator: 'floor', id: 'hall' },
    ),
    line(
      [
        [0, 0],
        [20, 0],
      ],
      { layer: 'walls', generator: 'wall', id: 'south-wall', height: 3 },
    ),
    line(
      [
        [20, 0],
        [20, 12],
      ],
      { layer: 'walls', generator: 'wall', id: 'east-wall', height: 3 },
    ),
    polygon(
      [
        [4, 4],
        [12, 4],
        [12, 5.2],
        [4, 5.2],
      ],
      { layer: 'racks', generator: 'rack', id: 'rack-1', levels: 2 },
    ),
  ],
}

const UPSTAIRS = {
  type: 'FeatureCollection',
  features: [
    polygon(
      [
        [0, 0],
        [20, 0],
        [20, 12],
        [0, 12],
      ],
      { layer: 'floor', generator: 'floor', id: 'upstairs' },
    ),
  ],
}

const stage = (page: Page) => page.locator('.editor-page .stage')

async function screenOf(page: Page, [x, y, z]: Vec3): Promise<{ x: number; y: number }> {
  const box = (await stage(page).boundingBox())!
  const at = await stage(page).evaluate(
    (el, p) =>
      (
        el as unknown as { engine: { screenOf(...p: number[]): { x: number; y: number } } }
      ).engine.screenOf(...p),
    [x, y, z],
  )
  return { x: box.x + at.x, y: box.y + at.y }
}

async function look(page: Page, camera: Camera): Promise<void> {
  await stage(page).evaluate(
    (el, c) =>
      (el as unknown as { engine: { setCamera3D(c: Camera): void } }).engine.setCamera3D(c),
    camera,
  )
  await page.waitForTimeout(300) // a few frames at the new camera
}

async function clickAt(page: Page, point: Vec3): Promise<void> {
  const at = await screenOf(page, point)
  await page.mouse.click(at.x, at.y)
  await page.waitForTimeout(300)
}

/** Press at `from` and drag to where `to` is on the screen. */
async function dragTo(page: Page, from: Vec3, to: Vec3): Promise<void> {
  const a = await screenOf(page, from)
  const b = await screenOf(page, to)
  await page.mouse.move(a.x, a.y)
  await page.mouse.down()
  await page.mouse.move((a.x + b.x) / 2, (a.y + b.y) / 2, { steps: 4 })
  await page.mouse.move(b.x, b.y, { steps: 4 })
  await page.mouse.up()
  await page.waitForTimeout(300)
}

async function saved(page: Page): Promise<void> {
  await expect(page.locator('.status')).toHaveText('All changes saved', { timeout: 15_000 })
}

/** The editor makes its engine once the page is up: the draft may be saved before. */
async function engineMade(page: Page): Promise<void> {
  await expect
    .poll(() => stage(page).evaluate((el) => 'engine' in el), { timeout: 30_000 })
    .toBe(true)
}

async function openEditor(page: Page, floor = FLOOR): Promise<void> {
  page.on('dialog', (dialog) => void dialog.accept())
  await signIn(page, 'editor', `/maps/${MAP}/edit/${floor}`)
  await expect(stage(page).locator('canvas')).toBeVisible()
  await saved(page)
  await engineMade(page)
  await to3d(page)
  // Walls whole: these tests reach walls' faces from outside (iteration 19).
  await page.click('button[name=walls-high]')
  await page.waitForTimeout(1200) // the camera's move from the plan
}

async function sketch(page: Page, floor = FLOOR): Promise<Map<string, Feature>> {
  const response = await page.request.get(`/api/maps/${MAP}/draft/floors/${floor}/sketch`, {
    headers: HEADERS,
  })
  const features = ((await response.json()) as { features: Feature[] }).features
  return new Map(features.map((f) => [f.properties.id, f]))
}

async function property(page: Page, id: string, key: string): Promise<unknown> {
  return (await sketch(page)).get(id)?.properties[key]
}

/** Undo (or redo) with the keyboard, and wait for the autosave. */
async function press(page: Page, keys: string): Promise<void> {
  await page.keyboard.press(keys)
  await saved(page)
}

test.describe('iteration 6', () => {
  // Long ones, each a few hundred actions in 3D, which the shared browser draws on the CPU:
  // on a busy machine each takes seconds.
  test.describe.configure({ mode: 'serial', timeout: 360_000 })

  test.beforeAll(async ({ browser }) => {
    const editor = await (await browser.newContext()).newPage()
    await signIn(editor, 'editor', '/')
    const created = await api(editor.request, 'POST', '/api/maps', {
      slug: MAP,
      title: `3D editor ${RUN}`,
      visibility: 'workspace',
    })
    expect(created.status(), await created.text()).toBe(201)
    const manifest = await editor.request.fetch(`/api/maps/${MAP}/draft/manifest`, {
      method: 'PUT',
      headers: { ...HEADERS, 'content-type': 'application/yaml' },
      data: `floors:\n  - {id: ${FLOOR}, name: Ground, elevation: 0}\n  - {id: ${UPPER}, name: Upstairs, elevation: 4}\n`,
    })
    expect(manifest.ok(), await manifest.text()).toBe(true)
    for (const [floor, doc] of [
      [FLOOR, GROUND],
      [UPPER, UPSTAIRS],
    ] as const) {
      const put = await editor.request.fetch(`/api/maps/${MAP}/draft/floors/${floor}/sketch`, {
        method: 'PUT',
        headers: { ...HEADERS, 'content-type': 'application/json' },
        data: JSON.stringify(doc),
      })
      expect(put.ok(), await put.text()).toBe(true)
    }
    await editor.context().close()
  })

  test.afterAll(async ({ browser }) => {
    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin', '/')
    await api(admin.request, 'DELETE', `/api/maps/${MAP}`)
  })

  test('criteria 1, 2 and 3: heights, rack levels and a wall camera edited in 3D, undone in 2D, published', async ({
    page,
  }) => {
    await openEditor(page)
    // From the south-west, above: the south wall's face, the rack's top.
    await look(page, { position: [4, -14, 13], target: [10, 5, 1], fov: 45 })

    // Criterion 1: the south wall from 3 to 4.5 m, by its handle; the rack from 2 to 3 levels.
    await clickAt(page, [10, -0.1, 1.5])
    await expect(page.locator('input[name=prop-id]')).toHaveValue('south-wall')
    await dragTo(page, [10, 0, 3], [10, 0, 4.5])
    await clickAt(page, [8, 4.6, 2.95])
    await expect(page.locator('input[name=prop-id]')).toHaveValue('rack-1')
    await dragTo(page, [8, 4.6, 3], [8, 4.6, 4.5])
    await saved(page)
    const height = Number(await property(page, 'south-wall', 'height'))
    expect(Math.abs(height - 4.5)).toBeLessThanOrEqual(0.1)
    expect(await property(page, 'rack-1', 'levels')).toBe(3)

    // Criterion 3: undo and redo in 2D what was done in 3D, and back.
    await page.click('button[name=mode-2d]')
    await press(page, 'Control+z')
    expect(await property(page, 'rack-1', 'levels')).toBe(2)
    await press(page, 'Control+z')
    expect(await property(page, 'south-wall', 'height')).toBe(3)
    await press(page, 'Control+y')
    await press(page, 'Control+y')
    expect(await property(page, 'south-wall', 'height')).toBe(height)
    expect(await property(page, 'rack-1', 'levels')).toBe(3)
    // An edit in 2D (the panel), undone in 3D.
    await page.fill('input[name=prop-levels]', '4')
    await page.locator('input[name=prop-levels]').blur()
    await saved(page)
    expect(await property(page, 'rack-1', 'levels')).toBe(4)
    await to3d(page)
    await page.waitForTimeout(1200)
    await press(page, 'Control+z')
    expect(await property(page, 'rack-1', 'levels')).toBe(3)

    // Criterion 2: a camera on the east wall's inner face (x 19.9), from the west.
    await look(page, { position: [6, 6, 4], target: [20, 6, 2], fov: 45 })
    await page.locator('li[data-widget=camera]').click()
    await page.getByRole('button', { name: 'Object' }).click()
    await clickAt(page, [19.9, 6, 2.2])
    await saved(page)
    const cameras = () =>
      sketch(page).then((s) => [...s.values()].filter((f) => f.properties.widget === 'camera'))
    let [camera] = await cameras()
    expect(camera).toBeDefined()
    const expectOnTheWall = (f: Feature, y: number, z: number) => {
      const [fx, fy] = f.geometry.coordinates as [number, number]
      expect(f.properties.mount).toBe('wall')
      expect(Math.abs(Math.abs(Number(f.properties.rotation)) - 180)).toBeLessThan(1) // inward
      expect(Math.abs(fx - 19.9)).toBeLessThan(0.05)
      expect(Math.abs(fy - y)).toBeLessThan(0.3)
      expect(Math.abs(Number(f.properties.z) - z)).toBeLessThan(0.15)
    }
    expectOnTheWall(camera!, 6, 2.2)
    // Moved along the wall, it stays on it and keeps facing the room.
    await page.keyboard.press('v')
    await clickAt(page, [19.82, 6, 2.27]) // the middle of its box, out of the wall
    await expect(page.locator('input[name=prop-id]')).toHaveValue(camera!.properties.id)
    await dragTo(page, [19.82, 6, 2.27], [19.9, 8.5, 1.8])
    await saved(page)
    ;[camera] = await cameras()
    expectOnTheWall(camera!, 8.5, 1.8)

    // Published: the scene has the heights, the levels and the camera; the 2D panel too.
    await page.getByRole('button', { name: 'Publish' }).click()
    await page.waitForURL(`**/maps/${MAP}`)
    const scene = (await (
      await page.request.get(`/api/maps/${MAP}/floors/${FLOOR}/scene.json`)
    ).json()) as { primitives: Primitive[] }
    const primitive = (id: string) => scene.primitives.find((p) => p.id === id)!
    expect(primitive('south-wall').height).toBeCloseTo(height)
    expect(primitive('rack-1').height).toBeCloseTo(4.5)
    expect(primitive('rack-1').properties.levels).toBe(3)
    const placed = primitive(camera!.properties.id).transform!
    expect(placed.translation[2]).toBeCloseTo(Number(camera!.properties.z))
    expect(Math.abs(Math.cos(placed.theta) + 1)).toBeLessThan(0.01) // facing west, inward
    await page.goto(`/maps/${MAP}/edit/${FLOOR}`)
    await saved(page)
    await engineMade(page)
    await expect(page.locator('button[name=mode-2d]')).toHaveAttribute('aria-pressed', 'true')
    await clickAt(page, [10, 0, 0])
    await expect(page.locator('input[name=prop-id]')).toHaveValue('south-wall')
    await expect(page.locator('input[name=prop-height]')).toHaveValue(String(height))
  })

  test('criterion 4: an operator moves a cart in 3D, with the 2D rules and permissions', async ({
    browser,
  }) => {
    const openNetwork = async (user: string) => {
      const page = await (await browser.newContext()).newPage()
      await signIn(page, user, '/v/network')
      await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
      await to3d(page)
      await settled(page, () =>
        map(page).evaluate((el) =>
          JSON.stringify((el as unknown as { engine: { camera3D(): Camera } }).engine.camera3D()),
        ),
      ) // the camera's move to 3D: orbiting waits for its end
      // Toasts last 4 s: keep what they said, however slowly the shared browser answers.
      await page.evaluate(() => {
        const said: string[] = []
        ;(window as unknown as { toasts: string[] }).toasts = said
        new MutationObserver(() => {
          for (const toast of document.querySelectorAll('.toast')) {
            const text = toast.textContent ?? ''
            if (!said.includes(text)) said.push(text)
          }
        }).observe(document.body, { childList: true, subtree: true, characterData: true })
      })
      return page
    }
    const toasts = (page: Page) =>
      page.evaluate(() => (window as unknown as { toasts: string[] }).toasts.join('\n'))
    const map = (page: Page) => page.locator('.live-map .stage')
    /**
     * Wait until `read` gives the same twice in a row (the shared browser draws slowly: a
     * page building its 3D scene on a busy machine may not answer for many seconds).
     */
    const settled = async (page: Page, read: () => Promise<string>) => {
      let last = ''
      await expect
        .poll(
          async () => {
            const now = await read()
            const same = now === last
            last = now
            return same
          },
          { timeout: 60_000, intervals: [500] },
        )
        .toBe(true)
    }
    const position = async (page: Page) => {
      const entities = (await viewEntities(page.request, 'network')).entities
      const { x, y } = entities.find((e) => e.id === 'cart-01')!.position
      return { x, y }
    }
    /**
     * Drag cart-01 by its model's top to above a point of the floor: what is
     * grabbed stays under the pointer, at the height it was grabbed.
     */
    const dragCart = async (page: Page, x: number, y: number) => {
      const box = (await map(page).boundingBox())!
      const [from, to] = await map(page).evaluate(
        (el, [x, y]) => {
          const engine = (
            el as unknown as {
              engine: {
                drawnPose(id: string): { x: number; y: number }
                inspect(): {
                  entities: Record<string, { z: number; base: number; height: number }>
                }
                screenOf(x: number, y: number, z: number): { x: number; y: number }
              }
            }
          ).engine
          const pose = engine.drawnPose('cart-01')
          const drawn = engine.inspect().entities['cart-01']!
          const top = drawn.z - drawn.base + drawn.height // above the floor
          return [engine.screenOf(pose.x, pose.y, top), engine.screenOf(x, y, top)]
        },
        [x, y],
      )
      // The demo's danger popups open by the AGVs and stay a few seconds, maybe right
      // over the cart: close them, so the press lands on the map.
      await expect
        .poll(async () => {
          await page.keyboard.press('Escape')
          return page.evaluate(
            ([x, y]) => document.elementFromPoint(x!, y!)?.tagName,
            [box.x + from!.x, box.y + from!.y],
          )
        })
        .toBe('CANVAS')
      await page.mouse.move(box.x + from!.x, box.y + from!.y)
      await page.mouse.down()
      await page.mouse.move(box.x + (from!.x + to!.x) / 2, box.y + (from!.y + to!.y) / 2, {
        steps: 5,
      })
      await page.mouse.move(box.x + to!.x, box.y + to!.y, { steps: 5 })
      await page.mouse.up()
      await page.waitForTimeout(1500)
      await settled(page, () =>
        map(page).evaluate((el) =>
          JSON.stringify(
            (el as unknown as { engine: { drawnPose(id: string): unknown } }).engine.drawnPose(
              'cart-01',
            ),
          ),
        ),
      ) // drawn where it ends up, before the next drag
    }

    const operator = await openNetwork('operator')
    const start = await position(operator)
    try {
      await dragCart(operator, start.x + 3, start.y)
      const moved = await position(operator)
      expect(Math.abs(moved.x - (start.x + 3))).toBeLessThan(0.5)
      expect(Math.abs(moved.y - start.y)).toBeLessThan(0.5)

      // The same rule as in 2D: carts stay in picking and storage areas.
      await dragCart(operator, 5, 27)
      await expect
        .poll(() => toasts(operator), { timeout: 20_000 })
        .toContain('only in a zone of type picking or storage')
      expect(await position(operator)).toEqual(moved)
      // Its scene would keep drawing next to the viewer's, in the same browser; its
      // context stays, for the cart's way back.
      await operator.close()

      // Without the permission, a drag in 3D orbits the camera and moves nothing.
      const viewer = await openNetwork('viewer')
      const camera = () =>
        map(viewer).evaluate((el) =>
          JSON.stringify((el as unknown as { engine: { camera3D(): Camera } }).engine.camera3D()),
        )
      const before = await camera()
      await dragCart(viewer, moved.x + 3, moved.y)
      expect(await position(viewer)).toEqual(moved)
      expect(await camera()).not.toBe(before)
    } finally {
      await api(operator.request, 'POST', '/api/views/network/entities/cart-01/position', {
        x: start.x,
        y: start.y,
      })
    }
  })

  test('other floors as ghosts, a copy to another floor, and the checks of clashes', async ({
    page,
  }) => {
    await openEditor(page)
    type Floors = { floorsShown: string; loadedFloors: string[] }
    const floors = () =>
      stage(page).evaluate((el) =>
        (el as unknown as { engine: { inspect(): Floors } }).engine.inspect(),
      )

    // The floor upstairs, as a ghost at its elevation.
    await page.selectOption('select[name=other-floors]', 'all')
    await expect
      .poll(async () => (await floors()).loadedFloors)
      .toEqual(expect.arrayContaining([FLOOR, UPPER]))
    expect((await floors()).floorsShown).toBe('all')
    await page.selectOption('select[name=other-floors]', 'none')
    await expect.poll(async () => (await floors()).floorsShown).toBe('current')

    // The rack copied upstairs, under a new id.
    await look(page, { position: [4, -14, 13], target: [10, 5, 1], fov: 45 })
    await clickAt(page, [8, 4.6, 4.45])
    await expect(page.locator('input[name=prop-id]')).toHaveValue('rack-1')
    await page.selectOption('select[name=copy-floor]', UPPER)
    await page.getByRole('button', { name: 'Copy', exact: true }).click()
    await expect(page.getByText(`Copied 1 item to floor ${UPPER}.`)).toBeVisible()
    const copy = (await sketch(page, UPPER)).get(`rack-1-${UPPER.toLowerCase()}`)
    expect(copy?.properties.levels).toBe(3)
    await saved(page) // the ground floor saves on, without a conflict

    // A fixture inside the east wall, a low mezzanine: warnings, which move the camera there.
    const ground = { type: 'FeatureCollection', features: [...(await sketch(page)).values()] }
    ground.features.push(
      {
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [20, 3] },
        properties: {
          layer: 'fixtures',
          generator: 'fixture',
          id: 'in-wall',
          widget: 'camera',
          z: 1.5,
        },
      } as unknown as Feature,
      polygon(
        [
          [14, 7],
          [18, 7],
          [18, 11],
          [14, 11],
        ],
        {
          layer: 'racks',
          generator: 'rack',
          id: 'mezzanine',
          levels: 1,
          level_height: 0.2,
          base_z: 1.9,
        },
      ) as unknown as Feature,
    )
    const put = await page.request.fetch(`/api/maps/${MAP}/draft/floors/${FLOOR}/sketch`, {
      method: 'PUT',
      headers: { ...HEADERS, 'content-type': 'application/json' },
      data: JSON.stringify(ground),
    })
    expect(put.ok(), await put.text()).toBe(true)
    await page.reload()
    await expect(stage(page).locator('canvas')).toBeVisible()
    await saved(page)
    await to3d(page)
    await page.waitForTimeout(1200)
    await page.getByRole('button', { name: 'Check the draft' }).click()
    const issues = page.locator('.issues li')
    await expect(
      issues.filter({ hasText: 'fixture in-wall is inside wall east-wall' }),
    ).toHaveCount(1)
    await expect(
      issues.filter({ hasText: '1.90 m of headroom under rack mezzanine (less than 2.10 m)' }),
    ).toHaveCount(1)
    await expect(page.locator('.issues li[data-severity=error]')).toHaveCount(0) // warnings only
    const target = () =>
      stage(page).evaluate(
        (el) => (el as unknown as { engine: { camera3D(): Camera } }).engine.camera3D().target,
      )
    await page.locator('.issues li[data-code=low-headroom] button').click()
    await expect(page.locator('input[name=prop-id]')).toHaveValue('mezzanine')
    await expect
      .poll(async () => Math.hypot((await target())[0] - 16, (await target())[1] - 9))
      .toBeLessThan(0.5)
  })
})
