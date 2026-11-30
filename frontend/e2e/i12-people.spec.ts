/**
 * Iteration 12, parts P and X: people assigned to benches, and the exchanges with the
 * systems that plan them (ADR-0041, ADR-0042; docs/people.md, docs/connectors.md).
 *
 * The test makes what it needs and removes it: a person of its own, a `webhook-out`
 * instance telling the token service's receiver (`/webhooks/flaky`, which refuses each
 * delivery the first time) of that person's assignments, a `webhook-in` instance for a
 * system's token, a view hiding people. A delivery waiting across a restart of the
 * backend is the unit suite's (tests/api/test_connector_deliveries.py).
 */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import {
  api,
  bearer,
  closeContextsAfterEach,
  eventually,
  INTRANET,
  RUN,
  signIn,
  viewEntities,
} from './support'

closeContextsAfterEach()

const PERSON = { display_name: `Ivo Dodici ${RUN}`, external_id: `I12-${RUN}`.toUpperCase() }
const OUT = `i12-out-${RUN}`
const IN = `i12-in-${RUN}`
const HIDDEN = `i12-hidden-${RUN}`
const BENCH = 'wb-a5'
const PSEUDONYM = /^person-[0-9a-f]{16}$/

interface Assignment {
  id: string
  person: string
  target: { kind: string; id: string }
  shift: string | null
  date: string | null
  source: string
  external_id: string | null
  revision: number
}
interface Received {
  event: string
  tries: number
  body: { change?: string; assignment?: string }
}
interface Deliveries {
  deliveries: { id: string; event: string; summary: string; state: string; attempts: number }[]
}

/** What the token service's receiver took of this test's assignments. */
async function received(request: APIRequestContext, assignment: string): Promise<Received[]> {
  const response = await request.get(`${INTRANET}/webhooks/flaky`)
  expect(response.ok()).toBe(true)
  return ((await response.json()) as Received[]).filter((r) => r.body.assignment === assignment)
}

async function assignmentsOf(request: APIRequestContext, person: string): Promise<Assignment[]> {
  const from = new Date(Date.now() - 86_400_000).toISOString()
  const to = new Date(Date.now() + 5 * 86_400_000).toISOString()
  const query = new URLSearchParams({ from, to, person })
  const response = await request.get(`/api/views/production/assignments?${query}`)
  expect(response.ok(), await response.text()).toBe(true)
  return ((await response.json()) as { assignments: Assignment[] }).assignments
}

async function deliveries(request: APIRequestContext): Promise<Deliveries['deliveries']> {
  const response = await request.get(`/api/connectors/instances/${OUT}/deliveries`)
  expect(response.ok(), await response.text()).toBe(true)
  return ((await response.json()) as Deliveries).deliveries
}

/** The bench's attributes as `view` shows them. */
async function benchOn(request: APIRequestContext, view: string) {
  const bench = (await viewEntities(request, view)).entities.find((e) => e.id === BENCH)
  expect(bench, `${BENCH} on ${view}`).toBeDefined()
  return bench!.attributes
}

test.describe('iteration 12: people and the systems that plan them', () => {
  let personId = ''
  let push = ''
  let full = ''
  const tokens: string[] = []

  test.beforeAll(async ({ browser }) => {
    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin', '/')
    // The production system's token (it pushes), and an auditor's (it reads people in full).
    const token = async (name: string, permissions: string[]) => {
      const made = await api(admin.request, 'POST', '/api/tokens', {
        name: `${name} ${RUN}`,
        includes_all: true,
        permissions,
      })
      expect(made.status(), await made.text()).toBe(201)
      const body = (await made.json()) as {
        token: { id: string; account: { username: string } }
        secret: string
      }
      tokens.push(body.token.id)
      return body
    }
    const pusher = await token('I12 MES', ['connectors:push'])
    push = pusher.secret
    full = (await token('I12 audit', ['persons:full'])).secret

    const instances = [
      {
        id: OUT,
        type: 'webhook-out',
        config: {
          events: ['assignment.created', 'assignment.changed', 'assignment.ended'],
          source: IN, // what IN wrote is not told back
          secret: 'file:/workspace/examples/sites/demo-plant/mes-webhook.secret',
          requests: [
            {
              when: `event.person_external_id == '${PERSON.external_id}'`,
              url: 'http://token-service:8000/webhooks/flaky?assignment={event.assignment}',
              body: {
                change: '{event.type}',
                assignment: '{event.assignment}',
                revision: '{event.revision}',
                target: '{event.target}',
                source: '{event.source}',
              },
            },
          ],
        },
      },
      {
        id: IN,
        type: 'webhook-in',
        config: {
          accounts: [pusher.token.account.username],
          routes: [
            {
              path: 'assignments',
              assignment: {
                external_id: '$.id',
                person: '$.person',
                target: '$.bench',
                shift: '$.shift',
                date: '$.date',
                ended: '$.cancelled',
              },
            },
            {
              path: 'entities/{kind}',
              mapping: {
                id: '$.id',
                kind: '{kind}',
                position: { x: '$.x', y: '$.y', floor: 'W1' },
                attributes: { load: '$.load' },
              },
              message: { text: '$.note' },
            },
            {
              path: 'docks',
              location: { map: 'demo-warehouse', code: '$.dock', occupancy: '$.state' },
            },
          ],
        },
      },
    ]
    for (const instance of instances) {
      const made = await api(admin.request, 'POST', '/api/connectors/instances', instance)
      expect(made.status(), await made.text()).toBe(201)
    }
    const view = await api(admin.request, 'POST', '/api/views', {
      id: HIDDEN,
      title: `Production, people hidden ${RUN}`,
      maps: ['demo-production'],
      floors: ['P1'],
      privacy: { persons: 'hidden' },
      visibility: 'workspace',
    })
    expect(view.status(), await view.text()).toBe(201)
    await admin.context().close()

    const planner = await (await browser.newContext()).newPage()
    await signIn(planner, 'planner', '/')
    const person = await api(planner.request, 'POST', '/api/people', PERSON)
    expect(person.status(), await person.text()).toBe(201)
    personId = ((await person.json()) as { id: string }).id
    await planner.context().close()
  })

  test.afterAll(async ({ browser }) => {
    const planner = await (await browser.newContext()).newPage()
    await signIn(planner, 'planner', '/')
    if (personId) await api(planner.request, 'DELETE', `/api/people/${personId}`) // and theirs
    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin', '/')
    for (const id of [OUT, IN])
      await api(admin.request, 'DELETE', `/api/connectors/instances/${id}`)
    await api(admin.request, 'DELETE', `/api/views/${HIDDEN}`)
    for (const id of tokens) await api(admin.request, 'DELETE', `/api/tokens/${id}`)
  })

  /** The production hall as the planner sees it, the Assignments panel open. */
  async function plan(page: Page) {
    await signIn(page, 'planner', '/v/production')
    await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
    await page.click('button[name=assignments]')
    return page.locator('.assignments-panel')
  }

  test('criteria 5 and 7: a person dragged onto a bench is assigned for the shift, and the system hears it once, signed and retried; what it writes comes back to no one; an old If-Match is refused @smoke', async ({
    page,
    browser,
    request,
  }) => {
    test.setTimeout(240_000)
    const panel = await plan(page)
    await panel.locator('input[name=people-query]').fill(PERSON.display_name)
    const person = panel.locator(`li[data-person="${personId}"]`)
    await expect(person).toBeVisible()
    const shift = (await panel.locator('select[name=shift]').inputValue()).split(':')[1]
    expect(shift).toBeTruthy()

    // Dragged onto the bench, where the engine has it.
    const bench = (await viewEntities(page.request, 'production')).entities.find(
      (e) => e.id === BENCH,
    )!
    const stage = page.locator('.live-map .stage')
    const at = await stage.evaluate(
      (el, [x, y]) => {
        const engine = (
          el as unknown as {
            engine: {
              screenOf(x: number, y: number): { x: number; y: number }
              entityAt(x: number, y: number): string | null
            }
          }
        ).engine
        const point = engine.screenOf(x!, y!)
        return { ...point, entity: engine.entityAt(point.x, point.y) }
      },
      [bench.position.x, bench.position.y],
    )
    expect(at.entity).toBe(BENCH)
    await person.dragTo(stage, { targetPosition: { x: at.x, y: at.y }, force: true })
    await expect(panel.locator(`tr[data-target="${BENCH}"] .chip`)).toContainText(
      PERSON.display_name,
    )
    const [dragged] = await assignmentsOf(page.request, personId)
    expect(dragged).toMatchObject({
      target: { kind: 'entity', id: BENCH },
      shift,
      source: 'manual',
    })

    // The system takes one delivery of it, signed (the receiver checks), after a refusal.
    const heard = await eventually(async () => {
      const got = await received(request, dragged!.id)
      return got.length ? got : null
    }, 60_000)
    expect(heard).toEqual([
      expect.objectContaining({
        event: 'assignment.created',
        tries: 2,
        body: expect.objectContaining({ change: 'assignment.created', target: BENCH }),
      }),
    ])

    // The system's own assignment, pushed: FloorMesh has it, as the system's.
    const day = new Date(Date.now() + 86_400_000).toISOString().slice(0, 10)
    const pushed = await request.post(`/api/connectors/${IN}/push/assignments`, {
      ...bearer(push),
      data: {
        id: `X-${RUN}`,
        person: PERSON.external_id,
        bench: 'wb-a4',
        shift: 'afternoon',
        date: day,
      },
    })
    expect(pushed.status(), await pushed.text()).toBe(200)
    expect(await pushed.json()).toMatchObject({ assignments: 1, problems: [] })
    const theirs = (await assignmentsOf(page.request, personId)).find((a) => a.source === IN)
    expect(theirs).toMatchObject({
      external_id: `X-${RUN}`,
      target: { id: 'wb-a4' },
      shift: 'afternoon',
      date: day,
    })

    // The bench changed with the revision read; an older one is refused.
    const url = `/api/views/production/assignments/${dragged!.id}`
    const write = {
      person: personId,
      target: { kind: 'entity', id: 'wb-a3' },
      shift,
      date: dragged!.date,
    }
    const ifMatch = (revision: number) => ({
      'X-FloorMesh-Request': '1',
      'If-Match': `"${revision}"`,
    })
    const changed = await page.request.put(url, { headers: ifMatch(1), data: write })
    expect(changed.status(), await changed.text()).toBe(200)
    expect(((await changed.json()) as Assignment).revision).toBe(2)
    expect((await page.request.put(url, { headers: ifMatch(1), data: write })).status()).toBe(412)

    // The change reaches the system; what the system wrote never went into the outbox.
    await eventually(async () => {
      const got = await received(request, dragged!.id)
      return got.some((r) => r.body.change === 'assignment.changed')
    }, 60_000)
    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin', '/connectors')
    const log = await deliveries(admin.request)
    expect(log.filter((d) => d.summary.includes(theirs!.id))).toEqual([])
    expect(await received(request, theirs!.id)).toEqual([])
    expect(
      log.filter((d) => d.summary.includes(dragged!.id)).map((d) => [d.event, d.state]),
    ).toEqual([
      ['assignment.changed', 'delivered'],
      ['assignment.created', 'delivered'],
    ])

    // Criterion 7: the deliveries' log on the Connectors page, each tried twice.
    await admin.locator(`tr[data-connector="${OUT}"] a`).click()
    const rows = admin.locator('table.deliveries tr[data-delivery]')
    await expect(rows).toHaveCount(2)
    await expect(rows.first()).toContainText('assignment.changed')
    await expect(rows.first()).toContainText('delivered after 2 attempts')
    await expect(rows.first()).toContainText(dragged!.id)
  })

  test('criterion 6: a bench shows its people as pseudonyms in an anonymized view and not at all where people are hidden; their history only with persons:full', async ({
    page,
    request,
  }) => {
    test.setTimeout(150_000)
    const panel = await plan(page)
    // Assigned now, for a quarter of an hour.
    const made = await api(page.request, 'POST', '/api/views/production/assignments', {
      person: personId,
      target: { kind: 'entity', id: BENCH },
      start: new Date(Date.now() - 60_000).toISOString(),
      end: new Date(Date.now() + 15 * 60_000).toISOString(),
    })
    expect(made.status(), await made.text()).toBe(201)
    const now = (await made.json()) as Assignment

    const shown = await eventually(async () => {
      const assigned = (await benchOn(page.request, 'production')).assigned
      return Array.isArray(assigned) && assigned.length ? (assigned as string[]) : null
    }, 30_000)
    for (const name of shown) expect(name).toMatch(PSEUDONYM)
    expect(await benchOn(page.request, HIDDEN)).not.toHaveProperty('assigned')

    // In the bench's window, as the view shows people: never the name.
    await panel.locator('select[name=shift]').selectOption('')
    await panel.locator(`tr[data-target="${BENCH}"] th button`).click()
    const assigned = page.locator('.assigned').first()
    await expect(assigned).toContainText(/person-[0-9a-f]{16}/)
    await expect(assigned).not.toContainText(PERSON.display_name)

    // Who changed what, when: only with persons:full.
    const revisions = `/api/views/production/assignments/${now.id}/revisions`
    expect((await page.request.get(revisions)).status()).toBe(403)
    const history = await request.get(revisions, bearer(full))
    expect(history.status(), await history.text()).toBe(200)
    const changes = (await history.json()) as { change: string; by: string | null }[]
    expect(changes).toEqual([
      expect.objectContaining({ change: 'created', by: expect.any(String) }),
    ])
  })

  test('criterion 8: webhook-in updates an entity, its messages, a location’s state and assignments as MQTT maps them; a token without connectors:push is refused', async ({
    request,
    page,
  }) => {
    const pushTo = (path: string, data: unknown, secret = push) =>
      request.post(`/api/connectors/${IN}/push/${path}`, { ...bearer(secret), data })
    const forklift = `i12-fl-${RUN}`
    await signIn(page, 'planner', '/')
    const dockState = async () => {
      const state = await page.request.get('/api/maps/demo-warehouse/location-states/DOCK-4')
      return state.ok()
        ? ((await state.json()) as { occupancy: string | null; source: string })
        : null
    }
    const before = await dockState()
    // Not what it is already: saying the same again changes nothing, not even who said it.
    const occupancy = before?.occupancy === 'blocked' ? 'empty' : 'blocked'
    const told = await pushTo('entities/forklift', {
      id: forklift,
      x: 6,
      y: 46,
      load: 3,
      note: 'Low tyre',
    })
    expect(told.status(), await told.text()).toBe(200)
    expect(await told.json()).toMatchObject({ entities: 1, messages: 1, problems: [] })
    const docked = await pushTo('docks', { dock: 'DOCK-4', state: occupancy })
    expect(await docked.json()).toMatchObject({ locations: 1, problems: [] })
    const cancelled = await pushTo('assignments', { id: `X-${RUN}`, cancelled: true })
    expect(await cancelled.json()).toMatchObject({ assignments: 1, problems: [] })

    const entity = await eventually(
      async () =>
        (await viewEntities(page.request, 'warehouse')).entities.find((e) => e.id === forklift),
      30_000,
    )
    expect(entity).toMatchObject({ kind: 'forklift', attributes: { load: 3 } })
    // The journal is written a moment later.
    await eventually(async () => {
      const journal = await page.request.get(`/api/views/warehouse/entities/${forklift}/messages`)
      return JSON.stringify(await journal.json()).includes('Low tyre')
    }, 30_000)
    const dock = await eventually(async () => {
      const kept = await dockState()
      return kept?.source === IN ? kept : null
    }, 30_000)
    expect(dock.occupancy).toBe(occupancy)
    if (before?.occupancy) await pushTo('docks', { dock: 'DOCK-4', state: before.occupancy })
    expect((await assignmentsOf(page.request, personId)).filter((a) => a.source === IN)).toEqual([])

    // A token the instance does not name, or without the permission, pushes nothing.
    expect((await pushTo('docks', { dock: 'DOCK-4', state: 'empty' }, full)).status()).toBe(403)
  })
})
