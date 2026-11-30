/**
 * Iteration 19, buildings in 3D: a building of two floors in a view in 3D, its walls cut
 * down where the camera looks in, turned round, what walls and their types force, floors
 * and ceilings, rooms' labels, a view keeping its walls through a share link and an
 * intranet's page; in the editor, a wall's top pulled to a typed 2,40, a side moved 0,30
 * with the walls meeting it, a window placed on a face and its sill dragged; a view filtering
 * a room the draft split, told before publishing.
 *
 * Covered elsewhere: nothing changes for today's maps (criterion 1, the oracle of steps 1, 4
 * and 11, and scripts/bench/buildings-3d.cjs against 0.9.0), draw calls and frames (2, the
 * bench), the cut under 4 ms and its 300 ms (3, the bench and walls3d.spec.ts), glass and
 * bricks (6, primitives3d.spec.ts and the photos of steps 3 and 5), heights by segment the
 * same in Python and TypeScript (9, contracts/editing/walls.json), the release (12).
 */
import { expect, test, type Locator, type Page } from '@playwright/test'

import { api, closeContextsAfterEach, eventually, INTRANET, RUN, signIn, to3d } from './support'

closeContextsAfterEach()

type Vec3 = [number, number, number]
type Ring = number[][]

interface Inspection {
  floorsDrawn: string[]
  walls: { mode: string; runs: number; down: string[] }
  rooms: Record<'ceilings' | 'labels', { shown: number; of: number }>
}

interface Feature {
  type: 'Feature'
  geometry: { type: string; coordinates: unknown }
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

/**
 * A building 20 × 12 m: an outer wall (its line the outer face), a partition at x = 10 and
 * a wall from it to the east facade at y = 6, three rooms (the south-east one with a false
 * ceiling at 2.70); south of it a wall never cut down, north of it a fence always low.
 */
function building(prefix: string): Feature[] {
  const id = (name: string) => `${prefix}-${name}`
  const room = (name: string, r: Ring, number: string, more: Record<string, unknown> = {}) =>
    polygon(r, {
      layer: 'rooms',
      generator: 'zone',
      type: 'room',
      id: id(name),
      building: id('b'),
      number,
      ...more,
    })
  const wall = (name: string, coordinates: Ring, more: Record<string, unknown> = {}) =>
    line(coordinates, { layer: 'walls', generator: 'wall', id: name, ...more })
  return [
    polygon(ring(-10, -30, 30, 40), { layer: 'floor', generator: 'floor', id: id('ground') }),
    polygon(ring(0, 0, 20, 12), {
      layer: 'buildings',
      generator: 'building',
      id: id('b'),
      number: '1',
    }),
    polygon(ring(0, 0, 20, 12), {
      layer: 'walls',
      generator: 'wall',
      id: 'outer',
      building: id('b'),
      thickness: 0.3,
      side: 'inside',
    }),
    wall(
      'part',
      [
        [10, 0],
        [10, 12],
      ],
      { building: id('b'), thickness: 0.1 },
    ),
    wall(
      'y6',
      [
        [10, 6],
        [20, 6],
      ],
      { building: id('b'), thickness: 0.1 },
    ),
    room('room-a', ring(0.3, 0.3, 9.95, 11.7), '1.01'),
    room('room-b', ring(10.05, 0.3, 19.7, 5.95), '1.02', { ceiling: 2.7 }),
    room('room-c', ring(10.05, 6.05, 19.7, 11.7), '1.03'),
    wall(
      'keep',
      [
        [2, -4],
        [8, -4],
      ],
      { thickness: 0.2, height: 2, keep_whole: true },
    ),
    wall(
      'fence',
      [
        [2, 16],
        [8, 16],
      ],
      { thickness: 0.2, height: 2, always_low: true },
    ),
  ]
}

/** A map of floors (each with its features) in the draft, elevations 4 m apart. */
async function makeMap(page: Page, slug: string, floors: [string, Feature[]][]): Promise<void> {
  const made = await api(page.request, 'POST', '/api/maps', { slug, title: 'Buildings in 3D' })
  expect(made.status(), await made.text()).toBe(201)
  const manifest = [
    `site: ${slug}`,
    'title: Buildings in 3D',
    'floors:',
    ...floors.flatMap(([floor], n) => [
      `  - id: ${floor}`,
      `    elevation: ${n * 4}`,
      '    height: 4',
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

/** A stage's engine: what it inspects, a site point on the screen, what a ray there hits. */
function engineOf(page: Page, stage: Locator) {
  type Engine = {
    inspect(): Inspection
    screenOf(...p: number[]): { x: number; y: number }
    setCamera3D(c: { position: Vec3; target: Vec3; fov: number }): void
    raycastScene(x: number, y: number): { id: string; point: Vec3; wall?: { wall: string } } | null
  }
  // After a reload the stage is there before its engine: wait for the engine first.
  const inspect = async () => {
    await expect
      .poll(() => stage.evaluate((el) => !!(el as unknown as { engine?: Engine }).engine))
      .toBe(true)
    return stage.evaluate((el) => (el as unknown as { engine: Engine }).engine.inspect(), undefined)
  }
  const screen = async (p: Vec3) => {
    const box = (await stage.locator('canvas').first().boundingBox())!
    const at = await stage.evaluate(
      (el, q) => (el as unknown as { engine: Engine }).engine.screenOf(...q),
      p,
    )
    return { x: box.x + at.x, y: box.y + at.y }
  }
  const look = async (position: Vec3, target: Vec3) => {
    await stage.evaluate(
      (el, c) => (el as unknown as { engine: Engine }).engine.setCamera3D({ ...c, fov: 50 }),
      { position, target },
    )
    await page.waitForTimeout(500)
  }
  /** What a ray through a site point hits first: the wall it is of, and how high. */
  const ray = async (p: Vec3) => {
    const box = (await stage.locator('canvas').first().boundingBox())!
    const at = await screen(p)
    return stage.evaluate(
      (el, [x, y]) => {
        const hit = (el as unknown as { engine: Engine }).engine.raycastScene(x!, y!)
        return hit && { wall: hit.wall?.wall ?? null, z: hit.point[2] }
      },
      [at.x - box.x, at.y - box.y],
    )
  }
  return { inspect, screen, look, ray }
}

/** Whether a ray at a point of a wall's face meets that wall there, or goes past it. */
const meets = (hit: { wall: string | null; z: number } | null, wall: string) =>
  hit?.wall === wall && hit.z > 1.5

test.describe('iteration 19', () => {
  test('criteria 3, 4, 5 and 7: a building cut down where the camera looks, its floors and ceilings, labels, and a view keeping its walls', async ({
    page,
    browser,
  }) => {
    test.setTimeout(360_000)
    const slug = `i19-${RUN}`
    const [ground, upper] = [`B19-${RUN}`, `B19U-${RUN}`]
    const [view, locked] = [`i19-${RUN}`, `i19-${RUN}-locked`]
    await signIn(page, 'admin', '/maps')
    const upstairs = [
      polygon(ring(0, 0, 20, 12), {
        layer: 'buildings',
        generator: 'building',
        id: `${slug}-b1`,
        number: '1',
      }),
      polygon(ring(0, 0, 20, 12), {
        layer: 'walls',
        generator: 'wall',
        id: 'upper',
        building: `${slug}-b1`,
        thickness: 0.3,
        side: 'inside',
      }),
    ]
    await makeMap(page, slug, [
      [ground, building(slug)],
      [upper, upstairs],
    ])
    try {
      const published = await api(page.request, 'POST', `/api/maps/${slug}/publish`)
      expect(published.status(), await published.text()).toBe(200)
      // The view keeping its walls is public: a share link needs one.
      for (const spec of [
        { id: view, walls: { mode: 'cut' }, visibility: 'workspace' },
        { id: locked, walls: { mode: 'high', locked: true }, visibility: 'public' },
      ]) {
        const made = await api(page.request, 'POST', '/api/views', {
          ...spec,
          title: 'A building in 3D',
          maps: [slug],
          mode: '3d',
        })
        expect(made.status(), await made.text()).toBe(201)
      }

      await page.goto(`/v/${view}`)
      const stage = page.locator('.live-map .stage')
      await expect(stage.locator('canvas').first()).toBeVisible({ timeout: 60_000 })
      const engine = engineOf(page, stage)
      await expect.poll(async () => (await engine.inspect()).walls.runs).toBeGreaterThan(0)

      // Criterion 4: this floor and those below, by default; never the floors above.
      await expect(page.locator('select[name=floor-display]')).toHaveValue('below')
      expect((await engine.inspect()).floorsDrawn).toEqual([ground])
      await page.selectOption('.toolbar label.floor select', upper)
      await expect.poll(async () => (await engine.inspect()).floorsDrawn).toEqual([upper, ground])
      await page.selectOption('.toolbar label.floor select', ground)
      await expect.poll(async () => (await engine.inspect()).floorsDrawn).toEqual([ground])

      // Criterion 3: from the south, looking at the west room's middle, the south facade goes
      // down (picking goes past it), the north one stands; the fence is always low, the wall
      // kept whole never goes down.
      const south: Vec3 = [5, -0.02, 2.2]
      const north: Vec3 = [5, 11.72, 2.2]
      await engine.look([5, -25, 6], [5, 6, 0])
      await expect.poll(async () => meets(await engine.ray(south), 'outer')).toBe(false)
      expect(meets(await engine.ray(north), 'outer')).toBe(true)
      let down = (await engine.inspect()).walls.down
      expect(down).toContain('fence')
      expect(down).not.toContain('keep')
      expect(down).not.toContain('part')
      const southRuns = down.filter((id) => id === 'outer' || id.startsWith('outer:'))
      expect(southRuns.length).toBeGreaterThan(0)
      // Criterion 7: the rooms' labels show over the cut walls.
      await expect.poll(async () => (await engine.inspect()).rooms.labels.shown).toBeGreaterThan(0)
      // Criterion 4: no ceiling while walls are cut down; whole, the building's and the false
      // one are seen, and the facade hides the labels behind it.
      expect((await engine.inspect()).rooms.ceilings.shown).toBe(0)
      await page.click('button[name=walls-high]')
      await expect
        .poll(async () => (await engine.inspect()).rooms.ceilings)
        .toEqual({
          shown: 2,
          of: 2,
        })
      await expect.poll(async () => (await engine.inspect()).rooms.labels.shown).toBe(0)
      await expect.poll(async () => meets(await engine.ray(south), 'outer')).toBe(true)

      // Turned round, from the north: the north facade goes down, the south one stands.
      await page.click('button[name=walls-cut]')
      await engine.look([5, 37, 6], [5, 6, 0])
      const northFace: Vec3 = [5, 12.02, 2.2]
      const southFace: Vec3 = [5, 0.32, 2.2]
      await expect.poll(async () => meets(await engine.ray(northFace), 'outer')).toBe(false)
      await expect.poll(async () => meets(await engine.ray(southFace), 'outer')).toBe(true)
      down = (await engine.inspect()).walls.down
      expect(down).toContain('fence')
      expect(down).not.toContain('keep')
      expect(down.filter((id) => southRuns.includes(id))).toEqual([])

      // Criterion 5: the mode chosen stays after a reload, for a view that lets one choose.
      await page.click('button[name=walls-low]')
      await page.reload()
      await expect(page.locator('button[name=walls-low]')).toHaveAttribute('aria-pressed', 'true', {
        timeout: 60_000,
      })
      await expect.poll(async () => (await engine.inspect()).walls.mode).toBe('low')

      // A view keeping its walls: no choice, in the application, through a share link and in
      // an intranet's page, whose command is refused.
      await page.goto(`/v/${locked}`)
      await expect(stage.locator('canvas').first()).toBeVisible({ timeout: 60_000 })
      await expect.poll(async () => (await engine.inspect()).walls.mode).toBe('high')
      await expect(page.locator('button[name^=walls-]')).toHaveCount(0)
      const shared = await api(page.request, 'POST', `/api/views/${locked}/shares`, {
        label: 'e2e i19',
      })
      expect(shared.status(), await shared.text()).toBe(201)
      const { path } = (await shared.json()) as { path: string }
      const visitor = await (await browser.newContext()).newPage()
      await visitor.goto(path)
      const theirs = visitor.locator('.live-map .stage')
      await expect(theirs.locator('canvas').first()).toBeVisible({ timeout: 60_000 })
      await expect
        .poll(async () => (await engineOf(visitor, theirs).inspect()).walls.mode)
        .toBe('high')
      await expect(visitor.locator('button[name^=walls-]')).toHaveCount(0)

      const intranet = await (await browser.newContext()).newPage()
      await intranet.goto(`${INTRANET}/?map=${locked}`)
      await intranet.click('#sign-in button[type=submit]')
      await expect(intranet.locator('#map-status')).toHaveText('Live.', { timeout: 60_000 })
      const framed = intranet.frameLocator('floormesh-map iframe').locator('.live-map .stage')
      await intranet.evaluate(() =>
        (document.querySelector('#map') as unknown as { setWalls(mode: string): void }).setWalls(
          'low',
        ),
      )
      await expect(intranet.locator('#map-status')).toHaveText(
        'FloorMesh: The view keeps its walls.',
      )
      expect(
        await framed.evaluate(
          (el) => (el as unknown as { engine: { inspect(): Inspection } }).engine.inspect().walls,
        ),
      ).toMatchObject({ mode: 'high' })
    } finally {
      await api(page.request, 'DELETE', `/api/views/${locked}`)
      await api(page.request, 'DELETE', `/api/views/${view}`)
      await api(page.request, 'DELETE', `/api/maps/${slug}`)
    }
  })

  test('criteria 8 and 10: a top pulled to 2,40, a side moved 0,30 with the walls meeting it, a window placed on a face and its sill dragged', async ({
    page,
  }) => {
    test.setTimeout(360_000)
    const slug = `i19e-${RUN}`
    const floor = `B19E-${RUN}`
    page.on('dialog', (dialog) => void dialog.accept())
    await signIn(page, 'admin', '/maps')
    await makeMap(page, slug, [[floor, building(slug)]])
    try {
      await page.goto(`/maps/${slug}/edit/${floor}`)
      const stage = page.locator('.editor-page .stage')
      await expect(stage.locator('canvas').first()).toBeVisible()
      const saved = () =>
        expect(page.locator('.editor-page .status')).toHaveAttribute('data-state', 'saved', {
          timeout: 30_000,
        })
      await saved()
      await to3d(page)
      await page.click('button[name=walls-high]')
      await page.waitForTimeout(1200) // the camera's move from the plan
      const engine = engineOf(page, stage)
      const item = (id: string) =>
        stage.evaluate((el, wanted) => {
          const d = (el as unknown as { editor: { document: { get(id: string): unknown } } }).editor
            .document
          return d.get(wanted) as Feature | undefined
        }, id)
      const press = async (from: Vec3, to: Vec3) => {
        const [a, b] = [await engine.screen(from), await engine.screen(to)]
        await page.mouse.move(a.x, a.y)
        await page.waitForTimeout(200)
        await page.mouse.down()
        await page.mouse.move(b.x, b.y, { steps: 6 })
        await page.waitForTimeout(300)
      }
      const click = async (p: Vec3) => {
        const at = await engine.screen(p)
        await page.mouse.click(at.x, at.y)
        await page.waitForTimeout(500)
      }

      // Criterion 8: the outer wall selected, its south segment's top pulled up and 2,40
      // typed: that segment is 2.40 m high, the others the wall's; one step to undo.
      await engine.look([16, -18, 9], [12, 6, 1])
      await click([15, -0.01, 1.5])
      await expect(page.locator('input[name=prop-id]')).toHaveValue('outer')
      await press([15, 0.15, 3], [15, 0.15, 3.4])
      await page.keyboard.type('2,40')
      await page.keyboard.press('Enter')
      await page.mouse.up()
      await saved()
      const heights = (await item('outer'))!.properties.heights as (number | null)[]
      expect(heights[0]).toBeCloseTo(2.4, 3)
      expect(heights.slice(1)).toEqual([null, null, null])
      await page.keyboard.press('Control+z')
      await saved()
      expect((await item('outer'))!.properties.heights).toBeUndefined()

      // The east facade's outer face pulled out, 0,30 typed: the segment moves 0.30 m, its
      // neighbours follow, and so does the wall meeting it from the partition.
      await engine.look([40, 2, 8], [15, 6, 1])
      await press([20.01, 3, 1.5], [20.3, 3, 1.5])
      await page.keyboard.type('0,3')
      await page.keyboard.press('Enter')
      await page.mouse.up()
      await saved()
      const moved = (await item('outer'))!.geometry.coordinates as Ring[]
      expect(moved[0]![1]![0]).toBeCloseTo(20.3, 3)
      expect(moved[0]![2]![0]).toBeCloseTo(20.3, 3)
      const met = (await item('y6'))!.geometry.coordinates as Ring
      expect(met[1]![0]).toBeCloseTo(20.3, 3)
      await page.keyboard.press('Control+z')
      await saved()
      expect(((await item('outer'))!.geometry.coordinates as Ring[])[0]![1]![0]).toBeCloseTo(20, 3)
      expect(((await item('y6'))!.geometry.coordinates as Ring)[1]![0]).toBeCloseTo(20, 3)

      // Criterion 10: with D, a window clicked on the south facade 1.6 m up: on the wall, its
      // middle within a centimetre of the point, naming it; its sill dragged down.
      await page.keyboard.press('Escape')
      await engine.look([15, -18, 6], [15, 6, 1.5])
      await page.keyboard.press('d')
      await page.selectOption('select[name=opening-kind]', 'window')
      const exact = await engine.screen([15, -0.01, 1.6])
      const face = { x: Math.round(exact.x), y: Math.round(exact.y) } // a click is on a pixel
      await page.mouse.move(face.x, face.y, { steps: 4 })
      await page.waitForTimeout(500)
      // Where the pointer's ray meets the face: a pixel is a couple of centimetres here.
      const box = (await stage.locator('canvas').first().boundingBox())!
      const clicked = await stage.evaluate(
        (el, [x, y]) =>
          (
            el as unknown as {
              engine: { raycastScene(x: number, y: number): { point: Vec3 } | null }
            }
          ).engine.raycastScene(x!, y!)!.point,
        [face.x - box.x, face.y - box.y],
      )
      await page.mouse.click(face.x, face.y)
      await saved()
      const placed = await eventually(
        async () =>
          stage.evaluate((el) => {
            const d = (
              el as unknown as {
                editor: { document: { ids(): string[]; get(id: string): unknown } }
              }
            ).editor.document
            return (d.ids().map((id) => d.get(id)) as Feature[]).find(
              (f) => f.properties.generator === 'window',
            )
          }),
        10_000,
        200,
      )
      expect(placed.properties.wall).toBe('outer')
      const jambs = placed.geometry.coordinates as Ring
      expect(Math.abs((jambs[0]![0]! + jambs[1]![0]!) / 2 - clicked[0])).toBeLessThan(0.01)
      expect(jambs[0]![1]).toBeCloseTo(0.15, 3) // on the wall's axis

      // The editor's walls have no holes for their openings: with walls low, the window is
      // clicked where it stands.
      await page.keyboard.press('Escape')
      await page.keyboard.press('v')
      await page.click('button[name=walls-low]')
      await page.waitForTimeout(800)
      await click([(jambs[0]![0]! + jambs[1]![0]!) / 2, -0.01, 1.6])
      await expect(page.locator('input[name=prop-id]')).toHaveValue(placed.properties.id as string)
      await page.keyboard.down('Alt') // free of the catches
      const middle = (jambs[0]![0]! + jambs[1]![0]!) / 2
      await press([middle, 0.15, 1], [middle, 0.15, 0.55])
      await page.mouse.up()
      await page.keyboard.up('Alt')
      await saved()
      const window = (await item(placed.properties.id as string))!.properties
      const sill = window.sill as number
      expect(sill).toBeLessThan(0.9)
      expect(sill).toBeGreaterThan(0.2)
      expect(sill + (window.height as number)).toBeCloseTo(2.2, 3) // its head where it was
    } finally {
      await api(page.request, 'DELETE', `/api/maps/${slug}`)
    }
  })

  test('criterion 11: a view filtering a room the draft split is told of before publishing, with the room taking its place', async ({
    page,
  }) => {
    const slug = `i19c-${RUN}`
    const floor = `B19C-${RUN}`
    const view = `i19c-${RUN}`
    page.on('dialog', (dialog) => {
      // Publish, then decline once the check has its warnings.
      if (dialog.message().startsWith('Publish the draft')) void dialog.accept()
      else void dialog.dismiss()
    })
    await signIn(page, 'admin', '/maps')
    const features = building(slug)
    await makeMap(page, slug, [[floor, features]])
    try {
      const published = await api(page.request, 'POST', `/api/maps/${slug}/publish`)
      expect(published.status(), await published.text()).toBe(200)
      const made = await api(page.request, 'POST', '/api/views', {
        id: view,
        title: 'West room',
        maps: [slug],
        filters: { zones: [`${slug}-room-a`] },
      })
      expect(made.status(), await made.text()).toBe(201)
      // The west room split by a partition: two rooms with ids of their own.
      const id = (name: string) => `${slug}-${name}`
      const split = [
        ...features.filter((f) => f.properties.id !== id('room-a')),
        polygon(ring(0.3, 0.3, 9.95, 7.95), {
          layer: 'rooms',
          generator: 'zone',
          type: 'room',
          id: id('room-a1'),
          building: id('b'),
          number: '1.04',
          name: 'Office',
        }),
        polygon(ring(0.3, 8.05, 9.95, 11.7), {
          layer: 'rooms',
          generator: 'zone',
          type: 'room',
          id: id('room-a2'),
          building: id('b'),
          number: '1.05',
        }),
      ]
      const sketch = await page.request.put(`/api/maps/${slug}/draft/floors/${floor}/sketch`, {
        headers: HEADERS,
        data: { type: 'FeatureCollection', features: split },
      })
      expect(sketch.ok(), await sketch.text()).toBeTruthy()

      await page.goto(`/maps/${slug}`)
      await page.getByRole('button', { name: 'Publish' }).click()
      const warning = page.locator('.issues li.warning', { hasText: 'no longer has' })
      await expect(warning).toContainText(
        `view 'West room' (${view}) shows what is in zone '${id('room-a')}', which the draft ` +
          `no longer has: '${id('room-a1')}' (Office) covers most of it now`,
        { timeout: 60_000 },
      )
      // Not published: the view still shows the room.
      const map = await (await api(page.request, 'GET', `/api/maps/${slug}`)).json()
      expect((map as { published: { number: number } }).published.number).toBe(1)
    } finally {
      await api(page.request, 'DELETE', `/api/views/${view}`)
      await api(page.request, 'DELETE', `/api/maps/${slug}`)
    }
  })
})
