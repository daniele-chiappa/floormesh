/**
 * Iteration 11, part E, and part C's card in an intranet: FloorMesh in the pages of an
 * intranet on its site (ADR-0035, docs/embedding.md). The example intranet is served by
 * the token service, an origin FloorMesh trusts (scripts/dev-jwt.sh); in CI a front puts
 * both on one site (deploy/ci/site.conf). Its page signs in with the intranet's identity
 * service and hands FloorMesh's components its access token.
 */
import { expect, test, type Page } from '@playwright/test'

import {
  accessToken,
  bearer,
  closeContextsAfterEach,
  ELSEWHERE,
  INTRANET,
  PASSWORD,
  RUN,
  SITE,
  watchSignIn,
} from './support'

closeContextsAfterEach()

type Message = { type?: string; view?: string; entities?: unknown[]; code?: string }

/** What the page's WebSockets (its components', its frames') sent and received. */
function sockets(page: Page): { sent: Message[]; received: Message[] }[] {
  const seen: { sent: Message[]; received: Message[] }[] = []
  const parse = (payload: string | Buffer): Message => {
    try {
      return JSON.parse(String(payload)) as Message
    } catch {
      return {}
    }
  }
  page.on('websocket', (socket) => {
    const one = { sent: [] as Message[], received: [] as Message[] }
    seen.push(one)
    socket.on('framesent', (frame) => one.sent.push(parse(frame.payload)))
    socket.on('framereceived', (frame) => one.received.push(parse(frame.payload)))
  })
  return seen
}

/** The example intranet, signed in as the person its form offers (jwt-operator). */
async function intranet(page: Page, query = ''): Promise<void> {
  await page.goto(`${INTRANET}/${query}`)
  await page.click('#sign-in button[type=submit]')
  await expect(page.locator('#portal')).toBeVisible()
}

test.describe('iteration 11: FloorMesh in an intranet’s pages', () => {
  test('criteria 6 and 8: a trusted page shows a live view through its token, hears it and commands it; the light components', async ({
    page,
  }) => {
    const seen = sockets(page)
    const engine: string[] = []
    page.on('request', (request) => {
      const url = request.url()
      if (request.frame() === page.mainFrame() && /\/src\/engine\/|\/engine-|three/.test(url)) {
        engine.push(url)
      }
    })
    const watched = await watchSignIn(page)
    await intranet(page)

    // The page signed in with the intranet's token, once for its map and its components,
    // and the frame took that session and said it is ready (iteration 22).
    await expect(page.locator('#map-status')).toHaveText('Live.')
    expect(watched.exchanges).toEqual(['page'])
    const frame = page.frameLocator('floormesh-map iframe')
    await expect(frame.locator('.live-map .status[data-status]')).toHaveText('live')

    // A command (select, highlight), and the event that comes back (selection).
    const row = page.locator('#fleet tr[data-entity="agv-02"]')
    await row.locator('button[data-do=show]').click()
    await expect(row).toHaveClass(/selected/)
    await expect(page.locator('#map-status')).toHaveText('Live.') // no error

    // A click on a vehicle in the frame: the page hears which.
    const stage = frame.locator('.live-map .stage')
    await expect(async () => {
      const box = (await stage.boundingBox())!
      const at = await stage.evaluate((el) =>
        (
          el as unknown as { engine: { project(id: string): { x: number; y: number } | null } }
        ).engine.project('agv-04'),
      )
      expect(at).not.toBeNull()
      await page.mouse.click(box.x + at!.x, box.y + at!.y + 2)
      await expect(page.locator('#picked')).toHaveText('Picked on the map: agv-04.', {
        timeout: 2000,
      })
    }).toPass({ timeout: 45_000 })

    // <floormesh-entity> follows the picked vehicle, live, subscribed to it alone.
    await expect(page.locator('#entity-title')).toHaveText('agv-04')
    await expect(page.locator('floormesh-entity')).toContainText('agv-04')
    const alone = seen.find((s) =>
      s.sent.some((m) => m.type === 'subscribe' && JSON.stringify(m.entities) === '["agv-03"]'),
    )
    expect(alone, 'the first vehicle’s subscription').toBeDefined()
    const snapshot = alone!.received.find((m) => m.type === 'snapshot')
    expect(((snapshot?.entities ?? []) as { id: string }[]).map((e) => e.id)).toEqual(['agv-03'])
    // <floormesh-alarms> has its view's alarms.
    const alarms = seen.find((s) => s.sent.some((m) => m.view === 'control-room'))
    await expect.poll(() => alarms?.received.some((m) => m.type === 'snapshot')).toBe(true)
    // The components themselves never load the 3D engine: only the map's frame does.
    expect(engine).toEqual([])
    expect(await watched.errors()).toEqual([])
    expect(watched.exchanges).toEqual(['page'])
  })

  test('criterion 6: a frame on a page without the components signs in with the token it is handed', async ({
    page,
  }) => {
    const token = await accessToken(page.request, 'jwt-operator')
    const floormesh = new URL(SITE).origin
    const watched = await watchSignIn(page)
    // A document of the intranet's, written over: a page fulfilled by the test would be
    // no address of the local network, and the browser would not let it frame one.
    await page.goto(`${INTRANET}/intranet.css`)
    await page.setContent(`<!doctype html>
<iframe id="map" src="${SITE}/v/logistics-agv?embed=1" style="width: 800px; height: 500px"></iframe>
<script>
  const frame = document.getElementById('map')
  window.said = []
  addEventListener('message', (event) => {
    if (event.origin !== ${JSON.stringify(floormesh)} || event.source !== frame.contentWindow) return
    window.said.push(event.data.type)
    if (event.data.type === 'floormesh:auth-required')
      frame.contentWindow.postMessage(
        { type: 'floormesh:token', v: 1, token: ${JSON.stringify(token)} },
        ${JSON.stringify(floormesh)},
      )
  })
</script>`)
    const said = () => page.evaluate(() => (window as unknown as { said: string[] }).said)
    await expect.poll(said, { timeout: 60_000 }).toContain('floormesh:ready')
    expect(await said()).not.toContain('floormesh:error')
    expect(watched.exchanges).toEqual(['frame'])
  })

  test('criterion 7: a page of the site that FloorMesh does not trust gets nothing of the session', async ({
    page,
    request,
  }) => {
    test.skip(!ELSEWHERE, 'no untrusted page to open (FLOORMESH_E2E_ELSEWHERE_URL)')
    // A FloorMesh session in this browser, which the untrusted page's requests carry.
    await page.goto(`${SITE}/login`)
    await page.fill('input[name=identifier]', 'operator')
    await page.fill('input[name=password]', PASSWORD)
    await page.click('button[type=submit]')
    await page.waitForURL((url) => url.pathname !== '/login')

    await page.goto(ELSEWHERE!)
    const tried = await page.evaluate(async (floormesh) => {
      const read = await fetch(`${floormesh}/api/maps`, { credentials: 'include' }).then(
        () => 'read',
        () => 'refused',
      )
      const live = await new Promise<string>((resolve) => {
        const socket = new WebSocket(`${floormesh.replace(/^http/, 'ws')}/ws`)
        socket.onopen = () =>
          socket.send(JSON.stringify({ type: 'subscribe', protocol: 1, view: 'logistics-agv' }))
        socket.onmessage = (event) => {
          const message = JSON.parse(String(event.data)) as { type: string; code?: string }
          if (message.type === 'snapshot') resolve('snapshot')
          if (message.type === 'error') resolve(message.code ?? 'error')
        }
        socket.onclose = (event) => resolve(`closed ${event.code}`)
        setTimeout(() => resolve('nothing'), 10_000)
      })
      const frame = document.createElement('iframe')
      frame.src = `${floormesh}/v/logistics-agv?embed=1`
      document.body.append(frame)
      return { read, live }
    }, SITE)
    expect(tried.read).toBe('refused') // CORS: not a trusted origin
    expect(tried.live).toMatch(/^(forbidden_origin|closed 4403)$/)
    // The frame is refused by the page's frame-ancestors, which name the trusted only.
    await expect
      .poll(() => page.frames().some((f) => f.url().startsWith('chrome-error://')))
      .toBe(true)
    const policy = (await request.get(`${SITE}/v/logistics-agv?embed=1`)).headers()[
      'content-security-policy'
    ]
    expect(policy).toContain(`frame-ancestors 'self' `)
    expect(policy).toContain(INTRANET)
    expect(policy).not.toContain(ELSEWHERE!)
    // Messages from such a page never reach a view: it cannot frame one (and a framed
    // view hears its own host only, src/lib/__tests__/embed.spec.ts).
  })

  test("iteration 27: the components speak their page's language, the map's frame too", async ({
    page,
  }) => {
    const watched = await watchSignIn(page)
    await intranet(page)
    await expect(page.locator('#map-status')).toHaveText('Live.')
    const frame = page.frameLocator('floormesh-map iframe')
    await expect(frame.locator('.live-map .status[data-status]')).toHaveText('live')
    await expect(page.locator('floormesh-search input')).toHaveAttribute('aria-label', 'Search')

    // The page turns Italian; each component speaks it as its own lang says so.
    await page.evaluate(() => {
      document.documentElement.lang = 'it'
      for (const id of ['map', 'search', 'alarms']) {
        document.getElementById(id)!.setAttribute('lang', 'it-IT')
      }
    })
    const search = page.locator('floormesh-search input')
    await expect(search).toHaveAttribute('aria-label', 'Cerca')
    await expect(search).toHaveAttribute('placeholder', 'A vehicle, a location, an article')
    await search.fill(`nothing-${RUN}`)
    await expect(page.locator('floormesh-search .results')).toContainText(
      `Niente per «nothing-${RUN}».`,
    )
    // The alarms: none, or their priorities, in Italian.
    await expect
      .poll(() =>
        page.locator('floormesh-alarms').evaluate((element) => {
          const root = element.shadowRoot!
          const note = root.querySelector('.body.note')?.textContent ?? null
          const priorities = [...root.querySelectorAll('.priority')].map((p) => p.textContent)
          const italian = ['urgente', 'alta', 'media', 'bassa']
          const ok =
            note === 'Nessun allarme.' ||
            (note === null &&
              priorities.length > 0 &&
              priorities.every((p) => italian.includes(p!)))
          return ok ? 'in Italian' : JSON.stringify({ note, priorities })
        }),
      )
      .toBe('in Italian')

    // The map's frame opens the view again in Italian, without keeping it as a choice.
    await expect(page.locator('floormesh-map iframe')).toHaveAttribute('src', /[?&]lang=it(&|$)/)
    await expect(frame.locator('html')).toHaveAttribute('lang', 'it')
    await expect(frame.locator('.live-map .status[data-status]')).toHaveText('dal vivo')
    expect(
      await frame.locator('html').evaluate(() => localStorage.getItem('floormesh.locale')),
    ).toBeNull()
    expect(await watched.errors()).toEqual([])
  })

  test('criterion 18: <floormesh-card> shows a card of a view, and runs its button', async ({
    page,
    request,
  }) => {
    const editor = bearer(await accessToken(request, 'jwt-editor'))
    const view = `i11-cards-${RUN}`
    const card = `i11-card-${RUN}`
    const made = await request.post('/api/views', {
      ...editor,
      data: {
        id: view,
        title: 'Cards',
        maps: ['demo-plant'],
        floors: ['A1'],
        filters: { kinds: ['agv', 'card'] },
        visibility: 'workspace',
      },
    })
    expect(made.status(), await made.text()).toBe(201)
    try {
      const placed = await request.post(`/api/views/${view}/entities`, {
        ...editor,
        data: {
          widget: 'card',
          id: card,
          x: 30,
          y: 16,
          floor: 'A1',
          attributes: {
            title: 'Vehicle 1',
            template: '<p>Battery {{values.battery}} %</p>',
            sources: { battery: { entity: 'agv-01', path: 'attributes.battery' } },
            buttons: [{ entity: 'agv-01', action: 'ask-fleet', label: 'Ask about it' }],
          },
        },
      })
      expect(placed.status(), await placed.text()).toBe(201)

      await intranet(page, `?card=${card}&card-view=${view}`)
      const element = page.locator('floormesh-card')
      await expect(element.locator('.title')).toHaveText('Vehicle 1')
      await expect(element.locator('.content')).toContainText(/Battery \d/)
      const ask = element.locator('button[name=action-ask-fleet]')
      await expect(ask).toBeEnabled()
      await ask.click()
      await expect(element.locator('.said')).toContainText(/^Ask about it: done \(.+\)$/)
      await expect(page.locator('#card-said')).toHaveText('ask-fleet on agv-01: done.')
    } finally {
      await request.delete(`/api/views/${view}/entities/${card}`, editor)
      await request.delete(`/api/views/${view}`, editor)
    }
  })
})
