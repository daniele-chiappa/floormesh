/**
 * Iteration 11, part N: the network and the devices. A cable's window with its ends and
 * their ports, a cabinet's front where devices change units and cabinets, devices that
 * fall silent (presence, ADR-0037), devices' messages and their journal, and probes that
 * ask the fleet manager when a vehicle goes into error. Devices of the test come and go
 * on the demo's MQTT broker.
 */
import { expect, test, type APIRequestContext, type Browser, type Page } from '@playwright/test'

import { api, broker, closeContextsAfterEach, gql, panelIds, RUN, signIn } from './support'

closeContextsAfterEach()

type Vec3 = [number, number, number]
type Engine = {
  screenOf(x: number, y: number, z: number): { x: number; y: number } | null
  pickAt(x: number, y: number): void
}

const stage = (page: Page) => page.locator('.live-map .stage')

async function openView(page: Page, user: string, view: string): Promise<void> {
  await signIn(page, user, `/v/${view}`)
  await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
}

/**
 * A window kept open (the AGVs' popups that open by themselves replace the current one):
 * the one there already, or the popup `open` opens, detached.
 */
async function keep(page: Page, selector: string, open: () => Promise<void>) {
  const kept = page.locator(`.entity-window.kept:has(${selector}), .entity-window.kept${selector}`)
  const popup = page.locator(`.entity-popup.popup:has(${selector}), .entity-popup.popup${selector}`)
  await expect(async () => {
    if (await kept.count()) return
    if (!(await popup.count())) await open()
    // An anchored popup at the top may be under the header: no pointer reaches it.
    await popup.locator('button[name=detach]').dispatchEvent('click', undefined, { timeout: 2000 })
    await expect(kept).toHaveCount(1, { timeout: 2000 })
  }).toPass({ timeout: 45_000 })
  return kept
}

/** An entity's window, kept open. */
async function windowOf(page: Page, id: string) {
  await expect.poll(() => panelIds(page)).toContain(id)
  return keep(page, `[data-entity="${id}"]`, () =>
    page.locator('.side-panel .list li', { hasText: id }).first().click(),
  )
}

const CABLE = 'sw-a1-ap-01'

async function cable(request: APIRequestContext) {
  const response = await request.get(`/api/views/network/links/${CABLE}`)
  expect(response.status(), await response.text()).toBe(200)
  return (await response.json()) as { route: { segments: { floor: string; points: Vec3[] }[] } }
}

/**
 * Take in charge, as an operator, the alarms a test raised about its own entity: once the
 * entity is gone, its open alarms stay where it was, and other tests count alarms there.
 */
async function settle(browser: Browser, view: string, subject: string): Promise<void> {
  const operator = await (await browser.newContext()).newPage()
  await signIn(operator, 'operator', '/')
  const { alarms } = (await (await operator.request.get(`/api/views/${view}/alarms`)).json()) as {
    alarms: { id: string; subject: string; acknowledged: boolean }[]
  }
  for (const alarm of alarms.filter((a) => a.subject === subject && !a.acknowledged)) {
    await api(operator.request, 'POST', `/api/views/${view}/alarms/${alarm.id}/acknowledge`, {
      note: 'acceptance test',
    })
  }
}

test.describe('iteration 11: the network and the devices', () => {
  test('criterion 11: a cable’s window shows its two ends, their ports and the ports’ state, a port down in red @smoke', async ({
    page,
  }) => {
    await openView(page, 'operator', 'network')
    // The middle of the cable's longest stretch, where a click picks it.
    let longest: [Vec3, Vec3] | null = null
    for (const segment of (await cable(page.request)).route.segments) {
      for (const [i, a] of segment.points.slice(0, -1).entries()) {
        const b = segment.points[i + 1]!
        const length = Math.hypot(b[0] - a[0], b[1] - a[1])
        if (
          !longest ||
          length > Math.hypot(longest[1][0] - longest[0][0], longest[1][1] - longest[0][1])
        ) {
          longest = [a, b]
        }
      }
    }
    const [a, b] = longest!
    const middle: Vec3 = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2]
    const window = await keep(page, `[data-link="${CABLE}"]`, () =>
      stage(page).evaluate((el, at) => {
        const engine = (el as unknown as { engine: Engine }).engine
        const point = engine.screenOf(...at)!
        engine.pickAt(point.x, point.y)
      }, middle),
    )
    const panel = window.locator('.link-panel')

    const endA = panel.locator('tr[data-end=A]')
    await expect(endA.locator('button[name=open-A]')).toHaveText('SW-A1')
    await expect(endA.locator('td.port')).toHaveText('ge-0/0/1')
    await expect(endA.locator('td.port-state')).toHaveAttribute('data-status', 'up')
    await expect(panel.locator('tr[data-end=B] button[name=open-B]')).toHaveText('AP-01')

    // The switch says its port is down: the window shows it, in red.
    const live = await gql<{
      view: { live: { entities: { id: string; attributes: { ports: object } }[] } }
    }>(page.request, 'query { view(slug: "network") { live { entities { id attributes } } } }')
    const ports = live.view.live.entities.find((e) => e.id === 'SW-A1')!.attributes.ports
    const down = await api(page.request, 'PATCH', '/api/views/network/entities/SW-A1', {
      attributes: { ports: { ...ports, 'ge-0/0/1': { status: 'down' } } },
    })
    expect(down.status(), await down.text()).toBe(200)
    try {
      const state = endA.locator('td.port-state')
      await expect(state).toHaveAttribute('data-status', 'down')
      const [red, green] = (await state.evaluate((el) => getComputedStyle(el).color))
        .match(/\d+/g)!
        .map(Number)
      expect(red!).toBeGreaterThan(green!)
    } finally {
      await api(page.request, 'PATCH', '/api/views/network/entities/SW-A1', {
        attributes: { ports },
      })
    }
  })

  test('criterion 12: in a cabinet’s front a switch changes units and cabinets, its cable follows, an overlap is refused, and without entities:move nothing moves', async ({
    page,
    browser,
  }) => {
    await openView(page, 'operator', 'network')
    const before = JSON.stringify((await cable(page.request)).route)
    const front = (await windowOf(page, 'CAB-A')).locator('.cabinet-front')
    const toast = page.locator('.toast')
    try {
      await front
        .locator('.device[data-device="SW-A1"]')
        .dragTo(front.locator('.unit[data-unit="20"]'))
      await expect(toast).toContainText('SW-A1: CAB-A U20')
      // Its cable is routed again from the switch's new height.
      await expect
        .poll(async () => JSON.stringify((await cable(page.request)).route), { timeout: 15_000 })
        .not.toBe(before)

      const rack = async (cabinet: string, unit: string) => {
        if (!(await front.locator('form.move').isVisible())) {
          await front.locator('button[name="move-SW-A1"]').click()
        }
        await front.locator('form.move select[name=cabinet]').selectOption(cabinet)
        await front.locator('form.move input[name=unit]').fill(unit)
        await front.locator('form.move button[name=rack]').click()
      }
      await rack('CAB-B', '8') // where SW-B1 is
      await expect(toast).toContainText("'SW-B1' is in U8 of 'CAB-B'")
      await rack('CAB-B', '2')
      await expect(toast).toContainText('SW-A1: CAB-B U2')

      // Without entities:move: the same front, nothing to drag nor to move.
      const viewer = await (await browser.newContext()).newPage()
      await openView(viewer, 'viewer', 'network')
      const theirs = (await windowOf(viewer, 'CAB-B')).locator('.cabinet-front')
      await expect(theirs.locator('.device[data-device="SW-A1"]')).toBeVisible()
      await expect(theirs.locator('.device[draggable=true]')).toHaveCount(0)
      await expect(theirs.locator('button[name^="move-"]')).toHaveCount(0)
    } finally {
      const back = await api(page.request, 'POST', '/api/views/network/entities/SW-A1/slot', {
        container: 'CAB-A',
        slot: 38,
      })
      expect(back.status(), await back.text()).toBe(200)
    }
  })

  test('criterion 13: a device that stops talking goes offline after its offline_after and a tick, raises the example alarm, and is back with its next message', async ({
    page,
    browser,
  }) => {
    test.setTimeout(240_000)
    const id = `e2e-sensor-${RUN}`
    const topic = `floormesh/demo-plant/entities/sensor/${id}`
    const mqtt = await broker()
    const say = () =>
      mqtt.publishAsync(topic, JSON.stringify({ x: 14, y: 12, status: 'ok', temperature: 21.5 }), {
        qos: 1,
      })
    type Seen = {
      id: string
      status: string
      presence: { offline_since: string | null; expected: boolean } | null
    }
    await signIn(page, 'viewer', '/')
    const seen = async () =>
      (
        await gql<{ view: { live: { entities: Seen[] } } }>(
          page.request,
          'query { view(slug: "wallboard") { live { entities { id status presence } } } }',
        )
      ).view.live.entities.find((e) => e.id === id)
    try {
      await say()
      await expect.poll(async () => (await seen())?.status).toBe('ok')
      const quiet = Date.now()
      await expect.poll(async () => (await seen())?.status, { timeout: 90_000 }).toBe('offline')
      expect(Date.now() - quiet).toBeLessThan(30_000 + 5_000 + 15_000) // offline_after, a tick, slack
      const presence = (await seen())!.presence!
      expect([presence.offline_since !== null, presence.expected]).toEqual([true, true])
      // The example rule: a device expected now, offline for 30 s.
      await expect
        .poll(
          async () => {
            const { alarms } = (await (
              await page.request.get('/api/views/wallboard/alarms')
            ).json()) as {
              alarms: { rule: string; subject: string; active: boolean }[]
            }
            return alarms.some((a) => a.rule === 'device-offline' && a.subject === id && a.active)
          },
          { timeout: 90_000 },
        )
        .toBe(true)

      await say()
      await expect.poll(async () => (await seen())?.status, { timeout: 15_000 }).toBe('ok')
      expect((await seen())!.presence?.offline_since ?? null).toBeNull()
    } finally {
      await settle(browser, 'wallboard', id)
      await mqtt.publishAsync(topic, '', { qos: 1 })
      await mqtt.endAsync()
    }
  })

  test('criterion 14: a bench’s error message on MQTT is in its window and its journal, raises the rule on messages, and is seen again in the replay', async ({
    page,
    browser,
  }) => {
    const view = `i11-benches-${RUN}`
    const id = `e2e-bench-${RUN}`
    const topic = `floormesh/demo-plant/entities/workbench/${id}`
    await signIn(page, 'admin', '/')
    const made = await api(page.request, 'POST', '/api/views', {
      id: view,
      title: 'Benches',
      // In the production hall: its alarm stays there once the bench is gone, out of the
      // ground floor's views, whose alarms other tests count.
      maps: ['demo-production'],
      floors: ['P1'],
      filters: { kinds: ['workbench'] },
      visibility: 'workspace',
    })
    expect(made.status(), await made.text()).toBe(201)
    const mqtt = await broker()
    try {
      await mqtt.publishAsync(
        topic,
        JSON.stringify({ x: 40, y: 25, floor: 'P1', status: 'ok', phase: 'running' }),
        {
          qos: 1,
        },
      )
      const said = JSON.stringify({ message: 'Spindle overheating', severity: 'error', code: 'E7' })
      await expect
        .poll(async () =>
          (await page.request.get(`/api/views/${view}/entities/${id}/messages`)).status(),
        )
        .toBe(200)
      await mqtt.publishAsync(topic, said, { qos: 1 })

      type Journal = {
        messages: { ts: string; severity: string; code: string | null; text: string }[]
      }
      const journal = async () =>
        (
          (await (
            await page.request.get(`/api/views/${view}/entities/${id}/messages`)
          ).json()) as Journal
        ).messages
      await expect.poll(async () => (await journal()).length).toBe(1)
      const [message] = await journal()
      expect([message!.severity, message!.code, message!.text]).toEqual([
        'error',
        'E7',
        'Spindle overheating',
      ])

      // The rule on devices' messages: an alarm for an error.
      await expect
        .poll(async () => {
          const { alarms } = (await (
            await page.request.get(`/api/views/${view}/alarms`)
          ).json()) as {
            alarms: { rule: string; message: string | null }[]
          }
          return alarms.some(
            (a) => a.rule === 'device-error' && a.message === `${id}: Spindle overheating`,
          )
        })
        .toBe(true)

      // In its window, live.
      await page.goto(`/v/${view}`)
      const window = await windowOf(page, id)
      await expect(window.locator('.entity-messages li[data-severity=error] .text')).toHaveText(
        'E7 Spindle overheating',
      )

      // In the replay, a little after it was said.
      const at = new Date(Date.parse(message!.ts) + 3000).toISOString()
      await page.goto(`/v/${view}?at=${encodeURIComponent(at)}`)
      await expect(page.locator('.replay-bar')).toBeVisible()
      const replayed = await windowOf(page, id)
      await expect(replayed.locator('.entity-messages li .text')).toHaveText(
        'E7 Spindle overheating',
      )
    } finally {
      await settle(browser, view, id)
      await mqtt.publishAsync(topic, '', { qos: 1 })
      await mqtt.endAsync()
      await api(page.request, 'DELETE', `/api/views/${view}`)
    }
  })

  test('criterion 15: a vehicle going into error from online gets the fleet manager’s diagnosis once per cooldown; one back from offline, none', async ({
    page,
  }) => {
    const vehicle = `e2e-probed-${RUN}` // ids of its own: the suite's other AGVs have pasts
    const returning = `e2e-probed-back-${RUN}`
    const mqtt = await broker()
    const say = (id: string, status: string) =>
      mqtt.publishAsync(
        `floormesh/demo-plant/entities/agv/${id}`,
        JSON.stringify({ x: 20, y: 22, status }),
        {
          qos: 1,
        },
      )
    await signIn(page, 'viewer', '/')
    type Journal = { messages: { source: string; text: string }[] }
    const diagnoses = async (id: string) => {
      const response = await page.request.get(`/api/views/wallboard/entities/${id}/messages`)
      if (!response.ok()) return null
      return ((await response.json()) as Journal).messages.filter(
        (m) => m.source === 'probe:diagnose',
      )
    }
    try {
      await say(vehicle, 'moving')
      await expect.poll(async () => (await diagnoses(vehicle))?.length).toBe(0)
      await say(vehicle, 'error')
      await expect.poll(async () => (await diagnoses(vehicle))?.length, { timeout: 30_000 }).toBe(1)
      expect((await diagnoses(vehicle))![0]!.text).toMatch(/^Diagnosis: .+\. .+$/)

      await say(vehicle, 'moving') // and into error again, within the probe's cooldown
      await say(vehicle, 'error')
      await say(returning, 'offline') // back from silence, in error
      await say(returning, 'error')
      await expect.poll(async () => (await diagnoses(returning))?.length).toBe(0)
      await page.waitForTimeout(8000) // what a probe started would have said by now
      expect((await diagnoses(vehicle))!.length).toBe(1)
      expect((await diagnoses(returning))!.length).toBe(0)
    } finally {
      for (const id of [vehicle, returning]) {
        await mqtt.publishAsync(`floormesh/demo-plant/entities/agv/${id}`, '', { qos: 1 })
      }
      await mqtt.endAsync()
    }
  })
})
