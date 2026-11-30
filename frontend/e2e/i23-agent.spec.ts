/**
 * Iteration 23: the agent in the map editor (ADR-0071), with the agent service playing the
 * suite's script (`fixtures/agent.yaml`): FloorMesh's MCP tools are called for real with
 * the conversation's delegated token, and nothing reaches a model. Each message carries
 * the label of the turn it plays.
 *
 * In CI the e2e job starts the service so; on a developer's stack:
 * `FLOORMESH_AGENT_SCRIPT=/etc/floormesh-agent/e2e.yaml docker compose --profile agent
 * up -d --no-deps agent`.
 */
import { fileURLToPath } from 'node:url'

import { expect, test, type Locator, type Page } from '@playwright/test'

import { api, closeContextsAfterEach, RUN, signIn } from './support'

closeContextsAfterEach()

const HEADERS = { 'X-FloorMesh-Request': '1' }
const ROOMS = fileURLToPath(new URL('./fixtures/rooms.dxf', import.meta.url))

/** What the page heard on the agent's socket and when each element was first outlined. */
interface Heard {
  agent: { type: string; name?: string; call?: string; ok?: boolean; at: number }[]
  touched: Record<string, number>
}

/** Keep, in the page, the agent's messages and the first time each element is outlined. */
async function listen(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const heard = { agent: [], touched: {} } as unknown as {
      agent: { type: string; name?: string; call?: string; ok?: boolean; at: number }[]
      touched: Record<string, number>
    }
    Object.assign(window, { heard })
    const Native = window.WebSocket
    window.WebSocket = class extends Native {
      constructor(url: string | URL, protocols?: string | string[]) {
        super(url, protocols)
        if (String(url).endsWith('/agent'))
          this.addEventListener('message', (event: MessageEvent<string>) => {
            const m = JSON.parse(event.data) as Record<string, unknown>
            heard.agent.push({
              type: String(m.type),
              name: m.name as string | undefined,
              call: m.call as string | undefined,
              ok: m.ok as boolean | undefined,
              at: performance.now(),
            })
          })
      }
    }
    setInterval(() => {
      const stage = document.querySelector('.stage') as unknown as {
        editor?: { touchedIds: string[] }
      } | null
      for (const id of stage?.editor?.touchedIds ?? []) heard.touched[id] ??= performance.now()
    }, 25)
  })
}

const heard = (page: Page) => page.evaluate(() => (window as unknown as { heard: Heard }).heard)

/** A map of the editor's, seen by the workspace; with a floor `B1` unless `empty`. */
async function aMap(page: Page, name: string, empty = false): Promise<string> {
  const slug = `i23-${name}-${RUN}`
  const made = await api(page.request, 'POST', '/api/maps', {
    slug,
    title: `Agent ${name} ${RUN}`,
    visibility: 'workspace',
  })
  expect(made.status(), await made.text()).toBe(201)
  if (!empty) {
    const saved = await page.request.fetch(`/api/maps/${slug}/draft/manifest`, {
      method: 'PUT',
      headers: { ...HEADERS, 'content-type': 'application/yaml' },
      data: 'floors:\n  - {id: B1, name: Hall, elevation: 0}\n',
    })
    expect(saved.ok(), await saved.text()).toBe(true)
  }
  return slug
}

/** The draft's manifest and files, by their hashes. */
async function draftOf(page: Page, slug: string) {
  const draft = (await (await page.request.get(`/api/maps/${slug}/draft`)).json()) as {
    manifest: unknown
    files: { path: string; sha256: string }[]
  }
  return {
    manifest: draft.manifest,
    files: draft.files.map((f) => `${f.path} ${f.sha256}`).sort(),
  }
}

async function openEditor(page: Page, slug: string, floor = 'B1'): Promise<void> {
  await page.goto(`/maps/${slug}/edit/${floor}`)
  await page.locator('.editor-page .stage canvas').first().waitFor()
  const status = page.locator('.editor-page .status')
  await expect(status).toHaveAttribute('data-state', 'saved', { timeout: 60_000 })
  await expect(status).toHaveAttribute('data-following', 'true')
}

async function openAgent(page: Page): Promise<Locator> {
  await page.locator('button[name=agent]').click()
  const panel = page.locator('.agent-panel')
  await expect(panel).toBeVisible()
  return panel
}

async function say(panel: Locator, text: string): Promise<void> {
  await panel.locator('textarea[name=agent-message]').fill(text)
  await panel.locator('button[name=agent-send]').click()
}

const lastTurn = (panel: Locator) => panel.locator('.turn').last()

test.describe('iteration 23, the agent in the map editor', () => {
  test('criterion 1: from an empty map to a hall with racks, each change seen and outlined at once', async ({
    page,
  }) => {
    test.setTimeout(180_000)
    await listen(page)
    await signIn(page, 'editor', '/maps')
    const slug = await aMap(page, 'empty', true)

    // A map with no floor: its page asks the agent.
    await page.goto(`/maps/${slug}`)
    await expect(page.getByText('No floor yet')).toBeVisible({ timeout: 30_000 })
    let panel = await openAgent(page)
    await say(panel, '[empty] Start the map: a hall of 40 by 20 m.')
    await expect(lastTurn(panel)).toHaveAttribute('data-status', 'done', { timeout: 30_000 })
    await expect(lastTurn(panel).locator('li[data-ok=true] code')).toHaveText([
      'edit_floors',
      'edit_features',
    ])
    const floor = page.getByRole('link', { name: /^Open in the editor/ })
    await expect(floor).toBeVisible({ timeout: 10_000 })

    // The floor it made, in the editor: the same conversation goes on there.
    await floor.click()
    await page.locator('.editor-page .stage canvas').first().waitFor()
    await expect(page.locator('.editor-page .status')).toHaveAttribute('data-state', 'saved', {
      timeout: 60_000,
    })
    panel = await openAgent(page)
    await expect(panel.locator('.turn .said')).toHaveText([/^\[empty\]/])
    await say(panel, '[racks] Racks along the hall, please.')
    await expect(lastTurn(panel)).toHaveAttribute('data-status', 'done', { timeout: 30_000 })
    await expect(lastTurn(panel).locator('li[data-ok=true] code')).toHaveText([
      'edit_features',
      'arrange',
    ])

    // Each revision reached the editor, outlined, within a second of its tool's answer: the
    // editor outlines a revision once it has loaded it, its floor built again.
    const outlined = async () =>
      Object.keys((await heard(page)).touched).filter((id) => id.startsWith('rack')).length
    await expect.poll(outlined, { timeout: 10_000 }).toBe(10)
    // The page was not loaded again on the way: what it heard of this turn, from its start.
    const { agent: all, touched } = await heard(page)
    let start = 0
    all.forEach((m, i) => void (m.type === 'turn_started' && (start = i)))
    const agent = all.slice(start)
    const names = new Map(agent.filter((m) => m.type === 'tool').map((m) => [m.call, m.name]))
    const answered = (name: string) =>
      agent.find((m) => m.type === 'tool_result' && names.get(m.call) === name)!.at
    const racks = Object.entries(touched).filter(([id]) => id.startsWith('rack'))
    await test.info().attach('looks', {
      body: JSON.stringify({ agent, touched }, null, 2),
      contentType: 'application/json',
    })
    expect(touched['rack-a1']).toBeLessThanOrEqual(answered('edit_features') + 1000)
    const arranged = racks.filter(([id]) => id !== 'rack-a1').map(([, at]) => at)
    expect(arranged).toHaveLength(9)
    for (const at of arranged) expect(at).toBeLessThanOrEqual(answered('arrange') + 1000)

    // The draft holds the hall and its ten racks.
    const sketch = (await (
      await page.request.get(`/api/maps/${slug}/draft/floors/G/sketch`)
    ).json()) as { features: { properties: { id: string } }[] }
    const ids = sketch.features.map((f) => f.properties.id)
    expect(ids).toEqual(expect.arrayContaining(['ground', 'hall', 'hall-walls', 'rack-a1']))
    expect(ids.filter((id) => id.startsWith('rack'))).toHaveLength(10)

    await api(page.request, 'DELETE', `/api/maps/${slug}`)
  })

  test('criterion 4: Stop ends the turn within 5 s, and Undo leaves the draft as it was', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    await signIn(page, 'editor', '/maps')
    const slug = await aMap(page, 'undo')
    const before = await draftOf(page, slug)
    await openEditor(page, slug)
    const panel = await openAgent(page)

    await say(panel, '[slow] An office zone, then go on.')
    await expect(lastTurn(panel).locator('li[data-ok=true]')).toHaveCount(1, { timeout: 30_000 })
    await expect(page.locator('[data-agent=at-work]')).toBeVisible()
    const stopped = Date.now()
    await panel.locator('button[name=agent-stop]').click()
    await expect(lastTurn(panel)).toHaveAttribute('data-status', 'stopped', { timeout: 5_000 })
    expect(Date.now() - stopped).toBeLessThan(5_000)
    await expect(page.locator('[data-agent=at-work]')).toHaveCount(0)
    expect((await draftOf(page, slug)).files).not.toEqual(before.files) // the zone's sketch

    await panel.locator('button[name=agent-undo]').click()
    await expect(lastTurn(panel)).toHaveAttribute('data-undone', 'true', { timeout: 10_000 })
    expect(await draftOf(page, slug)).toEqual(before) // manifest and files, hash for hash
    await expect(panel.locator('button[name=agent-undo]')).toBeDisabled()

    await api(page.request, 'DELETE', `/api/maps/${slug}`)
  })

  test('criterion 1: a drawing attached to a message reaches the draft, the editor not loading again', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    await signIn(page, 'editor', '/maps')
    const slug = await aMap(page, 'drawing')
    await openEditor(page, slug)
    const panel = await openAgent(page)

    await panel.locator('input[name=agent-files]').setInputFiles(ROOMS)
    await expect(panel.locator('.attached li span')).toHaveText(['rooms.dxf'])
    await say(panel, '[drawing] Here is the plan of the hall.')
    await expect(lastTurn(panel)).toHaveAttribute('data-status', 'done', { timeout: 30_000 })
    await expect(lastTurn(panel).locator('li[data-ok=true] code')).toHaveText(['analyse_drawing'])
    await expect(panel.locator('.attached')).toHaveCount(0)

    expect((await draftOf(page, slug)).files).toEqual([
      expect.stringMatching(/^drawings\/rooms\.dxf /),
    ])
    // The upload is the editor's own revision: nothing is loaded again, nothing is lost.
    await expect(page.locator('.editor-page .status')).toHaveAttribute('data-state', 'saved')
    await expect(page.getByText('loaded again')).toHaveCount(0)

    await api(page.request, 'DELETE', `/api/maps/${slug}`)
  })

  test("criterion 1: another editor of the draft sees the agent's changes and stays read-only meanwhile", async ({
    browser,
  }) => {
    test.setTimeout(180_000)
    const asker = await (await browser.newContext()).newPage()
    await signIn(asker, 'editor', '/maps')
    const slug = await aMap(asker, 'watched')
    const other = await (await browser.newContext()).newPage()
    await listen(other)
    await signIn(other, 'admin', '/maps')
    await openEditor(asker, slug)
    await openEditor(other, slug)
    const panel = await openAgent(asker)

    await say(panel, '[slow] An office zone, then go on.')
    const banner = other.locator('[data-agent=at-work]')
    await expect(banner).toContainText("'s agent is at work on this draft", { timeout: 10_000 })
    await expect(other.getByRole('button', { name: 'Rectangle', exact: true })).toBeDisabled()
    await expect(other.getByRole('button', { name: 'Publish', exact: true })).toBeDisabled()
    await expect.poll(async () => Object.keys((await heard(other)).touched)).toContain('office')

    await panel.locator('button[name=agent-stop]').click()
    await expect(banner).toHaveCount(0, { timeout: 5_000 })
    await expect(other.getByRole('button', { name: 'Rectangle', exact: true })).toBeEnabled()

    await api(asker.request, 'DELETE', `/api/maps/${slug}`)
  })
})
