/**
 * Iteration 20, between floors: straight, L- and U-shaped stairs joining two floors, the
 * floor above cut where they go through, stairs too short told with the line they need; a
 * route from the first floor down to the ground floor, by the stairs or by the elevator; on
 * the demo's office building, the elevator's car going up with its landing door opening, a
 * window following it from floor to floor, an evacuation walking the first floor down the
 * stairs; stairs drawn with the Stairs tool, from a typed 5,32 m, seen from the floor they
 * reach, undone and redone in one step.
 *
 * Covered elsewhere: nothing changes for today's maps (criterion 1, the oracle of steps 1–4
 * and the plan's step 18), the routes' time on three floors of 200 × 100 m (5,
 * tests/mapping/test_journeys.py), trails keeping their floors (7, trails.spec.ts and the
 * check of step 14), the checks' codes (9, tests/mapping/test_verticals.py), agents' stairs
 * and routes (10, tests/api/test_mcp_verticals.py), frames on the GPU (11, the plan's step
 * 18), the release (12).
 */
import { expect, test, type Locator, type Page } from '@playwright/test'

import { api, closeContextsAfterEach, eventually, RUN, signIn, to3d } from './support'

closeContextsAfterEach()

type Ring = number[][]

interface Feature {
  type: 'Feature'
  geometry: { type: string; coordinates: unknown }
  properties: Record<string, unknown>
}

interface Primitive {
  id: string
  kind: string
  shape?: number[][]
  holes?: number[][][]
  properties: Record<string, unknown>
}

const HEADERS = { 'X-FloorMesh-Request': '1' }

const ring = (x0: number, y0: number, x1: number, y1: number): Ring => [
  [x0, y0],
  [x1, y0],
  [x1, y1],
  [x0, y1],
  [x0, y0],
]
const polygon = (r: Ring, properties: Record<string, unknown>): Feature => ({
  type: 'Feature',
  geometry: { type: 'Polygon', coordinates: [r] },
  properties,
})
const line = (coordinates: Ring, properties: Record<string, unknown>): Feature => ({
  type: 'Feature',
  geometry: { type: 'LineString', coordinates },
  properties,
})
const floorOf = (id: string) =>
  polygon(ring(0, 0, 30, 14), { layer: 'floor', generator: 'floor', id })
const stairs = (id: string, coordinates: Ring, more: Record<string, unknown> = {}) =>
  line(coordinates, { layer: 'stairs', generator: 'stairs', id, ...more })

/** A map of floors (each with its features) in the draft, 3.5 m apart. */
async function makeMap(page: Page, slug: string, floors: [string, Feature[]][]): Promise<void> {
  const made = await api(page.request, 'POST', '/api/maps', { slug, title: 'Between floors' })
  expect(made.status(), await made.text()).toBe(201)
  const manifest = [
    `site: ${slug}`,
    'title: Between floors',
    'floors:',
    ...floors.flatMap(([floor], n) => [
      `  - id: ${floor}`,
      `    elevation: ${n * 3.5}`,
      '    height: 3.5',
      '    sources:',
      `      - file: sketch/${floor}.geojson`,
    ]),
  ].join('\n')
  const saved = await page.request.put(`/api/maps/${slug}/draft/manifest`, {
    headers: { ...HEADERS, 'content-type': 'application/yaml' },
    data: manifest,
  })
  expect(saved.ok(), await saved.text()).toBeTruthy()
  for (const [floor, features] of floors) {
    const sketch = await page.request.put(`/api/maps/${slug}/draft/floors/${floor}/sketch`, {
      headers: HEADERS,
      data: { type: 'FeatureCollection', features },
    })
    expect(sketch.ok(), await sketch.text()).toBeTruthy()
  }
}

/** A floor of the draft as built. */
async function draftScene(page: Page, slug: string, floor: string): Promise<Primitive[]> {
  const answer = await page.request.get(
    `/api/maps/${slug}/floors/${floor}/scene.json?version=draft`,
  )
  expect(answer.ok(), await answer.text()).toBeTruthy()
  return ((await answer.json()) as { primitives: Primitive[] }).primitives
}

async function sketchOf(page: Page, slug: string, floor: string): Promise<Feature[]> {
  const answer = await page.request.get(`/api/maps/${slug}/draft/floors/${floor}/sketch`)
  expect(answer.ok()).toBeTruthy()
  return ((await answer.json()) as { features: Feature[] }).features
}

/** Shoelace area of a ring, open or closed. */
function area(r: number[][]): number {
  let sum = 0
  for (let i = 0; i < r.length; i++) {
    const [x1, y1] = r[i]!
    const [x2, y2] = r[(i + 1) % r.length]!
    sum += x1! * y2! - x2! * y1!
  }
  return Math.abs(sum) / 2
}

interface Seen {
  floorsDrawn: string[]
  flights: { drawn: number; meshes: number }
  entities: Record<string, { floor: string | null; z: number }>
  openings: Record<string, { openness: number }>
}

interface Latest {
  floor: string
  x: number
  y: number
}

type Engine = {
  inspect(): Seen
  screenOf(x: number, y: number): { x: number; y: number }
  project(id: string): { x: number; y: number } | null
  model: {
    entities: Map<string, { entity: { id: string; kind: string }; motion: { latest?: Latest } }>
  }
}

type Stage = { engine: Engine }

/** A stage's engine: what it inspects, a site point on the screen, its entities' places. */
function engineOf(stage: Locator) {
  const inspect = () => stage.evaluate((el) => (el as unknown as Stage).engine.inspect())
  const screen = async ([x, y]: [number, number]) => {
    const box = (await stage.locator('canvas').first().boundingBox())!
    const at = await stage.evaluate(
      (el, p) => (el as unknown as Stage).engine.screenOf(p[0]!, p[1]!),
      [x, y],
    )
    return { x: box.x + at.x, y: box.y + at.y }
  }
  /** Where an entity is drawn on the screen, if on the floor shown. */
  const project = (id: string) =>
    stage.evaluate((el, i) => (el as unknown as Stage).engine.project(i), id)
  /** Each entity of a kind where it last was. */
  const latest = (kind: string) =>
    stage.evaluate(
      (el, k) =>
        [...(el as unknown as Stage).engine.model.entities.values()]
          .filter((e) => e.entity.kind === k && e.motion.latest)
          .map((e) => ({ id: e.entity.id, ...e.motion.latest! })),
      kind,
    )
  return { inspect, screen, project, latest }
}

/** Build the draft's preview if the editor has none: the walking routes and what other
 * floors put here come with it. */
async function preview(page: Page): Promise<void> {
  const routes = page.locator('section.routes')
  if (!(await routes.isVisible())) await page.getByRole('button', { name: 'Preview' }).click()
  await expect(routes).toBeVisible({ timeout: 60_000 })
}

test.describe('iteration 20', () => {
  test('criteria 2 and 3: straight, L and U stairs join two floors, the floor above cut, stairs too short told', async ({
    page,
  }) => {
    test.setTimeout(240_000)
    const slug = `i20-stairs-${RUN}`
    const [ground, first] = [`S20-${RUN}`, `S20U-${RUN}`]
    await signIn(page, 'admin', '/maps')
    await makeMap(page, slug, [
      [
        ground,
        [
          floorOf(`${slug}-g`),
          stairs('straight', [
            [2, 2],
            [7.32, 2],
          ]),
          // An L: 2,52 m, a landing 1,2 m square, 2,52 m on; a U: two flights side by side.
          stairs('l', [
            [10, 2],
            [13.12, 2],
            [13.12, 5.12],
          ]),
          stairs(
            'u',
            [
              [17, 2.6],
              [20.375, 2.6],
              [20.375, 3.95],
              [17, 3.95],
            ],
            { width: 1.25 },
          ),
          stairs('short', [
            [2, 10],
            [5, 10],
          ]),
        ],
      ],
      [first, [floorOf(`${slug}-f`)]],
    ])
    try {
      const below = await draftScene(page, slug, ground)
      const said = (id: string) => below.find((p) => p.id === id && p.kind === 'stairs')!.properties
      // Criterion 2: 20 risers of 0,175 and treads of 0,28 on 5,32 m of line.
      const straight = said('straight')
      expect([straight.risers, straight.riser, straight.going, straight.steep]).toEqual([
        20,
        0.175,
        0.28,
        false,
      ])
      const flights = straight.flights as { risers: number; base: number }[]
      const last = flights[flights.length - 1]!
      // The last step at the floor above, within a centimetre.
      expect(Math.abs(last.base + last.risers * 0.175 - 3.5)).toBeLessThan(0.01)
      // Criterion 3: two flights each, a landing between.
      for (const id of ['l', 'u']) {
        expect((said(id).flights as unknown[]).length, id).toBe(2)
        expect(said(id).steep, id).toBe(false)
      }
      // The floor above: a void over each, its floor cut there.
      const above = await draftScene(page, slug, first)
      expect(
        above
          .filter((p) => p.kind === 'void')
          .map((p) => p.id)
          .sort(),
      ).toEqual(['l', 'short', 'straight', 'u'])
      const cut = above.find((p) => p.id === `${slug}-f`)!
      const holes = (cut.holes ?? []).map(area).reduce((a, b) => a + b, 0)
      expect(holes).toBeGreaterThan(5.32 * 1.2) // the straight stairs' footprint, and more
      // Stairs too short: told, with the line they need.
      const check = await api(page.request, 'POST', `/api/maps/${slug}/draft/check`)
      const issues = ((await check.json()) as { issues: { code: string; message: string }[] })
        .issues
      const steep = issues.filter((i) => i.code === 'stairs-steep')
      expect(steep).toHaveLength(1)
      expect(steep[0]!.message).toContain('short')
      expect(steep[0]!.message).toMatch(/a line of 5\.\d\d m would/)

      // In 3D on the first floor with every floor shown: the flights drawn with their steps.
      const published = await api(page.request, 'POST', `/api/maps/${slug}/publish`)
      expect(published.status(), await published.text()).toBe(200)
      const view = await api(page.request, 'POST', '/api/views', {
        id: slug,
        title: 'Between floors',
        maps: [slug],
        mode: '3d',
      })
      expect(view.status(), await view.text()).toBe(201)
      await page.goto(`/v/${slug}`)
      const stage = page.locator('.live-map .stage')
      await expect(stage.locator('canvas').first()).toBeVisible({ timeout: 60_000 })
      await page.selectOption('.toolbar label.floor select', first)
      await page.selectOption('select[name=floor-display]', 'all')
      const map = engineOf(stage)
      await expect
        .poll(async () => (await map.inspect()).floorsDrawn, { timeout: 60_000 })
        .toEqual([first, ground])
      await expect.poll(async () => (await map.inspect()).flights.drawn).toBe(4)
    } finally {
      await api(page.request, 'DELETE', `/api/views/${slug}`)
      await api(page.request, 'DELETE', `/api/maps/${slug}`)
    }
  })

  test('criterion 5: a route from the first floor down, by the stairs, or by the elevator without them', async ({
    page,
  }) => {
    test.setTimeout(240_000)
    const slug = `i20-route-${RUN}`
    const [ground, first] = [`R20-${RUN}`, `R20U-${RUN}`]
    await signIn(page, 'admin', '/maps')
    await makeMap(page, slug, [
      [
        ground,
        [
          floorOf(`${slug}-g`),
          stairs('st', [
            [2, 2],
            [7.32, 2],
          ]),
          polygon(ring(24, 9, 26, 11), {
            layer: 'elevators',
            generator: 'elevator',
            id: 'lift',
            to: first,
          }),
        ],
      ],
      [first, [floorOf(`${slug}-f`)]],
    ])
    try {
      await page.goto(`/maps/${slug}/edit/${first}`)
      const stage = page.locator('.editor-page .stage')
      await stage.locator('canvas').first().waitFor()
      await expect(page.locator('.editor-page .status')).toHaveAttribute('data-state', 'saved', {
        timeout: 60_000,
      })
      await preview(page)
      const routes = page.locator('section.routes')
      const map = engineOf(stage)
      await page.selectOption('select[name=route-to]', ground)
      await routes.locator('button[name=test-route]').click()
      const from = await map.screen([20, 2])
      await page.mouse.click(from.x, from.y)
      const to = await map.screen([20, 12])
      await page.mouse.click(to.x, to.y)
      const legs = routes.locator('ol.legs li')
      const kinds = () =>
        legs.evaluateAll((items) => items.map((li) => li.getAttribute('data-kind')))
      // The quickest, from the first floor to the ground floor: walk, go down, walk on.
      await expect.poll(kinds, { timeout: 30_000 }).toHaveLength(3)
      await expect(routes.locator('p.route')).toContainText(' m')
      await routes.locator('input[name=route-no-elevators]').check()
      await expect.poll(kinds).toEqual(['walk', 'stairs', 'walk'])
      await routes.locator('input[name=route-no-elevators]').uncheck()
      await routes.locator('input[name=route-no-stairs]').check()
      await expect.poll(kinds).toEqual(['walk', 'elevator', 'walk'])
      // Ends on changed once the route is drawn: the same point, on that floor.
      await page.selectOption('select[name=route-to]', first)
      await expect(routes.locator('p.route')).toContainText('on this floor')
      await expect(legs).toHaveCount(0)
    } finally {
      await api(page.request, 'DELETE', `/api/maps/${slug}`)
    }
  })

  test('criteria 4 and 7: the offices’ elevator going up, its landing door opening, and a window following it from floor to floor', async ({
    page,
  }) => {
    test.setTimeout(300_000)
    await signIn(page, 'operator', '/v/offices')
    const stage = page.locator('.live-map .stage')
    await expect(stage.locator('canvas').first()).toBeVisible({ timeout: 60_000 })
    const map = engineOf(stage)
    // Criterion 4, in 3D with both floors: the car up to the first floor, smoothly, and the
    // landing door there opening.
    await to3d(page)
    await page.selectOption('select[name=floor-display]', 'all')
    const car = async () => {
      const seen = await map.inspect()
      return {
        t: Date.now() / 1000,
        z: seen.entities['lift-car']?.z ?? null,
        door: seen.openings['lift:door:O1']?.openness ?? null,
      }
    }
    await eventually(async () => ((await car()).z ?? 9) < 0.5, 120_000, 500) // at the ground floor
    const heights: { t: number; z: number }[] = []
    const opened = await eventually(
      async () => {
        const now = await car()
        if (now.z !== null) heights.push({ t: now.t, z: now.z })
        return now.z !== null && now.z > 3.45 && (now.door ?? 0) > 0.5 && now
      },
      150_000,
      200,
    )
    expect(opened.door).toBeGreaterThan(0.5)
    expect(heights.some(({ z }) => z > 0.5 && z < 3)).toBe(true) // seen between the floors
    for (let i = 1; i < heights.length; i++) {
      // No jump: never faster than the car goes (1 m/s), whatever the time between two looks.
      const [a, b] = [heights[i - 1]!, heights[i]!]
      expect(Math.abs(b.z - a.z)).toBeLessThan(1.5 * (b.t - a.t) + 0.2)
    }

    // Criterion 7, in 2D: its window's Follow shows the floor it is on.
    await page.click('button[name=mode-2d]')
    const shown = () => page.locator('.toolbar label.floor select').inputValue()
    // Its window opened by a click on the car, wherever the car is drawn: clear of the toolbar
    // (iteration 22), above the car or below it; again if the car leaves the floor shown
    // before its Follow is pressed.
    const window = page.locator('.entity-window[data-entity="lift-car"]')
    const follow = window.locator('button[name=follow]')
    const before = await eventually(
      async () => {
        const at = await map.project('lift-car')
        if (!at) {
          // On the other floor: show it.
          const there = (await map.latest('elevator')).find((e) => e.id === 'lift-car')?.floor
          if (there) await page.selectOption('.toolbar label.floor select', there)
          return false
        }
        const box = (await stage.locator('canvas').first().boundingBox())!
        await page.mouse.click(box.x + at.x, box.y + at.y)
        try {
          await follow.click({ timeout: 5000 })
        } catch {
          return false
        }
        return (await follow.getAttribute('aria-pressed')) === 'true' && (await shown())
      },
      120_000,
      1000,
    )
    const [placed, bar] = await Promise.all([
      window.boundingBox(),
      page.locator('.live-map .toolbar').boundingBox(),
    ])
    expect(placed!.y).toBeGreaterThanOrEqual(bar!.y + bar!.height)
    // The car goes to the other floor: the floor shown goes with it, and back.
    await expect.poll(shown, { timeout: 150_000, intervals: [1000] }).not.toBe(before)
    await expect.poll(shown, { timeout: 150_000, intervals: [1000] }).toBe(before)
  })

  test('criterion 6: an evacuation walks the offices’ first floor down the stairs, never by the elevator, and the roll call counts them', async ({
    page,
  }) => {
    test.setTimeout(300_000)
    await signIn(page, 'operator', '/v/offices')
    const stage = page.locator('.live-map .stage')
    await expect(stage.locator('canvas').first()).toBeVisible({ timeout: 60_000 })
    const map = engineOf(stage)
    const people = () => map.latest('person')
    const upstairs = await eventually(
      async () => {
        const found = (await people()).filter((p) => p.floor === 'O1').map((p) => p.id)
        return found.length > 0 && found
      },
      150_000,
      1000,
    )
    const rollCall = async () =>
      (await (await api(page.request, 'GET', '/api/views/offices/evacuation')).json()) as {
        active: boolean
        roll_call: { place: string; missing: number }[]
      }
    try {
      const called = await api(page.request, 'POST', '/api/views/offices/evacuation', {
        note: 'e2e drill, iteration 20',
      })
      expect(called.status(), await called.text()).toBe(200)
      // Down the stairs: never in the elevator's shaft (21,8–23,8 × 17,7–19,7), and every one
      // of the first floor on the ground floor at the end.
      const inShaft: string[] = []
      const downstairs = new Set<string>()
      await eventually(
        async () => {
          for (const p of await people()) {
            if (p.x > 21.8 && p.x < 23.8 && p.y > 17.7 && p.y < 19.7) inShaft.push(p.id)
            if (upstairs.includes(p.id) && p.floor === 'O0') downstairs.add(p.id)
          }
          const all = (await rollCall()).roll_call.find((l) => l.place === 'all')
          return all?.missing === 0 && downstairs.size === upstairs.length
        },
        180_000,
        1000,
      )
      expect(inShaft).toEqual([])
    } finally {
      if ((await rollCall()).active)
        await api(page.request, 'DELETE', '/api/views/offices/evacuation')
    }
  })

  test('criterion 8: stairs drawn with the tool from a typed 5,32, seen from the floor they reach, one step to undo', async ({
    page,
  }) => {
    test.setTimeout(240_000)
    const slug = `i20-tool-${RUN}`
    const [ground, first] = [`T20-${RUN}`, `T20U-${RUN}`]
    await signIn(page, 'admin', '/maps')
    // Upstairs, the floor drawn clear of where the stairs come up: a click there picks what
    // the build put there, not the sketch's floor.
    await makeMap(page, slug, [
      [ground, [floorOf(`${slug}-g`)]],
      [
        first,
        [polygon(ring(8, 0, 30, 14), { layer: 'floor', generator: 'floor', id: `${slug}-f` })],
      ],
    ])
    try {
      await page.goto(`/maps/${slug}/edit/${ground}`)
      const stage = page.locator('.editor-page .stage')
      await stage.locator('canvas').first().waitFor()
      await expect(page.locator('.editor-page .status')).toHaveAttribute('data-state', 'saved', {
        timeout: 60_000,
      })
      const map = engineOf(stage)
      await page.locator('.tools button', { hasText: 'Stairs' }).click()
      const start = await map.screen([2, 2])
      await page.mouse.click(start.x, start.y)
      const toward = await map.screen([6, 2]) // the way the typed length goes
      await page.mouse.move(toward.x, toward.y)
      await expect(page.locator('section.stairs .count')).toContainText('risers')
      await page.keyboard.type('5,32')
      await page.keyboard.press('Enter')
      await page.keyboard.press('Enter')
      const drawn = async () =>
        (await sketchOf(page, slug, ground)).filter((f) => f.properties.generator === 'stairs')
      await eventually(async () => (await drawn()).length === 1, 30_000)
      const [made] = await drawn()
      const [a, b] = made!.geometry.coordinates as number[][]
      expect(Math.hypot(b![0]! - a![0]!, b![1]! - a![1]!)).toBeCloseTo(5.32, 2)
      const built = (await draftScene(page, slug, ground)).find((p) => p.kind === 'stairs')!
      expect([built.properties.risers, built.properties.riser]).toEqual([20, 0.175])
      // One step undoes it, one redoes it.
      await page.keyboard.press('Escape')
      await page.keyboard.press('Control+z')
      await eventually(async () => (await drawn()).length === 0, 30_000)
      await page.keyboard.press('Control+Shift+z')
      await eventually(async () => (await drawn()).length === 1, 30_000)

      // From the floor they reach: their void, drawn on the ground floor, edited there.
      await page.goto(`/maps/${slug}/edit/${first}`)
      await stage.locator('canvas').first().waitFor()
      await expect(page.locator('.editor-page .status')).toHaveAttribute('data-state', 'saved', {
        timeout: 60_000,
      })
      await preview(page)
      await eventually(
        async () => {
          const at = await map.screen([4.5, 2])
          await page.mouse.click(at.x, at.y)
          return page.locator('section.ghost').isVisible()
        },
        60_000,
        2000,
      )
      await expect(page.locator('section.ghost')).toContainText('drawn on floor')
      await page.locator('section.ghost button[name=edit-on]').click()
      await expect(page).toHaveURL(new RegExp(`/edit/${ground}`))
    } finally {
      await api(page.request, 'DELETE', `/api/maps/${slug}`)
    }
  })
})
