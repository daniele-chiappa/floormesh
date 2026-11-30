/**
 * Iteration 16: maps through MCP, as the web client sees them. What an agent changes through
 * the MCP server reaches an editor open on the draft at once, the map's page says who
 * changed it, and a draft is thrown away from the map's page (criteria 8 and 9). The tools
 * themselves are tested in `backend/tests/api/test_mcp_*.py`, the scripted agent of
 * criterion 10 in `test_mcp_acceptance.py`.
 */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import { api, RUN, signIn } from './support'

const SVG = `<svg xmlns="http://www.w3.org/2000/svg"
  xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" viewBox="0 0 40 20">
  <g inkscape:groupmode="layer" inkscape:label="floor"><rect width="40" height="20"/></g>
</svg>`

const SQUARE = {
  type: 'Polygon',
  coordinates: [
    [
      [2, 2],
      [8, 2],
      [8, 8],
      [2, 8],
      [2, 2],
    ],
  ],
}

/** A map of one floor drawn from an SVG, as its draft; its slug, floor and id. */
async function aMap(page: Page, name: string) {
  const slug = `i16-${name}-${RUN}`
  const floor = `f${RUN}`
  const made = await api(page.request, 'POST', '/api/maps', { slug, title: slug })
  expect(made.status(), await made.text()).toBe(201)
  const upload = await page.request.put(`/api/maps/${slug}/draft/files/maps/hall.svg`, {
    headers: { 'X-FloorMesh-Request': '1', 'content-type': 'image/svg+xml' },
    data: SVG,
  })
  expect(upload.ok(), await upload.text()).toBeTruthy()
  const manifest = `site: ${slug}
floors:
  - id: ${floor}
    sources:
      - file: maps/hall.svg
        units: m
layer_rules:
  - { match: "^floor$", generator: floor }
`
  const saved = await page.request.put(`/api/maps/${slug}/draft/manifest`, {
    headers: { 'X-FloorMesh-Request': '1', 'content-type': 'application/yaml' },
    data: manifest,
  })
  expect(saved.ok(), await saved.text()).toBeTruthy()
  return { slug, floor, id: ((await made.json()) as { id: string }).id }
}

/** An API token that writes this map alone, for an hour: an agent's. */
async function agentToken(page: Page, mapId: string) {
  const expires = new Date(Date.now() + 3_600_000).toISOString()
  const created = await api(page.request, 'POST', '/api/tokens', {
    name: `Tracer ${RUN}`,
    access: 'write',
    resources: [{ type: 'map', id: mapId }],
    expires_at: expires,
  })
  expect(created.status(), await created.text()).toBe(201)
  return (await created.json()) as { secret: string; token: { id: string } }
}

/** A tool called through `/mcp` as an agent calls it (a request without a session, the
 * answer as JSON or as one server-sent event). */
async function mcp(
  request: APIRequestContext,
  secret: string,
  tool: string,
  args: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  const response = await request.post('/mcp', {
    headers: {
      Authorization: `Bearer ${secret}`,
      'content-type': 'application/json',
      accept: 'application/json, text/event-stream',
      'mcp-protocol-version': '2025-11-25',
    },
    data: { jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: tool, arguments: args } },
  })
  expect(response.ok(), await response.text()).toBeTruthy()
  const body = await response.text()
  const json = body.trimStart().startsWith('{')
    ? body
    : body
        .split('\n')
        .find((line) => line.startsWith('data: '))!
        .slice('data: '.length)
  const answer = JSON.parse(json) as {
    result: { isError?: boolean; structuredContent?: Record<string, unknown>; content: unknown }
  }
  expect(answer.result.isError ?? false, JSON.stringify(answer.result.content)).toBe(false)
  return answer.result.structuredContent ?? {}
}

async function cleanUp(page: Page, slug: string, tokenId: string): Promise<void> {
  await api(page.request, 'DELETE', `/api/tokens/${tokenId}`)
  await api(page.request, 'DELETE', `/api/maps/${slug}`)
}

test('iteration 16 criterion 8: an editor loads again, at once, what an agent changed through MCP', async ({
  page,
}) => {
  test.setTimeout(120_000)
  await signIn(page, 'admin', '/maps')
  const { slug, floor, id } = await aMap(page, 'follow')
  const agent = await agentToken(page, id)

  await page.goto(`/maps/${slug}/edit/${floor}`)
  await page.locator('.editor-page .stage canvas').first().waitFor()
  await expect(page.locator('.editor-page .status')).toHaveAttribute('data-state', 'saved', {
    timeout: 60_000,
  })
  await expect(page.locator('.editor-page .status')).toHaveAttribute('data-following', 'true')

  const drawn = await mcp(page.request, agent.secret, 'edit_features', {
    map: slug,
    add: [{ geometry: SQUARE, preset: 'zone:storage', properties: { name: 'From the agent' } }],
    check: false,
  })
  // Within 2 s the editor has the agent's zone, and says who drew it.
  await expect(page.locator('p.banner[role=status]')).toContainText(
    `Tracer ${RUN} (an agent, through MCP) changed the draft: loaded again.`,
    { timeout: 2_000 },
  )
  await expect(page.locator('.editor-page .status')).toHaveAttribute('data-state', 'saved')
  const sketch = (await (
    await page.request.get(`/api/maps/${slug}/draft/floors/${floor}/sketch`)
  ).json()) as { features: { properties: { id: string } }[] }
  expect(sketch.features.map((f) => f.properties.id)).toEqual(drawn.added)

  await cleanUp(page, slug, agent.token.id)
})

test('iteration 16 criterion 9: the map page says an agent changed the draft, and throws it away', async ({
  page,
}) => {
  test.setTimeout(120_000)
  await signIn(page, 'admin', '/maps')
  const { slug, floor, id } = await aMap(page, 'discard')
  const published = await api(page.request, 'POST', `/api/maps/${slug}/publish`)
  expect(published.status(), await published.text()).toBe(200)
  const agent = await agentToken(page, id)

  // Published: no draft until the agent's change makes one, which the page shows.
  await page.goto(`/maps/${slug}`)
  await expect(page.getByRole('button', { name: 'Start a draft' })).toBeVisible()
  await mcp(page.request, agent.secret, 'edit_features', {
    map: slug,
    add: [{ geometry: SQUARE, preset: 'zone:storage' }],
    check: false,
  })
  await expect(page.locator('[data-testid=draft-changed]')).toContainText(
    `Tracer ${RUN} (an agent, through MCP) changed the draft`,
  )

  await expect(page.locator('[data-testid=discard-draft]')).toBeVisible()
  page.once('dialog', (dialog) => void dialog.accept())
  await page.locator('[data-testid=discard-draft]').click()
  await expect(page.locator('p.ok[role=status]').first()).toContainText('Draft thrown away')
  const sketch = await page.request.get(`/api/maps/${slug}/draft/floors/${floor}/sketch`)
  expect(((await sketch.json()) as { features: unknown[] }).features).toEqual([])

  await cleanUp(page, slug, agent.token.id)
})
