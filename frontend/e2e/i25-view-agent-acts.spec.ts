/**
 * Iteration 25: the agent proposes in a live view, and the backend carries it out once the
 * person says yes (ADR-0073). The agent service plays the suite's script
 * (`fixtures/agent.yaml`, `[note]`): it proposes a note on cart-01 in the demo's `network`
 * view through FloorMesh's MCP server, and its call waits for the answer. Nothing reaches a
 * model.
 *
 * In CI the e2e job starts the service so; on a developer's stack:
 * `FLOORMESH_AGENT_SCRIPT=/etc/floormesh-agent/e2e.yaml docker compose --profile agent
 * up -d --no-deps agent`.
 */
import { expect, test, type Locator, type Page } from '@playwright/test'

import { api, closeContextsAfterEach, RUN, signIn, viewEntities } from './support'

closeContextsAfterEach()

const VIEW = 'network'
const NOTED = 'checked by the agent'

/** When the page heard a proposal come to wait, and when it showed its card and its mark. */
interface Heard {
  proposed: number | null
  card: number | null
  marked: number | null
}

/** Keep, in the page, when a proposal comes, and when its card and the map's mark appear. */
async function listen(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const heard: Heard = { proposed: null, card: null, marked: null }
    Object.assign(window, { heard })
    const Native = window.WebSocket
    window.WebSocket = class extends Native {
      constructor(url: string | URL, protocols?: string | string[]) {
        super(url, protocols)
        if (!String(url).endsWith('/agent')) return
        this.addEventListener('message', (event: MessageEvent<string>) => {
          const m = JSON.parse(event.data) as { type: string; proposal?: { status: string } }
          if (m.type === 'proposal' && m.proposal?.status === 'waiting')
            heard.proposed ??= performance.now()
        })
      }
    }
    setInterval(() => {
      if (heard.proposed === null) return
      if (document.querySelector('.agent-panel .proposal[data-status=waiting]'))
        heard.card ??= performance.now()
      const stage = document.querySelector('.live-map .stage') as unknown as {
        engine?: { marked: { entities: string[] } }
      } | null
      if (stage?.engine?.marked.entities.includes('cart-01')) heard.marked ??= performance.now()
    }, 25)
  })
}

const heard = (page: Page) => page.evaluate(() => (window as unknown as { heard: Heard }).heard)

async function noteOf(page: Page): Promise<unknown> {
  const live = await viewEntities(page.request, VIEW)
  return live.entities.find((e) => e.id === 'cart-01')?.attributes.note
}

/** As the operator, cart-01's note made `note`, by the cart's own action. */
async function noteBefore(page: Page, note: string): Promise<void> {
  const run = await api(page.request, 'POST', `/api/views/${VIEW}/entities/cart-01/actions/note`, {
    fields: { note },
  })
  expect(run.status(), await run.text()).toBe(200)
  await expect.poll(() => noteOf(page)).toBe(note)
}

async function openAgent(page: Page, who: string): Promise<Locator> {
  await signIn(page, who, `/v/${VIEW}`)
  await page.locator('.live-map .stage canvas').first().waitFor()
  await expect(page.locator('button[name=agent]')).toBeVisible({ timeout: 30_000 })
  await page.locator('button[name=agent]').click()
  const panel = page.locator('.side-panel .agent-panel')
  await expect(panel.locator('textarea[name=agent-message]')).toBeFocused()
  return panel
}

/** Ask for the note: the agent proposes it, and its card waits. */
async function ask(panel: Locator): Promise<Locator> {
  await panel.locator('textarea[name=agent-message]').fill(`[note] Note on cart-01 (${RUN})`)
  await panel.locator('button[name=agent-send]').click()
  const card = panel.locator('.turn').last().locator('.proposal')
  await expect(card).toHaveAttribute('data-status', 'waiting', { timeout: 30_000 })
  return card
}

const lastTurn = (panel: Locator) => panel.locator('.turn').last()

test.describe('iteration 25, the agent acts in a live view once the person says yes', () => {
  test('criterion 1: the operator sees the proposal at once, on the card and the map, and Do it carries it out', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    await listen(page)
    const panel = await openAgent(page, 'operator')
    await noteBefore(page, `before ${RUN}`)
    const card = await ask(panel)

    // In view, however long the conversation: FloorMesh's words, the agent's apart, how long
    // it waits; the map marks the cart.
    await expect(card).toBeInViewport()
    await expect(card.locator('.proposed')).toContainText('cart-01')
    await expect(card.locator('.proposed')).toContainText(NOTED)
    await expect(card.locator('.agent-why')).toHaveText(
      'Agent: “You asked for a note on the cart.”',
    )
    await expect(card.locator('.left')).toHaveText(/^waits [12]:\d\d$/)
    await expect(page.locator('.agent-note')).toContainText('Proposed:')
    await expect.poll(async () => (await heard(page)).marked, { timeout: 5_000 }).not.toBeNull()
    const { proposed, card: shown, marked } = await heard(page)
    expect(shown! - proposed!).toBeLessThanOrEqual(1_000)
    expect(marked! - proposed!).toBeLessThanOrEqual(1_000)
    expect(await noteOf(page)).toBe(`before ${RUN}`) // nothing yet

    const clicked = Date.now()
    await card.locator('button[name=agent-do-it]').click()
    await expect(card).toHaveAttribute('data-status', 'done', { timeout: 2_000 })
    expect(Date.now() - clicked).toBeLessThanOrEqual(2_000)
    await expect(card.locator('.outcome')).toHaveText('Done')
    await expect.poll(() => noteOf(page)).toBe(NOTED)
    await expect(lastTurn(panel)).toHaveAttribute('data-status', 'done', { timeout: 30_000 })
    await expect(lastTurn(panel).locator('li[data-ok=true] code')).toHaveText(['propose_action'])
  })

  test('criterion 2: No leaves everything as it is', async ({ page }) => {
    test.setTimeout(120_000)
    const panel = await openAgent(page, 'operator')
    await noteBefore(page, `kept ${RUN}`)
    const card = await ask(panel)
    await card.locator('button[name=agent-no]').click()
    await expect(card).toHaveAttribute('data-status', 'declined', { timeout: 2_000 })
    await expect(card.locator('.outcome')).toHaveText('Declined')
    await expect(lastTurn(panel)).toHaveAttribute('data-status', 'done', { timeout: 30_000 })
    expect(await noteOf(page)).toBe(`kept ${RUN}`)
  })

  test('criterion 3: Stop while it waits stops it, carried out never', async ({ page }) => {
    test.setTimeout(120_000)
    const panel = await openAgent(page, 'operator')
    await noteBefore(page, `stopped ${RUN}`)
    const card = await ask(panel)
    await panel.locator('button[name=agent-stop]').click()
    await expect(card).toHaveAttribute('data-status', 'stopped', { timeout: 5_000 })
    await expect(card.locator('.outcome')).toHaveText('Stopped')
    await expect(lastTurn(panel)).toHaveAttribute('data-status', 'stopped', { timeout: 10_000 })
    expect(await noteOf(page)).toBe(`stopped ${RUN}`)
  })

  test('criterion 4: what the person may not do is refused before they see it', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const panel = await openAgent(page, 'viewer')
    const before = await noteOf(page)
    await panel.locator('textarea[name=agent-message]').fill(`[note] Note on cart-01 (${RUN})`)
    await panel.locator('button[name=agent-send]').click()
    await expect(lastTurn(panel)).toHaveAttribute('data-status', 'done', { timeout: 30_000 })
    await expect(lastTurn(panel).locator('li[data-ok=false] code')).toHaveText(['propose_action'])
    await expect(lastTurn(panel).locator('.proposal')).toHaveCount(0)
    expect(await noteOf(page)).toBe(before)
  })
})
