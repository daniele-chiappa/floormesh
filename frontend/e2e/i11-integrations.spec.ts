/**
 * Iteration 11, part H: other systems' HTTP endpoints, called by FloorMesh's server
 * (ADR-0036). The token service of development plays the intranet's fleet manager
 * (`/fleet-api/agvs/{agv}/diagnosis`); the demo's integration `agv-diagnosis` asks it,
 * and the AGVs' widget offers operators an action calling it.
 */
import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'

import { expect, test, type APIRequestContext } from '@playwright/test'

import { api, closeContextsAfterEach, panelIds, RUN, signIn } from './support'

closeContextsAfterEach()

type Result = {
  outcome: string
  error: string | null
  values: Record<string, unknown>
}

async function trySaved(request: APIRequestContext, id: string, values: object): Promise<Result> {
  const tried = await api(request, 'POST', `/api/integrations/${id}/try`, { values })
  expect(tried.status(), await tried.text()).toBe(200)
  return (await tried.json()) as Result
}

test.describe('iteration 11: integrations', () => {
  test('criterion 9: an integration reaches its hosts only, never shows its secret, keeps to its limits, and is tried with its results', async ({
    page,
    browser,
  }) => {
    await signIn(page, 'admin', '/')
    const operator = await (await browser.newContext()).newPage()
    await signIn(operator, 'operator', '/')
    const id = `i11-fleet-${RUN}`
    // A secret where the server reads it (the workspace, shared by the test and the stack).
    const secret = `i11-secret-${RUN}-${Math.random().toString(36).slice(2)}`
    const file = resolve('e2e-results', `i11-secret-${RUN}`)
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, secret)
    const fleet = {
      id,
      title: 'The fleet manager, for a test',
      url: 'http://{server}/fleet-api/agvs/{agv}/diagnosis',
      headers: { 'X-Api-Key': '{secrets.key}' },
      secrets: { key: `file:${file}` },
      params: [
        { id: 'server', example: 'token-service:8000' },
        { id: 'agv', example: 'agv-01' },
      ],
      allowed_hosts: ['token-service:8000'],
      cache_ttl: 60,
      results: { cause: '$.cause', advice: '$.advice' },
    }
    const made: string[] = []
    const make = async (definition: object) => {
      const response = await api(page.request, 'POST', '/api/integrations', definition)
      if (response.status() === 201) made.push((definition as { id: string }).id)
      return response
    }
    try {
      const elsewhere = await make({
        id: `${id}-elsewhere`,
        url: 'http://example.com/diagnosis',
        allowed_hosts: ['token-service:8000'],
      })
      expect(elsewhere.status()).toBe(422) // a host outside its list, when written

      const saved = await make(fleet)
      expect(saved.status(), await saved.text()).toBe(201)
      const asked = await trySaved(page.request, id, {
        server: 'token-service:8000',
        agv: 'agv-01',
      })
      expect(asked.outcome, asked.error ?? '').toBe('ok')
      expect(typeof asked.values.cause).toBe('string')
      const outside = await trySaved(page.request, id, { server: 'example.com', agv: 'agv-01' })
      expect(outside.outcome).toBe('refused') // a host outside its list, when called

      // Its limits: an answer too long fails, one that never comes times out.
      const small = await make({
        ...fleet,
        id: `${id}-small`,
        title: 'The fleet manager, in short',
        max_response: 16,
        cache_ttl: 0,
      })
      expect(small.status()).toBe(201)
      const long = await trySaved(page.request, `${id}-small`, {
        server: 'token-service:8000',
        agv: 'agv-01',
      })
      expect(long.outcome).toBe('failed')
      // A system that takes the request and stays silent: an address nobody answers is
      // not one, as a network may refuse it at once.
      const silent = await make({
        id: `${id}-silent`,
        url: 'http://token-service:8000/fleet-api/silent',
        allowed_hosts: ['token-service:8000'],
        timeout: 1,
      })
      expect(silent.status()).toBe(201)
      expect((await trySaved(page.request, `${id}-silent`, {})).outcome).toBe('timed_out')

      // The secret: a reference in the definition, never its value in an answer or a log.
      const shown = [
        await (await page.request.get(`/api/integrations/${id}`)).text(),
        await (await page.request.get(`/api/integrations/${id}/yaml`)).text(),
        await (await page.request.get(`/api/integrations/${id}/log`)).text(),
        JSON.stringify([asked, outside, long]),
      ]
      expect(shown[0]).toContain(`file:${file}`)
      for (const text of shown) expect(text).not.toContain(secret)

      // Answers are kept for `cache_ttl` for FloorMesh's own calls (a try always calls):
      // here an action's, with the demo's integration given a cache for a while.
      const demo = (await (await page.request.get('/api/integrations/agv-diagnosis')).json()) as {
        definition: object
        revision: number
      }
      const write = (definition: object, revision: number) =>
        page.request.put('/api/integrations/agv-diagnosis', {
          headers: { 'X-FloorMesh-Request': '1', 'If-Match': `"${revision}"` },
          data: definition,
        })
      const cached = await write({ ...demo.definition, cache_ttl: 60 }, demo.revision)
      expect(cached.status(), await cached.text()).toBe(200)
      try {
        for (let i = 0; i < 2; i++) {
          const ran = await api(
            operator.request,
            'POST',
            '/api/views/logistics-agv/entities/agv-05/actions/ask-fleet',
            { fields: {} },
          )
          expect(ran.status(), await ran.text()).toBe(200)
        }
        const log = (await (
          await page.request.get('/api/integrations/agv-diagnosis/log')
        ).json()) as { outcome: string; by: string }[]
        expect(
          log
            .filter((c) => c.by === 'operator')
            .map((c) => c.outcome)
            .slice(-2),
        ).toEqual(['ok', 'cached'])
      } finally {
        const now = (await (await page.request.get('/api/integrations/agv-diagnosis')).json()) as {
          revision: number
        }
        await write(demo.definition, now.revision)
      }

      // Trying it in its page: the results it takes from the answer.
      await page.goto('/integrations')
      await page.locator('aside li button', { hasText: 'The fleet manager, for a test' }).click()
      await expect(page.locator('input[name=param-server]')).toHaveValue('token-service:8000')
      await page.locator('input[name=param-agv]').fill('agv-02')
      await page.locator('button[name=try]').click()
      const result = page.locator('.result')
      await expect(result.locator('strong')).toHaveText('ok')
      await expect(result.locator('dt')).toHaveText(['cause', 'advice'])
      await expect(page.locator('main')).not.toContainText(secret)
    } finally {
      for (const done of made) await api(page.request, 'DELETE', `/api/integrations/${done}`)
    }
  })

  test('criterion 10: an operator asks the fleet manager from a vehicle’s window, and reads its answer there; a viewer has no such button', async ({
    browser,
  }) => {
    const windowOf = async (user: string) => {
      const page = await (await browser.newContext()).newPage()
      await signIn(page, user, '/v/logistics-agv')
      await expect.poll(() => panelIds(page)).toContain('agv-03')
      // Kept in a window of its own: the AGVs' popups that open by themselves do not replace it.
      await page.locator('.side-panel .list li', { hasText: 'agv-03' }).first().click()
      await expect(page.locator('.entity-popup.popup')).toHaveAttribute('data-entity', 'agv-03')
      // An anchored popup at the top may be under the header: no pointer reaches it.
      await page.locator('.entity-popup.popup button[name=detach]').dispatchEvent('click')
      return { page, window: page.locator('.entity-window.kept[data-entity="agv-03"]') }
    }

    const operator = await windowOf('operator')
    await operator.window.locator('button[name=action-ask-fleet]').click()
    const answer = operator.window.locator('.answer')
    await expect(answer.locator('p')).toHaveText(/^.+\. .+$/) // "{cause}. {advice}"
    await expect(answer.locator('dt')).toHaveText(['cause', 'advice', 'severity'])
    await expect(operator.page.locator('.toast')).toContainText('Ask the fleet manager: done')

    const viewer = await windowOf('viewer')
    await expect(viewer.window).toBeVisible()
    await expect(viewer.window.locator('button[name^=action-]')).toHaveCount(0)
  })
})
