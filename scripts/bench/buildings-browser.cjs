// The buildings bench, in the browser (iteration 18, ADR-0062): a building of about 2,100
// wall runs dragged in the map editor of a development build, the one that hands its engine
// and editor to benches. The building is the grid of `buildings.py`, 32 × 32 rooms of 3 m,
// on a map made here and deleted at the end.
//
// It measures frames per second, and frame times:
// - idle;
// - dragging the building (its outer wall and partitions, as drawn: 64 items);
// - dragging it again once its 1,024 rooms are worked out (1,088 items);
// and how long the rooms took to come back after the first drag.
//
// A Playwright browser server runs the page (`--browser`, or PW_TEST_CONNECT_WS_ENDPOINT as
// for the acceptance tests). WebGPU needs a secure context: a browser with a GPU on the
// same host opens the application as `http://localhost:5173` (`--app`, the default):
//
//   docker compose run --rm -T tools bash -c 'cd frontend && NODE_PATH=node_modules \
//     node ../scripts/bench/buildings-browser.cjs --browser ws://<gpu host>:4002/'
//
// See docs/performance.md.

const { chromium } = require('playwright')

function option(name, fallback) {
  const at = process.argv.indexOf(`--${name}`)
  return at > 0 ? process.argv[at + 1] : fallback
}

const browserUrl = option('browser', process.env.PW_TEST_CONNECT_WS_ENDPOINT)
if (!browserUrl) {
  console.error('--browser ws://<host>:<port>/: the Playwright browser server to run the page')
  process.exit(2)
}
const app = option('app', 'http://localhost:5173')
const N = Number(option('rooms', '32'))
const ROOM = 3
const HEADERS = { 'X-FloorMesh-Request': '1' }

function grid() {
  const size = N * ROOM
  const ring = [[0, 0], [size, 0], [size, size], [0, size], [0, 0]]
  const feature = (geometry, properties) => ({ type: 'Feature', geometry, properties })
  const ground = [[-10, -10], [size + 40, -10], [size + 40, size + 10], [-10, size + 10], [-10, -10]]
  const features = [
    feature({ type: 'Polygon', coordinates: [ground] }, { layer: 'floor', generator: 'floor', id: 'ground' }),
    feature({ type: 'Polygon', coordinates: [ring] }, { layer: 'buildings', generator: 'building', id: 'b', number: '1' }),
    feature({ type: 'Polygon', coordinates: [ring] }, { layer: 'walls', generator: 'wall', id: 'o', building: 'b', thickness: 0.3, side: 'inside' }),
  ]
  for (let i = 1; i < N; i++) {
    const x = ROOM * i
    const wall = (id, coordinates) =>
      feature({ type: 'LineString', coordinates }, { layer: 'walls', generator: 'wall', id, building: 'b', thickness: 0.1 })
    features.push(wall(`x${i}`, [[x, 0], [x, size]]), wall(`y${i}`, [[0, x], [size, x]]))
  }
  return { type: 'FeatureCollection', features }
}

;(async () => {
  const browser = await chromium.connect(browserUrl)
  const page = await browser.newPage({ viewport: { width: 1600, height: 900 }, baseURL: app })
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  await page.goto('/login?next=%2Fmaps')
  await page.fill('input[name=identifier]', option('user', 'admin'))
  await page.fill('input[name=password]', option('password', 'segreta'))
  await page.click('button[type=submit]')
  await page.waitForURL((u) => u.pathname === '/maps')
  const slug = `bench-buildings-${Date.now().toString(36)}`
  const ok = async (response, what) => {
    if (!response.ok()) throw new Error(`${what}: ${response.status()} ${await response.text()}`)
  }
  await ok(await page.request.post('/api/maps', { headers: HEADERS, data: { slug, title: 'Buildings bench', visibility: 'private' } }), 'map')
  const result = {}
  try {
    const manifest = `site: ${slug}\ntitle: Buildings bench\nfloors:\n  - id: F0\n    elevation: 0\n    height: 4\n    sources:\n      - file: sketch/F0.geojson\n`
    await ok(await page.request.put(`/api/maps/${slug}/draft/manifest`, { headers: { ...HEADERS, 'content-type': 'application/yaml' }, data: manifest }), 'manifest')
    await ok(await page.request.put(`/api/maps/${slug}/draft/floors/F0/sketch`, { headers: HEADERS, data: grid() }), 'sketch')
    await page.goto(`/maps/${slug}/edit/F0`)
    const stage = page.locator('.editor-page .stage')
    await stage.locator('canvas').first().waitFor({ timeout: 120000 })
    await page.locator('.status', { hasText: 'All changes saved' }).waitFor({ timeout: 120000 })
    result.webgpu = await page.evaluate(() => Boolean(navigator.gpu))
    const box = await stage.boundingBox()
    const at = await stage.evaluate((el, p) => el.engine.screenOf(p, p), ROOM * 1.5)
    const select = () =>
      stage.evaluate((el) => {
        el.editor.selection.set(['b'])
        el.editor.selectBuilding()
        return el.editor.selection.size
      })
    // Frames counted by requestAnimationFrame while `during` runs.
    const frames = async (during) => {
      await page.evaluate(() => {
        const times = []
        window.__frames = times
        const tick = (t) => {
          if (window.__frames !== times) return
          times.push(t)
          requestAnimationFrame(tick)
        }
        requestAnimationFrame(tick)
      })
      const started = Date.now()
      await during()
      const took = Date.now() - started
      const times = await page.evaluate(() => {
        const t = window.__frames
        window.__frames = null
        return t
      })
      const gaps = times.slice(1).map((t, i) => t - times[i]).sort((a, b) => a - b)
      const quantile = (q) => Math.round(gaps[Math.floor(gaps.length * q)] * 10) / 10
      return {
        fps: Math.round((times.length / (took / 1000)) * 10) / 10,
        median_ms: quantile(0.5),
        p95_ms: quantile(0.95),
      }
    }
    // 120 pointer moves, `dx` pixels each, swaying up and down.
    const drag = async (from, dx) => {
      await page.mouse.move(box.x + from, box.y + at.y)
      await page.mouse.down()
      const measured = await frames(async () => {
        for (let k = 1; k <= 120; k++) {
          await page.mouse.move(box.x + from + k * dx, box.y + at.y + Math.sin(k / 10) * 20)
          await page.waitForTimeout(16)
        }
      })
      await page.mouse.up()
      return measured
    }
    result.idle = await frames(() => page.waitForTimeout(2000))
    result.selected = await select()
    result.drag = await drag(at.x, 2)
    const asked = Date.now()
    for (;;) {
      const rooms = await stage.evaluate((el) => {
        const d = el.editor.document
        return d.ids().filter((id) => d.get(id).properties.type === 'room').length
      })
      if (rooms >= N * N || Date.now() - asked > 60000) {
        result.rooms = rooms
        result.rooms_ms = Date.now() - asked
        break
      }
      await page.waitForTimeout(100)
    }
    result.selected_with_rooms = await select()
    result.drag_with_rooms = await drag(at.x + 240, -2)
    result.errors = errors
    console.log(JSON.stringify(result, null, 1))
  } finally {
    await ok(await page.request.delete(`/api/maps/${slug}`, { headers: HEADERS }), 'delete')
    await browser.close()
  }
})().catch((error) => {
  console.error(error)
  process.exit(1)
})
