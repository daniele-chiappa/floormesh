/**
 * Iteration 26 (making a map without a manual): the pages of making a map, in English and
 * in Italian, have no serious or critical accessibility violation (WCAG 2.2 AA, axe-core).
 * Moderate and minor ones are left to the audits.
 */
import { expect, test } from '@playwright/test'

import { api, closeContextsAfterEach, RUN, signIn, violations } from './support'

closeContextsAfterEach()

for (const [locale, words] of [
  ['en-US', { build: 'Build', change: 'change', create: 'Create and draw', wall: 'Wall' }],
  ['it-IT', { build: 'Costruire', change: 'cambia', create: 'Crea e disegna', wall: 'Muro' }],
] as const) {
  test(`iteration 26: making a map, ${locale}, has no serious accessibility violation`, async ({
    browser,
  }) => {
    test.setTimeout(180_000)
    const map = `axe-${locale.slice(0, 2)}-${RUN}`
    const page = await (await browser.newContext({ locale })).newPage()
    page.on('dialog', (dialog) => void dialog.accept())
    await signIn(page, 'editor', '/')
    expect((await api(page.request, 'PUT', '/api/auth/me/locale', { locale: null })).ok()).toBe(
      true,
    )
    try {
      await page.reload()
      expect(await violations(page), 'home').toEqual([])
      await page.getByRole('button', { name: words.build }).click()
      expect(await violations(page, 'header'), 'the Build menu').toEqual([])
      await page.keyboard.press('Escape')

      await page.goto('/maps')
      expect(await violations(page), 'maps').toEqual([])
      await page.goto('/maps/new')
      await page.fill('input[name=title]', `Axe ${RUN}`)
      expect(await violations(page), 'a new map').toEqual([])
      await page.getByRole('button', { name: words.change }).click()
      await page.fill('input[name=slug]', map)
      await page.getByRole('button', { name: words.create }).click()
      await page.waitForURL(`**/maps/${map}/edit/${map}-g`)

      const tools = page.getByRole('toolbar').first()
      await expect(tools.getByRole('button').first()).toBeEnabled()
      expect(await violations(page), 'the editor').toEqual([])
      await page.keyboard.press('w')
      await expect(page.getByRole('region', { name: words.wall })).toBeVisible()
      expect(await violations(page, '.side'), 'the wall panel').toEqual([])

      await page.goto(`/maps/${map}`)
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
      expect(await violations(page), "the map's page").toEqual([])
      await page.goto(`/maps/${map}/import`)
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
      expect(await violations(page), 'the import').toEqual([])
    } finally {
      await api(page.request, 'DELETE', `/api/maps/${map}`)
    }
  })
}
