/**
 * Iteration 8, part A (procedural models and openings): acceptance criteria 1-7
 * of the plan, on the demo (its cabinets, access points and doors) and on a hall
 * made for the test, whose door, sectional door and window are opened by
 * devices the test publishes on MQTT.
 *
 * What is drawn is read from the engines (`inspect()`: models, heights, how
 * open each opening is); pixels are not compared (the shared browser renders
 * on the CPU). Covered by the backend's tests instead: a generator of a package
 * installed afterwards is found and served (criterion 2,
 * backend/tests/widgets/test_procedural.py; the studio lists the built-in ones,
 * which are plugins of the same entry point group), cables routed through the
 * gaps of the openings, under their lintels (criterion 4,
 * backend/tests/links/test_routing.py), and the frontend's: two devices in one
 * slot (criterion 3, packages/engine/src/floormesh/__tests__/containers.spec.ts; the demo's
 * cabinets hold one switch each).
 */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import {
  api,
  autoOpen,
  broker,
  closeContextsAfterEach,
  eventually,
  type LiveEntity,
  RUN,
  signIn,
  to3d,
  viewEntities,
} from './support'

closeContextsAfterEach()

const HEADERS = { 'X-FloorMesh-Request': '1' }
const MAP = `i8-hall-${RUN}`
const FLOOR = `H${RUN}`.toUpperCase()
/** The hall in 3D, with everything; its doors only, without their devices; the demo in 3D. */
const VIEW = `${MAP}-view`
const DOORS = `${MAP}-doors`
const ALL = `i8-all-${RUN}`
const AP = `i8-ap-${RUN}`

/** The hall's openings, and the devices opening them. */
const DOOR = `i8-door-${RUN}`
const BAY = `i8-bay-${RUN}`
const WIN = `i8-win-${RUN}`
const DC = `i8-dc-${RUN}` // the door's contact
const BC = `i8-bc-${RUN}` // the bay's contact, piston and radio receiver
const BP = `i8-bp-${RUN}`
const RX = `i8-rx-${RUN}`
const DEVICES = [
  ['contact', DC, 4.5, 0.5],
  ['contact', BC, 19.5, 2.5],
  ['actuator', BP, 19.5, 6.3],
  ['receiver', RX, 19.5, 6.8],
] as const

/** 19-inch rack units, and the demo cabinets' plinth, panels and roof (the `cabinet` generator). */
const UNIT = 0.04445
const [PLINTH, PANEL, ROOF] = [0.1, 0.02, 0.04]

type Vec2 = [number, number]
type Vec3 = [number, number, number]

interface Drawn {
  mesh: string | null
  floor: string | null
  z: number
  bottom: number
  height: number
  flat: boolean
  parts: string[]
}

interface Inspection {
  mode: '2d' | '3d'
  primitives: Record<string, number>
  entities: Record<string, Drawn>
  openings: Record<string, { kind: string; openness: number; color: string | null }>
}

interface Engine {
  inspect(): Inspection
  drawnPose(id: string): { x: number; y: number } | undefined
  screenOf(x: number, y: number, z?: number): { x: number; y: number }
  setCamera3D(camera: { position: Vec3; target: Vec3; fov: number }): void
}

interface Primitive {
  id: string
  type: string
  kind: string
  shape?: Vec2[]
  base_z?: number
  height?: number
  width?: number
  head?: number
  sill?: number
  center?: Vec2
  properties: Record<string, unknown>
}

interface Feature {
  geometry: { type: string; coordinates: Vec2[] }
  properties: Record<string, unknown> & { id: string }
}

type Resolved = LiveEntity & {
  widget: LiveEntity['widget'] & { severity: string | null; view2d: { opacity: number } }
}

function inspect(page: Page, stage = '.live-map .stage'): Promise<Inspection> {
  return page
    .locator(stage)
    .evaluate((el) => (el as unknown as { engine: Engine }).engine.inspect())
}

/** The widget an entity is drawn with, from its mesh's key (`3d:<widget>/<mesh>`). */
function widgetOf(drawn: Drawn): string | undefined {
  return drawn.mesh?.split(':')[1]?.split('/')[0]
}

async function open(page: Page, user: string, view: string): Promise<void> {
  await signIn(page, user, `/v/${view}`)
  await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
}

async function entity(request: APIRequestContext, id: string, view = VIEW) {
  return (await viewEntities(request, view)).entities.find((e) => e.id === id) as
    Resolved | undefined
}

/**
 * Wait for an entity of the view to be in `status`, with these `attributes`: readings sent
 * together arrive one by one, and the status may come before the last of them.
 */
async function reaches(
  request: APIRequestContext,
  id: string,
  status: string,
  attributes: Record<string, unknown> = {},
  timeout = 10_000,
) {
  return eventually(
    async () => {
      const found = await entity(request, id)
      const has = Object.entries(attributes).every(([k, v]) => found?.attributes[k] === v)
      return found?.status === status && has ? found : null
    },
    timeout,
    250,
  )
}

async function scene(request: APIRequestContext, map: string, floor: string) {
  const response = await request.get(`/api/maps/${map}/floors/${floor}/scene.json`)
  expect(response.status()).toBe(200)
  const primitives = ((await response.json()) as { primitives: Primitive[] }).primitives
  return new Map(primitives.map((p) => [p.id, p]))
}

/** Whether a point is inside a ring (even-odd rule). */
function inside([x, y]: Vec2, ring: readonly Vec2[]): boolean {
  let hit = false
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i]!
    const [xj, yj] = ring[j]!
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) hit = !hit
  }
  return hit
}

/** A wall of the scene (any of its pieces) standing at a point. */
function wallAt(primitives: Map<string, Primitive>, point: Vec2): Primitive | undefined {
  return [...primitives.values()].find(
    (p) => p.kind === 'wall' && p.shape && inside(point, p.shape),
  )
}

/** An opening's lintel and sill, with where they start and end above the floor. */
function cut(primitives: Map<string, Primitive>, opening: string) {
  const piece = (name: string) => {
    const p = primitives.get(`${opening}:${name}`)
    return p && [p.base_z!, p.base_z! + p.height!]
  }
  return { lintel: piece('lintel'), sill: piece('sill') }
}

function line(points: Vec2[], properties: Record<string, unknown>) {
  return { type: 'Feature', geometry: { type: 'LineString', coordinates: points }, properties }
}

/**
 * A 20 × 10 m hall. Its door (south, 1 m, opening outwards), its sectional door
 * (east, 4 m, in a 5 m wall) and its window (north, 2 m on a 1 m sill): each
 * drawn from its left jamb to its right one, seen from the outside.
 */
const HALL = {
  type: 'FeatureCollection',
  features: [
    {
      type: 'Feature',
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [0, 0],
            [20, 0],
            [20, 10],
            [0, 10],
            [0, 0],
          ],
        ],
      },
      properties: { layer: 'floor', generator: 'floor', id: 'hall' },
    },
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
        [20, 10],
      ],
      { layer: 'walls', generator: 'wall', id: 'east-wall', height: 5 },
    ),
    line(
      [
        [20, 10],
        [0, 10],
      ],
      { layer: 'walls', generator: 'wall', id: 'north-wall', height: 3 },
    ),
    line(
      [
        [4, 0],
        [5, 0],
      ],
      { layer: 'openings', generator: 'door', id: DOOR, sources: `contact:${DC}` },
    ),
    line(
      [
        [20, 2],
        [20, 6],
      ],
      {
        layer: 'openings',
        generator: 'sectional-door',
        id: BAY,
        height: 4,
        timeout: 3,
        sources: [
          { entity: BC, role: 'contact' },
          { entity: BP, role: 'actuator' },
          { entity: RX, role: 'command' },
        ],
      },
    ),
    line(
      [
        [12, 10],
        [10, 10],
      ],
      { layer: 'openings', generator: 'window', id: WIN },
    ),
  ],
}

test.describe('iteration 8', () => {
  test.describe.configure({ mode: 'serial' })

  test.beforeAll(async ({ browser }) => {
    const editor = await (await browser.newContext()).newPage()
    await signIn(editor, 'editor', '/')
    const created = await api(editor.request, 'POST', '/api/maps', {
      slug: MAP,
      title: `Hall ${RUN}`,
      visibility: 'workspace',
    })
    expect(created.status(), await created.text()).toBe(201)
    const manifest = await editor.request.fetch(`/api/maps/${MAP}/draft/manifest`, {
      method: 'PUT',
      headers: { ...HEADERS, 'content-type': 'application/yaml' },
      data: `floors:\n  - {id: ${FLOOR}, name: Hall, elevation: 0}\n`,
    })
    expect(manifest.ok(), await manifest.text()).toBe(true)
    const sketch = await editor.request.fetch(`/api/maps/${MAP}/draft/floors/${FLOOR}/sketch`, {
      method: 'PUT',
      headers: { ...HEADERS, 'content-type': 'application/json' },
      data: JSON.stringify(HALL),
    })
    expect(sketch.ok(), await sketch.text()).toBe(true)
    const published = await api(editor.request, 'POST', `/api/maps/${MAP}/publish`)
    expect(published.status(), await published.text()).toBe(200)
    await editor.context().close()

    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin', '/')
    for (const view of [
      { id: VIEW, title: 'The hall', maps: [MAP], mode: '3d' },
      {
        id: DOORS,
        title: 'The hall’s doors',
        maps: [MAP],
        filters: { kinds: ['door', 'sectional_door', 'window'] },
        widget_overrides: { 'sectional-door': { base: { view2d: { opacity: 0.5 } } } },
      },
      { id: ALL, title: 'Everything in 3D', maps: ['demo-plant'], mode: '3d' },
    ]) {
      const response = await api(admin.request, 'POST', '/api/views', {
        visibility: 'workspace',
        ...view,
      })
      expect(response.status(), await response.text()).toBe(201)
    }
    await admin.context().close()

    const mqtt = await broker()
    for (const [kind, id, x, y] of DEVICES) {
      const reading =
        kind === 'contact' ? { contact: 'closed' } : kind === 'actuator' ? { position: 0 } : {}
      await mqtt.publishAsync(
        `floormesh/demo-plant/entities/${kind}/${id}`,
        JSON.stringify({ x, y, floor: FLOOR, ...reading }),
        { qos: 1 },
      )
    }
    await mqtt.endAsync()
  })

  test.afterAll(async ({ browser }) => {
    const mqtt = await broker()
    for (const [kind, id] of DEVICES) {
      await mqtt.publishAsync(`floormesh/demo-plant/entities/${kind}/${id}`, '', { qos: 1 })
    }
    await mqtt.endAsync()
    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin', '/')
    for (const view of [VIEW, DOORS, ALL]) await api(admin.request, 'DELETE', `/api/views/${view}`)
    await api(admin.request, 'DELETE', `/api/maps/${MAP}`)
    await admin.context().close()
  })

  test('criterion 1: in 3D, every entity of the demo has a model; the access point’s ring takes its states’ colours, as in 2D', async ({
    page,
    browser,
  }) => {
    const netadmin = await (await browser.newContext()).newPage()
    await signIn(netadmin, 'netadmin', '/')
    const created = await api(netadmin.request, 'POST', '/api/views/network/entities', {
      widget: 'access-point',
      id: AP,
      x: 45,
      y: 27,
      floor: 'A1',
      status: 'offline',
    })
    expect(created.status(), await created.text()).toBe(201)
    try {
      await open(page, 'viewer', ALL)
      const widgets = [
        'access-point',
        'actuator',
        'agv-generic',
        'cabinet',
        'cart',
        'door',
        'door-contact',
        'gate',
        'person',
        'radio-receiver',
        'sectional-door',
        'switch', // inside its cabinet, at its slot
        'window',
      ]
      const seen = await eventually(
        async () => {
          const state = await inspect(page)
          const drawn = new Set(Object.values(state.entities).map(widgetOf))
          return widgets.every((w) => drawn.has(w)) && state.entities[AP] ? state : null
        },
        30_000,
        500,
      )
      const flat = Object.entries(seen.entities).filter(([, d]) => d.flat)
      expect(flat).toEqual([]) // no icon flat on the floor
      for (const [id, drawn] of Object.entries(seen.entities))
        expect(drawn.height, `${id} (${drawn.mesh})`).toBeGreaterThan(0)

      // The access point: a dome with its ring, coloured by the state `offline` as in 2D.
      const ap = seen.entities[AP]!
      expect(ap.mesh).toBe('3d:access-point/fallback')
      expect(ap.parts).toEqual(['body', 'signal'])
      const resolved = (await viewEntities(page.request, ALL)).entities.find((e) => e.id === AP)!
      expect(resolved.widget.parts.signal).toEqual({ color: '#8a8f98', effect: null })
      expect(seen.entities['AP-01']!.z).toBeCloseTo(2.8, 2) // on the ceiling
      await page.click('button[name=mode-2d]')
      await expect
        .poll(async () => (await inspect(page)).entities[AP]?.flat, { timeout: 10_000 })
        .toBe(true)
      expect((await inspect(page)).entities[AP]!.parts).toEqual(['body', 'signal'])
    } finally {
      await api(netadmin.request, 'DELETE', `/api/views/network/entities/${AP}`)
    }
  })

  test('criterion 2: a generator in the studio, its parameters and its preview; a widget using it', async ({
    browser,
  }) => {
    test.setTimeout(180_000)
    const widget = `wallbox-${RUN}`
    const topic = `floormesh/demo-plant/entities/${widget}/${widget}-1`
    const designer = await (
      await browser.newContext({ viewport: { width: 1400, height: 1000 } })
    ).newPage()
    const mqtt = await broker()
    try {
      await signIn(designer, 'designer', '/widgets')
      await designer.getByRole('button', { name: 'New widget' }).click()
      await designer.fill('input[name=new-id]', widget)
      await designer.fill('input[name=new-name]', 'Wall box')
      await designer.fill('input[name=new-kind]', widget)
      await designer.getByRole('button', { name: 'Create' }).click()
      await expect(designer.locator('.notice')).toContainText('created')
      await designer.locator('.actions a', { hasText: 'Edit' }).click()
      await designer.waitForURL(`**/widgets/${widget}/edit`)
      await designer.getByRole('tab', { name: 'Icon & parts' }).click()

      // Every generator installed, with its parameters as a form.
      const installed = (await (
        await api(designer.request, 'GET', '/api/widgets/generators')
      ).json()) as {
        name: string
      }[]
      const choices = await designer
        .locator('select[name=fallback] option')
        .evaluateAll((options) => options.map((o) => (o as HTMLOptionElement).value))
      expect(choices).toEqual(['', ...installed.map((g) => g.name)])
      await designer.selectOption('select[name=fallback]', 'cabinet')
      await expect(designer.locator('input[name=param-units]')).toHaveValue('42')
      await designer.fill('input[name=param-units]', '24')
      await designer.locator('input[name=param-units]').press('Tab')
      await designer.selectOption('select[name=param-mount]', 'wall')
      await designer.uncheck('input[name=param-glass]')
      await expect(designer.locator('select[name=part-door]')).toBeVisible()
      await designer.getByRole('button', { name: 'Save' }).click()
      await expect(designer.locator('.notice')).toHaveText('Saved.')
      await expect(designer.locator('[aria-label="Draft problems"]')).toHaveCount(0)

      // The simulator's preview in 3D: a 24U wall cabinet.
      await designer.getByRole('tab', { name: 'States & events' }).click()
      await designer.click('button[name=sim-3d]')
      const high = PANEL + 24 * UNIT + ROOF
      const preview = await eventually(
        async () => {
          const drawn = (await inspect(designer, '.simulator .stage')).entities.preview
          return drawn && !drawn.flat && Math.abs(drawn.height - high) < 0.01 ? drawn : null
        },
        15_000,
        300,
      )
      expect(preview.mesh).toBe(`3d:${widget}/fallback`)

      // Published: an entity of its kind is drawn with it.
      await designer.getByRole('button', { name: 'Publish' }).click()
      await expect(designer.locator('.notice')).toContainText('Published as version 1')
      await mqtt.publishAsync(topic, JSON.stringify({ x: 20, y: 27 }), { qos: 1 })
      const viewer = await (await browser.newContext()).newPage()
      await open(viewer, 'viewer', ALL)
      const drawn = await eventually(
        async () => {
          const found = (await inspect(viewer)).entities[`${widget}-1`]
          return found?.mesh === `3d:${widget}/fallback` ? found : null
        },
        20_000,
        300,
      )
      expect(drawn.flat).toBe(false)
      expect(drawn.height).toBeCloseTo(high, 2)
    } finally {
      await mqtt.publishAsync(topic, '', { qos: 1 })
      await mqtt.endAsync()
      await api(designer.request, 'DELETE', `/api/widgets/${widget}`)
    }
  })

  test('criterion 3: cabinets as high as their units, on the floor or on a wall, their switches at their slots @smoke', async ({
    page,
    browser,
  }) => {
    await open(page, 'viewer', 'network')
    await to3d(page)
    const stage = page.locator('.live-map .stage')
    const seen = await eventually(
      async () => {
        const state = await inspect(page)
        return ['CAB-A', 'CAB-B', 'SW-A1', 'SW-B1'].every((id) => state.entities[id]) ? state : null
      },
      20_000,
      300,
    )
    const [a, b] = [seen.entities['CAB-A']!, seen.entities['CAB-B']!]
    // CAB-A: 42U on the floor, about 2 m; CAB-B: 12U hung 1.6 m up.
    expect(a.bottom).toBeCloseTo(0, 2)
    expect(a.height).toBeCloseTo(PLINTH + 42 * UNIT + ROOF, 2)
    expect(b.bottom).toBeCloseTo(1.6, 2)
    expect(b.height).toBeCloseTo(1.6 + PANEL + 12 * UNIT + ROOF, 2)
    // Their switches inside them, at their units: SW-A1 at U38, SW-B1 at U8.
    expect(seen.entities['SW-A1']!.z).toBeCloseTo(PLINTH + 37 * UNIT, 3)
    expect(seen.entities['SW-B1']!.z).toBeCloseTo(1.6 + PANEL + 7 * UNIT, 3)
    const poses = await stage.evaluate((el) => {
      const e = (el as unknown as { engine: Engine }).engine
      return [e.drawnPose('CAB-A')!, e.drawnPose('SW-A1')!]
    })
    expect(Math.hypot(poses[0]!.x - poses[1]!.x, poses[0]!.y - poses[1]!.y)).toBeLessThan(0.4)

    // Its popup shows the switch at its slot, on the cabinet's front (clicked again if the
    // camera was still moving).
    // The demo's AGVs entering the danger zone open their popups by themselves, in place of
    // the current one: the cabinet's is looked at by its entity, and opened again if so.
    const popup = page.locator('.entity-popup[data-entity="CAB-A"]')
    const inPopup = async (check: () => Promise<void>) =>
      expect(async () => {
        if ((await popup.count()) === 0) {
          await page.keyboard.press('Escape')
          await page.locator('.side-panel .list li', { hasText: 'CAB-A' }).first().click()
        }
        await check()
      }).toPass({ timeout: 30_000 })
    await inPopup(() =>
      expect(popup.locator('.device[data-device="SW-A1"] > span')).toHaveText('U38', {
        timeout: 3000,
      }),
    )
    await expect(popup.locator('.slot-warnings')).toHaveCount(0)

    // Down to 24 units: lower, its own model; the switch at U38 no longer fits.
    const netadmin = await (await browser.newContext()).newPage()
    await signIn(netadmin, 'netadmin', '/')
    const units = async (value: number) => {
      const response = await api(netadmin.request, 'PATCH', '/api/views/network/entities/CAB-A', {
        attributes: { units: value },
      })
      expect(response.status(), await response.text()).toBe(200)
    }
    try {
      await units(24)
      const lower = await eventually(
        async () => {
          const found = (await inspect(page)).entities['CAB-A']
          return found && /^3d:cabinet\/fallback-[0-9a-f]{16}$/.test(found.mesh ?? '')
            ? found
            : null
        },
        15_000,
        300,
      )
      expect(lower.height).toBeCloseTo(PLINTH + 24 * UNIT + ROOF, 2)
      await inPopup(() =>
        expect(popup.locator('.slot-warnings li')).toHaveText(
          ['SW-A1 does not fit: U38–U38 of 24'],
          { timeout: 3000 },
        ),
      )
    } finally {
      await units(42)
    }
    await expect(popup.locator('.slot-warnings')).toHaveCount(0)
    await expect
      .poll(async () => (await inspect(page)).entities['CAB-A']?.mesh)
      .toBe('3d:cabinet/fallback')
  })

  test('criterion 4: doors, gates and windows cut their walls, with lintels and sills; symbols in 2D, leaves in 3D', async ({
    page,
  }) => {
    await open(page, 'viewer', ALL)
    // The demo: the loading bay, the yard gate, the office's door and windows.
    const demo = await scene(page.request, 'demo-plant', 'A1')
    const openings = [...demo.values()].filter((p) => p.type === 'opening')
    expect(Object.fromEntries(openings.map((p) => [p.id, p.kind]))).toEqual({
      'bay-1': 'sectional_door',
      'gate-west': 'gate',
      'door-office': 'door',
      'win-office-1': 'window',
      'win-office-2': 'window',
    })
    for (const opening of openings) {
      if (opening.kind === 'gate') continue // in the yard's entrance, a gap already
      expect(opening.properties.walls, opening.id).not.toEqual([])
      expect(opening.properties.covered, opening.id).toBeCloseTo(opening.width!, 2) // metres
      expect(wallAt(demo, opening.center!), opening.id).toBeUndefined() // a gap in its wall
      const { lintel } = cut(demo, opening.id)
      expect(lintel?.[0], opening.id).toBeCloseTo(opening.head!)
    }
    expect(cut(demo, 'bay-1').lintel![0]).toBe(4)
    expect(cut(demo, 'win-office-1')).toEqual({ lintel: [2.2, expect.any(Number)], sill: [0, 1] })

    // The hall: the wall pieces beside the door, the lintel up to each wall's top.
    const hall = await scene(page.request, MAP, FLOOR)
    expect(hall.get(DOOR)!.properties.walls).toEqual(['south-wall'])
    expect(wallAt(hall, [4.5, 0])).toBeUndefined()
    expect(wallAt(hall, [3.5, 0])?.id).toMatch(/^south-wall(:\d)?$/)
    expect(wallAt(hall, [5.5, 0])?.id).toMatch(/^south-wall(:\d)?$/)
    expect(cut(hall, DOOR)).toEqual({ lintel: [2.1, 3], sill: undefined })
    expect(cut(hall, BAY)).toEqual({ lintel: [4, 5], sill: undefined })
    expect(cut(hall, WIN)).toEqual({ lintel: [2.2, 3], sill: [0, 1] })

    // Drawn: in 3D their frames and leaves, and the lintels; in 2D their symbols, in the gaps.
    const kinds = { door: 1, gate: 1, sectional_door: 1, window: 2 }
    const in3d = await eventually(
      async () => {
        const state = await inspect(page)
        return Object.keys(state.openings).length === 5 ? state : null
      },
      15_000,
      300,
    )
    expect(in3d.primitives).toMatchObject({ ...kinds, lintel: 4, sill: 2 })
    expect(Object.keys(in3d.openings).sort()).toEqual(openings.map((p) => p.id).sort())
    await page.click('button[name=mode-2d]')
    await expect.poll(async () => (await inspect(page)).mode).toBe('2d')
    const in2d = await inspect(page)
    expect(in2d.primitives).toMatchObject({ ...kinds, sill: 2 })
    expect(in2d.primitives.lintel).toBeUndefined() // a plan is cut below them
    expect(Object.keys(in2d.openings)).toHaveLength(5)
  })

  test('criterion 5: a contact opens a door; a piston opens a sectional door partly; a command not carried out is a fault; a door opened by hand is forced, announced on MQTT', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    await autoOpen(page.context()) // the forced door's popup opens by itself
    const mqtt = await broker()
    const alerts: { topic: string; payload: Record<string, unknown> }[] = []
    mqtt.on('message', (topic, payload) =>
      alerts.push({ topic, payload: JSON.parse(payload.toString()) as Record<string, unknown> }),
    )
    await mqtt.subscribeAsync(`floormesh/demo-plant/doors/${BAY}/#`, { qos: 1 })
    const publish = (kind: string, id: string, reading: Record<string, unknown>) =>
      mqtt.publishAsync(`floormesh/demo-plant/entities/${kind}/${id}`, JSON.stringify(reading), {
        qos: 1,
      })
    const drawn = async (id: string) => (await inspect(page)).openings[id]
    try {
      await open(page, 'viewer', VIEW)
      await reaches(page.request, DOOR, 'closed')
      await reaches(page.request, BAY, 'closed')
      await expect.poll(async () => (await drawn(DOOR))?.openness).toBe(0)

      // The door's contact opens: the door is open at once, its leaf swung, in 3D and 2D.
      const opened = Date.now()
      await publish('contact', DC, { contact: 'open' })
      const door = await reaches(page.request, DOOR, 'open')
      expect(Date.now() - opened).toBeLessThan(2000)
      expect(door.attributes).toMatchObject({ openness: 1, percent: 100, contact: 'open' })
      await expect.poll(async () => (await drawn(DOOR))?.openness).toBe(1)
      await page.click('button[name=mode-2d]')
      await expect.poll(async () => (await inspect(page)).mode).toBe('2d')
      await expect.poll(async () => (await drawn(DOOR))?.openness).toBe(1)
      await to3d(page)

      // Commanded open, the piston halfway: opening; then stopped there: partly open.
      await publish('receiver', RX, { command: 'open' })
      await publish('actuator', BP, { position: 0.5, moving: 'opening' })
      const moving = await reaches(page.request, BAY, 'opening', { openness: 0.5 })
      expect(moving.attributes).toMatchObject({ openness: 0.5, percent: 50, commanded: 'open' })
      expect(moving.widget.states).toContain('moving')
      await expect.poll(async () => (await drawn(BAY))?.openness).toBe(0.5)
      await expect.poll(async () => (await drawn(BAY))?.color).toBe('#378add')
      await publish('receiver', RX, { command: 'stop' })
      await publish('actuator', BP, { position: 0.5, moving: null })
      await publish('contact', BC, { contact: 'open' })
      const partial = await reaches(page.request, BAY, 'partial', { contact: 'open' })
      expect(partial.attributes).toMatchObject({
        openness: 0.5,
        commanded: 'stop',
        contact: 'open',
      })
      await expect.poll(async () => (await drawn(BAY))?.color).toBeNull()

      // Commanded to close, and the piston does not move: a fault once its 3 s are over.
      const commanded = Date.now()
      await publish('receiver', RX, { command: 'close' })
      const fault = await reaches(page.request, BAY, 'fault')
      expect(Date.now() - commanded).toBeGreaterThanOrEqual(2500)
      expect(fault.widget.severity).toBe('warning')
      await expect.poll(async () => (await drawn(BAY))?.color).toBe('#ef9f27')
      const announced = await eventually(
        async () => alerts.find((a) => a.topic.endsWith('/door.fault')),
        10_000,
        200,
      )
      expect(announced.payload).toMatchObject({ event: 'door.fault', door: BAY, status: 'fault' })

      // Closed at last; then its contact opens with no command to: forced, critical.
      await publish('contact', BC, { contact: 'closed' })
      await publish('actuator', BP, { position: 0 })
      await reaches(page.request, BAY, 'closed')
      expect(alerts.filter((a) => a.topic.endsWith('/door.forced'))).toEqual([])
      await publish('contact', BC, { contact: 'open' })
      const forced = await reaches(page.request, BAY, 'forced')
      expect(forced.widget.severity).toBe('critical')
      const alarm = await eventually(
        async () => alerts.find((a) => a.topic.endsWith('/door.forced')),
        10_000,
        200,
      )
      expect(alarm.topic).toBe(`floormesh/demo-plant/doors/${BAY}/door.forced`)
      expect(alarm.payload).toMatchObject({
        event: 'door.forced',
        door: BAY,
        kind: 'sectional_door',
        status: 'forced',
        previous: 'closed',
      })
      // Its widget opens its popup by itself.
      await expect(page.locator('.entity-popup.popup', { hasText: BAY })).toContainText('forced')
      await expect.poll(async () => (await drawn(BAY))?.color).toBe('#e24b4a')
    } finally {
      await publish('contact', BC, { contact: 'closed' })
      await publish('contact', DC, { contact: 'closed' })
      await mqtt.endAsync()
    }
    await reaches(page.request, BAY, 'closed')
  })

  test('criterion 6: in the editor, doors drawn on walls in 2D and in 3D snap onto them and cut them; their devices chosen in the form', async ({
    page,
  }) => {
    test.setTimeout(180_000)
    const [door2, window2] = [`i8-door2-${RUN}`, `i8-win2-${RUN}`]
    const stage = page.locator('.editor-page .stage')
    const at = async ([x, y]: Vec2) => {
      const box = (await stage.boundingBox())!
      const point = await stage.evaluate(
        (el, p) => (el as unknown as { engine: Engine }).engine.screenOf(p[0]!, p[1]!, 0),
        [x, y],
      )
      return { x: box.x + point.x, y: box.y + point.y }
    }
    const clickAt = async (point: Vec2) => {
      const { x, y } = await at(point)
      await page.mouse.click(x, y)
      await page.waitForTimeout(200)
    }
    const saved = () =>
      expect(page.locator('.status')).toHaveText('All changes saved', { timeout: 15_000 })
    const sketch = async () => {
      const response = await page.request.get(`/api/maps/${MAP}/draft/floors/${FLOOR}/sketch`, {
        headers: HEADERS,
      })
      const features = ((await response.json()) as { features: Feature[] }).features
      return new Map(features.map((f) => [f.properties.id, f]))
    }
    const rename = async (id: string) => {
      await page.fill('input[name=prop-id]', id)
      await page.locator('input[name=prop-id]').press('Enter')
      await page.locator('input[name=prop-id]').blur()
      await saved()
    }
    const near = (p: Vec2, q: Vec2) => Math.hypot(p[0] - q[0], p[1] - q[1]) < 0.06
    /** The line tool, drawing as `preset` (keys typed in fields are not shortcuts). */
    const drawAs = async (preset: string) => {
      await expect(
        page.getByRole('toolbar', { name: 'Tools' }).getByRole('button').first(),
      ).toBeEnabled() // keys reach the tools once the editor is up
      await page.keyboard.press('l')
      await page.selectOption('select[name=preset]', preset)
      await page.locator('select[name=preset]').blur()
    }

    page.on('dialog', (dialog) => void dialog.accept())
    await signIn(page, 'editor', `/maps/${MAP}/edit/${FLOOR}`)
    await expect(stage.locator('canvas')).toBeVisible()
    await saved()

    // In 2D: a door drawn a little off the south wall lands on its line.
    await drawAs('doors')
    await clickAt([8, 0.08])
    await clickAt([9, 0.08])
    await page.keyboard.press('Enter')
    await saved()
    await rename(door2)
    let drawn = (await sketch()).get(door2)!
    expect(drawn.properties).toMatchObject({ layer: 'openings', generator: 'door' })
    const [p0, p1] = drawn.geometry.coordinates as [Vec2, Vec2]
    expect(p0[1]).toBeCloseTo(0, 3)
    expect(p1[1]).toBeCloseTo(0, 3)
    expect(near(p0, [8, 0]) && near(p1, [9, 0])).toBe(true)

    // Its contact, among the live entities of the map's views.
    await expect(page.locator(`datalist#entity-ids option[value="${DC}"]`)).toHaveCount(1)
    await page.fill('input[name=prop-source-contact]', DC)
    await page.locator('input[name=prop-source-contact]').blur()
    await saved()
    expect((await sketch()).get(door2)!.properties.sources).toBe(`contact:${DC}`)

    // Flipped, it opens inwards; undone, outwards again.
    await page.click('button[name=flip-opening]')
    await saved()
    drawn = (await sketch()).get(door2)!
    expect(drawn.geometry.coordinates).toEqual([p1, p0])
    await page.keyboard.press('Control+z')
    await saved()
    expect((await sketch()).get(door2)!.geometry.coordinates).toEqual([p0, p1])

    // In 3D: a window drawn on the floor by the north wall, from inside the hall.
    await to3d(page)
    await page.waitForTimeout(1200)
    await stage.evaluate((el) =>
      (el as unknown as { engine: Engine }).engine.setCamera3D({
        position: [15, 2, 14],
        target: [15, 9, 0],
        fov: 45,
      }),
    )
    await page.waitForTimeout(300)
    await drawAs('windows')
    await clickAt([16, 9.92])
    await clickAt([14, 9.92])
    await page.keyboard.press('Enter')
    await saved()
    await rename(window2)
    const [w0, w1] = (await sketch()).get(window2)!.geometry.coordinates as [Vec2, Vec2]
    expect(w0[1]).toBeCloseTo(10, 3)
    expect(w1[1]).toBeCloseTo(10, 3)
    expect(near(w0, [16, 10]) && near(w1, [14, 10])).toBe(true)

    // Published: both cut their walls, and the new door is live, open or closed with its contact.
    await page.getByRole('button', { name: 'Publish' }).click()
    await page.waitForURL(`**/maps/${MAP}`)
    const hall = await scene(page.request, MAP, FLOOR)
    expect(hall.get(door2)!.properties.walls).toEqual(['south-wall'])
    expect(wallAt(hall, [8.5, 0])).toBeUndefined()
    expect(cut(hall, door2)).toEqual({ lintel: [2.1, 3], sill: undefined })
    expect(wallAt(hall, [15, 10])).toBeUndefined()
    expect(cut(hall, window2)).toEqual({ lintel: [2.2, 3], sill: [0, 1] })
    const live = await eventually(async () => entity(page.request, door2), 10_000, 300)
    expect(live.kind).toBe('door')
    expect(live.status).toBe((await entity(page.request, DOOR))!.status)
  })

  test('criterion 7: openings obey filters and overrides; a view without their devices shows their state, not the devices @smoke', async ({
    page,
  }) => {
    const frames: string[] = []
    page.on('websocket', (socket) =>
      socket.on('framereceived', ({ payload }) => frames.push(String(payload))),
    )
    await open(page, 'viewer', DOORS)
    const shown = (await viewEntities(page.request, DOORS)).entities as Resolved[]
    expect(new Set(shown.map((e) => e.kind))).toEqual(new Set(['door', 'sectional_door', 'window']))
    const bay = shown.find((e) => e.id === BAY)!
    expect(bay.status).toBe('closed')
    expect(bay.attributes).toMatchObject({
      openness: 0,
      percent: 0,
      contact: 'closed',
      position: 0,
    })
    expect(bay.widget.view2d.opacity).toBe(0.5) // the view's override
    await expect.poll(async () => (await inspect(page)).openings[BAY]?.openness).toBe(0)

    // Its devices are never sent: neither as entities, nor as ids of the door's.
    const devices = DEVICES.map(([, id]) => id)
    for (const device of devices) {
      expect(JSON.stringify(shown)).not.toContain(device)
      expect(frames.filter((f) => f.includes(device))).toEqual([])
    }
    expect(frames.some((f) => f.includes(BAY))).toBe(true)

    // A view of other kinds has no openings.
    const agvs = await viewEntities(page.request, 'logistics-agv')
    expect(
      agvs.entities.filter((e) => ['door', 'gate', 'sectional_door', 'window'].includes(e.kind)),
    ).toEqual([])
  })
})
