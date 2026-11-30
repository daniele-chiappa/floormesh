/**
 * Iteration 14, part U (OPC UA in): acceptance criteria on the demo's presses, served by
 * `opcua-emulator` as a server following OPC 40001-1 Machinery does (docs/opcua.md).
 *
 * Covered by the backend's tests instead: a change arriving within a second by
 * subscription and within `every` read (criterion 2, tests/connectors/test_opcua_values.py),
 * a server gone and back, its subscriptions with it (7,
 * tests/connectors/test_opcua_session.py, where a test server can be stopped), and 2,000
 * values a second (8, scripts/bench/opcua.py, docs/performance.md).
 */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import { api, closeContextsAfterEach, eventually, RUN, signIn, viewEntities } from './support'

closeContextsAfterEach()

const CONNECTOR = `e2e-presses-${RUN}`
const PREFIX = `e2e-${RUN}-`
const PRESS = `${PREFIX}PR-1`
const ENDPOINT = 'opc.tcp://opcua-emulator:4840/floormesh/'

/** The instance as written in its editor's YAML: with `commands` or without. */
function definition(commands: boolean): string {
  return [
    `id: ${CONNECTOR}`,
    'type: opcua',
    'config:',
    `  endpoint: ${ENDPOINT}`,
    '  username: floormesh',
    '  password: env:OPCUA_EMULATOR_PASSWORD',
    '  machinery:',
    `    prefix: ${PREFIX}`,
    '    nodes: [{ attribute: pieces, path: Pieces }, { attribute: reason, path: StopReason }]',
    '    positions:',
    '      PR-1: { floor: P1, at: [3, 3] }',
    '      PR-2: { floor: P1, at: [6, 3] }',
    '      PR-3: { floor: P1, at: [9, 3] }',
    ...(commands ? ['    commands: [{ name: reset, method: ResetCounters }]'] : []),
    '',
  ].join('\n')
}

async function press(request: APIRequestContext) {
  const { entities } = await viewEntities(request, 'production')
  return entities.find((e) => e.id === PRESS) ?? null
}

async function reset(request: APIRequestContext) {
  const response = await api(
    request,
    'POST',
    `/api/views/production/entities/${encodeURIComponent(PRESS)}/actions/reset`,
    { fields: {} },
  )
  expect(response.status(), await response.text()).toBe(200)
  return (await response.json()) as { outcome: string; message: string | null }
}

async function openPress(page: Page) {
  const popup = page.locator('.entity-popup.popup')
  await expect(async () => {
    await page.locator('.side-panel .list li', { hasText: PRESS }).click()
    await expect(popup).toHaveAttribute('data-entity', PRESS, { timeout: 2000 })
  }).toPass({ timeout: 30_000 })
  return popup
}

test.describe.serial('iteration 14, part U', () => {
  test('criteria 1, 3, 4, 5 and 6: an OPC UA server trusted, browsed and followed; its machines identified with their shells; a command declared is carried out, one not declared is not', async ({
    page,
    browser,
  }) => {
    test.setTimeout(180_000)
    page.on('dialog', (dialog) => dialog.accept())
    await signIn(page, 'admin', '/connectors')
    // Actions are an operator's (`entities:operate` on the view).
    const operator = await (await browser.newContext()).newPage()
    await signIn(operator, 'operator', '/')
    await page.getByRole('button', { name: 'New connector' }).click()
    await page.getByRole('tab', { name: 'YAML', exact: true }).click()
    await page.fill('textarea[name=connector-yaml]', definition(false))
    try {
      // Criterion 1: signed and encrypted by default; the server not trusted yet.
      await page.getByRole('button', { name: 'Test connection' }).click()
      const offered = page.locator('[data-server-certificate]')
      await expect(page.locator('[data-probe]')).toContainText('is not trusted')
      await expect(offered).toContainText('CN=FloorMesh OPC UA emulator')
      const sha256 = (await offered.locator('dd.code').first().textContent())!.trim()
      expect(sha256).toMatch(/^([0-9A-F]{2}:){31}[0-9A-F]{2}$/)
      await offered.getByRole('button', { name: 'Accept this certificate' }).click()
      await expect(page.locator('[data-probe]')).toContainText(
        'security sign_and_encrypt Aes128_Sha256_RsaOaep; 3 machines',
      )
      await expect(page.locator('textarea[name=connector-yaml]')).toHaveValue(new RegExp(sha256))

      // Criterion 3: the server browsed, a variable found without writing its NodeId.
      await page.locator('[data-browse]').click()
      await page.locator(".nodes a:has-text('Machines')").click()
      await page.locator(".nodes a:has-text('PR-1')").click()
      await expect(
        page.locator("[data-node='nsu=urn:floormesh:emulator;s=PR-1.Pieces']"),
      ).toContainText('UInt32')

      await page.getByRole('button', { name: 'Create' }).click()
      await page.getByText('Saved: it runs as defined now.').waitFor()
      const row = page.locator(`tr[data-connector="${CONNECTOR}"]`)
      await row.getByText('connected').waitFor({ timeout: 15_000 })

      // Criteria 4 and 5: the machines identified with nothing mapped, their states shown.
      const found = await eventually(
        async () => {
          const it = await press(page.request)
          return it?.attributes.phase ? it : null
        },
        15_000,
        250,
      )
      expect(found.kind).toBe('machine')
      expect(found.widget.widget).toBe('machine')
      expect(found.attributes.asset_id).toBe('urn:floormesh:demo:asset:pr250-0201')
      expect(found.attributes.serial_number).toBe('PR2-0201')
      expect(['executing', 'not_executing', 'out_of_service']).toContain(found.status)
      expect(['processing', 'setup', 'none']).toContain(found.attributes.phase)
      expect(typeof found.attributes.pieces).toBe('number')

      // Criterion 6: not declared, refused by FloorMesh, whatever the widget's action says.
      const refused = await reset(operator.request)
      expect(refused.outcome).toBe('refused')
      expect(refused.message).toContain("no command 'reset' is declared")

      await page.fill('textarea[name=connector-yaml]', definition(true))
      await page.getByRole('button', { name: 'Test connection' }).click()
      await expect(page.locator('[data-server-certificate]')).toBeVisible()
      await page.getByRole('button', { name: 'Accept this certificate' }).click()
      await expect(page.locator('[data-probe]')).toContainText('3 machines')
      await page.getByRole('button', { name: 'Save' }).click()
      await page.getByText('Saved: it runs as defined now.').waitFor()
      await row.getByText('connected').waitFor({ timeout: 15_000 })
      await eventually(async () => (await reset(operator.request)).outcome === 'done', 15_000, 500)
      await eventually(
        async () => (await press(page.request))?.attributes.pieces === 0,
        10_000,
        200,
      )

      // Criterion 4, on the map: the press's window has its Asset tab.
      const map = await page.context().newPage()
      await map.goto('/v/production')
      const popup = await openPress(map)
      await popup.locator('button[name=tab-asset]').click()
      const asset = popup.locator('.entity-asset')
      await expect(asset.locator('header strong')).toHaveText('PR-250 hydraulic press')
      await expect(asset.locator('details[data-submodel=Nameplate]')).toContainText('PR2-0201')
      await map.close()
    } finally {
      const listed = await page.request.get(`/api/connectors/instances/${CONNECTOR}`)
      if (listed.ok()) {
        const revision = String(((await listed.json()) as { revision: number }).revision)
        await page.request.delete(`/api/connectors/instances/${CONNECTOR}`, {
          headers: { 'X-FloorMesh-Request': '1', 'If-Match': `"${revision}"` },
        })
      }
    }
    await eventually(async () => (await press(page.request)) === null, 10_000, 250)
  })
})
