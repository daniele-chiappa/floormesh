// The live view's frames in two languages (iteration 27): does translating the interface cost
// frames? A demo view (`--view`, `production`), live, its side panel's list and an entity's
// window open, is watched for `--seconds` (20) in each language (`--locales`, `en-US,it-IT`),
// `--rounds` times (3), the languages taking turns. With `--before` (another build of the
// client, say 0.17.0's, before the translation, on another port) the same is measured there.
// It measures frames per second and frame times (requestAnimationFrame: the browser's frames,
// whatever the engine draws), the engine's own frames, and the main thread's long tasks (over
// 50 ms) with their total: where rendering the panels' texts again would show.
//
// A Playwright browser server with a GPU runs the pages (`--browser`, or
// PW_TEST_CONNECT_WS_ENDPOINT); it opens the application as `http://localhost:5173` (`--app`).
// Run it inside a running container, through the performance queue (docs/performance.md):
//
//   docker exec floormesh-frontend-1 bash -c 'cd /workspace/frontend && NODE_PATH=node_modules \
//     node ../scripts/bench/view-fps.cjs --browser ws://<gpu host>:4002/ \
//     --before http://localhost:5174'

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
const before = option('before', null)
const VIEW = option('view', 'production')
const SECONDS = Number(option('seconds', '20'))
const ROUNDS = Number(option('rounds', '3'))
const LOCALES = option('locales', 'en-US,it-IT').split(',')
const VIEWPORT = { width: 1600, height: 900 }

const round = (v) => Math.round(v * 100) / 100
const at = (values, q) => values[Math.min(values.length - 1, Math.round(q * (values.length - 1)))]
const median = (values) => at([...values].sort((a, b) => a - b), 0.5)

/** A context in `locale` on `baseURL`, signed in, on the view live, a window open. */
async function opened(browser, baseURL, locale) {
  const context = await browser.newContext({ viewport: VIEWPORT, baseURL, locale })
  const page = await context.newPage()
  await page.goto(`/login?next=${encodeURIComponent(`/v/${VIEW}`)}`)
  await page.fill('input[name=identifier]', option('user', 'viewer'))
  await page.fill('input[name=password]', option('password', 'segreta'))
  await page.click('button[type=submit]')
  await page.waitForURL((u) => u.pathname === `/v/${VIEW}`)
  // The person's own language would win over the browser's: none, for both builds.
  await page.request.put('/api/auth/me/locale', {
    data: { locale: null },
    headers: { 'X-FloorMesh-Request': '1' },
  })
  await page.reload()
  // The floor drawn (any build of the client has its engine on the stage).
  await page.locator('.live-map .stage').evaluate(
    (el) =>
      new Promise((resolve, reject) => {
        const started = performance.now()
        const tick = () => {
          if (el.engine?.floorScenes?.size) resolve()
          else if (performance.now() - started > 60_000) reject(new Error('no floor drawn'))
          else setTimeout(tick, 200)
        }
        tick()
      }),
  )
  await page.locator('.side-panel .list li').first().waitFor({ timeout: 30_000 })
  // An entity's window: its texts are rendered again at each of its updates.
  await page.locator('.side-panel .list li').first().click()
  await page.waitForTimeout(5000) // settled: scenes loaded, first snapshot drawn
  return { context, page, lang: await page.evaluate(() => document.documentElement.lang) }
}

/** `seconds` of the page as it runs: browser frames, the engine's, the long tasks. */
function watch(page, seconds) {
  return page.locator('.live-map .stage').evaluate(
    (stage, seconds) =>
      new Promise((resolve) => {
        const times = []
        const long = []
        let engineFrames = 0
        const observer = new PerformanceObserver((list) => {
          for (const entry of list.getEntries()) long.push(entry.duration)
        })
        observer.observe({ type: 'longtask', buffered: false })
        const off = stage.engine?.on?.('frame', () => engineFrames++)
        const start = performance.now()
        let last = start
        const tick = (now) => {
          times.push(now - last)
          last = now
          if (now - start < seconds * 1000) requestAnimationFrame(tick)
          else {
            observer.disconnect()
            off?.()
            resolve({ times: times.slice(1), long, engineFrames, ms: now - start })
          }
        }
        requestAnimationFrame(tick)
      }),
    seconds,
  )
}

function summary(runs) {
  const sorted = runs.flatMap((r) => r.times).sort((a, b) => a - b)
  return {
    runs: runs.length,
    fps: round(median(runs.map((r) => (r.times.length / r.ms) * 1000))),
    frame_p50_ms: round(at(sorted, 0.5)),
    frame_p95_ms: round(at(sorted, 0.95)),
    frame_p99_ms: round(at(sorted, 0.99)),
    frames_over_33ms: sorted.filter((t) => t > 33.4).length,
    engine_fps: round(median(runs.map((r) => (r.engineFrames / r.ms) * 1000))),
    long_tasks: runs.reduce((n, r) => n + r.long.length, 0),
    long_task_ms_per_s: round(
      median(runs.map((r) => (r.long.reduce((a, b) => a + b, 0) / r.ms) * 1000)),
    ),
  }
}

;(async () => {
  const browser = await chromium.connect(browserUrl)
  const builds = [['now', app], ...(before ? [['before', before]] : [])]
  const runs = {}
  const langs = {}
  try {
    for (let r = 0; r < ROUNDS; r++) {
      for (const [build, url] of builds) {
        for (const locale of LOCALES) {
          const key = `${build} ${locale}`
          const { context, page, lang } = await opened(browser, url, locale)
          langs[key] = lang
          ;(runs[key] ??= []).push(await watch(page, SECONDS))
          await context.close()
        }
      }
    }
    const result = { view: VIEW, seconds: SECONDS, rounds: ROUNDS, results: {} }
    for (const [key, list] of Object.entries(runs)) {
      result.results[key] = { lang: langs[key], ...summary(list) }
    }
    console.log(JSON.stringify(result, null, 1))
  } finally {
    await browser.close()
  }
})().catch((error) => {
  console.error(error)
  process.exit(1)
})
