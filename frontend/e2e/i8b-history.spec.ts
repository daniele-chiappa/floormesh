/**
 * Iteration 8, part B (history, replay and analyses): acceptance criteria 8-15
 * of the plan, on the demo: its AGVs, doors and cables, the survey robot, and
 * entities the test publishes on MQTT.
 *
 * They need some past: a fresh stack makes up an hour of it at first start
 * (FLOORMESH_HISTORY_BACKFILL, without door events: the doors' test waits for
 * live ones). What is drawn is read from the engine (`inspect()`); pixels are
 * not compared. Covered by the backend's tests instead: 500 entities at 10 Hz
 * recorded within the tick (criterion 15, `floormesh history measure` and
 * backend/tests/storage/test_volume.py) and the retention dropping whole days
 * (backend/tests/storage/test_partitions.py).
 */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import {
  api,
  broker,
  closeContextsAfterEach,
  eventually,
  gql,
  RUN,
  signIn,
  viewEntities,
} from './support'

closeContextsAfterEach()

const SMALL = { viewport: { width: 900, height: 560 } }
const MINUTE = 60_000

interface Inspection {
  entities: Record<string, { floor: string | null }>
  links: Record<string, { kind: string; a: string; b: string; points: [number, number, number][] }>
  openings: Record<string, { kind: string; openness: number }>
  trails: Record<string, number>
  heatmap: { metric: string; cells: number; visible: boolean } | null
}

interface Frame {
  entities: {
    id: string
    kind: string
    status: string | null
    attributes: Record<string, unknown>
    widget: { view2d: { trail: number } }
  }[]
  persons: { floor: string; zone: string | null; count: number }[] | null
}

interface ReplayEvent {
  ts: string
  type: string
  entity_id: string | null
  subject: string | null
  data: Record<string, unknown>
}

interface Heatmap {
  origin: [number, number]
  cell: number
  columns: number
  rows: number
  values: (number | null)[]
}

function inspect(page: Page): Promise<Inspection> {
  return page
    .locator('.live-map .stage')
    .evaluate((el) => (el as unknown as { engine: { inspect(): Inspection } }).engine.inspect())
}

async function get<T>(request: APIRequestContext, url: string): Promise<T> {
  const response = await api(request, 'GET', url)
  expect(response.status(), await response.text()).toBe(200)
  return (await response.json()) as T
}

function frameAt(request: APIRequestContext, view: string, at: number): Promise<Frame> {
  return get<{ start: Frame }>(
    request,
    `/api/views/${view}/replay?from=${new Date(at).toISOString()}`,
  ).then((chunk) => chunk.start)
}

function eventsOf(
  request: APIRequestContext,
  view: string,
  since: number,
  types: string[] = [],
): Promise<ReplayEvent[]> {
  const query = new URLSearchParams({ from: new Date(since).toISOString() })
  for (const type of types) query.append('type', type)
  return get<{ events: ReplayEvent[] }>(request, `/api/views/${view}/events?${query}`).then(
    (found) => found.events,
  )
}

/** The instant the paused replay shows, as the page's URL says (`null`: none yet). */
function atOf(page: Page): number | null {
  const at = new URL(page.url()).searchParams.get('at')
  return at === null ? null : Date.parse(at)
}

function shownAt(page: Page): number {
  const at = atOf(page)
  expect(at).not.toBeNull()
  return at!
}

/** Open a view replaying `at` (the page's `?at=`), and wait for the instant to be shown. */
async function replayAt(page: Page, view: string, at: number): Promise<void> {
  await page.goto(`/v/${view}?at=${new Date(at).toISOString()}`)
  await expect(page.locator('.live-map .toolbar .status')).toHaveText('replay')
  await expect(page.locator('.replay-bar .time')).toHaveAttribute('data-state', 'paused')
}

/** The mean of a heatmap's values around a point (cells within `radius` metres). */
function around(heatmap: Heatmap, x: number, y: number, radius: number): number | null {
  const found: number[] = []
  heatmap.values.forEach((value, i) => {
    if (value === null) return
    const cx = heatmap.origin[0] + ((i % heatmap.columns) + 0.5) * heatmap.cell
    const cy = heatmap.origin[1] + (Math.floor(i / heatmap.columns) + 0.5) * heatmap.cell
    if (Math.hypot(cx - x, cy - y) <= radius) found.push(value)
  })
  return found.length ? found.reduce((a, b) => a + b, 0) / found.length : null
}

test('iteration 8 criterion 8: the AGVs as they were 30 minutes ago, played at 10×, and Live again without reloading', async ({
  browser,
}) => {
  const page = await (await browser.newContext(SMALL)).newPage()
  await signIn(page, 'viewer', '/v/logistics-agv')
  await expect(page.locator('.live-map .toolbar .status')).toHaveText('live')
  await page.evaluate(() => Object.assign(window, { notReloaded: true }))

  // Half an hour ago, unless the server started about then: a fresh stack makes its first
  // hour up (FLOORMESH_HISTORY_BACKFILL) and its simulator starts again where the server
  // does, so a replay across that instant sees the AGVs jump. Then before it started.
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'admin', '/')
  const { started_at } = (await (await admin.request.get('/api/system')).json()) as {
    started_at: string | null
  }
  await admin.context().close()
  const started = started_at ? Date.parse(started_at) : null
  let target = Date.now() - 30 * MINUTE
  if (started !== null && Math.abs(target - started) < 5 * MINUTE) target = started - 10 * MINUTE

  // Back in time from the timeline, then to that instant on its track.
  await page.click('button[name=replay]')
  await expect(page.locator('.live-map .toolbar .status')).toHaveText('replay')
  await page.locator('input[name=replay-seek]').evaluate((el, value) => {
    ;(el as HTMLInputElement).value = String(value)
    el.dispatchEvent(new Event('change'))
  }, target)
  await expect
    .poll(() => Math.abs((atOf(page) ?? 0) - target), { timeout: 30_000 })
    .toBeLessThan(2000)
  const then = shownAt(page)

  // The AGVs of then, in the states they had then.
  const frame = await frameAt(page.request, 'logistics-agv', then)
  const agvs = frame.entities.filter((e) => e.kind === 'agv')
  expect(agvs.length).toBeGreaterThan(0)
  await expect
    .poll(async () => Object.keys((await inspect(page)).entities).sort())
    .toEqual(frame.entities.map((e) => e.id).sort())
  const statuses = await page.locator('.live-map .stage').evaluate(
    (el, ids) =>
      ids.map(
        (id) =>
          (
            el as unknown as { engine: { entity(id: string): { status: string | null } } }
          ).engine.entity(id)?.status ?? null,
      ),
    agvs.map((a) => a.id),
  )
  expect(statuses).toEqual(agvs.map((a) => a.status))

  // At 10×: they move smoothly, with their trails; 3 s are about half a minute of then.
  await page.selectOption('select[name=replay-speed]', '10')
  await page.click('button[name=replay-play]')
  const id = agvs[0]!.id
  // Where it is drawn, frame by frame for 3 s (in the page: the shared browser answers late),
  // and its trail meanwhile: at 10× a trail keeps 3 s, gone by the end of them when the
  // AGV stops at a station on the way.
  const { poses, trail } = await page.locator('.live-map .stage').evaluate(
    (el, agv) =>
      new Promise<{ poses: { t: number; x: number; y: number }[]; trail: number }>((resolve) => {
        const engine = (
          el as unknown as {
            engine: {
              drawnPose(id: string): { x: number; y: number } | undefined
              trails: Map<string, { length: number }>
            }
          }
        ).engine
        const found: { t: number; x: number; y: number }[] = []
        let longest = 0
        const end = performance.now() + 3000
        const frame = (t: number) => {
          const pose = engine.drawnPose(agv)
          if (pose) found.push({ t, x: pose.x, y: pose.y })
          longest = Math.max(longest, engine.trails.get(agv)?.length ?? 0)
          if (t < end) requestAnimationFrame(frame)
          else resolve({ poses: found, trail: longest })
        }
        requestAnimationFrame(frame)
      }),
    id,
  )
  // Speeds over a quarter of a second at least: a frame's callback and the engine's clock
  // differ by a few ms, and a step over two callbacks close together reads as a leap.
  // A jump of 7 m or more still shows.
  const speeds = poses.flatMap((p, i) => {
    const later = poses.slice(i + 1).find((q) => q.t - p.t >= 250)
    return later ? [Math.hypot(later.x - p.x, later.y - p.y) / ((later.t - p.t) / 1000)] : []
  })
  expect(speeds.filter((v) => v > 0.1).length).toBeGreaterThan(10) // it moves...
  expect(Math.max(...speeds)).toBeLessThan(40) // ...without jumps: 1.5 m/s at 10× is 15 m/s
  expect(trail).toBeGreaterThan(1) // ...drawing its trail
  await page.click('button[name=replay-play]') // pause
  expect(shownAt(page) - then).toBeGreaterThan(15_000)

  // Live again, in the same page.
  await page.click('button[name=go-live]')
  await expect(page.locator('.live-map .toolbar .status')).toHaveText('live')
  expect(new URL(page.url()).searchParams.get('at')).toBeNull()
  expect(
    await page.evaluate(() => (window as unknown as { notReloaded?: boolean }).notReloaded),
  ).toBe(true)
})

test('iteration 8 criterion 9: an entity is replayed only while it matched the view filter @smoke', async ({
  browser,
}) => {
  const page = await (await browser.newContext(SMALL)).newPage()
  await signIn(page, 'viewer', '/')
  const mqtt = await broker()
  const id = `i8-tagged-${RUN}`
  const topic = `floormesh/demo-plant/entities/agv/${id}`
  const publish = (fields: Record<string, unknown>) =>
    mqtt.publishAsync(topic, JSON.stringify(fields), { qos: 1 })
  const pause = () => page.waitForTimeout(3000)
  try {
    const before = Date.now()
    await publish({ x: 40, y: 27, status: 'moving', battery: 80, tags: [] }) // not line 3
    await pause()
    const on = Date.now()
    await publish({ x: 41, y: 27, tags: ['line-3'] })
    await pause()
    const off = Date.now()
    await publish({ x: 42, y: 27, tags: [] })
    await pause()
    await page.waitForTimeout(2000) // the history is written every second

    const shown = async (at: number) =>
      (await frameAt(page.request, 'logistics-agv', at)).entities.some((e) => e.id === id)
    expect(await shown(before + 1500)).toBe(false)
    expect(await shown(on + 1500)).toBe(true)
    expect(await shown(off + 1500)).toBe(false)

    // The page replaying then shows it; after, it does not.
    await replayAt(page, 'logistics-agv', on + 1500)
    await expect.poll(async () => Object.keys((await inspect(page)).entities)).toContain(id)
    await replayAt(page, 'logistics-agv', off + 1500)
    await expect.poll(async () => Object.keys((await inspect(page)).entities)).not.toContain(id)
  } finally {
    await mqtt.publishAsync(topic, '', { qos: 1 })
    await mqtt.endAsync()
  }
})

test('iteration 8 criterion 10: the timeline marks danger zones and forced doors; a click goes there with the popup; ?at= opens it again', async ({
  browser,
}) => {
  const page = await (await browser.newContext(SMALL)).newPage()
  await signIn(page, 'viewer', '/v/logistics-agv')
  await expect(page.locator('.live-map .toolbar .status')).toHaveText('live')
  await page.click('button[name=replay]')
  const danger = page.locator(
    '.replay-bar .marker[data-severity=critical][data-type="zone.entered"]',
  )
  await expect.poll(() => danger.count(), { timeout: 30_000 }).toBeGreaterThan(0)
  const marker = danger.last()
  const entity = await marker.getAttribute('data-entity')
  await marker.click()
  await expect(page.locator('.entity-popup.popup')).toContainText(entity!)
  await expect(page.locator('.replay-bar .time')).toHaveAttribute('data-state', 'paused')
  const at = shownAt(page)
  const time = await page.locator('.replay-bar .time').textContent()

  // The link opens the same instant.
  const again = await (await browser.newContext(SMALL)).newPage()
  await signIn(again, 'viewer', '/')
  await again.goto(new URL(page.url()).pathname + new URL(page.url()).search)
  await expect(again.locator('.live-map .toolbar .status')).toHaveText('replay')
  await expect(again.locator('.replay-bar .time')).toHaveText(time!)
  expect(shownAt(again)).toBe(at)

  // Doors forced open, in the timeline of a view of the openings only (a live one, on a
  // fresh stack): elsewhere the AGVs' danger zones crowd the same marks.
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'admin', '/')
  const doors = `i8b-doors-${RUN}`
  const created = await api(admin.request, 'POST', '/api/views', {
    id: doors,
    title: 'Openings',
    maps: ['demo-plant'],
    filters: { kinds: ['door', 'gate', 'sectional_door', 'window'] },
    visibility: 'workspace',
  })
  expect(created.status(), await created.text()).toBe(201)
  try {
    await again.goto(`/v/${doors}`)
    await expect(again.locator('.live-map .toolbar .status')).toHaveText('live')
    await again.click('button[name=replay]')
    await expect
      .poll(
        async () => {
          await again.selectOption('select[name=replay-span]', String(60 * MINUTE)) // reloads
          return again.locator('.replay-bar .marker[aria-label*="forced open"]').count()
        },
        { timeout: 200_000, intervals: [10_000] },
      )
      .toBeGreaterThan(0)
  } finally {
    await api(admin.request, 'DELETE', `/api/views/${doors}`)
  }
})

test('iteration 8 criterion 11: in the past, the AGVs on their access points of then, a cable routed as it was, a door open when it was', async ({
  browser,
}) => {
  test.setTimeout(420_000)
  const page = await (await browser.newContext(SMALL)).newPage()
  await signIn(page, 'viewer', '/')
  const operator = await (await browser.newContext()).newPage()
  await signIn(operator, 'operator', '/')
  const move = async (x: number, y: number) => {
    const moved = await api(
      operator.request,
      'POST',
      '/api/views/network/entities/AP-05/position',
      {
        x,
        y,
      },
    )
    expect(moved.status(), await moved.text()).toBe(200)
  }
  const liveRoute = async () => {
    const found = await gql<{
      view: { live: { links: { id: string; route?: { points: number[][] } }[] } }
    }>(page.request, '{ view(slug: "network") { live { links } } }')
    return found.view.live.links.find((l) => l.id === 'sw-a1-ap-05')
  }

  // The AGVs' associations: those of then, as the history has them.
  const then = Date.now() - 5 * MINUTE
  await replayAt(page, 'network', then)
  const shown = shownAt(page)
  const frame = await frameAt(page.request, 'network', shown)
  const links = (await inspect(page)).links
  for (const agv of frame.entities.filter((e) => e.kind === 'agv' && e.attributes.ap)) {
    expect(Object.keys(links)).toContain(`ap:${agv.id}:${String(agv.attributes.ap)}`)
  }

  // A cable as it was before its access point moved.
  try {
    await move(30, 21) // a known route first
    await page.waitForTimeout(3000)
    const before = Date.now()
    await page.waitForTimeout(2000)
    await move(18, 6)
    await eventually(
      async () => {
        const link = await liveRoute()
        return JSON.stringify(link ?? {}).includes('18') && link
      },
      10_000,
      500,
    )
    await replayAt(page, 'network', before)
    const cable = await eventually(async () => (await inspect(page)).links['sw-a1-ap-05'], 20_000)
    const end = cable.points[cable.points.length - 1]!
    expect(Math.hypot(end[0] - 30, end[1] - 21)).toBeLessThan(1) // not (18, 6), where it is now
  } finally {
    await move(30, 22)
  }

  // A door open when it was, and shut when it was.
  const [opened, closed] = await eventually(
    async () => {
      const found = await eventsOf(page.request, 'building', Date.now() - 60 * MINUTE, [
        'door.opened',
        'door.closed',
      ])
      for (const [i, event] of found.entries()) {
        if (event.type !== 'door.opened') continue
        const shut = found
          .slice(i + 1)
          .find((e) => e.type === 'door.closed' && e.entity_id === event.entity_id)
        if (shut && Date.parse(shut.ts) - Date.parse(event.ts) > 6000) return [event, shut]
      }
      return null
    },
    240_000,
    10_000,
  )
  await replayAt(page, 'building', Date.parse(opened.ts) + 3000)
  await expect
    .poll(async () => (await inspect(page)).openings[opened.entity_id!]?.openness ?? 0)
    .toBeGreaterThan(0.9)
  await replayAt(page, 'building', Date.parse(closed.ts) + 3000)
  await expect
    .poll(async () => (await inspect(page)).openings[closed.entity_id!]?.openness ?? 1)
    .toBeLessThan(0.1)
})

test('iteration 8 criterion 12: an hour of WiFi heatmap in under 2 s with its dead zones; moving an access point changes the next one', async ({
  browser,
}) => {
  test.setTimeout(420_000)
  const page = await (await browser.newContext(SMALL)).newPage()
  await signIn(page, 'viewer', '/v/wifi-survey')
  const heatmap = (view: string, metric: string, since: number, until = Date.now()) =>
    get<Heatmap>(
      page.request,
      `/api/views/${view}/heatmap?floor=A1&metric=${metric}` +
        `&from=${new Date(since).toISOString()}&to=${new Date(until).toISOString()}`,
    )

  const start = performance.now()
  const rssi = await heatmap('wifi-survey', 'rssi', Date.now() - 60 * MINUTE)
  expect(performance.now() - start).toBeLessThan(2000)
  expect(rssi.values.some((v) => v !== null && v < -75)).toBe(true) // the middle aisles
  const dead = await heatmap('wifi-survey', 'dead_zones', Date.now() - 60 * MINUTE)
  expect(dead.values.some((v) => v !== null && v >= 0.5)).toBe(true)

  // On the floor, with its legend.
  await expect(page.locator('.live-map .toolbar .status')).toHaveText('live')
  await page.selectOption('select[name=heatmap-metric]', 'dead_zones')
  await expect(
    page.locator('.heatmap-legend[data-metric=dead_zones][data-loading=false]'),
  ).toBeVisible()
  expect((await inspect(page)).heatmap).toMatchObject({ metric: 'dead_zones', visible: true })
  expect((await inspect(page)).heatmap!.cells).toBeGreaterThan(50)

  // AP-05 away from the AGVs' loop: the signal they have there drops.
  const operator = await (await browser.newContext()).newPage()
  await signIn(operator, 'operator', '/')
  const move = async (x: number, y: number) => {
    const moved = await api(
      operator.request,
      'POST',
      '/api/views/network/entities/AP-05/position',
      {
        x,
        y,
      },
    )
    expect(moved.status(), await moved.text()).toBe(200)
  }
  const near = (map: Heatmap) => around(map, 30, 24, 6)
  const before = near(await heatmap('network', 'rssi', Date.now() - 3 * MINUTE))
  expect(before).not.toBeNull()
  try {
    await move(18, 6)
    const moved = Date.now()
    await page.waitForTimeout(90_000) // every AGV passes by in a lap
    const after = near(await heatmap('network', 'rssi', moved + 10_000))
    expect(after).not.toBeNull()
    expect(after!).toBeLessThan(before! - 8)
  } finally {
    await move(30, 22)
  }
})

test('iteration 8 criterion 13: stays in zones as the events say, within a second, and no repeated entries on the edge @smoke', async ({
  browser,
}) => {
  const page = await (await browser.newContext(SMALL)).newPage()
  await signIn(page, 'viewer', '/v/logistics-agv')
  // A window that ends 10 s ago: both requests below then read the same history, already
  // written. Ending now, an exit on its edge was among the events but not yet in the stays
  // asked for a moment before.
  const until = Date.now() - 10_000
  const since = until - 15 * MINUTE
  const range = `from=${new Date(since).toISOString()}&to=${new Date(until).toISOString()}`
  const analysis = await get<{
    zones: { zone: string; stays: number }[]
    stays: {
      zone: string
      entity_id: string
      entered: string | null
      left: string | null
      seconds: number | null
    }[]
  }>(page.request, `/api/views/logistics-agv/analysis?${range}`)
  const exits = (
    await get<{ events: ReplayEvent[] }>(
      page.request,
      `/api/views/logistics-agv/events?${range}&type=zone.exited`,
    )
  ).events
  expect(exits.length).toBeGreaterThan(0)
  for (const exit of exits) {
    const since = exit.data.since as string | null
    if (!since) continue
    const stay = analysis.stays.find(
      (s) => s.entity_id === exit.entity_id && s.zone === exit.subject && s.left === exit.ts,
    )
    expect(stay, `${exit.entity_id} in ${exit.subject} until ${exit.ts}`).toBeDefined()
    const length = (Date.parse(exit.ts) - Date.parse(since)) / 1000
    expect(Math.abs(stay!.seconds! - length)).toBeLessThanOrEqual(1)
  }
  // With the hysteresis, an AGV passing through the press area enters it once a lap: the
  // demo's simulated ones (other tests send theirs in and out on purpose).
  const byEntity = new Map<string, number[]>()
  const lapping = analysis.stays.filter(
    (s) => s.zone === 'press-area' && s.entered && !s.entity_id.startsWith('e2e-'),
  )
  for (const stay of lapping) {
    byEntity.set(stay.entity_id, [
      ...(byEntity.get(stay.entity_id) ?? []),
      Date.parse(stay.entered!),
    ])
  }
  for (const [agv, entries] of byEntity) {
    const gaps = entries
      .sort((a, b) => a - b)
      .slice(1)
      .map((t, i) => t - entries[i]!)
    expect(Math.min(...gaps, Infinity), agv).toBeGreaterThan(30_000)
  }

  // The Analysis tab says the same, over its range (to the minute).
  const [from, to] = [since, until].map((t) => Math.floor(t / MINUTE) * MINUTE) as [number, number]
  const rounded = await get<{ zones: { zone: string; stays: number }[] }>(
    page.request,
    `/api/views/logistics-agv/analysis?from=${new Date(from).toISOString()}&to=${new Date(to).toISOString()}`,
  )
  await page.click('button[name=tab-analysis]')
  await page.locator('input[name=analysis-from]').fill(localInput(from))
  await page.locator('input[name=analysis-to]').fill(localInput(to))
  await page.click('button[name=analyse]')
  const press = rounded.zones.find((z) => z.zone === 'press-area')!
  await expect(page.locator('tr[data-zone=press-area] td').nth(1)).toHaveText(String(press.stays), {
    timeout: 30_000,
  })
  await expect(page.locator('a[name=stays-csv]')).toHaveAttribute('download', 'stays.csv')
})

/** An instant as a `datetime-local` input takes it, to the minute. */
function localInput(at: number): string {
  const local = new Date(
    Math.floor(at / MINUTE) * MINUTE - new Date(at).getTimezoneOffset() * MINUTE,
  )
  return local.toISOString().slice(0, 16)
}

test('iteration 8 criterion 14: people stay pseudonyms in the past, no small counts, no trails of them, no replay through a link that does not allow it', async ({
  browser,
}) => {
  const page = await (await browser.newContext(SMALL)).newPage()
  await signIn(page, 'viewer', '/')
  const then = Date.now() - 5 * MINUTE

  // Pseudonyms, without what identifies them, and no trail.
  const people = (await frameAt(page.request, 'safety-people', then)).entities
  expect(people.length).toBeGreaterThan(0)
  for (const person of people) {
    expect(person.id).toMatch(/^person-[0-9a-f]{8,}$/)
    expect(person.attributes).toEqual({})
    expect(person.widget.view2d.trail).toBe(0)
  }
  const live = (await viewEntities(page.request, 'safety-people')).entities.map((e) => e.id)
  expect(people.map((p) => p.id).filter((id) => live.includes(id)).length).toBeGreaterThan(0) // the live ones
  await replayAt(page, 'safety-people', then)
  await page.selectOption('select[name=replay-speed]', '5')
  await page.click('button[name=replay-play]')
  await page.waitForTimeout(3000)
  expect(Object.keys((await inspect(page)).trails)).toEqual([])
  const history = await gql<{ view: { history: { trails: { kind: string }[] } } }>(
    page.request,
    'query($since: DateTime!) { view(slug: "safety-people") { history(since: $since) { trails { kind } } } }',
    { since: new Date(then).toISOString() },
  )
  expect(history.view.history.trails.filter((t) => t.kind === 'person')).toEqual([])

  // Head counts: never a zone with fewer than three.
  for (const at of [then, then + MINUTE, then + 2 * MINUTE]) {
    const counts = (await frameAt(page.request, 'wallboard', at)).persons ?? []
    for (const count of counts.filter((c) => c.zone !== null)) {
      expect(count.count, `${count.zone} at ${new Date(at).toISOString()}`).toBeGreaterThanOrEqual(
        3,
      )
    }
  }

  // A share link of a view that is not replayed through its links.
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'admin', '/')
  const created = await api(admin.request, 'POST', '/api/views/wallboard/shares', {
    label: `i8b-${RUN}`,
  })
  expect(created.status()).toBe(201)
  const link = (await created.json()) as { id: string; token: string }
  try {
    const visitor = await (await browser.newContext(SMALL)).newPage()
    await visitor.goto(`/s/${link.token}`)
    await expect(visitor.locator('.live-map .toolbar .status')).toHaveText('live')
    await expect(visitor.locator('button[name=replay]')).toHaveCount(0)
    await expect(visitor.locator('select[name=heatmap-metric]')).toHaveCount(0)
    const from = `from=${new Date(then).toISOString()}`
    for (const path of ['replay', 'events', 'analysis', 'heatmap']) {
      const extra = path === 'heatmap' ? '&floor=A1' : ''
      const refused = await api(
        visitor.request,
        'GET',
        `/api/share/${link.token}/${path}?${from}${extra}`,
      )
      expect(refused.status(), path).toBe(403)
    }
  } finally {
    await api(admin.request, 'DELETE', `/api/views/wallboard/shares/${link.id}`)
  }
})

test('iteration 8 criterion 15: an hour replayed at 60×, a chunk at a time, while the page stays responsive', async ({
  browser,
}) => {
  const page = await (await browser.newContext(SMALL)).newPage()
  await signIn(page, 'viewer', '/')
  await replayAt(page, 'logistics-agv', Date.now() - 60 * MINUTE)
  const start = shownAt(page)
  await page.selectOption('select[name=replay-speed]', '60')
  await page.click('button[name=replay-play]')
  // The longest gap between two frames of the page, over 6 s of replay.
  const longest = await page.evaluate(
    () =>
      new Promise<number>((resolve) => {
        let last = performance.now()
        let worst = 0
        const end = last + 6000
        const tick = (now: number) => {
          worst = Math.max(worst, now - last)
          last = now
          if (now < end) requestAnimationFrame(tick)
          else resolve(worst)
        }
        requestAnimationFrame(tick)
      }),
  )
  await page.click('button[name=replay-play]') // pause: it answers at once
  await expect(page.locator('.replay-bar .time')).toHaveAttribute('data-state', 'paused', {
    timeout: 2000,
  })
  expect(longest).toBeLessThan(1000) // the shared browser draws on the CPU
  expect(shownAt(page) - start).toBeGreaterThan(3 * MINUTE) // about 6 minutes of then
})
