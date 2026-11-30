/**
 * Iteration 11, part C: cards (ADR-0038). Boxes of information on the map, written by
 * those who write the view and placed by those who move things, whose values the server
 * works out from other entities and integrations, with buttons running entities' actions.
 * The cards and their view are made for the test through the API, as an intranet editor
 * (the token service's jwt-editor) would.
 */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import { accessToken, api, bearer, closeContextsAfterEach, gql, RUN, signIn } from './support'

closeContextsAfterEach()

const VIEW = `i11-board-${RUN}`
const CARD = `i11-board-card-${RUN}`

type Bearer = ReturnType<typeof bearer>

async function board(request: APIRequestContext, editor: Bearer, attributes: object) {
  const view = await request.post('/api/views', {
    ...editor,
    data: {
      id: VIEW,
      title: 'Board',
      maps: ['demo-plant', 'demo-production'],
      floors: ['A1', 'P1'],
      filters: { kinds: ['agv', 'card', 'workbench'] },
      visibility: 'workspace',
    },
  })
  expect(view.status(), await view.text()).toBe(201)
  const card = await request.post(`/api/views/${VIEW}/entities`, {
    ...editor,
    data: { widget: 'card', id: CARD, x: 30, y: 16, floor: 'A1', attributes },
  })
  expect(card.status(), await card.text()).toBe(201)
}

/** The test's card and view gone; after a timeout the request may be closed already. */
async function forget(request: APIRequestContext, editor: Bearer) {
  try {
    await request.delete(`/api/views/${VIEW}/entities/${CARD}`, editor)
    await request.delete(`/api/views/${VIEW}`, editor)
  } catch {
    // a fresh stack each run; the error that matters is the test's own
  }
}

/** The view's map, live, with its card over it. */
async function open(page: Page, user: string) {
  await signIn(page, user, `/v/${VIEW}`)
  await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
  const card = page.locator(`.map-card[data-card="${CARD}"]`)
  await expect(card).toBeVisible()
  return card
}

test.describe('iteration 11: cards', () => {
  test('criterion 16: those who move things place a card and open it floating, never write it; those who write the view do, with a preview', async ({
    browser,
    request,
  }) => {
    const editor = bearer(await accessToken(request, 'jwt-editor'))
    await board(request, editor, {
      title: 'Line 3',
      template: '<p>Battery {{values.battery}} %</p>',
      sources: { battery: { entity: 'agv-01', path: 'attributes.battery' } },
    })
    try {
      const operator = await (await browser.newContext()).newPage()
      const card = await open(operator, 'operator') // entities:move, read access
      await expect(card.locator('header strong')).toHaveText('Line 3')
      await expect(card.locator('.content')).toContainText(/Battery \d/)
      const moved = await api(
        operator.request,
        'POST',
        `/api/views/${VIEW}/entities/${CARD}/position`,
        {
          x: 32,
          y: 17,
          floor: 'A1',
        },
      )
      expect(moved.status(), await moved.text()).toBe(200)
      const written = await api(operator.request, 'PATCH', `/api/views/${VIEW}/entities/${CARD}`, {
        attributes: { title: 'Mine' },
      })
      expect(written.status()).toBe(403)
      await card.locator('button[name=card-open]').click()
      const window = operator.locator(`.entity-window.floating[data-entity="${CARD}"]`)
      await expect(window).toContainText(/Battery \d/)
      await expect(window.locator('button[name=card-edit]')).toHaveCount(0)
      await expect(window.getByRole('button', { name: 'Delete' })).toHaveCount(0)

      const writer = await (await browser.newContext()).newPage()
      const theirs = await open(writer, 'editor') // write access, no entities:move
      await theirs.locator('button[name=card-open]').click()
      const edited = writer.locator(`.entity-window[data-entity="${CARD}"]`)
      await edited.locator('button[name=card-edit]').click()
      await edited.locator('input[name=card-title]').fill('Line 3, vehicle 1')
      await edited.locator('textarea[name=card-template]').fill('<p>{{values.battery}} % left</p>')
      await expect(edited.locator('.preview')).toContainText(
        /Line 3, vehicle 1\s*\d+(\.\d+)? % left/,
      )
      await edited.locator('button[name=card-save]').click()
      await expect(theirs.locator('header strong')).toHaveText('Line 3, vehicle 1')
      await expect(card.locator('header strong')).toHaveText('Line 3, vehicle 1') // live
      await expect(card.locator('.content')).toContainText(/\d % left|\d\.\d+ % left/)
    } finally {
      await forget(request, editor)
    }
  })

  test('criterion 17: a card shows an integration and a bench’s metrics without the client seeing how, and its button commands a vehicle', async ({
    browser,
    request,
  }) => {
    const editor = bearer(await accessToken(request, 'jwt-editor'))
    await board(request, editor, {
      title: 'Vehicle 1',
      template:
        '<p class="cause">{{values.cause}}</p><p class="made">{{values.made}}</p><p>{{values.status}}</p>',
      sources: {
        cause: { integration: 'agv-diagnosis', result: 'cause', every: '1m' },
        made: { entity: 'wb-a1', path: 'metrics.made' },
        status: { entity: 'agv-01', path: 'status' },
      },
      buttons: [
        { entity: 'agv-01', action: 'stop' },
        { entity: 'agv-01', action: 'resume' },
      ],
    })
    try {
      const page = await (await browser.newContext()).newPage()
      page.on('dialog', (dialog) => void dialog.accept()) // "Stop this vehicle where it is?"
      const card = await open(page, 'operator')
      await expect(card.locator('.cause')).not.toBeEmpty() // the fleet manager's answer

      type Seen = {
        id: string
        attributes: object
        values: Record<string, unknown>
        metrics: object
      }
      const live = async () =>
        (
          await gql<{ view: { live: { entities: Seen[] } } }>(
            page.request,
            `query($view: String!) { view(slug: $view) { live { entities { id attributes values metrics } } } }`,
            { view: VIEW },
          )
        ).view.live.entities
      await expect
        .poll(async () => {
          const entities = await live()
          const bench = entities.find((e) => e.id === 'wb-a1')
          const seen = entities.find((e) => e.id === CARD)
          return (
            seen &&
            bench &&
            seen.values.made === ((bench.metrics as { made?: unknown }).made ?? null)
          )
        })
        .toBe(true)
      // The client gets the values, never where they come from nor how they are asked.
      const seen = (await live()).find((e) => e.id === CARD)!
      expect(JSON.stringify(seen)).not.toContain('token-service')
      expect((await page.request.get('/api/integrations')).status()).toBe(403)

      // Its buttons: a command to the vehicle, through its connector, and back.
      const status = card.locator('.content p').last()
      await card.locator('button[name=action-stop]').click()
      await expect(page.locator('.toast')).toContainText('Stop: done')
      await expect(status).toHaveText('stopped')
      await card.locator('button[name=action-resume]').click()
      await expect(page.locator('.toast')).toContainText('Resume: done')
      await expect(status).not.toHaveText('stopped')
    } finally {
      await forget(request, editor)
    }
  })
})
