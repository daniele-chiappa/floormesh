// The buildings bench in 3D (iteration 19): the building of `buildings.py`, 32 × 32 rooms of
// 3 m and about 2,100 wall runs, published and seen in a view in 3D with its walls cut down
// where the camera looks in, then in the map editor in 3D, the camera orbiting it once in
// `--seconds` (10), moved every frame. It measures frames per second and frame times, the
// objects drawn (about the draw calls) and the walls' meshes, and how long cutting the walls
// down again takes (`inspect().walls`), on a second orbit.
//
// With `--floors` (1) the building is on as many floors, 4 m apart, every floor shown; with
// `--verticals` too, 20 stairs between them and 4 elevators from the ground floor to the top
// (iteration 20, ADR-0064; `--stairs`, `--elevators` say how many): run it with and without
// to compare the objects drawn, counted by floor too (`by_floor`).
//
// With `--before` (another build of the client, say 0.11.0's on another port) the building
// is seen in both from one camera, every floor shown, and the pixels that differ are counted
// (iteration 21). With `--maps` (published maps, say `demo-plant`) it also orbits each in a
// view in 3D, its walls whole, in both clients: frames, objects, and the pixels that differ
// from one camera, with shadows and without. Screenshots stay in memory: nothing is written
// to disk.
//
// A Playwright browser server runs the pages (`--browser`, or PW_TEST_CONNECT_WS_ENDPOINT as
// for the acceptance tests). WebGPU needs a secure context: a browser with a GPU on the same
// host opens the application as `http://localhost:5173` (`--app`, the default):
//
//   docker compose run --rm -T tools bash -c 'cd frontend && NODE_PATH=node_modules \
//     node ../scripts/bench/buildings-3d.cjs --browser ws://<gpu host>:4002/ \
//     --maps demo-plant --before http://localhost:5174'
//
// See docs/performance.md.

const { chromium } = require('playwright')

function option(name, fallback) {
  const at = process.argv.indexOf(`--${name}`)
  return at > 0 ? process.argv[at + 1] : fallback
}
const flag = (name) => process.argv.includes(`--${name}`)

const browserUrl = option('browser', process.env.PW_TEST_CONNECT_WS_ENDPOINT)
if (!browserUrl) {
  console.error('--browser ws://<host>:<port>/: the Playwright browser server to run the page')
  process.exit(2)
}
const app = option('app', 'http://localhost:5173')
const before = option('before', null)
const maps = (option('maps', '') || '').split(',').filter(Boolean)
const N = Number(option('rooms', '32'))
const SECONDS = Number(option('seconds', '10'))
const FLOORS = Number(option('floors', '1'))
const VERTICALS = flag('verticals')
const STAIRS = Number(option('stairs', '20'))
const ELEVATORS = Number(option('elevators', '4'))
const ROOM = 3
const STOREY = 4
const HEADERS = { 'X-FloorMesh-Request': '1' }
const VIEWPORT = { width: 1600, height: 900 }

/** The building of `buildings.py`, its rooms drawn as the editor works them out. */
function grid(prefix) {
  const size = N * ROOM
  const ring = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
  const feature = (geometry, properties) => ({ type: 'Feature', geometry, properties })
  const polygon = (r) => ({ type: 'Polygon', coordinates: [r] })
  const features = [
    feature(polygon(ring(-10, -10, size + 10, size + 10)), { layer: 'floor', generator: 'floor', id: `${prefix}-ground` }),
    feature(polygon(ring(0, 0, size, size)), { layer: 'buildings', generator: 'building', id: `${prefix}-b`, number: '1' }),
    feature(polygon(ring(0, 0, size, size)), { layer: 'walls', generator: 'wall', id: 'o', building: `${prefix}-b`, thickness: 0.3, side: 'inside' }),
  ]
  for (let i = 1; i < N; i++) {
    const x = ROOM * i
    const wall = (id, coordinates) =>
      feature({ type: 'LineString', coordinates }, { layer: 'walls', generator: 'wall', id, building: `${prefix}-b`, thickness: 0.1 })
    features.push(wall(`x${i}`, [[x, 0], [x, size]]), wall(`y${i}`, [[0, x], [size, x]]))
  }
  // The rooms between them, numbered as the editor numbers them.
  const inner = (k) => [k === 0 ? 0.3 : k * ROOM + 0.05, k === N - 1 ? size - 0.3 : (k + 1) * ROOM - 0.05]
  for (let i = 0; i < N; i++)
    for (let j = 0; j < N; j++) {
      const [[x0, x1], [y0, y1]] = [inner(i), inner(j)]
      const number = String(i * N + j + 1).padStart(4, '0')
      features.push(
        feature(polygon(ring(x0, y0, x1, y1)), {
          layer: 'rooms', generator: 'zone', type: 'room', id: `${prefix}-room-${number}`,
          building: `${prefix}-b`, number: `1.${number}`,
        }),
      )
    }
  return { type: 'FeatureCollection', features }
}

/**
 * The stairs and elevators drawn on floor `k` of `floors`: `--stairs` shared out between the
 * floors with one above, set apart from each other floor's, and `--elevators` from the ground
 * floor to the top, in rooms of their own.
 */
function verticals(k, floors) {
  const feature = (geometry, properties) => ({ type: 'Feature', geometry, properties })
  const features = []
  const pairs = floors.length - 1
  if (k < pairs) {
    const count = Math.floor(STAIRS / pairs) + (k < STAIRS % pairs ? 1 : 0)
    for (let i = 0; i < count; i++) {
      // Along a column of rooms, every fourth column, each floor a row further on.
      const x = ROOM * (4 * (i % (N / 4)) + 1) + 1.5
      const y = ROOM * (2 + 3 * k + 8 * Math.floor(i / (N / 4)))
      features.push(
        feature(
          { type: 'LineString', coordinates: [[x, y], [x, y + 6.3]] },
          { layer: 'stairs', generator: 'stairs', id: `st-${k}-${i}`, to: floors[k + 1] },
        ),
      )
    }
  }
  if (k === 0)
    for (let i = 0; i < ELEVATORS; i++) {
      const [x, y] = [ROOM * (8 * (i % 4) + 3) + 0.5, ROOM * (N - 2 - 3 * Math.floor(i / 4)) + 0.5]
      const ring = [[x, y], [x + 2, y], [x + 2, y + 2], [x, y + 2], [x, y]]
      features.push(
        feature(
          { type: 'Polygon', coordinates: [ring] },
          { layer: 'elevators', generator: 'elevator', id: `lift-${i}`, to: floors[floors.length - 1] },
        ),
      )
    }
  return features
}

async function signIn(page) {
  await page.goto('/login?next=%2Fmaps')
  await page.fill('input[name=identifier]', option('user', 'admin'))
  await page.fill('input[name=password]', option('password', 'segreta'))
  await page.click('button[type=submit]')
  await page.waitForURL((u) => u.pathname === '/maps')
}

async function ok(response, what) {
  if (!response.ok()) throw new Error(`${what}: ${response.status()} ${await response.text()}`)
  return response
}

/** The stage of a page once its engine has loaded the floor (walls, if it has any). */
async function stageOf(page, selector) {
  const stage = page.locator(selector)
  await stage.locator('canvas').first().waitFor({ timeout: 120000 })
  await stage.evaluate(
    (el) =>
      new Promise((resolve, reject) => {
        const started = performance.now()
        const tick = () => {
          const engine = el.engine
          if (engine && engine.floorScenes?.size) resolve()
          else if (performance.now() - started > 120000) reject(new Error('no floor drawn'))
          else setTimeout(tick, 200)
        }
        tick()
      }),
  )
  return stage
}

/**
 * One orbit of the camera round `center` in `seconds`, moved every frame: frames per second
 * and frame times; with `sample`, the walls each frame instead (cuts, runs down), which costs
 * frames of its own.
 */
function orbit(stage, { center, radius, height, seconds, sample }) {
  return stage.evaluate(
    (el, { center, radius, height, seconds, sample }) =>
      new Promise((resolve) => {
        const engine = el.engine
        const times = []
        const cuts = new Map()
        let down = 0
        let last = performance.now()
        const start = last
        const place = (elapsed) => {
          const a = (2 * Math.PI * elapsed) / (seconds * 1000)
          engine.setCamera3D({
            position: [center[0] + radius * Math.cos(a), center[1] + radius * Math.sin(a), height],
            target: [center[0], center[1], 1.5],
            fov: 45,
          })
        }
        place(0)
        const off = engine.on('frame', () => {
          const now = performance.now()
          times.push(now - last)
          last = now
          if (sample) {
            const walls = engine.inspect().walls
            cuts.set(walls.cuts, walls.cutMs)
            down = Math.max(down, walls.down.length)
          }
          if (now - start >= seconds * 1000) {
            off()
            const sorted = [...times.slice(1)].sort((a, b) => a - b)
            const at = (values, q) => values[Math.min(values.length - 1, Math.round(q * (values.length - 1)))]
            const round = (v) => Math.round(v * 100) / 100
            const result = {
              fps: round((times.length / (now - start)) * 1000),
              frame_p50_ms: round(at(sorted, 0.5)),
              frame_p95_ms: round(at(sorted, 0.95)),
              frame_max_ms: round(sorted[sorted.length - 1]),
            }
            if (sample) {
              const ms = [...cuts.values()].sort((a, b) => a - b)
              Object.assign(result, {
                cuts: ms.length,
                cut_p50_ms: round(at(ms, 0.5)),
                cut_p95_ms: round(at(ms, 0.95)),
                cut_max_ms: round(ms[ms.length - 1]),
                runs_down_max: down,
              })
            }
            resolve(result)
          } else place(now - start)
        })
      }),
    { center, radius, height, seconds, sample },
  )
}

/** What the stage draws: objects (about the draw calls), the most of them by the kind of
 * what they draw, and its walls if it says. */
function drawn(stage) {
  return stage.evaluate((el) => {
    const engine = el.engine
    let objects = 0
    const kinds = {}
    const floors = {}
    engine.scene.traverseVisible((o) => {
      if (!(o.isMesh || o.isLine || o.isPoints || o.isSprite)) return
      objects++
      let at = o
      while (at && !at.userData?.kind) at = at.parent
      const kind = at?.userData?.kind ?? 'other'
      kinds[kind] = (kinds[kind] ?? 0) + 1
      // A floor's primitives are its layer's group, `floor:<id>` right under the scene; the
      // rest is the view's.
      let up = o
      while (up && up.parent && up.parent !== engine.scene) up = up.parent
      const floor = up?.name?.startsWith('floor:') ? up.name.slice('floor:'.length) : 'other'
      floors[floor] = (floors[floor] ?? 0) + 1
    })
    const most = Object.fromEntries(
      Object.entries(kinds)
        .sort((a, b) => b[1] - a[1])
        .slice(0, 4),
    )
    const walls = typeof engine.inspect === 'function' ? engine.inspect().walls : undefined
    return {
      objects,
      by_kind: most,
      by_floor: floors,
      ...(walls ? { wall_runs: walls.runs, wall_meshes: walls.meshes } : {}),
    }
  })
}

/** The building in a view and in the editor; in a view of the other client too, if any. */
async function building(page, other) {
  const slug = `bench-3d-${Date.now().toString(36)}`
  const floors = Array.from({ length: FLOORS }, (_, k) => `${slug}-F${k}`)
  const floor = floors[0]
  const result = { floors: FLOORS, verticals: VERTICALS && { stairs: STAIRS, elevators: ELEVATORS } }
  await ok(await page.request.post('/api/maps', { headers: HEADERS, data: { slug, title: 'Buildings 3D bench', visibility: 'private' } }), 'map')
  try {
    const manifest =
      `site: ${slug}\ntitle: Buildings 3D bench\nfloors:\n` +
      floors
        .map((f, k) => `  - id: ${f}\n    elevation: ${k * STOREY}\n    height: ${STOREY}\n    sources:\n      - file: sketch/${f}.geojson\n`)
        .join('')
    await ok(await page.request.put(`/api/maps/${slug}/draft/manifest`, { headers: { ...HEADERS, 'content-type': 'application/yaml' }, data: manifest }), 'manifest')
    for (const [k, f] of floors.entries()) {
      const sketch = grid(k ? `${slug}-${k}` : slug)
      if (VERTICALS) sketch.features.push(...verticals(k, floors))
      await ok(await page.request.put(`/api/maps/${slug}/draft/floors/${f}/sketch`, { headers: HEADERS, data: sketch }), 'sketch')
    }
    let started = Date.now()
    await ok(await page.request.post(`/api/maps/${slug}/publish`, { headers: HEADERS, timeout: 300000 }), 'publish')
    result.publish_s = Math.round((Date.now() - started) / 100) / 10
    const view = { id: slug, title: 'Buildings 3D bench', maps: [slug], mode: '3d', walls: { mode: 'cut' } }
    await ok(await page.request.post('/api/views', { headers: HEADERS, data: view }), 'view')
    const size = N * ROOM
    const path = { center: [size / 2, size / 2], radius: size * 0.75, height: size * 0.45 + FLOORS * STOREY, seconds: SECONDS }
    try {
      started = Date.now()
      await page.goto(`/v/${slug}`)
      let stage = await stageOf(page, '.stage >> nth=0')
      if (FLOORS > 1) {
        await everyFloor(page, stage, floors[FLOORS - 1])
        result.flights = await stage.evaluate((el) => el.engine.inspect().flights)
      }
      result.view_ready_s = Math.round((Date.now() - started) / 100) / 10
      await page.waitForTimeout(2000)
      result.view = { ...(await drawn(stage)), ...(await orbit(stage, path)) }
      result.view_cuts = await orbit(stage, { ...path, sample: true })
      if (other) {
        await other.goto(`/v/${slug}`)
        const there = await stageOf(other, '.stage >> nth=0')
        if (FLOORS > 1) await everyFloor(other, there, floors[FLOORS - 1])
        await other.waitForTimeout(2000)
        result.view_before = { ...(await drawn(there)), ...(await orbit(there, path)) }
        // The same picture in both: every floor, from the south-west, its walls cut down.
        const camera = { center: [size / 2, size / 2], radius: size * 0.75, height: size * 0.45 + FLOORS * STOREY }
        const shot = { floor: floors[FLOORS - 1], all: FLOORS > 1, camera, angle: -0.75 * Math.PI }
        Object.assign(result, await samePicture([page, other], `/v/${slug}`, shot))
      }

      await page.goto(`/maps/${slug}/edit/${floor}`)
      stage = await stageOf(page, '.editor-page .stage')
      await page.locator('.status', { hasText: 'All changes saved' }).waitFor({ timeout: 120000 })
      await page.click('button[name=mode-3d]')
      await page.waitForTimeout(3000)
      result.editor = { ...(await drawn(stage)), ...(await orbit(stage, path)) }
      result.editor_cuts = await orbit(stage, { ...path, sample: true })
    } finally {
      await page.request.delete(`/api/views/${slug}`, { headers: HEADERS })
    }
  } finally {
    await ok(await page.request.delete(`/api/maps/${slug}`, { headers: HEADERS }), 'delete')
  }
  return result
}

/** The pixels of two screenshots that differ (any channel by more than `tolerance`). */
function differing(page, a, b, tolerance = 16) {
  return page.evaluate(
    async ({ a, b, tolerance }) => {
      const pixels = async (data) => {
        const image = new Image()
        image.src = `data:image/png;base64,${data}`
        await image.decode()
        const canvas = document.createElement('canvas')
        canvas.width = image.width
        canvas.height = image.height
        const context = canvas.getContext('2d')
        context.drawImage(image, 0, 0)
        return context.getImageData(0, 0, image.width, image.height)
      }
      const [x, y] = [await pixels(a), await pixels(b)]
      if (x.width !== y.width || x.height !== y.height) return { differing: null, of: null }
      let count = 0
      for (let i = 0; i < x.data.length; i += 4) {
        const d = Math.max(
          Math.abs(x.data[i] - y.data[i]),
          Math.abs(x.data[i + 1] - y.data[i + 1]),
          Math.abs(x.data[i + 2] - y.data[i + 2]),
        )
        if (d > tolerance) count++
      }
      const of = x.width * x.height
      return { differing: count, of, share_pct: Math.round((count / of) * 10000) / 100 }
    },
    { a: a.toString('base64'), b: b.toString('base64'), tolerance },
  )
}

/** A view showing every floor, from `top` down, once each is drawn. */
async function everyFloor(page, stage, top) {
  await page.selectOption('.toolbar label.floor select', top)
  await stage.evaluate((el) => el.engine.setFloorDisplay('all'))
  await stage.evaluate(
    (el, n) =>
      new Promise((resolve) => {
        const tick = () => (el.engine.inspect().floorsDrawn.length >= n ? resolve() : setTimeout(tick, 200))
        tick()
      }),
    FLOORS,
  )
}

/**
 * A view in each client, from one camera (`center`, `radius` away at `angle`, `height` up),
 * the floor `floor` shown (every floor with `all`): screenshots with shadows and without,
 * and the pixels that differ.
 */
async function samePicture(pages, url, { floor, all, camera, angle = -Math.PI / 2 }) {
  const shots = []
  const flat = []
  for (const page of pages) {
    await page.goto(url)
    const stage = await stageOf(page, '.stage >> nth=0')
    await page.waitForTimeout(2000) // the camera's first move over
    if (all) {
      await everyFloor(page, stage, floor)
    } else {
      await stage.evaluate((el) => el.engine.setFloorDisplay('current'))
    }
    // The map alone: toolbars differ from release to release.
    await page.addStyleTag({ content: '.toolbar { visibility: hidden !important; }' })
    await stage.evaluate(
      (el, { c, angle }) =>
        el.engine.setCamera3D({
          position: [c.center[0] + c.radius * Math.cos(angle), c.center[1] + c.radius * Math.sin(angle), c.height],
          target: [c.center[0], c.center[1], 0],
          fov: 45,
        }),
      { c: camera, angle },
    )
    await stage.evaluate((el) => el.engine.setShadows(true))
    await page.waitForTimeout(3000) // walls cut down where it looks, and gone down
    shots.push(await stage.screenshot())
    await stage.evaluate((el) => el.engine.setShadows(false))
    await page.waitForTimeout(1000)
    flat.push(await stage.screenshot())
  }
  return {
    pixels_with_shadows: await differing(pages[0], shots[0], shots[1]),
    pixels: await differing(pages[0], flat[0], flat[1]),
  }
}

/** A published map in a view in 3D, its walls whole, in each client: the same camera. */
async function parity(pages, map) {
  const [current] = pages
  const view = `bench-3d-${map}-${Date.now().toString(36)}`
  // No entity: those moving would differ between the two screenshots.
  const spec = {
    id: view, title: 'Buildings 3D bench', maps: [map], mode: '3d', walls: { mode: 'high' },
    filters: { kinds: ['bench-nothing'] },
  }
  await ok(await current.page.request.post('/api/views', { headers: HEADERS, data: spec }), 'view')
  const result = {}
  try {
    // Looking at the floor obliquely from the south, as far as its bounds ask.
    await current.page.goto(`/v/${view}`)
    const first = await stageOf(current.page, '.stage >> nth=0')
    const bounds = await first.evaluate((el) => el.engine.floorScenes.get(el.engine.floor).bounds)
    const [x0, y0] = bounds.min
    const [x1, y1] = bounds.max
    const span = Math.hypot(x1 - x0, y1 - y0)
    const camera = { center: [(x0 + x1) / 2, (y0 + y1) / 2], radius: span * 0.6, height: span * 0.35 }
    if (pages.length === 2) {
      Object.assign(result, await samePicture(pages.map((p) => p.page), `/v/${view}`, { camera }))
    }
    // Then each as views open, without shadows, for its objects and an orbit.
    for (const { name, page } of pages) {
      await page.goto(`/v/${view}`)
      const stage = await stageOf(page, '.stage >> nth=0')
      await page.waitForTimeout(2000)
      await stage.evaluate((el) => el.engine.setFloorDisplay('current'))
      result[name] = {
        ...(await drawn(stage)),
        ...(await orbit(stage, { ...camera, seconds: SECONDS })),
      }
    }
  } finally {
    await current.page.request.delete(`/api/views/${view}`, { headers: HEADERS })
  }
  return result
}

;(async () => {
  const browser = await chromium.connect(browserUrl)
  const errors = []
  const open = async (name, baseURL) => {
    const page = await browser.newPage({ viewport: VIEWPORT, baseURL })
    page.on('pageerror', (e) => errors.push(`${name}: ${e.message}`))
    await signIn(page)
    return { name, page }
  }
  const pages = [await open('now', app)]
  if (before) pages.push(await open('before', before))
  const result = { webgpu: await pages[0].page.evaluate(() => Boolean(navigator.gpu)) }
  try {
    if (!flag('no-building')) result.building = await building(pages[0].page, pages[1]?.page)
    for (const map of maps) result[map] = await parity(pages, map)
    result.errors = errors
    console.log(JSON.stringify(result, null, 1))
  } finally {
    await browser.close()
  }
})().catch((error) => {
  console.error(error)
  process.exit(1)
})
