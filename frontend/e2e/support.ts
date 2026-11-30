/** Helpers for the acceptance suite: signing in, GraphQL with the page's session, MQTT, polling. */
import AxeBuilder from '@axe-core/playwright'
import {
  expect,
  test,
  type APIRequestContext,
  type BrowserContext,
  type Page,
} from '@playwright/test'
import mqtt, { type MqttClient } from 'mqtt'

export const PASSWORD = 'segreta'

/** WCAG 2.2 AA, as axe-core checks it. */
const AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']

/**
 * The serious and critical accessibility violations of the page, or of a part of it
 * (`part`), leaving out what axe cannot judge (`skip`: a map's canvas). Moderate and minor
 * ones are left to the audits.
 */
export async function violations(
  page: Page,
  part?: string,
  skip: readonly string[] = [],
): Promise<string[]> {
  let axe = new AxeBuilder({ page }).withTags(AXE_TAGS)
  if (part) axe = axe.include(part)
  for (const selector of skip) axe = axe.exclude(selector)
  const { violations: found } = await axe.analyze()
  return found
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)
}
export const RUN = Date.now().toString(36)

export async function signIn(page: Page, user: string, next = '/'): Promise<void> {
  await page.goto(`/login?next=${encodeURIComponent(next)}`)
  await page.fill('input[name=identifier]', user)
  await page.fill('input[name=password]', PASSWORD)
  await page.click('button[type=submit]')
  await page.waitForURL((url) => url.pathname === next.split('?')[0])
}

const HEADERS = { 'X-FloorMesh-Request': '1' }

/** A GraphQL query with the session of `request` (e.g. `page.request`). */
export async function gql<T = Record<string, unknown>>(
  request: APIRequestContext,
  query: string,
  variables: Record<string, unknown> = {},
): Promise<T> {
  const response = await request.post('/graphql', { headers: HEADERS, data: { query, variables } })
  expect(response.ok()).toBeTruthy()
  const body = (await response.json()) as { data: T; errors?: { message: string }[] }
  expect(body.errors ?? []).toEqual([])
  return body.data
}

export async function api(request: APIRequestContext, method: string, url: string, data?: unknown) {
  return request.fetch(url, { method, headers: HEADERS, data })
}

export interface LiveEntity {
  id: string
  kind: string
  status: string | null
  attributes: Record<string, unknown>
  tags: string[]
  position: { x: number; y: number; floor: string }
  widget: {
    widget: string
    states: string[]
    events: string[]
    parts: Record<string, { color: string | null; effect: string | null }>
    templates: Record<string, string>
  }
}

const LIVE = `live { persons personCounts { floor zone count }
  entities { id kind status attributes tags position { x y floor } widget } }`

export async function viewEntities(request: APIRequestContext, view: string) {
  const data = await gql<{
    view: { live: { persons: string; personCounts: unknown; entities: LiveEntity[] } }
  }>(request, `query($view: String!) { view(slug: $view) { ${LIVE} } }`, { view })
  return data.view.live
}

/** Poll `probe` until it returns something truthy (or time runs out). */
export async function eventually<T>(
  probe: () => Promise<T | null | undefined | false>,
  timeout = 150_000,
  every = 1000,
): Promise<T> {
  const deadline = Date.now() + timeout
  for (;;) {
    const value = await probe()
    if (value) return value
    if (Date.now() > deadline) throw new Error('the condition was not met in time')
    await new Promise((resolve) => setTimeout(resolve, every))
  }
}

export async function broker(): Promise<MqttClient> {
  const url = process.env.FLOORMESH_E2E_MQTT_URL ?? 'mqtt://localhost:1883'
  return mqtt.connectAsync(url, {
    clientId: `floormesh-e2e-${RUN}-${Math.random().toString(36).slice(2, 6)}`,
  })
}

/**
 * Let events open popups by themselves in this context's pages (an AGV entering a danger
 * zone, a door forced): off in the suite (playwright.config), on for the tests of them.
 * Call it before the pages open.
 */
export async function autoOpen(context: BrowserContext): Promise<void> {
  await context.addInitScript(() => localStorage.setItem('floormesh.auto-open', 'on'))
}

/**
 * Switch a map (live, or the editor's) to 3D. The click returns once the 3D scene is built,
 * which the shared browser does on the CPU: on a busy machine, longer than an action's
 * usual half a minute.
 */
export async function to3d(page: Page): Promise<void> {
  await page.click('button[name=mode-3d]', { timeout: 120_000 })
  await expect(page.locator('button[name=mode-3d]')).toHaveAttribute('aria-pressed', 'true')
}

/** Entity ids listed in the side panel. */
export async function panelIds(page: Page): Promise<string[]> {
  return page.locator('.side-panel .list li .id').allTextContents()
}

/**
 * Close the browser contexts a test opened itself, after each test: live maps
 * left open keep rendering, and slow the shared browser down for the next ones.
 * Call it at the top of spec files that use `browser.newContext()`.
 */
export function closeContextsAfterEach(): void {
  test.afterEach(async ({ browser }, info) => {
    if (info.status !== info.expectedStatus) return // keep them for the failure's screenshots
    await Promise.all(browser.contexts().map((context) => context.close()))
  })
}

// --- iteration 11: an intranet on FloorMesh's site (docs/embedding.md) -------------------

const BASE = process.env.FLOORMESH_E2E_BASE_URL ?? 'http://localhost:5173'

/** FloorMesh as an intranet page of its site reaches it (in CI, through deploy/ci/site.conf). */
export const SITE = (process.env.FLOORMESH_E2E_SITE_URL ?? BASE).replace(/\/+$/, '')

/** The token service and its example intranet (scripts/dev-jwt.sh): an origin FloorMesh trusts. */
export const INTRANET = (
  process.env.FLOORMESH_E2E_INTRANET_URL ??
  `${new URL(SITE).protocol}//${new URL(SITE).hostname}:8190`
).replace(/\/+$/, '')

/** A page of the same site that FloorMesh does not trust, when there is one to open. */
export const ELSEWHERE = process.env.FLOORMESH_E2E_ELSEWHERE_URL?.replace(/\/+$/, '') ?? null

/** An access token of the intranet's identity service, as its pages get one. */
export async function accessToken(request: APIRequestContext, username: string): Promise<string> {
  const response = await request.post(`${INTRANET}/auth/login`, {
    data: { username, password: 'floormesh' },
  })
  expect(response.status(), await response.text()).toBe(200)
  return ((await response.json()) as { access_token: string }).access_token
}

export const bearer = (token: string) => ({ headers: { Authorization: `Bearer ${token}` } })

/** What an intranet page does as it signs in to FloorMesh: its token exchanges, by the
 * page or by a frame, and the `floormesh-error` events of its components. Call it before
 * the page opens. */
export async function watchSignIn(
  page: Page,
): Promise<{ exchanges: ('page' | 'frame')[]; errors(): Promise<unknown[]> }> {
  const exchanges: ('page' | 'frame')[] = []
  page.on('request', (request) => {
    if (request.url().endsWith('/api/auth/token-exchange'))
      exchanges.push(request.frame() === page.mainFrame() ? 'page' : 'frame')
  })
  await page.addInitScript(() => {
    const kept: unknown[] = []
    ;(window as unknown as { floormeshErrors: unknown[] }).floormeshErrors = kept
    // The components' events do not bubble: heard on the way down.
    document.addEventListener('floormesh-error', (e) => kept.push((e as CustomEvent).detail), true)
  })
  return {
    exchanges,
    errors: () =>
      page.evaluate(() => (window as unknown as { floormeshErrors: unknown[] }).floormeshErrors),
  }
}

/** A stop planned in a shift, as the site's calendar has it: a break. A shift's start is
 * one too, of no length: a test across it measures part of its work in the shift before. */
export interface Break {
  id: string
  start: number
  end: number
}

/** The break a test lasting at most `lasting` ms from `now` would run into: the one on
 * now, or the first to begin before the test ends. */
export function breakAhead(breaks: Break[], now: number, lasting: number): Break | undefined {
  return breaks
    .filter((b) => b.end > now && b.start < now + lasting)
    .sort((a, b) => a.start - b.start)[0]
}

/** The breaks of the shifts a view's places work, and their starts, from yesterday's to
 * tomorrow's. */
export async function breaksOf(request: APIRequestContext, view: string): Promise<Break[]> {
  const breaks: Break[] = []
  for (const day of [-1, 0, 1]) {
    const date = new Date(Date.now() + day * 86_400_000).toISOString().slice(0, 10)
    const said = await api(request, 'GET', `/api/views/${view}/assignments/shifts?date=${date}`)
    expect(said.ok(), await said.text()).toBe(true)
    const { shifts } = (await said.json()) as {
      shifts: { id: string; start: string; stops: { id: string; start: string; end: string }[] }[]
    }
    for (const { id, start, stops } of shifts) {
      const begins = Date.parse(start)
      breaks.push({ id: `${id} begins`, start: begins, end: begins })
      for (const stop of stops)
        breaks.push({ id: stop.id, start: Date.parse(stop.start), end: Date.parse(stop.end) })
    }
  }
  return breaks
}

/** Waits out the break of the demo's calendar that a test lasting at most `lasting` ms
 * would run into, and a minute more for the work to pick up again: in a break, places do
 * no measured work and simulated operators leave their benches (iteration 9, criterion 8).
 * A shift beginning meanwhile is waited out too: what a shift's metrics count starts again
 * with it (a bench's pieces made at 22:00, 7 of the 15 a test counted).
 * The test's timeout grows by the wait. `request` must read the view's shifts
 * (`assignments:edit` on it, or `people:manage`: the demo's planner). */
export async function outsideBreaks(
  request: APIRequestContext,
  view: string,
  lasting: number,
): Promise<void> {
  const breaks = await breaksOf(request, view)
  for (;;) {
    const now = Date.now()
    const ahead = breakAhead(breaks, now, lasting)
    if (!ahead) return
    const wait = ahead.end + 60_000 - now
    test.info().setTimeout(test.info().timeout + wait)
    test.info().annotations.push({
      type: 'break',
      description: `${ahead.id} until ${new Date(ahead.end).toISOString()}: waited ${Math.round(wait / 1000)} s`,
    })
    await new Promise((resolve) => setTimeout(resolve, wait))
  }
}
