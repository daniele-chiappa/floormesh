/**
 * Iteration 21, vehicles between floors: the offices' emulated AMR speaking VDA 5050 3.0
 * with its state, taking the elevator from floor to floor (riding its car up or down, the
 * landing door where it arrives opening, its window followed); on a map of the test's, an
 * AGV of 1.2 × 0.8 m tried as a route in the editor, its band drawn, by the goods elevator
 * it fits and never the stairs, the elevator's For changed and undone, and the check telling
 * the elevator it does not fit.
 *
 * Covered elsewhere: nothing changes for today's maps (criterion 1, the oracle of the plan's
 * step 18), a 3.0 order passing 3.0's schema (2, tests/connectors/test_vda5050_v3.py), the
 * journeys' time on three floors of 200 × 100 m (4, tests/mapping/test_journeys.py), the
 * simulation (5, tests/connectors/test_elevators.py and test_simulator.py), the checks'
 * codes and drawing stairs (6, tests/mapping/test_vehicle_checks.py), agents (8,
 * tests/api/test_mcp_verticals.py), the 3D bench (9, docs/performance.md), the release (10).
 */
import { writeFileSync } from 'node:fs'

import { expect, test, type Locator } from '@playwright/test'

import { api, closeContextsAfterEach, eventually, RUN, signIn, to3d, viewEntities } from './support'

closeContextsAfterEach()

const AMR = 'FloorMesh-AMR-01'
const HEADERS = { 'X-FloorMesh-Request': '1' }
const ELEVATIONS: Record<string, number> = { OS: -0.5, O0: 0, O1: 3.5 }

type Ring = number[][]

interface Feature {
  type: 'Feature'
  geometry: { type: string; coordinates: unknown }
  properties: Record<string, unknown>
}

interface Seen {
  entities: Record<string, { floor: string | null; z: number }>
  openings: Record<string, { openness: number }>
}

type Engine = {
  inspect(): Seen
  screenOf(x: number, y: number): { x: number; y: number }
}

type Stage = { engine: Engine }

/** Looks further apart than this may miss a whole trip between floors: the car takes some
 * 2.6 s from half a metre under the upper floor to half a metre over the lower one. */
const LOOKS_APART = 2_500

/** The first ride the looks see whole: from the look before the robot is in the car to the
 * first after it is out, and that `judged` says they saw well enough; `null` while there is
 * none. A ride under way at the first look is not one: the robot is in the car for a tenth
 * of its errands, and looks begin anywhere. */
function rideIn<T extends { riding: boolean }>(
  looks: T[],
  judged: (ride: T[]) => boolean = () => true,
): T[] | null {
  for (let from = 1; from < looks.length; from++) {
    const start = looks.findIndex((l, i) => i >= from && l.riding && !looks[i - 1]!.riding)
    if (start < 0) return null
    const end = looks.findIndex((l, i) => i > start && !l.riding)
    if (end < 0) return null
    const ride = looks.slice(start - 1, end + 1)
    if (judged(ride)) return ride
    from = end
  }
  return null
}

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
  /** The kinds of what the route drawn in the editor draws (`route-band` for a vehicle). */
  const routeKinds = () =>
    stage.evaluate((el) => {
      const layers = (el as unknown as { engine: { overlayScenes: Map<string, unknown> } }).engine
        .overlayScenes
      const route = layers.get('route') as
        { group: { children: { userData: { kind?: string } }[] } } | undefined
      return [...new Set((route?.group.children ?? []).map((c) => c.userData.kind ?? ''))]
    })
  return { inspect, screen, routeKinds }
}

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

test.describe('iteration 21', () => {
  test('criteria 2 and 3: the emulated AMR in 3.0, riding the elevator from floor to floor, the landing door opening, its window following it', async ({
    page,
  }) => {
    test.setTimeout(600_000)
    await signIn(page, 'viewer', '/v/offices')
    await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
    const amr = async () =>
      (await viewEntities(page.request, 'offices')).entities.find((e) => e.id === AMR)

    // Criterion 2: a vehicle speaking 3.0 shows its state as one speaking 2.x does.
    await expect
      .poll(async () => String((await amr())?.attributes.protocol_version ?? ''), {
        timeout: 90_000,
        intervals: [1000],
      })
      .toMatch(/^3/)
    const said = (await amr())!
    expect(typeof said.attributes.battery).toBe('number')
    expect(said.attributes.profile).toBe('robot')
    expect(said.attributes.fits_profile).toBe(true)
    expect(Object.keys(ELEVATIONS)).toContain(said.position?.floor)

    // Criterion 3: on its errands between the street and the first floor, it takes the lift.
    // In 3D with all floors, its window open and following it, wherever it is now.
    const stage = page.locator('.live-map .stage')
    const map = engineOf(stage)
    await to3d(page)
    await page.selectOption('select[name=floor-display]', 'all')
    await page.locator('.side-panel .list li', { hasText: AMR }).click()
    const window = page.locator(`.entity-window[data-entity="${AMR}"]`)
    // Its window goes with it on the screen, and it is on its way most of the time: a click
    // waiting for the button to stand still may wait out its whole errand.
    await window.locator('button[name=follow]').dispatchEvent('click')
    await expect(window.locator('button[name=follow]')).toHaveAttribute('aria-pressed', 'true')
    // One ride, in and out: its window says it is in the car meanwhile.
    const told = expect(window.locator('.riding-note')).toHaveText('In lift-car', {
      timeout: 420_000,
    })
    void told.catch(() => undefined) // awaited below, once the ride is over
    // What the test saw at each look, and what the server said of the robot and the car:
    // kept in the test's results (looks.json), for a ride that does not come.
    type Look = {
      t: number
      z: number | null
      car: number | null
      floor: string
      riding: boolean
      doors: string[]
      at: [number, number]
      status: string | null
      lift: { doors: unknown; vehicle: unknown; level: unknown } | null
    }
    const looks: Look[] = []
    /** The looks with the robot aboard between the ride's floors, half a metre clear of each. */
    const between = (ride: Look[]) => {
      const [low, high] = [ELEVATIONS[ride[0]!.floor]!, ELEVATIONS[ride.at(-1)!.floor]!].sort(
        (a, b) => a - b,
      )
      return ride.filter(
        (l) => l.riding && l.z !== null && l.car !== null && l.z > low + 0.5 && l.z < high - 0.5,
      )
    }
    /** A ride seen closely, or seen between the floors. One that a stalled browser saw only
     * before and after (no look for 9 s, once in CI) says nothing: the next is waited for. */
    const judged = (ride: Look[]) =>
      between(ride).length > 0 ||
      ride.every((l, i) => i === 0 || l.t - ride[i - 1]!.t <= LOOKS_APART)
    try {
      await eventually(
        async () => {
          const [seen, live] = await Promise.all([
            map.inspect(),
            viewEntities(page.request, 'offices'),
          ])
          const now = live.entities.find((e) => e.id === AMR)
          if (!now?.position) return false
          const lift = live.entities.find((e) => e.id === 'lift-car')?.attributes
          const doors = ['O0', 'O1'].filter(
            (f) => (seen.openings[`lift:door:${f}`]?.openness ?? 0) > 0.5,
          )
          const riding = now.attributes.riding === 'lift-car'
          const [z, car] = [seen.entities[AMR]?.z ?? null, seen.entities['lift-car']?.z ?? null]
          looks.push({
            t: Date.now(),
            z,
            car,
            floor: now.position.floor,
            riding,
            doors,
            at: [now.position.x, now.position.y],
            status: now.status,
            lift: lift
              ? {
                  doors: lift.doors,
                  vehicle: lift.vehicle,
                  level: (lift.car as { level?: unknown } | undefined)?.level,
                }
              : null,
          })
          return rideIn(looks, judged) !== null
        },
        420_000,
        250,
      )
    } finally {
      const kept = test.info().outputPath('looks.json')
      writeFileSync(kept, JSON.stringify(looks))
      await test.info().attach('looks', { path: kept, contentType: 'application/json' })
    }
    await told
    const ride = rideIn(looks, judged)!
    const from = ride[0]!.floor
    const to = ride.at(-1)!.floor
    expect([from, to].sort()).toEqual(['O0', 'O1'])
    // Up or down with the car, whatever map its source says, and the door opens there.
    expect(ride.some((l) => l.doors.includes(to))).toBe(true)
    const aboard = ride.filter((l) => l.riding && l.z !== null && l.car !== null)
    expect(between(ride).length).toBeGreaterThan(0)
    // No jump: always as high as the car, which goes up and down smoothly (iteration 20),
    // within what its source's last word lags behind the car's. Both are drawn in the same
    // frame: one the shared browser draws late holds them both, not one of them.
    const apart = aboard.map(({ z, car }) => Math.abs(z! - car!))
    expect(Math.max(...apart)).toBeLessThan(0.6)
    // And the floor shown goes with it.
    await expect
      .poll(() => page.locator('.toolbar label.floor select').inputValue(), { timeout: 30_000 })
      .toBe(to)
  })

  test('criteria 4, 6 and 7: an AGV tried as a route, by the goods elevator and never the stairs, For changed and undone, the elevator it does not fit told', async ({
    page,
  }) => {
    test.setTimeout(300_000)
    const slug = `i21-agv-${RUN}`
    const [ground, upper] = [`G21-${RUN}`, `U21-${RUN}`]
    await signIn(page, 'admin', '/maps')
    const made = await api(page.request, 'POST', '/api/maps', {
      slug,
      title: 'An AGV between floors',
    })
    expect(made.status(), await made.text()).toBe(201)
    const manifest = [
      `site: ${slug}`,
      'title: An AGV between floors',
      'profiles:',
      '  - { id: agv, name: Tugger, width: 0.8, length: 1.2 }',
      'floors:',
      ...[ground, upper].flatMap((floor, n) => [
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
    const floor = (id: string) =>
      polygon(ring(0, 0, 30, 14), { layer: 'floor', generator: 'floor', id })
    const lane = (id: string) =>
      polygon(ring(2, 5, 27, 9.2), { layer: 'zone:agv', generator: 'zone', id, type: 'agv' })
    const sketches: [string, Feature[]][] = [
      [
        ground,
        [
          floor(`${slug}-g`),
          lane(`${slug}-lane-g`),
          line(
            [
              [2, 2],
              [7.32, 2],
            ],
            { layer: 'stairs', generator: 'stairs', id: 'st' },
          ),
          // A goods elevator it fits, its door 1.2 m wide onto the lanes; a small one it does not.
          polygon(ring(24, 9, 26, 11), {
            layer: 'elevators', generator: 'elevator', id: 'goods', to: upper, door_width: 1.2,
            for: 'goods',
          }), // prettier-ignore
          polygon(ring(14, 10, 16, 12), {
            layer: 'elevators', generator: 'elevator', id: 'small', to: upper,
          }), // prettier-ignore
        ],
      ],
      [upper, [floor(`${slug}-u`), lane(`${slug}-lane-u`)]],
    ]
    for (const [id, features] of sketches) {
      const put = await page.request.put(`/api/maps/${slug}/draft/floors/${id}/sketch`, {
        headers: HEADERS,
        data: { type: 'FeatureCollection', features },
      })
      expect(put.ok(), await put.text()).toBeTruthy()
    }
    try {
      await page.goto(`/maps/${slug}/edit/${ground}`)
      const stage = page.locator('.editor-page .stage')
      await stage.locator('canvas').first().waitFor()
      await expect(page.locator('.editor-page .status')).toHaveAttribute('data-state', 'saved', {
        timeout: 60_000,
      })
      const map = engineOf(stage)
      const forOf = async (id: string) => {
        const got = await page.request.get(`/api/maps/${slug}/draft/floors/${ground}/sketch`, {
          headers: HEADERS,
        })
        const { features } = (await got.json()) as { features: Feature[] }
        return features.find((f) => f.properties.id === id)?.properties.for ?? 'both'
      }
      const routes = page.locator('section.routes')
      await page.getByRole('button', { name: 'Preview' }).click()
      await expect(routes).toBeVisible({ timeout: 60_000 })
      const legs = routes.locator('ol.legs li')
      const kinds = () =>
        legs.evaluateAll((items) => items.map((li) => li.getAttribute('data-kind')))
      const tryRoute = async () => {
        await routes.locator('button[name=test-route]').click()
        const from = await map.screen([4, 6.5])
        await page.mouse.click(from.x, from.y)
        const to = await map.screen([4, 6.5])
        await page.mouse.click(to.x, to.y)
      }

      // Criteria 4 and 7: as the AGV, up to the floor above by the goods elevator, its band
      // drawn under its line; never by the stairs, so none without elevators.
      await page.selectOption('select[name=route-as]', 'agv')
      await page.selectOption('select[name=route-to]', upper)
      await tryRoute()
      await expect.poll(kinds, { timeout: 30_000 }).toEqual(['walk', 'elevator', 'walk'])
      await expect(legs.nth(0)).toContainText('Drive')
      await expect(legs.nth(1)).toContainText('goods')
      await expect.poll(map.routeKinds).toContain('route-band')
      const none = routes.locator('p.route:not([data-found])')
      await routes.locator('input[name=route-no-elevators]').check()
      await expect(none).toBeVisible({ timeout: 30_000 })
      await expect(legs).toHaveCount(0)
      await routes.locator('input[name=route-no-elevators]').uncheck()

      // The goods elevator for people: no way up for the AGV; undone, it goes up again.
      const goods = await map.screen([25, 10])
      await page.mouse.click(goods.x, goods.y)
      const panel = page.locator('section.elevator')
      await expect(panel).toBeVisible()
      await panel.locator('select[name=elevator-for]').selectOption('people')
      // Routes are the draft's as saved, not the preview's.
      await expect.poll(() => forOf('goods'), { timeout: 30_000 }).toBe('people')
      await tryRoute()
      await expect(none).toBeVisible({ timeout: 30_000 })
      await page.getByRole('button', { name: 'Undo', exact: true }).click()
      await expect(panel.locator('select[name=elevator-for]')).toHaveValue('goods')
      await expect.poll(() => forOf('goods'), { timeout: 30_000 }).toBe('goods')
      await tryRoute()
      await expect.poll(kinds, { timeout: 30_000 }).toEqual(['walk', 'elevator', 'walk'])

      // Criterion 6: the check tells the elevator no vehicle of the map gets into.
      await page.getByRole('button', { name: 'Check the draft' }).click()
      const told = page.locator('section.warnings li[data-code=elevator-too-small]')
      await expect(told).toHaveCount(1, { timeout: 60_000 })
      await expect(told).toContainText('elevator small')
      await expect(told).toContainText('Tugger needs a door 1.00 m wide')
    } finally {
      await api(page.request, 'DELETE', `/api/maps/${slug}`)
    }
  })
})
