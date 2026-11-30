/**
 * Iteration 10, ready for a real plant: acceptance criteria 5-9, in the web client.
 *
 * - 5: a password someone else chose is changed before anything else;
 * - 6: signing in through Keycloak: teams from the groups, gone with them, and signing
 *   out closes live views within a second. It runs when the backend has Keycloak as
 *   its identity provider (`scripts/dev-sso.sh`), and makes a person of its own in the
 *   realm through Keycloak's admin API (FLOORMESH_E2E_KEYCLOAK_URL, by default
 *   http://keycloak:8080 as the tools container reaches it);
 * - 7: an API token for one view reads that view on GraphQL and the WebSocket, and
 *   nothing else; revoked, its connection closes within a second;
 * - 8: a connector made on the Connectors page: its mapping tried on a sample, its
 *   entities on the map within 2 s, changed and started again by itself, stopped
 *   without its entities going offline, then or in the history;
 * - 9: without `connectors:manage` the page only reads; secrets are only references.
 *
 * Criteria 1-4 (the production install, backups, upgrades), 10 (Prometheus and
 * Grafana), 11 (the load bench) and 12 (CI on a runner) are checked outside the
 * browser: see docs/operations.md and docs/performance.md.
 */
import { expect, test, type APIRequestContext, type Page, type Response } from '@playwright/test'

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

const KEYCLOAK = process.env.FLOORMESH_E2E_KEYCLOAK_URL ?? 'http://keycloak:8080'
const KEYCLOAK_ADMIN_PASSWORD = process.env.FLOORMESH_E2E_KEYCLOAK_ADMIN_PASSWORD ?? 'admin'
const REALM = 'floormesh-demo'
const SSO_PASSWORD = 'floormesh'

function baseUrl(): URL {
  return new URL(test.info().project.use.baseURL ?? 'http://localhost:5173')
}

// --- criterion 6: Keycloak ------------------------------------------------------------

/** Keycloak's admin API, as its bootstrap administrator. */
async function keycloak(request: APIRequestContext) {
  const signedIn = await request.post(`${KEYCLOAK}/realms/master/protocol/openid-connect/token`, {
    form: {
      grant_type: 'password',
      client_id: 'admin-cli',
      username: 'admin',
      password: KEYCLOAK_ADMIN_PASSWORD,
    },
  })
  expect(signedIn.ok(), await signedIn.text()).toBeTruthy()
  const headers = { Authorization: `Bearer ${(await signedIn.json()).access_token}` }
  const admin = `${KEYCLOAK}/admin/realms/${REALM}`
  const groupId = async (path: string): Promise<string> =>
    (await (await request.get(`${admin}/group-by-path${path}`, { headers })).json()).id
  return {
    async createUser(username: string, groups: string[]): Promise<string> {
      const made = await request.post(`${admin}/users`, {
        headers,
        data: {
          username,
          enabled: true,
          email: `${username}@example.com`,
          emailVerified: true,
          firstName: 'Casey',
          lastName: `Run ${RUN}`,
          credentials: [{ type: 'password', value: SSO_PASSWORD, temporary: false }],
          groups,
        },
      })
      expect(made.status(), await made.text()).toBe(201)
      return made.headers()['location'].split('/').pop()!
    },
    async leave(userId: string, group: string): Promise<void> {
      const left = await request.delete(`${admin}/users/${userId}/groups/${await groupId(group)}`, {
        headers,
      })
      expect(left.status()).toBe(204)
    },
    async deleteUser(userId: string): Promise<void> {
      await request.delete(`${admin}/users/${userId}`, { headers })
    },
  }
}

/** Sign in through Keycloak: its form, unless its session still knows the person. */
async function ssoSignIn(page: Page, username: string): Promise<void> {
  const home = baseUrl().origin
  await page.goto('/login')
  await page.getByRole('link', { name: 'Sign in with Keycloak (development)' }).click()
  await page.waitForURL((url) => url.pathname.includes('/realms/') || url.origin === home)
  if (page.url().includes('/realms/')) {
    await page.fill('#username', username)
    await page.fill('#password', SSO_PASSWORD)
    await page.click('#kc-login')
  }
  await page.waitForURL((url) => url.origin === home && url.pathname !== '/login')
}

async function me(page: Page) {
  const response = await page.request.get('/api/auth/me')
  expect(response.ok()).toBeTruthy()
  return (await response.json()) as {
    username: string
    has_password: boolean
    teams: { name: string }[]
  }
}

async function canMove(page: Page, view: string): Promise<boolean> {
  const data = await gql<{ view: { canMove: boolean } }>(
    page.request,
    'query($view: String!) { view(slug: $view) { canMove } }',
    { view },
  )
  return data.view.canMove
}

// --- criterion 7: API tokens ----------------------------------------------------------

type Frame = { type: string; code?: string }

/** A client with an API token on the WebSocket, as a machine would be (not a browser). */
/**
 * When the server's answer to a request of a page arrived, by the browser's clock (its
 * network timing): what a test measures the server from, rather than from when it asked
 * for a click, whose way to the browser a busy machine stretches to seconds.
 */
function answered(response: Response): number {
  const timing = response.request().timing()
  return timing.startTime + timing.responseEnd
}

function tokenSocket(token: string, view: string) {
  const url = new URL('/ws', baseUrl())
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  // Node's WebSocket (undici) sends headers; browsers cannot, hence tokens are for machines.
  const socket = new WebSocket(url, { headers: { Authorization: `Bearer ${token}` } } as never)
  const frames: Frame[] = []
  let closedAt = 0
  const closed = new Promise<{ code: number; at: number }>((resolve) => {
    socket.addEventListener('close', (event) => {
      closedAt = Date.now()
      resolve({ code: event.code, at: closedAt })
    })
  })
  socket.addEventListener('open', () => socket.send(JSON.stringify({ type: 'subscribe', view })))
  socket.addEventListener('message', (event) => frames.push(JSON.parse(String(event.data))))
  return {
    frames,
    closed,
    first: () => eventually(async () => frames[0] ?? null, 15_000, 50),
    close: () => socket.close(),
  }
}

async function withToken<T>(request: APIRequestContext, token: string, query: string) {
  const response = await request.post('/graphql', {
    headers: { Authorization: `Bearer ${token}` },
    data: { query },
  })
  expect(response.ok()).toBeTruthy()
  return (await response.json()) as { data: T | null; errors?: unknown[] }
}

// --- criterion 8: connectors ----------------------------------------------------------

const CONNECTOR = `i10-sensors-${RUN}`
const TOPIC = `e2e/${RUN}/sensors`
const SENSOR = `i10-sensor-${RUN}`

function connectorYaml(status: string): string {
  return `id: ${CONNECTOR}
type: mqtt-generic
enabled: true
config:
  broker: { host: mosquitto }
  subscriptions:
    - topic: "${TOPIC}/{id}"
      mapping:
        id: "{id}"
        kind: sensor
        position: { x: $.x, y: $.y, floor: A1 }
        status: $.${status}
`
}

/** The sensor in the wallboard view, whose sensors' widget greys them out when their
 * connector is lost (event `offline`). */
async function sensorIn(request: APIRequestContext) {
  const live = await viewEntities(request, 'wallboard')
  return live.entities.find((e) => e.id === SENSOR) ?? null
}

test.describe('iteration 10: ready for a real plant @smoke', () => {
  test('criterion 5: a password someone else chose is changed before anything else', async ({
    browser,
  }) => {
    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin')
    const username = `i10-reset-${RUN}`
    const made = await api(admin.request, 'POST', '/api/users', {
      username,
      password: `first-${RUN}-password`,
      display_name: 'Pat Reset',
    })
    expect(made.status()).toBe(201)
    const { id } = (await made.json()) as { id: string }
    const chosen = `chosen-by-an-admin-${RUN}`
    const reset = await api(admin.request, 'PUT', `/api/users/${id}/password`, { password: chosen })
    expect(reset.status()).toBe(204)

    const page = await (await browser.newContext()).newPage()
    await page.goto('/login?next=/views')
    await page.fill('input[name=identifier]', username)
    await page.fill('input[name=password]', chosen)
    await page.click('button[type=submit]')
    await page.waitForURL((url) => url.pathname === '/account')
    const refused = await page.request.get('/api/views')
    expect(refused.status()).toBe(403) // nothing else until then
    await page.fill('input[name=current-password]', chosen)
    await page.fill('input[name=new-password]', `mine-${RUN}-now`)
    await page.fill('input[name=new-password-again]', `mine-${RUN}-now`)
    await page.getByRole('button', { name: 'Change password' }).click()
    await page.waitForURL((url) => url.pathname === '/views')
    expect((await page.request.get('/api/views')).status()).toBe(200)

    await api(admin.request, 'PATCH', `/api/users/${id}`, { is_active: false }) // users stay
  })

  test.describe('criterion 6: signing in through Keycloak', () => {
    test.beforeEach(async ({ request }) => {
      const config = (await (await request.get('/api/auth/config')).json()) as {
        identity_providers: { name: string }[]
      }
      test.skip(
        !config.identity_providers.some((p) => p.name === 'keycloak'),
        'the backend has no Keycloak: start it with scripts/dev-sso.sh',
      )
    })

    test('teams come from the groups and go with them; signing out closes live views within a second', async ({
      browser,
      request,
    }) => {
      const admin = await keycloak(request)
      const username = `i10-sso-${RUN}`
      const userId = await admin.createUser(username, ['/plant/operators'])
      try {
        const context = await browser.newContext()
        const page = await context.newPage()
        await ssoSignIn(page, username)
        const first = await me(page)
        expect(first.username).toBe(username) // made at the first sign-in
        expect(first.has_password).toBe(false)
        expect(first.teams.map((t) => t.name)).toEqual(['Operators'])
        expect(await canMove(page, 'logistics-agv')).toBe(true) // Operators move things

        const live = await context.newPage()
        // When its live view's WebSocket closes, by the browser's clock.
        let closedAt = 0
        await live.exposeBinding('socketClosed', (_source, at: number) => {
          closedAt ||= at
        })
        await live.addInitScript(() => {
          const Native = window.WebSocket
          window.WebSocket = class extends Native {
            constructor(url: string | URL, protocols?: string | string[]) {
              super(url, protocols)
              if (!/\/ws(\?|$)/.test(String(url))) return
              this.addEventListener('close', () =>
                (window as unknown as { socketClosed(at: number): void }).socketClosed(Date.now()),
              )
            }
          }
        })
        const opened = live.waitForEvent('websocket', (ws) => ws.url().endsWith('/ws'))
        await live.goto('/v/logistics-agv')
        const socket = await opened
        await socket.waitForEvent('framereceived', (f) => String(f.payload).includes('"snapshot"'))
        const closed = socket.waitForEvent('close')
        const signedOut = page.waitForResponse((r) => r.url().endsWith('/api/auth/logout'))
        await page.locator('button[data-menu=person]').click()
        await page.getByRole('button', { name: 'Sign out' }).click()
        const signOutAt = answered(await signedOut)
        await closed
        await expect.poll(() => closedAt).toBeGreaterThan(0)
        expect(closedAt - signOutAt).toBeLessThan(1000)
        await expect(live).toHaveURL(/\/login/)

        await admin.leave(userId, '/plant/operators')
        await ssoSignIn(page, username) // Keycloak remembers them: straight back
        const again = await me(page)
        expect(again.teams).toEqual([])
        expect(await canMove(page, 'logistics-agv')).toBe(false)
      } finally {
        await admin.deleteUser(userId)
      }
    })
  })

  test('criterion 7: an API token for one view reads it and nothing else; revoked, it is cut off within a second', async ({
    browser,
    request,
  }) => {
    const page = await (await browser.newContext()).newPage()
    page.on('dialog', (dialog) => dialog.accept())
    await signIn(page, 'admin', '/tokens')
    const name = `i10-display-${RUN}`
    await page.fill('input[name=token-name]', name)
    await page.locator('label', { hasText: '· logistics-agv' }).locator('input').check()
    await page.getByRole('button', { name: 'Create token' }).click()
    const token = (await page.locator('[data-secret]').textContent())!.trim()
    expect(token).toMatch(/^fmt_/)

    const views = await withToken<{ views: { slug: string }[] }>(
      request,
      token,
      '{ views { slug } }',
    )
    expect(views.data!.views.map((v) => v.slug)).toEqual(['logistics-agv'])
    const other = await withToken<{ view: unknown }>(
      request,
      token,
      '{ view(slug: "safety") { slug } }',
    )
    expect(other.data?.view ?? null).toBeNull()
    const bearer = { Authorization: `Bearer ${token}` }
    const listed = await request.get('/api/views', { headers: bearer })
    expect(((await listed.json()) as { slug: string }[]).map((v) => v.slug)).toEqual([
      'logistics-agv',
    ])

    const refused = tokenSocket(token, 'safety')
    expect((await refused.first()).type).toBe('error')
    const socket = tokenSocket(token, 'logistics-agv')
    expect((await socket.first()).type).toBe('snapshot')

    const row = page.locator('tr', { hasText: name })
    const revoked = page.waitForResponse(
      (r) => r.request().method() === 'DELETE' && r.url().includes('/api/tokens/'),
    )
    await row.getByRole('button', { name: 'Revoke' }).click()
    const revokedAt = answered(await revoked)
    const { at } = await socket.closed
    expect(at - revokedAt).toBeLessThan(1000)
    await expect(row).toContainText('revoked')
    expect((await request.get('/api/views', { headers: bearer })).status()).toBe(401)
  })

  test('criterion 8: a connector made on the page shows its entities within 2 s, restarts when changed, and stops without anything going offline', async ({
    page,
  }) => {
    page.on('dialog', (dialog) => dialog.accept())
    await signIn(page, 'admin', '/connectors')
    await page.getByRole('button', { name: 'New connector' }).click()
    await page.getByRole('tab', { name: 'YAML', exact: true }).click()
    await page.fill('textarea[name=connector-yaml]', connectorYaml('status'))

    // The mapping tried on a sample, before anything is saved.
    await page.fill('input[name=sample-topic]', `${TOPIC}/${SENSOR}`)
    await page.fill('textarea[name=sample-payload]', '{"x": 20, "y": 12, "status": "idle"}')
    await page.getByRole('button', { name: 'Try', exact: true }).click()
    await expect(page.locator('[data-trial-match]')).toContainText('Subscription 1 matches')
    await expect(page.locator('[data-trial-patch]')).toContainText(SENSOR)
    await expect(page.locator('[data-trial-patch]')).toContainText('status: idle')
    expect(await sensorIn(page.request)).toBeNull()

    await page.getByRole('button', { name: 'Create' }).click()
    await page.getByText('Saved: it runs as defined now.').waitFor()
    const row = page.locator(`tr[data-connector="${CONNECTOR}"]`)
    await row.getByText('connected').waitFor({ timeout: 10_000 })

    const client = await broker()
    try {
      const publishedAt = Date.now()
      await client.publishAsync(
        `${TOPIC}/${SENSOR}`,
        JSON.stringify({ x: 20, y: 12, status: 'idle' }),
      )
      const sensor = await eventually(() => sensorIn(page.request), 5_000, 100)
      expect(Date.now() - publishedAt).toBeLessThan(2000)
      expect(sensor.status).toBe('idle')

      // Changed: it starts again by itself, and maps with its new definition.
      await page.fill('textarea[name=connector-yaml]', connectorYaml('state'))
      await page.getByRole('button', { name: 'Save' }).click()
      await page.getByText('Saved: it runs as defined now.').waitFor()
      await expect(page.locator('ol.log')).toContainText('definition changed')
      await row.getByText('connected').waitFor({ timeout: 10_000 })
      await client.publishAsync(
        `${TOPIC}/${SENSOR}`,
        JSON.stringify({ x: 22, y: 12, state: 'busy' }),
      )
      await eventually(async () => (await sensorIn(page.request))?.status === 'busy', 5_000, 100)

      // Stopped on purpose: its entity stays as it was, not offline, now or in the history.
      const stopping = Date.now()
      await row.getByRole('button', { name: 'Stop' }).click()
      await row.getByText('disabled').waitFor()
      await page.waitForTimeout(3000) // past a few ticks, and a write of the history
      const stopped = await sensorIn(page.request)
      expect(stopped?.status).toBe('busy')
      expect(stopped?.widget.events).not.toContain('offline')
      const query = new URLSearchParams({
        from: new Date(stopping - 1000).toISOString(),
        type: 'connector.lost',
      })
      const history = await page.request.get(`/api/views/occupancy/events?${query}`)
      expect(history.ok()).toBeTruthy()
      const lost = ((await history.json()) as { events: { source?: string }[] }).events
      expect(lost.filter((e) => JSON.stringify(e).includes(CONNECTOR))).toEqual([])
    } finally {
      await client.endAsync()
      if (await page.locator(`tr[data-connector="${CONNECTOR}"]`).count()) {
        await page.getByRole('button', { name: 'Remove connector' }).click()
        await row.waitFor({ state: 'detached' })
      }
    }
    await eventually(async () => (await sensorIn(page.request)) === null, 5_000, 200) // gone with it
  })

  test('criterion 9: without connectors:manage the page only reads; secrets are references', async ({
    browser,
  }) => {
    const viewer = await (await browser.newContext()).newPage()
    await signIn(viewer, 'viewer', '/connectors')
    const row = viewer.locator('tr[data-connector="sim-yard"]')
    await expect(row).toBeVisible()
    await expect(viewer.getByRole('button', { name: 'New connector' })).toHaveCount(0)
    await expect(row.getByRole('button', { name: 'Stop' })).toHaveCount(0)
    await row.locator('a').click()
    await expect(viewer.getByRole('button', { name: 'Save' })).toHaveCount(0)
    await expect(viewer.getByRole('button', { name: 'Remove connector' })).toHaveCount(0)
    const yard = await viewer.request.get('/api/connectors/instances/sim-yard')
    const { definition: current } = (await yard.json()) as { definition: unknown }
    const written = await api(viewer.request, 'PUT', '/api/connectors/instances/sim-yard', current)
    expect(written.status()).toBe(403)

    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin')
    const id = `i10-secret-${RUN}`
    const definition = (password: string) => ({
      id,
      type: 'mqtt-generic',
      enabled: false,
      config: {
        broker: { host: 'broker.invalid', username: 'plant', password },
        subscriptions: [
          { topic: `e2e/${RUN}/secret/{id}`, mapping: { id: '{id}', kind: 'sensor' } },
        ],
      },
    })
    const literal = `hunter2-${RUN}`
    const refused = await api(
      admin.request,
      'POST',
      '/api/connectors/instances',
      definition(literal),
    )
    expect(refused.status()).toBe(422)
    expect(await refused.text()).not.toContain(literal)
    // A variable the backend has (the demo's broker host, `mosquitto`), as a password would be.
    const made = await api(
      admin.request,
      'POST',
      '/api/connectors/instances',
      definition('env:MQTT_HOST'),
    )
    expect(made.status(), await made.text()).toBe(201)
    try {
      for (const reader of [admin, viewer]) {
        const read = await (await reader.request.get(`/api/connectors/instances/${id}`)).text()
        expect(read).toContain('env:MQTT_HOST') // the reference, never its value
        expect(read).not.toContain('mosquitto')
      }
      await admin.goto('/connectors')
      await admin.locator(`tr[data-connector="${id}"] a`).click()
      await admin.getByRole('tab', { name: 'YAML', exact: true }).click()
      const yaml = await admin.inputValue('textarea[name=connector-yaml]')
      expect(yaml).toContain('env:MQTT_HOST')
      expect(yaml).not.toContain('mosquitto')
    } finally {
      await api(admin.request, 'DELETE', `/api/connectors/instances/${id}`)
    }
  })
})
