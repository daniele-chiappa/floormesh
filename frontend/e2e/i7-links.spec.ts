/**
 * Iteration 7 (links): acceptance criteria of the plan, on the demo's network
 * view (cabinets with their switches, access points, simulated AGVs roaming
 * between them, cables in trays) and on a map of two floors made for the test.
 *
 * Links are read where clients get them: the WebSocket frames a page receives
 * and what its map's engine draws (`inspect()`); pixels are not compared (the
 * shared browser renders on the CPU). Covered by the backend's tests instead:
 * people taking part in relations only in `full` privacy
 * (backend/tests/live/test_links.py), and the routing budget of criterion 8,
 * every cable of the demo in less than 50 ms (backend/tests/links/test_routing.py).
 */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import { api, broker, closeContextsAfterEach, eventually, gql, RUN, signIn } from './support'

closeContextsAfterEach()

const VIEW = 'network'
/** An access point of the suite's own, north of the AGVs' loop, and a free port of SW-A1. */
const AP = `i7-ap-${RUN}`
const PORT = 'ge-0/0/8'
const CABLE = `i7-cable-${RUN}`
const RED = '#e24b4a'

type Vec3 = [number, number, number]

interface Link {
  id: string
  origin: 'link' | 'relation'
  kind: string
  a: { id: string; floor: string }
  b: { id: string; floor: string }
  segments: { floor: string; points: Vec3[]; tray: string | null }[]
  length: number
  widget: {
    widget: string
    states: string[]
    line: { color: string; width: number; unit: string; dash: number[] }
  }
}

interface Drawn {
  a: string
  b: string
  kind: string
  points: Vec3[]
  routes: { floor: string; points: Vec3[]; tray: string | null }[]
  widget: string
  states: string[]
  width: number
  dash: number[]
  color: string
}

interface EngineHandle {
  inspect(): { links: Record<string, Drawn> }
  project(id: string): { x: number; y: number } | null
  screenOf(x: number, y: number, z?: number): { x: number; y: number }
  drawnPose(id: string): { x: number; y: number } | undefined
  entity(id: string): { kind: string; attributes: Record<string, unknown> } | undefined
  links: { links: Map<string, Link> }
}

interface Frame {
  at: number
  message: {
    type: string
    links?: unknown[]
    ids?: string[]
    entities?: { id: string; kind: string; attributes: Record<string, unknown> }[]
  }
}

/** The WebSocket messages a page receives, with when they arrived (call before opening it). */
function listen(page: Page): Frame[] {
  const frames: Frame[] = []
  page.on('websocket', (socket) =>
    socket.on('framereceived', ({ payload }) => {
      try {
        frames.push({ at: Date.now(), message: JSON.parse(String(payload)) as Frame['message'] })
      } catch {
        // not a message of the protocol
      }
    }),
  )
  return frames
}

/** The links sent in snapshots and deltas since `since`, in order. */
function sent(frames: Frame[], since = 0): { at: number; link: Link }[] {
  return frames
    .filter((f) => f.at >= since && ['snapshot', 'delta'].includes(f.message.type))
    .flatMap((f) => ((f.message.links ?? []) as Link[]).map((link) => ({ at: f.at, link })))
}

function last(link: Link): Vec3 {
  const segment = link.segments[link.segments.length - 1]!
  return segment.points[segment.points.length - 1]!
}

function near(p: readonly number[], q: readonly number[], within = 0.05): boolean {
  return Math.hypot(p[0]! - q[0]!, p[1]! - q[1]!) <= within
}

function polyline(points: readonly Vec3[]): number {
  let length = 0
  for (let i = 1; i < points.length; i++) {
    const [a, b] = [points[i - 1]!, points[i]!]
    length += Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2])
  }
  return length
}

async function open(page: Page, user: string, view = VIEW): Promise<void> {
  await signIn(page, user, `/v/${view}`)
  await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
}

/** The map's stage, whose `engine` is hung on it in development builds. */
function stage(page: Page) {
  return page.locator('.live-map .stage')
}

type Stage = { engine: EngineHandle }

/** Click a point of the map: an entity where it is drawn, or a site point. */
async function click(page: Page, at: string | Vec3): Promise<void> {
  const box = (await stage(page).boundingBox())!
  const point = await stage(page).evaluate((el, target) => {
    const e = (el as unknown as Stage).engine
    return typeof target === 'string' ? e.project(target) : e.screenOf(...target)
  }, at)
  expect(point).not.toBeNull()
  const [x, y] = [box.x + point!.x, box.y + point!.y + (typeof at === 'string' ? 2 : 0)]
  // The demo's danger popups open by the AGVs for a few seconds, maybe over the point.
  await expect
    .poll(() => page.evaluate(([x, y]) => document.elementFromPoint(x!, y!)?.tagName, [x, y]), {
      timeout: 20_000,
    })
    .toBe('CANVAS')
  await page.mouse.click(x, y)
}

async function cable(request: APIRequestContext, id: string, view = VIEW) {
  const response = await api(request, 'GET', `/api/views/${view}/links/${id}`)
  expect(response.status(), await response.text()).toBe(200)
  return (await response.json()) as {
    revision: number
    spec: { route: { mode: string; waypoints: { at: Vec3 }[] }; a: { entity: string } }
    route: { segments: Link['segments']; length: number }
    link: Link | null
  }
}

async function change(request: APIRequestContext, id: string, body: Record<string, unknown>) {
  const response = await api(request, 'PATCH', `/api/views/${VIEW}/entities/${id}`, body)
  expect(response.status(), await response.text()).toBe(200)
}

let ports: Record<string, unknown> = {}

test.beforeAll(async ({ browser }) => {
  const netadmin = await (await browser.newContext()).newPage()
  await signIn(netadmin, 'netadmin', '/')
  const created = await api(netadmin.request, 'POST', `/api/views/${VIEW}/entities`, {
    widget: 'access-point',
    id: AP,
    x: 45,
    y: 27,
    floor: 'A1',
  })
  expect(created.status(), await created.text()).toBe(201)
  const live = await gql<{ view: { live: { entities: { id: string; attributes: never }[] } } }>(
    netadmin.request,
    'query { view(slug: "network") { live { entities { id attributes } } } }',
  )
  const sw = live.view.live.entities.find((e) => e.id === 'SW-A1')!
  ports = (sw.attributes as { ports: Record<string, unknown> }).ports
  await change(netadmin.request, 'SW-A1', {
    attributes: { ports: { ...ports, [PORT]: { status: 'up' } } },
  })
  await netadmin.context().close()
})

test.afterAll(async ({ browser }) => {
  const netadmin = await (await browser.newContext()).newPage()
  await signIn(netadmin, 'netadmin', '/')
  const list = (await (await api(netadmin.request, 'GET', `/api/views/${VIEW}/links`)).json()) as {
    links: { spec: { id: string } }[]
  }
  for (const { spec } of list.links.filter((l) => l.spec.id.includes(RUN))) {
    await api(netadmin.request, 'DELETE', `/api/views/${VIEW}/links/${spec.id}`)
  }
  await api(netadmin.request, 'DELETE', `/api/views/${VIEW}/entities/${AP}`)
  await change(netadmin.request, 'SW-A1', { status: 'online', attributes: { ports } })
  await netadmin.context().close()
})

test('iteration 7, criterion 1: a dashed line from each AGV to its access point, dotted ones to the others it hears @smoke', async ({
  browser,
}) => {
  const page = await (await browser.newContext()).newPage()
  await open(page, 'viewer')
  // Every AGV, at one instant: its relations in the model, drawn from where it is drawn.
  const agvs = await eventually(
    () =>
      stage(page).evaluate((el) => {
        const e = (el as unknown as Stage).engine
        const state = e.inspect()
        const rows = []
        for (const id of Object.keys((state as unknown as { entities: object }).entities)) {
          const agv = e.entity(id)
          if (agv?.kind !== 'agv' || !agv.attributes.ap) continue
          const ap = String(agv.attributes.ap)
          const association = e.links.links.get(`ap:${id}:${ap}`)
          const others = [...e.links.links.values()].filter((l) => l.a.id === id)
          const pose = e.drawnPose(id)
          const start = state.links[`ap:${id}:${ap}`]?.points[0]
          rows.push({
            agv: id,
            association: association && {
              widget: association.widget.widget,
              line: association.widget.line,
            },
            // Only the current access point: roaming replaces the association.
            associations: others.filter((l) => l.kind === 'ap').map((l) => l.b.id),
            candidates: ((agv.attributes.ap_candidates ?? []) as { id: string }[])
              .map((c) => c.id)
              .sort(),
            drawn: others
              .filter((l) => l.kind === 'ap_candidates')
              .map((l) => l.b.id)
              .sort(),
            dotted: others.find((l) => l.kind === 'ap_candidates')?.widget,
            follows: Boolean(
              pose && start && Math.hypot(pose.x - start[0], pose.y - start[1]) < 0.35,
            ),
          })
        }
        const consistent = rows.every(
          (r) =>
            r.association &&
            r.associations.length === 1 &&
            r.follows &&
            JSON.stringify(r.drawn) === JSON.stringify(r.candidates),
        )
        return rows.length >= 3 && consistent ? rows : null
      }),
    30_000,
    500,
  )
  for (const row of agvs) {
    expect(row.association!.widget).toBe('wifi-association')
    expect(row.association!.line).toMatchObject({ width: 1, unit: 'px', dash: [4, 3] })
    if (row.dotted) {
      expect(row.dotted.widget).toBe('wifi-candidate')
      expect(row.dotted.line).toMatchObject({ width: 1, dash: [1, 3] })
    }
  }
  expect(agvs.some((row) => row.dotted)).toBe(true)
  await page.context().close()

  // A view that hides the candidates: the server never sends them.
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'admin', '/')
  const hidden = `i7-no-candidates-${RUN}`
  const created = await api(admin.request, 'POST', '/api/views', {
    id: hidden,
    title: 'Associations only',
    maps: ['demo-plant'],
    floors: ['A1'],
    visibility: 'workspace',
    filters: { kinds: ['agv', 'access_point'] },
    links: { hide: ['ap_candidates'] },
  })
  expect(created.status(), await created.text()).toBe(201)
  try {
    const viewer = await (await browser.newContext()).newPage()
    const frames = listen(viewer)
    await open(viewer, 'viewer', hidden)
    await eventually(async () => sent(frames).some(({ link }) => link.kind === 'ap'), 10_000, 200)
    await viewer.waitForTimeout(3000) // a few ticks of roaming
    expect(sent(frames).filter(({ link }) => link.kind === 'ap_candidates')).toEqual([])
  } finally {
    await api(admin.request, 'DELETE', `/api/views/${hidden}`)
  }
})

test('iteration 7, criterion 2: an access point moved 20 m, its cable routed again for everyone within a second, AGVs roaming to it @smoke', async ({
  browser,
}) => {
  // Small pages: the shared browser draws them on the CPU, and hands frames over late when busy.
  const small = { viewport: { width: 800, height: 500 } }
  const viewer = await (await browser.newContext(small)).newPage()
  const netadmin = await (await browser.newContext(small)).newPage()
  const seen = [listen(viewer), listen(netadmin)]
  await open(viewer, 'viewer')
  await open(netadmin, 'netadmin')
  const operator = await (await browser.newContext()).newPage()
  await signIn(operator, 'operator', '/')
  const mqtt = await broker()
  // The cable's announcement, and the move's: each says when it happened on the server.
  type Announced = { topic: string; at: number; payload: { length?: string; at: string } }
  const announced: Announced[] = []
  mqtt.on('message', (topic, payload) =>
    announced.push({ topic, at: Date.now(), payload: JSON.parse(String(payload)) }),
  )
  await mqtt.subscribeAsync(
    ['floormesh/demo-plant/links/sw-a1-ap-05', 'floormesh/demo-plant/moves/+/AP-05'],
    { qos: 1 },
  )

  const target: [number, number] = [18, 6] // 20 m from (30, 22), on the AGVs' loop
  const start = Date.now()
  const moved = await api(operator.request, 'POST', `/api/views/${VIEW}/entities/AP-05/position`, {
    x: target[0],
    y: target[1],
  })
  expect(moved.status(), await moved.text()).toBe(200)
  try {
    // The server routes the cable again within a second of the move, by its own clock (the
    // events' times, on MQTT): the request's way there and the broker's way back, which a
    // busy machine stretches, are not the server's.
    const after = (kind: string) => async () =>
      announced.find((a) => a.at >= start && a.topic.includes(`/${kind}/`))
    const move = await eventually(after('moves'), 10_000, 50)
    const announcement = await eventually(after('links'), 10_000, 50)
    expect(Date.parse(announcement.payload.at) - Date.parse(move.payload.at)).toBeLessThan(1000)
    // ...and every client gets the new route: from the cabinet, along a tray, to the access point.
    for (const frames of seen) {
      const rerouted = await eventually(
        async () =>
          sent(frames, start).find(
            ({ link }) => link.id === 'sw-a1-ap-05' && near(last(link), target),
          ),
        10_000,
        100,
      )
      expect(rerouted.link.length).toBeCloseTo(Number(announcement.payload.length), 2)
      expect(rerouted.link.segments.some((s) => s.tray !== null)).toBe(true)
      expect(near(rerouted.link.segments[0]!.points[0]!, [2, 15], 0.6)).toBe(true)
    }

    // An AGV passing by roams to it: its new association comes in the same message as the
    // AGV's new attributes, and the old one is removed within a tick.
    const frames = seen[0]!
    const roamed = await eventually(
      async () => {
        const current = new Map<string, unknown>()
        for (const frame of frames) {
          for (const entity of frame.message.entities ?? []) {
            if (entity.kind !== 'agv') continue
            const before = current.get(entity.id)
            current.set(entity.id, entity.attributes.ap)
            if (frame.at < start || entity.attributes.ap !== 'AP-05' || before === 'AP-05') continue
            const links = (frame.message.links ?? []) as Link[]
            return {
              frame,
              agv: entity.id,
              before,
              together: links.some((l) => l.id === `ap:${entity.id}:AP-05`),
            }
          }
        }
        return null
      },
      90_000,
      500,
    )
    expect(roamed.together).toBe(true)
    if (roamed.before) {
      const gone = await eventually(
        async () =>
          frames.find(
            (f) =>
              f.at >= roamed.frame.at &&
              f.message.type === 'removed' &&
              f.message.links?.includes(`ap:${roamed.agv}:${String(roamed.before)}`),
          ),
        5_000,
        100,
      )
      expect(gone.at - roamed.frame.at).toBeLessThan(1000)
    }
  } finally {
    await mqtt.endAsync()
    await api(operator.request, 'POST', `/api/views/${VIEW}/entities/AP-05/position`, {
      x: 30,
      y: 22,
    })
  }
})

test('iteration 7, criteria 3, 5 and 6: netadmin lays a cable from a switch port, edits its route; ports and ends colour it; the cabinet counts its switch', async ({
  browser,
}) => {
  const page = await (await browser.newContext()).newPage()
  const frames = listen(page)
  await open(page, 'netadmin')

  // Criterion 6: the cabinet's badge counts its switch, whose cables start from the cabinet.
  const badge = page.locator('.fm-badge[data-container="CAB-A"]')
  await expect(badge).toHaveText('1')
  await expect(badge).toHaveAttribute('data-severity', '')
  const fromCabinet = await eventually(
    () =>
      stage(page).evaluate((el) => {
        const e = (el as unknown as Stage).engine
        const cab = e.drawnPose('CAB-A')
        const start = e.inspect().links['sw-a1-ap-01']?.points[0]
        return cab && start ? Math.hypot(cab.x - start[0], cab.y - start[1]) : null
      }),
    10_000,
    300,
  )
  expect(fromCabinet).toBeLessThan(0.6) // cables leaving one point fan out, 0.2 m apart

  // Criterion 3: a new cable, from a port of the switch inside CAB-A to the access point.
  await page.click('button[name=edit-cables]')
  await page.click('button[name=new-cable]')
  await click(page, 'CAB-A')
  await click(page, AP)
  await page.selectOption('select[name=cable-end-a]', 'SW-A1')
  await page.selectOption('select[name=cable-port-a]', PORT)
  await page.fill('input[name=cable-id]', CABLE)
  await page.click('.cable-editor button[type=submit]:has-text("Create")')
  const panel = page.locator('.cable-editor .panel')
  await expect(panel).toContainText(`${CABLE} · SW-A1:${PORT} → ${AP} · rev 1`)
  const created = await cable(page.request, CABLE)
  expect(created.spec.route.mode).toBe('auto')
  expect(created.route.segments.some((s) => s.tray !== null)).toBe(true) // along a tray

  // A point where the cable is clicked (selected, it is drawn whole), then dragged: halfway
  // along a leg, as far as can be from anything drawn (an AGV passing by would be picked),
  // and off the other cables (in the same tray, the fibre would be picked).
  const pickLeg = () =>
    eventually(
      () =>
        stage(page).evaluate((el, id) => {
          const e = (el as unknown as Stage).engine
          const state = e.inspect()
          const others = Object.keys((state as unknown as { entities: object }).entities)
            .map((entity) => e.drawnPose(entity))
            .filter((pose) => pose !== undefined)
          const toSegment = (p: number[], a: number[], b: number[]) => {
            const [dx, dy] = [b[0]! - a[0]!, b[1]! - a[1]!]
            const t = Math.max(
              0,
              Math.min(1, ((p[0]! - a[0]!) * dx + (p[1]! - a[1]!) * dy) / (dx * dx + dy * dy || 1)),
            )
            return Math.hypot(a[0]! + t * dx - p[0]!, a[1]! + t * dy - p[1]!)
          }
          const cables = Object.entries(state.links)
            .filter(([other]) => other !== id)
            .flatMap(([, link]) => link.routes.map((r) => r.points))
          const offCables = (p: number[]) =>
            cables.every((points) =>
              points.every((b, i) => i === 0 || toSegment(p, points[i - 1]!, b) > 0.6),
            )
          let best: [number, number, number] | null = null
          let clearest = 1.5
          for (const route of state.links[id]?.routes ?? []) {
            for (let i = 1; i < route.points.length; i++) {
              const [a, b] = [route.points[i - 1]!, route.points[i]!]
              if (Math.hypot(b[0] - a[0], b[1] - a[1]) < 2) continue
              for (const t of [0.25, 0.5, 0.75]) {
                const mid: [number, number, number] = [
                  a[0] + (b[0] - a[0]) * t,
                  a[1] + (b[1] - a[1]) * t,
                  a[2],
                ]
                if (!offCables(mid)) continue
                // On the map itself, not under a panel of the page (the cable editor's form).
                const at = e.screenOf(...mid)
                const box = el.getBoundingClientRect()
                const under = document.elementFromPoint(box.x + at.x, box.y + at.y)
                if (under?.tagName !== 'CANVAS') continue
                const clear = Math.min(...others.map((o) => Math.hypot(o.x - mid[0], o.y - mid[1])))
                if (clear > clearest) {
                  clearest = clear
                  best = mid
                }
              }
            }
          }
          return best
        }, CABLE),
      10_000,
      300,
    )
  const handles = page.locator('.cable-editor button.waypoint')
  // An AGV passing by, in a slow browser, may take the click: pick a leg again then. A busy
  // machine takes seconds to hand the click over and draw the handle: wait for it that long.
  await expect(async () => {
    await click(page, await pickLeg())
    await expect(handles).toHaveCount(1, { timeout: 10_000 })
  }).toPass({ timeout: 90_000 })
  const handle = (await handles.first().boundingBox())!
  await page.mouse.move(handle.x + 7, handle.y + 7)
  await page.mouse.down()
  await page.mouse.move(handle.x + 27, handle.y + 17, { steps: 4 })
  await page.mouse.move(handle.x + 47, handle.y + 27, { steps: 4 })
  await page.mouse.up()
  await expect
    .poll(async () => (await handles.first().boundingBox())!.x - handle.x, { timeout: 10_000 })
    .toBeGreaterThan(20)

  // Follow walls: the rack south of the tray, then back to one point with undo, and redo.
  await page.click('button[name=follow-walls]')
  await click(page, [21, 20.05, 0])
  await expect(panel).toContainText('racks-7')
  await page.click('.cable-editor button:has-text("Follow them")')
  await expect.poll(() => handles.count(), { timeout: 10_000 }).toBeGreaterThan(1)
  const followed = await handles.count()
  await expect(page.locator('select[name=cable-mode]')).toHaveValue('straight')
  await page.click('.cable-editor button:has-text("Undo")')
  await expect(handles).toHaveCount(1)
  await page.click('.cable-editor button:has-text("Redo")')
  await expect(handles).toHaveCount(followed)
  await page.click('button[name=save-cable]')
  await expect(panel).toContainText('rev 2')
  const saved = await cable(page.request, CABLE)
  expect(saved.revision).toBe(2)
  expect(saved.spec.route.mode).toBe('straight')
  expect(saved.spec.route.waypoints).toHaveLength(followed)

  // Someone else's save in between: refused.
  const stale = await page.request.fetch(`/api/views/${VIEW}/links/${CABLE}`, {
    method: 'PATCH',
    headers: { 'X-FloorMesh-Request': '1', 'If-Match': '"1"' },
    data: { name: 'Too late' },
  })
  expect(stale.status()).toBe(412)

  // Criterion 5: the port goes down, the cable turns red within a tick; then the access
  // point goes offline: dashed red.
  const colour = async (since: number, state: string) => {
    const found = await eventually(
      async () =>
        sent(frames, since).find(
          ({ link }) => link.id === CABLE && link.widget.states.includes(state),
        ),
      5_000,
      50,
    )
    expect(found.at - since).toBeLessThan(1000)
    return found.link.widget.line
  }
  let since = Date.now()
  await change(page.request, 'SW-A1', {
    attributes: { ports: { ...ports, [PORT]: { status: 'down' } } },
  })
  expect(await colour(since, 'port-down')).toMatchObject({ color: RED, dash: [] })
  since = Date.now()
  await change(page.request, 'SW-A1', {
    attributes: { ports: { ...ports, [PORT]: { status: 'up' } } },
  })
  await change(page.request, AP, { status: 'offline' })
  expect(await colour(since, 'end-offline')).toMatchObject({ color: RED, dash: [5, 4] })
  await change(page.request, AP, { status: null })

  // Criterion 6: the switch offline, the cabinet's badge turns critical.
  await change(page.request, 'SW-A1', { status: 'offline' })
  await expect(badge).toHaveAttribute('data-severity', 'critical')
  await change(page.request, 'SW-A1', { status: 'online' })
  await expect(badge).toHaveAttribute('data-severity', '')
})

test('iteration 7, criteria 4 and 8: a copper cable over 90 m is flagged; the reports add up; routes are deterministic @smoke', async ({
  page,
}) => {
  await signIn(page, 'netadmin', '/')
  const long = `i7-long-${RUN}`
  const created = await api(page.request, 'POST', `/api/views/${VIEW}/links`, {
    id: long,
    kind: 'ethernet',
    a: { entity: 'CAB-A' },
    b: { entity: AP },
    // Round the hall: 13 + 56 + 26 + 13 m.
    route: {
      mode: 'straight',
      waypoints: [{ at: [2, 2, 0] }, { at: [58, 2, 0] }, { at: [58, 28, 0] }],
    },
  })
  expect(created.status(), await created.text()).toBe(201)
  const info = await cable(page.request, long)
  expect(info.route.length).toBeGreaterThan(90)
  expect(info.link!.widget.states).toContain('too-long')

  const report = (await (
    await api(page.request, 'GET', `/api/views/${VIEW}/links/report`)
  ).json()) as {
    cables: { id: string; kind: string; length: number; too_long: boolean }[]
    materials: { kind: string; cables: number; length: number }[]
  }
  expect(report.cables.find((c) => c.id === long)).toMatchObject({ too_long: true })
  expect(report.cables.filter((c) => c.too_long).map((c) => c.id)).toEqual([long])

  // The CSV totals are the routes' lengths (± 1 cm).
  const csv = async (name: string) =>
    (await (await api(page.request, 'GET', `/api/views/${VIEW}/links/${name}`)).text())
      .trim()
      .split('\n')
      .map((line) => line.split(','))
  const [header, ...rows] = await csv('report.csv')
  const [, ...materials] = await csv('materials.csv')
  const at = (name: string) => header!.indexOf(name)
  const list = (await (await api(page.request, 'GET', `/api/views/${VIEW}/links`)).json()) as {
    links: {
      spec: { id: string; kind: string }
      route: { segments: Link['segments']; length: number }
    }[]
  }
  for (const [kind, cables, length] of materials) {
    const byKind = rows.filter((r) => r[at('kind')] === kind)
    expect(byKind).toHaveLength(Number(cables))
    const fromRows = byKind.reduce((sum, r) => sum + Number(r[at('length_m')]), 0)
    const routes = list.links
      .filter((l) => l.spec.kind === kind)
      .reduce((sum, l) => sum + l.route.segments.reduce((s, g) => s + polyline(g.points), 0), 0)
    expect(Math.abs(fromRows - Number(length))).toBeLessThanOrEqual(0.01)
    expect(Math.abs(routes - Number(length))).toBeLessThanOrEqual(0.01)
  }

  // Criterion 8: the same inputs, the same route, to the millimetre.
  const seeded = await cable(page.request, 'sw-a1-ap-01')
  const preview = async () =>
    (await (
      await api(page.request, 'POST', `/api/views/${VIEW}/links/route-preview`, {
        a: seeded.spec.a,
        b: (seeded.spec as unknown as { b: unknown }).b,
        route: seeded.spec.route,
      })
    ).json()) as { segments: unknown }
  const [first, second] = [await preview(), await preview()]
  expect(second.segments).toEqual(first.segments)
  expect(first.segments).toEqual(seeded.route.segments)
})

test('iteration 7, criterion 7: nothing reaches who must not see it, and only the Network team edits @smoke', async ({
  browser,
}) => {
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'admin', '/')
  const views = {
    aps: `i7-aps-${RUN}`, // no switches, no cabinets: no cables
    copperless: `i7-fibre-${RUN}`, // ethernet hidden
    shared: `i7-public-${RUN}`,
  }
  const base = { maps: ['demo-plant'], floors: ['A1'], visibility: 'workspace' }
  for (const [id, extra] of [
    [views.aps, { filters: { kinds: ['access_point', 'agv'] } }],
    [views.copperless, { links: { hide: ['ethernet'] } }],
    [
      views.shared,
      { visibility: 'public', filters: { kinds: ['cabinet', 'switch', 'access_point'] } },
    ],
  ] as const) {
    const created = await api(admin.request, 'POST', '/api/views', {
      ...base,
      id,
      title: id,
      ...extra,
    })
    expect(created.status(), await created.text()).toBe(201)
  }
  try {
    // No cable towards switches the view filters out: not listed, not found, not sent.
    const viewer = await (await browser.newContext()).newPage()
    await signIn(viewer, 'viewer', '/')
    const listed = (await (
      await api(viewer.request, 'GET', `/api/views/${views.aps}/links`)
    ).json()) as {
      links: unknown[]
    }
    expect(listed.links).toEqual([])
    expect(
      (await api(viewer.request, 'GET', `/api/views/${views.aps}/links/sw-a1-ap-01`)).status(),
    ).toBe(404)
    const live = await gql<{ view: { live: { links: Link[] } } }>(
      viewer.request,
      'query($view: String!) { view(slug: $view) { live { links } } }',
      { view: views.aps },
    )
    expect(live.view.live.links.filter((l) => l.origin === 'link')).toEqual([])
    expect(live.view.live.links.some((l) => l.kind === 'ap')).toBe(true)

    // Kinds the view hides never arrive on the WebSocket.
    const frames = listen(viewer)
    await viewer.goto(`/v/${views.copperless}`)
    await expect(viewer.locator('.live-map .status[data-status]')).toHaveText('live')
    await eventually(
      async () => sent(frames).some(({ link }) => link.kind === 'fiber'),
      10_000,
      200,
    )
    expect(sent(frames).filter(({ link }) => link.kind === 'ethernet')).toEqual([])
    await viewer.context().close()

    // Without `links:edit`: no editing in the map, and the API refuses.
    for (const user of ['viewer', 'operator', 'admin']) {
      const page = await (await browser.newContext()).newPage()
      await open(page, user)
      await expect(page.locator('button[name=edit-cables]')).toHaveCount(0)
      const attempt = await api(page.request, 'POST', `/api/views/${VIEW}/links`, {
        id: `i7-${user}-${RUN}`,
        kind: 'ethernet',
        a: { entity: 'CAB-A' },
        b: { entity: 'AP-01' },
      })
      expect(attempt.status(), user).toBe(403)
      const edit = await api(page.request, 'PATCH', `/api/views/${VIEW}/links/sw-a1-ap-01`, {
        name: 'Mine',
      })
      expect(edit.status(), user).toBe(403)
      await page.context().close()
    }

    // A share link shows the cables, and never edits them.
    const link = await api(admin.request, 'POST', `/api/views/${views.shared}/shares`, {})
    const token = ((await link.json()) as { token: string }).token
    const visitor = await (await browser.newContext()).newPage()
    const seen = listen(visitor)
    await visitor.goto(`/s/${token}`)
    await expect(visitor.locator('.live-map .status[data-status]')).toHaveText('live')
    await eventually(async () => sent(seen).some(({ link }) => link.origin === 'link'), 10_000, 200)
    await expect(visitor.locator('button[name=edit-cables]')).toHaveCount(0)
    const response = await visitor.request.fetch(`/api/views/${views.shared}/links`, {
      method: 'POST',
      headers: { 'X-FloorMesh-Request': '1' },
      data: {
        id: `i7-visitor-${RUN}`,
        kind: 'ethernet',
        a: { entity: 'CAB-A' },
        b: { entity: 'AP-01' },
      },
    })
    expect([401, 403]).toContain(response.status())
  } finally {
    for (const id of Object.values(views)) await api(admin.request, 'DELETE', `/api/views/${id}`)
  }
})

test('iteration 7, criterion 9: in 3D, a cable at its heights, up a riser to the floor above @smoke', async ({
  page,
}) => {
  const map = `i7-tower-${RUN}`
  const [lower, upper] = [`g-${RUN}`, `l1-${RUN}`]
  const view = `${map}-view`
  const below = `${map}-lower` // a view of the ground floor only
  const [down, up] = [`i7-sw-g-${RUN}`, `i7-sw-l1-${RUN}`]
  const riser = `i7-riser-${RUN}`
  const headers = { 'X-FloorMesh-Request': '1' }
  await signIn(page, 'admin', '/')
  expect(
    (
      await api(page.request, 'POST', '/api/maps', {
        slug: map,
        title: 'Tower',
        visibility: 'workspace',
      })
    ).status(),
  ).toBe(201)
  const svg = Buffer.from(
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" viewBox="0 0 30 20">' +
      '<g inkscape:groupmode="layer" inkscape:label="floor"><rect width="30" height="20"/></g>' +
      '<g inkscape:groupmode="layer" inkscape:label="walls"><polyline points="0,0 30,0 30,20 0,20 0,0" fill="none"/></g>' +
      '</svg>',
  )
  for (const name of ['lower', 'upper']) {
    const upload = await page.request.put(`/api/maps/${map}/draft/files/maps/${name}.svg`, {
      headers: { ...headers, 'content-type': 'image/svg+xml' },
      data: svg,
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
`
  const put = await page.request.put(`/api/maps/${map}/draft/manifest`, {
    headers: { ...headers, 'content-type': 'application/yaml' },
    data: manifest,
  })
  expect(put.status(), await put.text()).toBe(200)
  expect((await api(page.request, 'POST', `/api/maps/${map}/publish`)).status()).toBe(200)
  for (const [id, floors] of [
    [view, [lower, upper]],
    [below, [lower]],
  ] as const) {
    const created = await api(page.request, 'POST', '/api/views', {
      id,
      title: id,
      maps: [map],
      floors,
      visibility: 'workspace',
      mode: '3d',
    })
    expect(created.status(), await created.text()).toBe(201)
  }
  const mqtt = await broker()
  try {
    await mqtt.publishAsync(
      `floormesh/demo-plant/entities/switch/${down}`,
      JSON.stringify({ x: 5, y: 5, floor: lower }),
      { qos: 1 },
    )
    await mqtt.publishAsync(
      `floormesh/demo-plant/entities/switch/${up}`,
      JSON.stringify({ x: 25, y: 15, floor: upper }),
      { qos: 1 },
    )
    await page.context().clearCookies()
    await signIn(page, 'netadmin', '/')
    // Up the shaft at (15, 10): at 2.5 m on the ground floor, 0.5 m above the next.
    const created = await eventually(
      async () => {
        const response = await api(page.request, 'POST', `/api/views/${view}/links`, {
          id: riser,
          kind: 'ethernet',
          a: { entity: down },
          b: { entity: up },
          route: {
            mode: 'auto',
            waypoints: [{ at: [15, 10, 2.5] }, { at: [15, 10, 0.5], floor: upper }],
          },
        })
        return response.status() === 201 ? response : null
      },
      10_000,
      300,
    )
    expect(created.status()).toBe(201)
    const info = await cable(page.request, riser, view)
    expect(info.route.segments.map((s) => s.floor)).toEqual([lower, upper])
    const [ground, level] = info.route.segments
    expect(ground!.points[ground!.points.length - 1]).toEqual([15, 10, 2.5])
    expect(level!.points[0]).toEqual([15, 10, 0.5])
    const run = info.route.segments.reduce((sum, s) => sum + polyline(s.points), 0)
    expect(info.route.length).toBeCloseTo(run + 2.0, 2) // with the riser: from 2.5 m to 4.5 m

    // Drawn in 3D with both floors: on the ground floor, up the riser, on the floor above.
    await page.goto(`/v/${view}`)
    await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
    await page.selectOption('select[name=floor-display]', 'all')
    const parts = await eventually(
      () =>
        stage(page).evaluate((el, id) => {
          const routes = (el as unknown as Stage).engine.inspect().links[id]?.routes ?? []
          return routes.length === 3 ? routes : null
        }, riser),
      15_000,
      300,
    )
    expect(parts.map((r) => r.floor)).toEqual([lower, lower, upper])
    expect(parts[0]!.points.some((p) => p[2] === 2.5)).toBe(true) // at its height
    expect(parts[1]!.points).toEqual([
      [15, 10, 2.5],
      [15, 10, 4.5], // measured from the ground floor's level
    ])

    // A view of the ground floor only: the cable to the floor above is never sent.
    const ground_only = await gql<{ view: { live: { links: Link[] } } }>(
      page.request,
      'query($view: String!) { view(slug: $view) { live { links } } }',
      { view: below },
    )
    expect(ground_only.view.live.links.map((l) => l.id)).not.toContain(riser)
    const network = await gql<{ view: { live: { links: Link[] } } }>(
      page.request,
      'query { view(slug: "network") { live { links } } }',
    )
    expect(network.view.live.links.map((l) => l.id)).not.toContain(riser)
  } finally {
    await api(page.request, 'DELETE', `/api/views/${view}/links/${riser}`)
    for (const id of [down, up]) {
      await mqtt.publishAsync(`floormesh/demo-plant/entities/switch/${id}`, '', { qos: 1 })
    }
    await mqtt.endAsync()
    await page.context().clearCookies()
    await signIn(page, 'admin', '/')
    for (const id of [view, below]) await api(page.request, 'DELETE', `/api/views/${id}`)
    await api(page.request, 'DELETE', `/api/maps/${map}`)
  }
})
