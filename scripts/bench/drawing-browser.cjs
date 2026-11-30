// The large drawing bench, in the browser (iteration 15): how the floor that
// `drawing.py --keep` left (200,000 primitives) is drawn in the map editor of a
// development build, the one that hands its engine and editor to benches.
//
// It measures:
// - the editor ready, from opening it to the plan drawn;
// - the first draw: the floor's scene fetched again, parsed, built (`loadScene`) and on
//   the screen;
// - frames per second, and frame times, while panning and while zooming over the whole
//   plan;
// - snapping: the first snap, which indexes the drawings, then each snap at random points
//   of the plan, zoomed in to trace (20 px/m) and out to see it all.
//
// A Playwright browser server runs the page (`--browser`, or PW_TEST_CONNECT_WS_ENDPOINT as
// for the acceptance tests). WebGPU needs a secure context: a browser with a GPU on the
// same host opens the application as `http://localhost:5173` (`--app`, the default); one
// elsewhere, at an address it reaches, gets WebGL2, and without a GPU draws on the CPU:
//
//   docker compose run --rm -T tools bash -c 'cd frontend && NODE_PATH=node_modules \
//     node ../scripts/bench/drawing-browser.cjs --browser ws://<gpu host>:4002/ \
//       --out ../bench-drawing-browser.json'
//
// See docs/performance.md.

const fs = require('fs')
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
const seconds = Number(option('seconds', '3'))
const snaps = Number(option('snaps', '500'))
const out = option('out', null)

;(async () => {
  const browser = await chromium.connect(browserUrl)
  const page = await browser.newPage({ viewport: { width: 1600, height: 900 } })
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  await page.goto(`${app}/login?next=/maps/bench-drawing/edit/A`)
  await page.fill('input[name=identifier]', option('user', 'admin'))
  await page.fill('input[name=password]', option('password', 'segreta'))
  const opened = Date.now()
  await page.click('button[type=submit]')
  await page.waitForURL((u) => u.pathname === '/maps/bench-drawing/edit/A', { waitUntil: 'commit' })
  const stage = page.locator('.editor-page .stage')
  await stage.locator('canvas').first().waitFor({ timeout: 120000 })
  // Ready once the plan is drawn: its primitives counted, and the count still.
  let drawn = 0
  for (let tries = 0; tries < 600; tries++) {
    const now = await stage.evaluate((el) =>
      Object.values(el.engine.inspect().primitives).reduce((a, b) => a + b, 0),
    )
    if (now > 1000 && now === drawn) break
    drawn = now
    await page.waitForTimeout(500)
  }
  const ready = Date.now() - opened

  const result = await stage.evaluate(
    async (el, { seconds, snaps }) => {
      const engine = el.engine
      const editor = el.editor
      const nextFrame = () =>
        new Promise((resolve) => {
          const off = engine.on('frame', () => {
            off()
            resolve()
          })
        })
      const quantiles = (values) => {
        const sorted = [...values].sort((a, b) => a - b)
        const at = (q) => sorted[Math.min(sorted.length - 1, Math.round(q * (sorted.length - 1)))]
        const round = (v) => Math.round(v * 100) / 100
        return { p50: round(at(0.5)), p95: round(at(0.95)), max: round(sorted[sorted.length - 1]) }
      }

      // The first draw, from the scene's bytes to the screen.
      const t0 = performance.now()
      const answer = await fetch('/api/maps/bench-drawing/draft/floors/A/build', {
        method: 'POST',
        headers: { 'X-FloorMesh-Request': '1' },
      })
      const text = await answer.text()
      const t1 = performance.now()
      const preview = JSON.parse(text)
      const t2 = performance.now()
      engine.loadScene(preview.scene)
      engine.fit()
      const t3 = performance.now()
      await nextFrame()
      const t4 = performance.now()
      const firstDraw = {
        fetch_ms: Math.round(t1 - t0),
        parse_ms: Math.round(t2 - t1),
        build_ms: Math.round(t3 - t2),
        frame_ms: Math.round(t4 - t3),
        total_ms: Math.round(t4 - t1),
        primitives: preview.scene.primitives.length,
      }

      // Frames while the camera moves, every frame, for `seconds`.
      const moving = (move) =>
        new Promise((resolve) => {
          const times = []
          let last = performance.now()
          const start = last
          const off = engine.on('frame', () => {
            const now = performance.now()
            times.push(now - last)
            last = now
            move(now - start)
            if (now - start > seconds * 1000) {
              off()
              resolve({ fps: Math.round((times.length / (now - start)) * 10000) / 10, ...quantiles(times) })
            }
          })
        })
      await nextFrame()
      const pan = await moving(() => engine.view.panBy(4, 1))
      engine.fit()
      const viewport = engine.viewport
      const zoom = await moving((elapsed) =>
        engine.view.zoomAt(
          Math.floor(elapsed / 500) % 2 ? 0.98 : 1.02,
          viewport.width / 2,
          viewport.height / 2,
          viewport,
        ),
      )

      // Snapping: the first snap indexes the drawings.
      engine.fit()
      const bounds = engine.floorScene.bounds
      let seed = 15
      const random = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648)
      const point = () => [
        bounds.min[0] + random() * (bounds.max[0] - bounds.min[0]),
        bounds.min[1] + random() * (bounds.max[1] - bounds.min[1]),
      ]
      const s0 = performance.now()
      editor.snap(point())
      const index = Math.round(performance.now() - s0)
      const timed = () => {
        const times = []
        for (let n = 0; n < snaps; n++) {
          const p = point()
          const t = performance.now()
          editor.snap(p)
          times.push(performance.now() - t)
        }
        return quantiles(times)
      }
      const zoomedOut = { scale: Math.round(engine.view.scale * 100) / 100, ...timed() }
      engine.view.scale = 20
      const zoomedIn = { scale: 20, ...timed() }
      return {
        backend: engine.inspect().backend,
        firstDraw,
        pan,
        zoom,
        snap: { index_ms: index, zoomedIn, zoomedOut },
      }
    },
    { seconds, snaps },
  )
  const report = { browser: browserUrl, ready_ms: ready, ...result, errors }
  const text = JSON.stringify(report, null, 2)
  console.log(text)
  if (out) fs.writeFileSync(out, text + '\n')
  await browser.close()
})().catch((e) => {
  console.error('FAILED', e.message)
  process.exit(1)
})
