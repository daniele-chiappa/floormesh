/**
 * VDA 5050 vehicles (ADR-0047): a vehicle's factsheet gives it its size, and its
 * order's released nodes a route, drawn dashed ahead of it on the map. The vehicle
 * and the instance reading it are this run's own: the instance listens on an
 * interface of its own (the demo's `fleet` reads `uagv/v2/…`), and removing it at
 * the end removes the vehicle. An offline vehicle stays on the map, and would stay
 * in the views of the tests after this one.
 */
import { expect, test, type Page } from '@playwright/test'

import { PASSWORD, RUN, api, broker, eventually, signIn, viewEntities } from './support'

interface Inspection {
  routes: Record<string, number>
  routeLabels: Record<string, string[]>
  entities: Record<string, unknown>
}

function inspect(page: Page): Promise<Inspection> {
  return page
    .locator('.live-map .stage')
    .evaluate((el) => (el as unknown as { engine: { inspect(): Inspection } }).engine.inspect())
}

const SERIAL = `V-${RUN}`
const ID = `E2E-${SERIAL}`
const INTERFACE = `e2e-${RUN}`
const CONNECTOR = `vda5050-${RUN}`

function header(headerId: number, serialNumber = SERIAL) {
  return {
    headerId,
    timestamp: new Date().toISOString(),
    version: '2.0.0',
    manufacturer: 'E2E',
    serialNumber,
  }
}

type Node = { id: string; x: number; released: boolean; y?: number; map?: string }

function state(headerId: number, nodes: Node[], map = 'demo-hall', at: [number, number] = [10, 6]) {
  return {
    ...header(headerId),
    orderId: nodes.length ? `order-${RUN}` : '',
    orderUpdateId: 0,
    lastNodeId: '',
    lastNodeSequenceId: 0,
    nodeStates: nodes.map((n, i) => ({
      nodeId: n.id,
      sequenceId: 2 * i + 2,
      released: n.released,
      nodePosition: { x: n.x, y: n.y ?? 6, theta: 0, mapId: n.map ?? map },
    })),
    edgeStates: [],
    driving: nodes.length > 0,
    operatingMode: 'AUTOMATIC',
    agvPosition: { x: at[0], y: at[1], theta: 0, mapId: map, positionInitialized: true },
    loads: [],
    actionStates: [],
    batteryState: { batteryCharge: 80, charging: false },
    errors: [],
    information: [],
    safetyState: { eStop: 'NONE', fieldViolation: false },
  }
}

test('a VDA 5050 vehicle: its factsheet sizes it, its order draws its route ahead of it', async ({
  page,
  playwright,
}, testInfo) => {
  const admin = await playwright.request.newContext({
    baseURL: testInfo.project.use.baseURL,
    extraHTTPHeaders: { 'X-FloorMesh-Request': '1' },
  })
  await admin.post('/api/auth/login', { data: { identifier: 'admin', password: PASSWORD } })
  const made = await api(admin, 'POST', '/api/connectors/instances', {
    id: CONNECTOR,
    type: 'vda5050',
    enabled: true,
    config: {
      broker: { host: 'mosquitto' },
      interface: INTERFACE,
      maps: { 'demo-hall': { floor: 'A1' } },
    },
  })
  expect(made.status(), await made.text()).toBe(201)
  let removed = false
  const mqtt = await broker()
  const publish = (topic: string, message: unknown) =>
    mqtt.publishAsync(`${INTERFACE}/v2/E2E/${SERIAL}/${topic}`, JSON.stringify(message), {
      qos: 1,
    })
  try {
    // Nothing is retained: the vehicle speaks once the instance listens.
    await expect
      .poll(
        async () => {
          const health = (await (await admin.get('/api/connectors')).json()) as {
            id: string
            state: string
          }[]
          return health.find((c) => c.id === CONNECTOR)?.state
        },
        { timeout: 15_000 },
      )
      .toBe('connected')
    const physical = { speedMax: 1.5, length: 1.9, width: 0.8, heightMin: 0.3, heightMax: 1.4 }
    await publish('factsheet', { ...header(1), physicalParameters: physical })
    await publish(
      'state',
      state(2, [
        { id: 'n1', x: 12, released: true },
        { id: 'n2', x: 14, released: true },
        { id: 'n3', x: 16, released: false }, // on the horizon: not drawn
      ]),
    )
    await signIn(page, 'viewer', '/v/occupancy')
    await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')

    await expect.poll(async () => (await inspect(page)).routes[ID], { timeout: 20_000 }).toBe(2)
    const vehicle = await eventually(
      async () => (await viewEntities(page.request, 'occupancy')).entities.find((e) => e.id === ID),
      10_000,
      500,
    )
    const view2d = (vehicle.widget as unknown as { view2d: { size: number[]; route: number[][] } })
      .view2d
    expect(view2d.size).toEqual([1.9, 0.8])
    expect(view2d.route).toEqual([
      [12, 6],
      [14, 6],
    ])

    // The order done: no route.
    await publish('state', state(3, []))
    await expect
      .poll(async () => (await inspect(page)).routes[ID], { timeout: 20_000 })
      .toBeUndefined()

    // The instance removed, its vehicle goes with it.
    expect((await api(admin, 'DELETE', `/api/connectors/instances/${CONNECTOR}`)).status()).toBe(
      204,
    )
    removed = true
    await expect
      .poll(async () => (await inspect(page)).entities[ID], { timeout: 10_000 })
      .toBeUndefined()
    const live = await viewEntities(page.request, 'occupancy')
    expect(live.entities.some((e) => e.id === ID)).toBe(false)
  } finally {
    await mqtt.endAsync()
    if (!removed) await api(admin, 'DELETE', `/api/connectors/instances/${CONNECTOR}`)
    await admin.dispose()
  }
})

test('iteration 21 step 5: an order up the lift, each floor its part of the route, joined up the shaft in 3D', async ({
  page,
  playwright,
}, testInfo) => {
  const admin = await playwright.request.newContext({
    baseURL: testInfo.project.use.baseURL,
    extraHTTPHeaders: { 'X-FloorMesh-Request': '1' },
  })
  await admin.post('/api/auth/login', { data: { identifier: 'admin', password: PASSWORD } })
  const connector = `${CONNECTOR}-lift`
  const lift = `${INTERFACE}-lift`
  const made = await api(admin, 'POST', '/api/connectors/instances', {
    id: connector,
    type: 'vda5050',
    enabled: true,
    config: {
      broker: { host: 'mosquitto' },
      interface: lift,
      maps: { 'offices-0': { floor: 'O0' }, 'offices-1': { floor: 'O1' } },
    },
  })
  expect(made.status(), await made.text()).toBe(201)
  const mqtt = await broker()
  try {
    await expect
      .poll(
        async () => {
          const health = (await (await admin.get('/api/connectors')).json()) as {
            id: string
            state: string
          }[]
          return health.find((c) => c.id === connector)?.state
        },
        { timeout: 15_000 },
      )
      .toBe('connected')
    // On O0 to the lift at (14, 6), out of it on O1 half a metre on, and along.
    const nodes: Node[] = [
      { id: 'n1', x: 12, released: true },
      { id: 'n2', x: 14, released: true },
      { id: 'n3', x: 14, y: 6.5, released: true, map: 'offices-1' },
      { id: 'n4', x: 18, y: 6.5, released: true, map: 'offices-1' },
    ]
    await mqtt.publishAsync(
      `${lift}/v2/E2E/${SERIAL}/state`,
      JSON.stringify(state(1, nodes, 'offices-0')),
      { qos: 1 },
    )
    await signIn(page, 'viewer', '/v/offices')
    await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
    const vehicle = await eventually(
      async () => (await viewEntities(page.request, 'offices')).entities.find((e) => e.id === ID),
      10_000,
      500,
    )
    const view2d = (vehicle.widget as unknown as { view2d: { route_floors: string[] } }).view2d
    expect(view2d.route_floors).toEqual(['O0', 'O0', 'O1', 'O1'])

    // Its own: the offices' delivery robot has a route of its own now and then.
    const labels = () => inspect(page).then((i) => [...(i.routeLabels[ID] ?? [])].sort())
    await page.selectOption('select[name=floor-display]', 'current')
    await page.selectOption('.live-map .toolbar label.floor select', 'O0')
    await expect.poll(labels, { timeout: 20_000 }).toEqual(['↑ O1']) // where it goes up
    await page.selectOption('.live-map .toolbar label.floor select', 'O1')
    await expect.poll(labels, { timeout: 20_000 }).toEqual(['↑ from O0']) // where it comes from
    // Both floors shown: one line, straight up the shaft, and nothing to say.
    await page.selectOption('select[name=floor-display]', 'all')
    await expect.poll(labels, { timeout: 20_000 }).toEqual([])
    expect((await inspect(page)).routes[ID]).toBe(4)
  } finally {
    await mqtt.endAsync()
    await api(admin, 'DELETE', `/api/connectors/instances/${connector}`)
    await admin.dispose()
  }
})

test("iteration 21 step 7: a vehicle in the offices' car, its window saying so, followed from floor to floor", async ({
  page,
  playwright,
}, testInfo) => {
  test.setTimeout(240_000)
  const admin = await playwright.request.newContext({
    baseURL: testInfo.project.use.baseURL,
    extraHTTPHeaders: { 'X-FloorMesh-Request': '1' },
  })
  await admin.post('/api/auth/login', { data: { identifier: 'admin', password: PASSWORD } })
  const connector = `${CONNECTOR}-ride`
  const ride = `${INTERFACE}-ride`
  const serial = `${SERIAL}-R`
  const id = `E2E-${serial}`
  const made = await api(admin, 'POST', '/api/connectors/instances', {
    id: connector,
    type: 'vda5050',
    enabled: true,
    config: {
      broker: { host: 'mosquitto' },
      interface: ride,
      maps: { 'offices-0': { floor: 'O0' }, 'offices-1': { floor: 'O1' } },
    },
  })
  expect(made.status(), await made.text()).toBe(201)
  const mqtt = await broker()
  let headerId = 0
  // In the elevator's car, its source never leaving O0's map: the car takes it up and down.
  const report = () =>
    mqtt.publishAsync(
      `${ride}/v2/E2E/${serial}/state`,
      JSON.stringify({
        ...state(++headerId, [], 'offices-0', [22.8, 18.7]),
        ...header(headerId, serial),
      }),
      { qos: 1 },
    )
  let reporting: ReturnType<typeof setInterval> | undefined
  try {
    await expect
      .poll(
        async () => {
          const health = (await (await admin.get('/api/connectors')).json()) as {
            id: string
            state: string
          }[]
          return health.find((c) => c.id === connector)?.state
        },
        { timeout: 15_000 },
      )
      .toBe('connected')
    reporting = setInterval(() => void report(), 1000)
    await signIn(page, 'viewer', '/v/offices')
    await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
    await page.click('button[name=mode-2d]')
    const floorShown = page.locator('.live-map .toolbar label.floor select')
    await floorShown.selectOption('O0')

    // In once the car is level with O0: on its floor, at its height, riding it.
    const riding = async () =>
      (await viewEntities(page.request, 'offices')).entities.find((e) => e.id === id)?.attributes
        .riding
    await expect.poll(riding, { timeout: 120_000, intervals: [1000] }).toBe('lift-car')
    await page.locator('.side-panel .list li', { hasText: id }).click()
    const window = page.locator(`.entity-window[data-entity="${id}"]`)
    await expect(window.locator('.riding-note')).toHaveText('In lift-car')
    await window.locator('button[name=follow]').click()
    await expect(window.locator('button[name=follow]')).toHaveAttribute('aria-pressed', 'true')

    // The car goes up with it: the floor shown goes with it, though its source says O0.
    await expect
      .poll(() => floorShown.inputValue(), { timeout: 150_000, intervals: [1000] })
      .toBe('O1')
    await window.locator('button[name=riding]').click()
    await expect(page.locator('.entity-window[data-entity="lift-car"]')).toBeVisible()
  } finally {
    clearInterval(reporting)
    await mqtt.endAsync()
    await api(admin, 'DELETE', `/api/connectors/instances/${connector}`)
    await admin.dispose()
  }
})
