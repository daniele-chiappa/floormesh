/**
 * Iteration 9 on the demo's production hall (floor P1): sirens sounded by
 * alarms and told on MQTT, a siren out of order, people walking the walkways,
 * operators and their team leader, the toilet's privacy, an evacuation and
 * its roll call. The crews are simulated (`sim-asm`, `sim-mac`); what they do
 * is read through views (GraphQL and REST), as a client would.
 */
import { expect, test, type APIRequestContext, type Browser, type Page } from '@playwright/test'

import {
  api,
  broker,
  closeContextsAfterEach,
  eventually,
  outsideBreaks,
  RUN,
  signIn,
  viewEntities,
} from './support'

closeContextsAfterEach()

type Point = [number, number]

async function admin(browser: Browser): Promise<Page> {
  const page = await (await browser.newContext()).newPage()
  await signIn(page, 'admin', '/')
  return page
}

async function newRule(request: APIRequestContext, rule: Record<string, unknown>): Promise<string> {
  const created = await api(request, 'POST', '/api/alarm-rules', rule)
  expect(created.status(), await created.text()).toBe(201)
  return String(rule.id)
}

/** A siren's sound, as a view shows it. */
async function sound(request: APIRequestContext, view: string, siren: string): Promise<unknown> {
  const live = await viewEntities(request, view)
  return live.entities.find((e) => e.id === siren)?.attributes.sound
}

/**
 * The admin, seeing people as they are for this test (a team of its own with
 * `persons:full`), and a view of the hall showing them so.
 */
async function seeingPeople(page: Page): Promise<{ view: string; cleanup(): Promise<void> }> {
  const me = (await (await api(page.request, 'GET', '/api/auth/me')).json()) as { id: string }
  const team = await api(page.request, 'POST', '/api/teams', {
    name: `e2e-full-${RUN}`,
    access: 'read',
    includes_all: true,
    permissions: ['persons:full'],
  })
  expect(team.status(), await team.text()).toBe(201)
  const { id } = (await team.json()) as { id: string }
  await api(page.request, 'PUT', `/api/teams/${id}/members/${me.id}`)
  const view = `i9-p1-full-${RUN}`
  const created = await api(page.request, 'POST', '/api/views', {
    id: view,
    title: 'P1 as it is',
    maps: ['demo-production'],
    floors: ['P1'],
    privacy: { persons: 'full' },
    visibility: 'private',
  })
  expect(created.status(), await created.text()).toBe(201)
  return {
    view,
    async cleanup() {
      await api(page.request, 'DELETE', `/api/views/${view}`)
      await api(page.request, 'DELETE', `/api/teams/${id}`)
    },
  }
}

function near(a: { x: number; y: number }, [x, y]: Point, within: number): boolean {
  return Math.hypot(a.x - x, a.y - y) <= within
}

test.describe('iteration 9, the production hall', () => {
  test('criteria 12 and 13: an urgent alarm sounds its department’s siren, is told on MQTT, and silence comes with taking it in charge @smoke', async ({
    browser,
  }) => {
    const page = await admin(browser)
    const mqtt = await broker()
    const rule = `i9-urgent-${RUN}`
    const told: Record<string, unknown>[] = []
    await mqtt.subscribeAsync(`floormesh/demo-plant/alarms/urgent/${rule}/#`, { qos: 1 })
    mqtt.on('message', (_topic, payload) => told.push(JSON.parse(payload.toString())))
    try {
      await newRule(page.request, {
        id: rule,
        title: 'A bench on fire (test)',
        priority: 'urgent',
        kinds: ['workbench'],
        where: "id == 'wb-a3'",
        when: 'attributes.phase != null', // whatever it does: set up, stopped too
        message: '{id} needs someone',
      })
      // Its department's siren sounds within a couple of seconds; the other one does not.
      await expect
        .poll(() => sound(page.request, 'production', 'SIR-ASM'), { timeout: 10_000 })
        .toBe('continuous')
      expect(await sound(page.request, 'production', 'SIR-MAC')).not.toBe('continuous')
      // The control room's channel heard of it, with the notification's id.
      await expect.poll(() => told.length, { timeout: 15_000 }).toBeGreaterThan(0)
      const [notification] = told as {
        alarm: { rule: string; subject: string }
        notification: string
        level: number
      }[]
      expect([notification!.alarm.rule, notification!.alarm.subject, notification!.level]).toEqual([
        rule,
        'wb-a3',
        1,
      ])
      expect(notification!.notification).toBeTruthy()
      // Taken in charge: the siren goes silent.
      const alarms = (await (
        await api(page.request, 'GET', '/api/views/production/alarms')
      ).json()) as {
        alarms: { id: string; rule: string }[]
      }
      const alarm = alarms.alarms.find((a) => a.rule === rule)!
      await signIn(page, 'operator', '/')
      const taken = await api(
        page.request,
        'POST',
        `/api/views/production/alarms/${alarm.id}/acknowledge`,
        {
          note: 'on it',
        },
      )
      expect(taken.status(), await taken.text()).toBe(200)
      // (another alarm of the department may keep it at its own tone)
      await expect
        .poll(() => sound(page.request, 'production', 'SIR-ASM'), { timeout: 15_000 })
        .not.toBe('continuous')
    } finally {
      await mqtt.endAsync()
      await signIn(page, 'admin', '/')
      await api(page.request, 'DELETE', `/api/alarm-rules/${rule}`)
    }
  })

  test('criterion 13: a siren that does not answer goes out of order and opens its alarm @smoke', async ({
    browser,
  }) => {
    const page = await admin(browser)
    const mqtt = await broker()
    const forklift = `e2e-fire-${RUN}`
    const rule = `i9-a1-urgent-${RUN}`
    const view = `i9-a1-sirens-${RUN}`
    try {
      await api(page.request, 'POST', '/api/views', {
        id: view,
        title: 'A1 sirens',
        maps: ['demo-plant'],
        floors: ['A1'],
        filters: { kinds: ['siren', 'forklift'] },
        visibility: 'workspace',
      })
      await newRule(page.request, {
        id: rule,
        title: 'A forklift on fire (test)',
        priority: 'urgent',
        kinds: ['forklift'],
        where: `id == '${forklift}'`,
        when: "status == 'fire'",
      })
      await mqtt.publishAsync(
        `floormesh/demo-plant/entities/forklift/${forklift}`,
        JSON.stringify({ x: 20, y: 12, status: 'fire' }),
        { qos: 1 },
      )
      // A1 has no places: every siren of the floor sounds; SIR-02 answers nothing.
      await expect
        .poll(() => sound(page.request, view, 'SIR-01'), { timeout: 10_000 })
        .toBe('continuous')
      const fault = await eventually(async () => {
        const found = (await (
          await api(page.request, 'GET', `/api/views/${view}/alarms`)
        ).json()) as {
          alarms: { id: string; rule: string; subject: string; message: string | null }[]
        }
        return found.alarms.find((a) => a.rule === 'siren-fault' && a.subject === 'SIR-02')
      }, 20_000)
      expect(fault.message).toBe('SIR-02 did not activate: no answer')
      // Both taken in charge: SIR-01 goes silent.
      await signIn(page, 'operator', '/')
      const listed = (await (
        await api(page.request, 'GET', `/api/views/${view}/alarms`)
      ).json()) as {
        alarms: { id: string; rule: string }[]
      }
      for (const a of listed.alarms.filter((a) => a.rule === rule || a.rule === 'siren-fault')) {
        await api(page.request, 'POST', `/api/views/${view}/alarms/${a.id}/acknowledge`, {
          note: 'e2e',
        })
      }
      await expect.poll(() => sound(page.request, view, 'SIR-01'), { timeout: 15_000 }).toBe('off')
    } finally {
      await mqtt.publishAsync(`floormesh/demo-plant/entities/forklift/${forklift}`, '', { qos: 1 })
      await mqtt.endAsync()
      await signIn(page, 'admin', '/')
      await api(page.request, 'DELETE', `/api/alarm-rules/${rule}`)
      await api(page.request, 'DELETE', `/api/views/${view}`)
    }
  })

  test('criterion 15: simulated people walk on the walkways, around the racks @smoke', async ({
    browser,
  }) => {
    const page = await admin(browser)
    type Primitive = {
      kind: string
      shape?: Point[]
      properties: Record<string, unknown>
      center?: Point
      theta?: number
      width?: number
      depth?: number
    }
    const scene = (await (
      await api(page.request, 'GET', '/api/views/production/floors/P1/scene.json')
    ).json()) as { primitives: Primitive[] }
    const areas = scene.primitives.filter(
      (p) => p.kind === 'zone' && ['walkway', 'amenity'].includes(String(p.properties.type)),
    )
    // Doors lead from one walkway to the next: their way through counts too.
    const doors = scene.primitives.filter((p) =>
      ['door', 'gate', 'sectional_door'].includes(p.kind),
    )
    const inDoor = (door: Primitive, x: number, y: number): boolean => {
      const [cx, cy] = door.center!
      const [dx, dy] = [x - cx, y - cy]
      const along = dx * Math.cos(door.theta!) + dy * Math.sin(door.theta!)
      const across = -dx * Math.sin(door.theta!) + dy * Math.cos(door.theta!)
      return Math.abs(along) <= door.width! / 2 && Math.abs(across) <= door.depth! / 2 + 0.5
    }
    const racks = scene.primitives.filter((p) => p.kind === 'rack')
    const inside = (shape: Point[], x: number, y: number, margin = 0): boolean => {
      const xs = shape.map((p) => p[0])
      const ys = shape.map((p) => p[1])
      return (
        x >= Math.min(...xs) - margin &&
        x <= Math.max(...xs) + margin &&
        y >= Math.min(...ys) - margin &&
        y <= Math.max(...ys) + margin
      )
    }
    let seen = 0
    for (let n = 0; n < 12; n++) {
      const live = await viewEntities(page.request, 'production')
      for (const person of live.entities.filter((e) => e.kind === 'person')) {
        const { x, y } = person.position
        seen++
        expect(
          areas.some((a) => inside(a.shape!, x, y, 0.05)) || doors.some((d) => inDoor(d, x, y)),
          `${x},${y} off the walkways`,
        ).toBe(true)
        expect(
          racks.some((r) => inside(r.shape!, x, y, 0.2)),
          `${x},${y} in a rack`,
        ).toBe(false)
      }
      await page.waitForTimeout(1000)
    }
    expect(seen).toBeGreaterThan(20)
  })

  test('criteria 16 and 17: operators badge in and work their benches; the team leader walks to a bench in alarm', async ({
    browser,
  }) => {
    test.setTimeout(660_000)
    const page = await admin(browser)
    const full = await seeingPeople(page)
    const rule = `i9-lead-${RUN}`
    try {
      // Not in a break of the demo's calendar, nor into one: operators leave their benches
      // in it, for the 15 minutes it lasts. The plant's calendar is the hall's, as the
      // planner sees it.
      const planner = await (await browser.newContext()).newPage()
      await signIn(planner, 'planner', '/')
      await outsideBreaks(planner.request, 'production', 8 * 60_000)
      // Badged in at their departments' clocks, at their benches (once the shift is on:
      // between shifts, or back from an evacuation, they are still on their way).
      const live = await eventually(async () => {
        const now = await viewEntities(page.request, full.view)
        const operators = now.entities.filter(
          (e) => e.kind === 'person' && /^(asm|mac)-\d+$/.test(e.id),
        )
        const running = now.entities.filter(
          (e) => e.kind === 'workbench' && e.attributes.phase === 'running',
        )
        // A clock's last reading is someone's: at the end of a shift, someone badging out,
        // and the next operator badges in 3 minutes later. Both departments' clocks can say
        // `out` at once, the benches running all the same.
        const clocks = now.entities.filter((e) => e.kind === 'time_clock')
        const badgedIn = clocks.some((c) => c.attributes.last_direction === 'in')
        return operators.length > 4 && running.length > 3 && badgedIn && now
        // Breaks, errands and stops of several operators at once keep the benches idle for
        // up to some 4 minutes (measured with the crews' shifts staggered).
      }, 480_000)
      const clocks = live.entities.filter((e) => e.kind === 'time_clock')
      expect(clocks.map((c) => c.attributes.last_direction)).toContain('in')

      // An alarm about wb-m4: Machining's team leader walks there.
      await newRule(page.request, {
        id: rule,
        title: 'Look at this bench (test)',
        priority: 'high',
        kinds: ['workbench'],
        where: "id == 'wb-m4'",
        when: 'attributes.phase != null', // whatever it does: set up, stopped too
      })
      await eventually(async () => {
        const now = await viewEntities(page.request, full.view)
        const leader = now.entities.find((e) => e.id === 'mac-lead')
        return leader && near(leader.position, [67, 30.7], 0.6) // beside its operator
      }, 150_000) // after the benches they may be fixing already
    } finally {
      await api(page.request, 'DELETE', `/api/alarm-rules/${rule}`)
      await full.cleanup()
    }
  })

  test('criterion 18: nobody is seen in the toilet, a privacy zone @smoke', async ({ browser }) => {
    const page = await admin(browser)
    const full = await seeingPeople(page)
    const mqtt = await broker()
    const person = `e2e-private-${RUN}`
    const topic = `floormesh/demo-plant/entities/person/${person}`
    const shown = async () =>
      (await viewEntities(page.request, full.view)).entities.some((e) => e.id === person)
    try {
      await mqtt.publishAsync(topic, JSON.stringify({ x: 20, y: 5, floor: 'P1' }), { qos: 1 })
      await expect.poll(shown).toBe(true) // in the corridor, as they are
      await mqtt.publishAsync(topic, JSON.stringify({ x: 3, y: 5, floor: 'P1' }), { qos: 1 })
      await expect.poll(shown).toBe(false) // in the toilet: nowhere
      await mqtt.publishAsync(topic, JSON.stringify({ x: 3.5, y: 6, floor: 'P1' }), { qos: 1 })
      await page.waitForTimeout(1500)
      expect(await shown()).toBe(false)
      await mqtt.publishAsync(topic, JSON.stringify({ x: 20, y: 5, floor: 'P1' }), { qos: 1 })
      await expect.poll(shown).toBe(true) // out again
    } finally {
      await mqtt.publishAsync(topic, '', { qos: 1 })
      await mqtt.endAsync()
      await full.cleanup()
    }
  })

  test('criterion 19: an evacuation sounds every siren, everyone reaches the muster point, the roll call counts down to nobody missing', async ({
    browser,
  }) => {
    const page = await (await browser.newContext()).newPage()
    await signIn(page, 'operator', '/v/control-room')
    const rollCall = async () =>
      (await (await api(page.request, 'GET', '/api/views/control-room/evacuation')).json()) as {
        active: boolean
        roll_call: { place: string; present: number; arrived: number; missing: number }[]
        people: unknown[] | null
      }
    try {
      page.on('dialog', (dialog) => void dialog.accept())
      await page.locator('.live-map .toolbar button[name=rollcall]').click()
      const panel = page.locator('.entity-window[data-tool=rollcall]')
      await panel.locator('input[name=evacuation-note]').fill('e2e drill')
      await panel.locator('button[name=call-evacuation]').click()
      await expect(page.locator('.evacuation-banner')).toBeVisible()
      // Every siren, whatever the alarms want.
      for (const siren of ['SIR-ASM', 'SIR-MAC', 'SIR-SRV']) {
        await expect
          .poll(() => sound(page.request, 'production', siren), { timeout: 15_000 })
          .toBe('evacuation')
      }
      const started = await rollCall()
      const everyone = started.roll_call.find((l) => l.place === 'all')!
      expect(everyone.present).toBeGreaterThan(4)
      expect(started.people).toBeNull() // the control room counts people, it does not name them
      await expect(panel.locator('tr[data-place="assembly"]')).toBeVisible()
      // They walk to the yard: nobody missing after a while.
      await eventually(
        async () => {
          const now = await rollCall()
          return now.roll_call.find((l) => l.place === 'all')?.missing === 0
        },
        180_000,
        3000,
      )
      await expect(panel.locator('tr[data-place="all"] .missing')).toHaveText('0', {
        timeout: 10_000,
      })
      await panel.locator('button[name=end-evacuation]').click()
      await expect(page.locator('.evacuation-banner')).toHaveCount(0, { timeout: 10_000 })
      await expect
        .poll(() => sound(page.request, 'production', 'SIR-ASM'), { timeout: 15_000 })
        .not.toBe('evacuation')
    } finally {
      if ((await rollCall()).active)
        await api(page.request, 'DELETE', '/api/views/control-room/evacuation')
    }
  })
})
