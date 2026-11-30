/**
 * Iteration 24: the agent in a live view (ADR-0072), with the agent service playing the
 * suite's script (`fixtures/agent.yaml`): FloorMesh's MCP tools are called for real with
 * the conversation's delegated token, which reads the view, and nothing reaches a model.
 * Each message carries the label of the turn it plays.
 *
 * In CI the e2e job starts the service so; on a developer's stack:
 * `FLOORMESH_AGENT_SCRIPT=/etc/floormesh-agent/e2e.yaml docker compose --profile agent
 * up -d --no-deps agent`.
 */
import { expect, test, type Locator, type Page } from '@playwright/test'

import { api, closeContextsAfterEach, RUN, signIn } from './support'

closeContextsAfterEach()

/** What the page heard on the agent's socket, what it said there, and when marks appeared. */
interface Heard {
  agent: { type: string; name?: string; at: number }[]
  said: { type: string; context?: Record<string, unknown> | null }[]
  /** When the map first marked what the agent shows, and when it marked nothing again. */
  marked: number | null
}

/** Keep, in the page, the agent's messages both ways and when the map marks something. */
async function listen(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const heard: Heard = { agent: [], said: [], marked: null }
    Object.assign(window, { heard })
    const Native = window.WebSocket
    window.WebSocket = class extends Native {
      constructor(url: string | URL, protocols?: string | string[]) {
        super(url, protocols)
        if (!String(url).endsWith('/agent')) return
        this.addEventListener('message', (event: MessageEvent<string>) => {
          const m = JSON.parse(event.data) as Record<string, unknown>
          heard.agent.push({
            type: String(m.type),
            name: m.name as string | undefined,
            at: performance.now(),
          })
        })
        const send = this.send.bind(this)
        this.send = (data: Parameters<WebSocket['send']>[0]) => {
          if (typeof data === 'string') heard.said.push(JSON.parse(data))
          send(data)
        }
      }
    }
    setInterval(() => {
      const stage = document.querySelector('.live-map .stage') as unknown as {
        engine?: { marked: { entities: string[] } }
      } | null
      if ((stage?.engine?.marked.entities.length ?? 0) > 0) heard.marked ??= performance.now()
    }, 25)
  })
}

const heard = (page: Page) => page.evaluate(() => (window as unknown as { heard: Heard }).heard)

/** What the map marks now: the entities ringed and the zones outlined, on the floor shown. */
const marked = (page: Page) =>
  page.evaluate(() => {
    const stage = document.querySelector('.live-map .stage') as unknown as {
      engine: { marked: { entities: string[]; zones: string[] } }
    }
    return stage.engine.marked
  })

async function openAgent(page: Page): Promise<Locator> {
  await page.locator('button[name=agent]').click()
  const panel = page.locator('.side-panel .agent-panel')
  await expect(panel).toBeVisible()
  await expect(panel.locator('textarea[name=agent-message]')).toBeFocused()
  return panel
}

async function say(panel: Locator, text: string): Promise<void> {
  await panel.locator('textarea[name=agent-message]').fill(text)
  await panel.locator('button[name=agent-send]').click()
}

const lastTurn = (panel: Locator) => panel.locator('.turn').last()

/** The view `network` of the demo, live, its map drawn. */
async function openNetwork(page: Page, query = ''): Promise<void> {
  await signIn(page, 'viewer', `/v/network${query}`)
  await page.locator('.live-map .stage canvas').first().waitFor()
  await expect(page.locator('button[name=agent]')).toBeVisible({ timeout: 30_000 })
}

test.describe('iteration 24, the agent in a live view', () => {
  test('criterion 1: a viewer asks, and sees on the map what the agent speaks of within a second', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    await listen(page)
    await openNetwork(page)
    const panel = await openAgent(page)
    await say(panel, `[where] Where is AP-01? (${RUN})`)
    await expect(lastTurn(panel)).toHaveAttribute('data-status', 'done', { timeout: 30_000 })
    await expect(lastTurn(panel).locator('.reply')).toContainText('wired to CAB-A')
    await expect(lastTurn(panel).locator('li[data-ok=true] code')).toHaveText([
      'view_now',
      'view_events',
      'show_on_view',
    ])

    // Marked at most a second after the agent called show_on_view.
    await expect.poll(async () => (await heard(page)).marked, { timeout: 5_000 }).not.toBeNull()
    const { agent, marked: at, said } = await heard(page)
    const call = agent.find((m) => m.type === 'tool' && m.name === 'show_on_view')
    expect(call).toBeDefined()
    expect(at! - call!.at).toBeLessThanOrEqual(1_000)
    expect(await marked(page)).toEqual({ entities: ['AP-01', 'CAB-A'], zones: ['charging-bay'] })
    const note = page.locator('.agent-note')
    await expect(note).toContainText('AP-01, its cabinet and the charging bay')

    // The message said what the view showed, and the time zone.
    const [asked] = said.filter((m) => m.type === 'say')
    expect(asked!.context).toMatchObject({ floor: 'A1', replay_at: null })
    expect(asked!.context!.time_zone).toBeTruthy()
    expect(asked).not.toHaveProperty('attachments')

    // The note's × stops showing them; Show again shows them once more.
    await note.locator('button[name=agent-unshow]').click()
    await expect(note).toBeHidden()
    expect(await marked(page)).toEqual({ entities: [], zones: [] })
    await lastTurn(panel).locator('button[name=agent-show-again]').click()
    await expect(note).toBeVisible()
    expect(await marked(page)).toEqual({ entities: ['AP-01', 'CAB-A'], zones: ['charging-bay'] })
  })

  test('criterion 2: the agent in a view changes nothing', async ({ page }) => {
    test.setTimeout(90_000)
    await openNetwork(page)
    const panel = await openAgent(page)
    await expect(panel.locator('button[name=agent-attach]')).toHaveCount(0)
    await expect(panel.locator('button[name=agent-undo]')).toHaveCount(0)
    await say(panel, `[write] Draw an office here. (${RUN})`)
    await expect(lastTurn(panel)).toHaveAttribute('data-status', 'done', { timeout: 30_000 })
    await expect(lastTurn(panel).locator('li[data-ok=false] code')).toHaveText(['edit_features'])
    await expect(lastTurn(panel).locator('.reply')).toContainText('cannot change the map')
  })

  test('criterion 3: a view that keeps its data from the agent has none', async ({ page }) => {
    await signIn(page, 'admin', '/views')
    const slug = `i24-quiet-${RUN}`
    const made = await api(page.request, 'POST', '/api/views', {
      id: slug,
      title: `Quiet ${RUN}`,
      maps: ['demo-plant'],
      agent: false,
      visibility: 'workspace',
    })
    expect(made.status(), await made.text()).toBe(201)
    try {
      await page.goto(`/v/${slug}`)
      await page.locator('.live-map .stage canvas').first().waitFor()
      await expect(page.locator('.side-panel [role=tab]').first()).toBeVisible()
      await expect(page.locator('button[name=agent]')).toHaveCount(0)
      await expect(page.locator('button[name=tab-agent]')).toHaveCount(0)
      const status = await page.request.get(`/api/views/${slug}/agent`)
      expect(((await status.json()) as { enabled: boolean }).enabled).toBe(false)
    } finally {
      await api(page.request, 'DELETE', `/api/views/${slug}`)
    }
  })

  test('criterion 4: in a replay the agent answers about now, and is told the instant', async ({
    page,
  }) => {
    test.setTimeout(90_000)
    await listen(page)
    const at = new Date(Date.now() - 10 * 60_000)
    await openNetwork(page, `?at=${at.toISOString()}`)
    await expect(page.locator('.live-map .toolbar .status')).toHaveText('replay')
    const panel = await openAgent(page)
    await expect(panel.locator('.replay')).toContainText('answers about the view now')
    await say(panel, `[replay] What was happening then? (${RUN})`)
    await expect(lastTurn(panel)).toHaveAttribute('data-status', 'done', { timeout: 30_000 })
    const [asked] = (await heard(page)).said.filter((m) => m.type === 'say')
    const replayAt = Date.parse(String(asked!.context!.replay_at))
    expect(Math.abs(replayAt - at.getTime())).toBeLessThan(60_000)
  })
})
