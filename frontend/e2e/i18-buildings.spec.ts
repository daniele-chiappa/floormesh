/**
 * Iteration 18, buildings drawn by their walls (ADR-0062): a building drawn with the Wall
 * tool on a new map, a partition parting it into two rooms worked out by the server, a door
 * placed on the partition, a second building beside it, the first moved as one, the two
 * buildings' floors united into a zone where AGVs go; published, a view keeps to one room,
 * and an AGV entering it enters the room and the zone of use (`zone.entered`).
 *
 * Covered elsewhere: joins of every shape against the server's (criterion 2,
 * tests/mapping/test_walls.py and the shared vectors), typed lengths and the thickness
 * asked at each segment (3, wall-tool.spec.ts), stable room ids and areas (4,
 * test_buildings.py), nodes and walls at a T following (5, network.spec.ts), a door typed
 * 0.50 m from a corner and kept on its wall (6, hosting.spec.ts and openings.json),
 * folding and pocket doors (6, openings.spec.ts), the checks (9, test_checks.py), double
 * lines (10, double-lines.json and test_mcp_editing.py), agents doing it all (11,
 * test_mcp_editing.py), timings (12, scripts/bench and docs/performance.md).
 */
import { expect, test, type Page } from '@playwright/test'

import {
  api,
  broker,
  closeContextsAfterEach,
  eventually,
  RUN,
  signIn,
  viewEntities,
} from './support'

closeContextsAfterEach()

const SLUG = `i18-${RUN}`
const FLOOR = `B18-${RUN}`
const VIEW = `i18-${RUN}`

interface Item {
  id: string
  geometry: { type: string; coordinates: number[][] | number[][][] }
  properties: Record<string, unknown>
}

/** The editor's stage: a site point on the screen, and the editor's document. */
function editorOf(page: Page) {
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
  const click = async (p: [number, number]) => {
    const s = await at(p)
    await page.mouse.click(s.x, s.y)
  }
  const items = () =>
    stage.evaluate((el) => {
      const d = (
        el as unknown as {
          editor: { document: { ids(): string[]; get(id: string): unknown } }
        }
      ).editor.document
      return d.ids().map((id) => d.get(id)) as Item[]
    })
  const select = (ids: string[]) =>
    stage.evaluate(
      (el, chosen) =>
        (
          el as unknown as { editor: { selection: { set(ids: string[]): void } } }
        ).editor.selection.set(chosen),
      ids,
    )
  return { stage, at, click, items, select }
}

/** A building's rooms. */
const rooms = (items: Item[], building: string) =>
  items.filter((i) => i.properties.type === 'room' && i.properties.building === building)

/** A wall drawn with the Wall tool, closed on its first point: a building. */
async function drawBuilding(
  page: Page,
  editor: ReturnType<typeof editorOf>,
  corners: [number, number][],
) {
  await page.click('.tools button[title="Wall (W)"]')
  await page.locator('section.wall').waitFor()
  await page.selectOption('select[name=wall-side]', 'inside') // the panel keeps the last one
  for (const p of [...corners, corners[0]!]) await editor.click(p)
}

test('iteration 18 criteria 3, 4, 5, 6, 7 and 8: a building drawn by its walls, its rooms, a door, moved, united into an AGV zone, published and entered @smoke', async ({
  page,
}) => {
  test.setTimeout(240_000)
  page.on('dialog', (dialog) => void dialog.accept())
  await signIn(page, 'admin', '/maps')
  const made = await api(page.request, 'POST', '/api/maps', { slug: SLUG, title: 'Buildings' })
  expect(made.status(), await made.text()).toBe(201)
  const manifest = `site: ${SLUG}\ntitle: Buildings\nfloors:\n  - id: ${FLOOR}\n    elevation: 0\n    height: 4\n    sources:\n      - file: sketch/${FLOOR}.geojson\n`
  const saved = await page.request.put(`/api/maps/${SLUG}/draft/manifest`, {
    headers: { 'X-FloorMesh-Request': '1', 'content-type': 'application/yaml' },
    data: manifest,
  })
  expect(saved.ok(), await saved.text()).toBeTruthy()
  const ground = {
    type: 'Feature',
    geometry: {
      type: 'Polygon',
      coordinates: [
        [
          [0, 0],
          [40, 0],
          [40, 25],
          [0, 25],
          [0, 0],
        ],
      ],
    },
    properties: { layer: 'floor', generator: 'floor', id: 'ground' },
  }
  const sketch = await page.request.put(`/api/maps/${SLUG}/draft/floors/${FLOOR}/sketch`, {
    headers: { 'X-FloorMesh-Request': '1' },
    data: { type: 'FeatureCollection', features: [ground] },
  })
  expect(sketch.ok(), await sketch.text()).toBeTruthy()
  const mqtt = await broker()
  const agv = `e2e-i18-${RUN}`
  const topic = `floormesh/demo-plant/entities/agv/${agv}`
  try {
    await page.goto(`/maps/${SLUG}/edit/${FLOOR}`)
    const editor = editorOf(page)
    await editor.stage.locator('canvas').first().waitFor()
    await expect(page.locator('.editor-page .status')).toHaveAttribute('data-state', 'saved', {
      timeout: 60_000,
    })

    // A wall closed on its first point is a building, with its room.
    await drawBuilding(page, editor, [
      [4, 4],
      [16, 4],
      [16, 12],
      [4, 12],
    ])
    const building = await eventually(
      async () => (await editor.items()).find((i) => i.properties.generator === 'building'),
      10_000,
      100,
    )
    expect(building.properties).toMatchObject({ number: '1' })
    // No name: the editor names it by its number. Absent as the editor made it, or null once
    // the server has written the item back (the sketch's optional name).
    expect(building.properties.name ?? null).toBeNull()
    await expect
      .poll(async () => rooms(await editor.items(), building.id).length, { timeout: 10_000 })
      .toBe(1)

    // A partition from wall to wall parts it: two rooms, worked out by the server.
    await page.keyboard.press('Escape')
    await page.click('.tools button[title="Wall (W)"]')
    await page.selectOption('select[name=wall-side]', 'centre')
    await editor.click([13, 4])
    await editor.click([13, 12])
    const parted = Date.now()
    await page.keyboard.press('Enter')
    await expect
      .poll(async () => rooms(await editor.items(), building.id).length, { timeout: 10_000 })
      .toBe(2)
    test.info().annotations.push({
      type: 'rooms after the partition',
      description: `${Date.now() - parted} ms`,
    })
    const before = rooms(await editor.items(), building.id)
    expect(before.map((r) => r.properties.number).sort()).toEqual(['1.01', '1.02'])
    const partition = (await editor.items()).find(
      (i) => i.properties.generator === 'wall' && i.geometry.type === 'LineString',
    )!

    // A door on the partition, clicked on its axis away from its middle (where its length is
    // written while it is selected): it names its wall.
    await page.keyboard.press('Escape')
    await editor.select([])
    await page.click('.tools button[title="Door or window (D)"]')
    await page.locator('section.opening').waitFor()
    const door = await editor.at([13, 6])
    await page.mouse.move(door.x, door.y)
    await page.mouse.click(door.x, door.y)
    const opening = await eventually(
      async () => (await editor.items()).find((i) => i.properties.generator === 'door'),
      5_000,
      100,
    )
    expect(opening.properties.wall).toBe(partition.id)

    // A second building, its outer face 0.40 m from the first's once that is moved.
    await page.keyboard.press('Escape')
    await drawBuilding(page, editor, [
      [18.4, 4],
      [26, 4],
      [26, 12],
      [18.4, 12],
    ])
    const second = await eventually(
      async () =>
        (await editor.items()).find(
          (i) => i.properties.generator === 'building' && i.id !== building.id,
        ),
      10_000,
      100,
    )
    expect(second.properties).toMatchObject({ number: '2' })

    // The building moved as one, from its properties: walls, rooms and door with it.
    await page.keyboard.press('Escape')
    await page.click('.tools button[title="Select (V)"]')
    await editor.select([before[0]!.id])
    await page.keyboard.press('b')
    await page.fill('input[name=building-dx]', '2')
    await page.click('button[name=move-building]')
    await expect
      .poll(
        async () =>
          (await editor.items()).find((i) => i.id === opening.id)!.geometry.coordinates[0],
      )
      .toEqual([
        expect.closeTo((opening.geometry.coordinates[0]![0] as number) + 2, 4),
        expect.closeTo(opening.geometry.coordinates[0]![1] as number, 4),
      ])
    await page.waitForTimeout(1500) // the rooms worked out again
    const after = rooms(await editor.items(), building.id)
    expect(after.map((r) => r.id).sort()).toEqual(before.map((r) => r.id).sort()) // the same ids

    // The two buildings' floors united into one zone where AGVs go, the walls between them
    // bridged (up to 0.50 m by default).
    await editor.select([building.id, second.id])
    await page.fill('input[name=union-use]', 'agv')
    await page.fill('input[name=union-name]', 'AGV route')
    await page.click('button[name=make-union-zone]')
    const zones = await eventually(
      async () => {
        const found = (await editor.items()).filter((i) => i.properties.type === 'agv')
        return found.length ? found : null
      },
      10_000,
      200,
    )
    expect(zones).toHaveLength(1)
    const zone = zones[0]!
    expect(zone.properties.name).toBe('AGV route')

    // Published: a view keeps to the right room; an AGV entering it enters the room and
    // the zone where AGVs go.
    await expect(page.locator('.editor-page .status')).toHaveAttribute('data-state', 'saved', {
      timeout: 30_000,
    })
    await page.getByRole('button', { name: 'Publish' }).click()
    await expect(page.getByText('Published.')).toBeVisible({ timeout: 60_000 })
    const right = after.find((r) => r.properties.number === '1.02') ?? after[0]!
    const view = await api(page.request, 'POST', '/api/views', {
      id: VIEW,
      title: 'One room',
      maps: [SLUG],
      visibility: 'workspace',
      filters: { zones: [right.id] },
    })
    expect(view.status(), await view.text()).toBe(201)
    const ring = right.geometry.coordinates[0] as number[][]
    const inside = [
      ring.reduce((sum, p) => sum + p[0]!, 0) / ring.length,
      ring.reduce((sum, p) => sum + p[1]!, 0) / ring.length,
    ]
    const since = Date.now()
    await mqtt.publishAsync(topic, JSON.stringify({ x: 1, y: 1, floor: FLOOR, status: 'moving' }), {
      qos: 1,
    })
    await page.waitForTimeout(1000)
    expect((await viewEntities(page.request, VIEW)).entities.map((e) => e.id)).not.toContain(agv)
    await mqtt.publishAsync(topic, JSON.stringify({ x: inside[0], y: inside[1], floor: FLOOR }), {
      qos: 1,
    })
    await expect
      .poll(async () => (await viewEntities(page.request, VIEW)).entities.map((e) => e.id), {
        timeout: 15_000,
      })
      .toContain(agv)
    const entered = await eventually(
      async () => {
        const query = new URLSearchParams({
          from: new Date(since - 1000).toISOString(),
          type: 'zone.entered',
        })
        const found = await page.request.get(`/api/views/${VIEW}/events?${query}`)
        const events = (
          (await found.json()) as {
            events: {
              entity_id: string | null
              subject: string | null
              data: Record<string, unknown>
            }[]
          }
        ).events
        const ours = JSON.stringify(events.filter((e) => e.entity_id === agv))
        return ours.includes(right.id) && ours.includes(zone.id) ? ours : null
      },
      20_000,
      500,
    )
    expect(entered).toContain(right.id)
  } finally {
    await mqtt.publishAsync(topic, '', { qos: 1 })
    await mqtt.endAsync()
    await api(page.request, 'DELETE', `/api/views/${VIEW}`)
    await api(page.request, 'DELETE', `/api/maps/${SLUG}`)
  }
})
