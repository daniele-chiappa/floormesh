/**
 * Iteration 13, part A (the Asset Administration Shell): acceptance criteria on the demo
 * plant's machining centres (`wb-m1` to `wb-m5`), whose shells the `twins` connector reads
 * from `aas-emulator`, and on the production view as an AAS repository.
 *
 * The demo's AASX packages are made as docs/aas.md says, by `floormesh emulate aas
 * --pack` in the container the suite runs in. Covered by the backend's tests instead:
 * hostile packages refused (criterion 1: paths out of the package, zip bombs, XXE,
 * tests/aas/test_package.py), the connector against the emulator (2,
 * tests/emulators/test_aas.py: it reaches no host but its repository's, with no registry
 * read, no redirect followed and files named by a URL left as URLs,
 * tests/connectors/test_aas.py), and IDTA's test engines and BaSyx's strict decoder on a
 * view's repository and the emulator's (3, tests/api/test_aas_server.py).
 */
import { execFileSync } from 'node:child_process'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import { api, bearer, closeContextsAfterEach, RUN, signIn, viewEntities } from './support'

closeContextsAfterEach()

const SHELL = 'urn:floormesh:demo:aas:wb-m1'
const NAMEPLATE = 'urn:floormesh:demo:sm:wb-m1:nameplate'

/** An id in an AAS API path: base64url, without padding. */
const b64 = (id: string) => Buffer.from(id).toString('base64url')

interface Summary {
  id: string
  source: string
  entities: string[]
}

async function shells(request: APIRequestContext): Promise<Summary[]> {
  const response = await request.get('/api/aas/shells')
  expect(response.status()).toBe(200)
  return (await response.json()) as Summary[]
}

/** The demo's machines as their maker's AASX packages (docs/aas.md). */
function packages(): string {
  const dir = mkdtempSync(join(tmpdir(), `i13-aasx-${RUN}-`))
  const demo = resolve('..', 'examples', 'sites', 'demo-plant', 'emulators', 'aas.yaml')
  execFileSync('floormesh', ['emulate', 'aas', demo, '--pack', dir], { stdio: 'pipe' })
  return dir
}

async function openMachine(page: Page, id: string) {
  const popup = page.locator('.entity-popup.popup')
  await expect(async () => {
    await page.locator('.side-panel .list li', { hasText: id }).click()
    await expect(popup).toHaveAttribute('data-entity', id, { timeout: 2000 })
  }).toPass({ timeout: 30_000 })
  return popup
}

test.describe.serial('iteration 13, part A', () => {
  test('criterion 1: the demo machine’s AASX package imported on the Assets page; its window shows its nameplate and documents', async ({
    browser,
  }) => {
    const viewer = await (await browser.newContext()).newPage()
    await signIn(viewer, 'viewer', '/assets')
    await expect(viewer.locator('main')).toContainText(
      'Instance administrators manage asset shells.',
    )
    expect((await viewer.request.get('/api/aas/shells')).status()).toBe(403)

    const page = await (await browser.newContext()).newPage()
    await signIn(page, 'admin', '/assets')
    // The emulator's shells, read by the demo's `twins` connector.
    const row = page.locator(`tr[data-shell="${SHELL}"]`)
    await expect(row).toContainText('connector twins', { timeout: 60_000 })
    try {
      await page.setInputFiles('input[name=aasx-file]', join(packages(), 'wb-m1.aasx'))
      await expect(page.locator('[role=status]')).toContainText('wb-m1.aasx: shell')
      await expect(row).toContainText('imported')
      await expect(row).toContainText('wb-m1')
      const imported = (await shells(page.request)).find((s) => s.id === SHELL)!
      expect([imported.source, imported.entities]).toEqual(['upload', ['wb-m1']])

      // A file that is no package is refused, saying why.
      await page.setInputFiles('input[name=aasx-file]', {
        name: `notes-${RUN}.aasx`,
        mimeType: 'application/octet-stream',
        buffer: Buffer.from('not a zip'),
      })
      await expect(page.locator('[role=alert]')).toContainText(`notes-${RUN}.aasx:`)

      // The machine's window: its shell in the Asset tab, the nameplate first and open.
      await page.goto('/v/production')
      await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
      const popup = await openMachine(page, 'wb-m1')
      await popup.locator('button[name=tab-asset]').click()
      await expect(popup.locator('button[name=tab-asset]')).toHaveAttribute('aria-selected', 'true')
      const asset = popup.locator('.entity-asset')
      await expect(asset.locator('header strong')).toHaveText('MC-500 machining centre')
      const nameplate = asset.locator('details[data-submodel=Nameplate]')
      await expect(nameplate).toHaveAttribute('open', '')
      await expect(nameplate).toContainText('Demo Machine Works')
      await expect(nameplate).toContainText('MC5-0117')
      const documents = asset.locator('details[data-submodel=HandoverDocumentation]')
      await documents.locator('summary').click()
      const manual = documents.locator('ul.documents li', { hasText: 'Operating manual' })
      const href = await manual.locator('a').getAttribute('href')
      const pdf = await page.request.get(href!)
      expect(pdf.status()).toBe(200)
      expect(pdf.headers()['content-type']).toContain('application/pdf')
      expect((await pdf.body()).subarray(0, 5).toString()).toBe('%PDF-')
    } finally {
      // The repository's shell again, as the connector reads it.
      await api(page.request, 'POST', '/api/connectors/instances/twins/restart')
    }
    await expect
      .poll(async () => (await shells(page.request)).find((s) => s.id === SHELL)?.source, {
        timeout: 60_000,
      })
      .toBe('connector:twins')
  })

  test('criteria 3 and 4: the production view as an AAS repository, for a token of its own: its shells, hourly totals and machines; no other view, no people, nothing without a token', async ({
    browser,
    request,
  }) => {
    const admin = await (await browser.newContext()).newPage()
    await signIn(admin, 'admin')
    const views = (await (await admin.request.get('/api/views')).json()) as {
      id: string
      slug: string
    }[]
    const production = views.find((v) => v.slug === 'production')!
    const made = await api(admin.request, 'POST', '/api/tokens', {
      name: `I13 AAS ${RUN}`,
      access: 'read',
      resources: [{ type: 'view', id: production.id }],
    })
    expect(made.status(), await made.text()).toBe(201)
    const { token: description, secret } = (await made.json()) as {
      token: { id: string }
      secret: string
    }
    const base = '/api/views/production/aas/v3'
    const get = (path: string) => request.get(`${base}${path}`, bearer(secret))
    try {
      // Shells, a page at a time.
      const all = await get('/shells?limit=1000')
      expect(all.status()).toBe(200)
      type Shell = { id: string; assetInformation: { assetType: string; globalAssetId: string } }
      const listed = ((await all.json()) as { result: Shell[] }).result
      const ids = listed.map((s) => s.id)
      expect(ids).toContain('urn:floormesh:aas:production:wb-m1')
      expect(ids).toContain('urn:floormesh:aas:production:M-ASM')
      const machine = listed.find((s) => s.id.endsWith(':wb-m1'))!
      expect(machine.assetInformation).toMatchObject({
        assetType: 'workbench',
        globalAssetId: 'urn:floormesh:demo:asset:mc500-0117',
      })
      const first = (await (await get('/shells?limit=2')).json()) as {
        result: Shell[]
        paging_metadata: { cursor?: string }
      }
      expect(first.result).toHaveLength(2)
      const next = (await (
        await get(`/shells?limit=2&cursor=${first.paging_metadata.cursor}`)
      ).json()) as { result: Shell[] }
      expect(next.result.map((s) => s.id)).not.toContain(first.result[0]!.id)

      // A machine's own nameplate, as its maker wrote it, next to FloorMesh's submodels.
      const refs = (await (
        await get(`/shells/${b64('urn:floormesh:aas:production:wb-m1')}/submodel-refs`)
      ).json()) as { result: { keys: { value: string }[] }[] }
      const submodels = refs.result.map((r) => r.keys[0]!.value)
      expect(submodels).toContain(NAMEPLATE)
      expect(submodels).toContain('urn:floormesh:sm:production:wb-m1:operational-data')
      const nameplate = await get(`/submodels/${b64(NAMEPLATE)}/$value`)
      expect(JSON.stringify(await nameplate.json())).toContain('MC5-0117')
      // A meter's hourly totals: the last 24 hours and 31 days, with how much was measured.
      const totals = await get(
        `/submodels/${b64('urn:floormesh:sm:production:M-ASM:hourly-totals')}/$value`,
      )
      expect(totals.status()).toBe(200)
      const told = JSON.stringify(await totals.json())
      for (const key of ['LastHours', 'LastDays', 'Coverage']) expect(told).toContain(key)

      // Never people: none of the view's people is a shell, nor can be asked for.
      expect(listed.filter((s) => s.assetInformation.assetType === 'person')).toEqual([])
      const people = (await viewEntities(admin.request, 'production')).entities.filter(
        (e) => e.kind === 'person',
      )
      for (const person of people.slice(0, 3)) {
        const asked = await get(`/shells/${b64(`urn:floormesh:aas:production:${person.id}`)}`)
        expect(asked.status()).toBe(404)
      }

      // Another view is not its: as if there were none. Without a token, nothing.
      expect(
        (await request.get('/api/views/occupancy/aas/v3/shells', bearer(secret))).status(),
      ).toBe(404)
      expect((await request.get(`${base}/shells`)).status()).toBe(401)
    } finally {
      await api(admin.request, 'DELETE', `/api/tokens/${description.id}`)
    }
    expect((await get('/shells')).status()).toBe(401) // revoked
  })
})
