import { expect, test } from '@playwright/test'

import { api, closeContextsAfterEach, signIn } from './support'

closeContextsAfterEach()

async function liveMessages(baseURL: string, subscribe: object, seconds: number) {
  const url = baseURL.replace(/^http/, 'ws') + '/ws'
  const socket = new WebSocket(url)
  const messages: Record<string, unknown>[] = []
  let closed: number | null = null
  socket.onmessage = (event) => messages.push(JSON.parse(String(event.data)))
  socket.onclose = (event) => (closed = event.code)
  await new Promise((resolve) => (socket.onopen = resolve))
  socket.send(JSON.stringify({ type: 'subscribe', ...subscribe }))
  await new Promise((resolve) => setTimeout(resolve, seconds * 1000))
  return { socket, messages, closed: () => closed }
}

test('criterion 8: a share link opens without signing in, embeds, receives only the view, and dies when revoked @smoke', async ({
  browser,
  baseURL,
}) => {
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'admin', '/')
  const created = await api(admin.request, 'POST', '/api/views/wallboard/shares', { label: 'e2e' })
  expect(created.status()).toBe(201)
  const { token, path, link } = (await created.json()) as {
    token: string
    path: string
    link: { id: string }
  }

  // What the WebSocket sends a share-link visitor: vehicles and sensors, people as counts only.
  const live = await liveMessages(baseURL!, { share: token }, 3)
  const entities = live.messages.flatMap(
    (m) => (m.entities as { kind: string; id: string }[] | undefined) ?? [],
  )
  expect(entities.length).toBeGreaterThan(0)
  expect(new Set(entities.map((e) => e.kind))).toEqual(new Set(['agv', 'sensor']))
  const raw = JSON.stringify(live.messages)
  expect(raw).not.toContain('"source"')
  expect(raw).not.toContain('person-')
  expect(live.messages[0]).toMatchObject({ type: 'snapshot', view: { persons: 'aggregated' } })

  // The page, without signing in: the view's entities and head counts, no connectors.
  const visitor = await (await browser.newContext()).newPage()
  await visitor.goto(path)
  await expect(visitor.locator('.toolbar .status')).toHaveText('live')
  await expect
    .poll(
      async () => (await visitor.locator('.side-panel .list li .kind').allTextContents()).length,
    )
    .toBeGreaterThan(10)
  const kinds = new Set(await visitor.locator('.side-panel .list li .kind').allTextContents())
  expect(kinds).toEqual(new Set(['agv', 'sensor']))
  await expect(visitor.locator('.people')).toContainText('People')
  await expect(visitor.getByRole('tab', { name: 'Connectors' })).toHaveCount(0)

  // Embed mode: the map alone.
  const embedded = await (await browser.newContext()).newPage()
  await embedded.goto(`${path}?embed=1`)
  await expect(embedded.locator('.toolbar .status')).toHaveText('live')
  await expect(embedded.locator('header')).toHaveCount(0)
  await expect(embedded.locator('.side-panel')).toHaveCount(0)

  // Revoking the link closes every connection at once.
  expect(
    (await api(admin.request, 'DELETE', `/api/views/wallboard/shares/${link.id}`)).status(),
  ).toBe(204)
  await expect(visitor.getByRole('alert')).toContainText('no longer available')
  await expect(embedded.getByRole('alert')).toContainText('no longer available')
  await expect.poll(() => live.closed()).toBe(4410)
})
