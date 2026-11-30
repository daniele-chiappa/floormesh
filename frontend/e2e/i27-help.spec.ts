/**
 * Iteration 27, the help (ADR-0075): a «?» of a page opens, in a new tab, the section of a
 * guide the instance serves, the version installed, with nothing asked of another site;
 * the guides are in English, and the page around them speaks the person's language.
 */
import { expect, test } from '@playwright/test'

import { api, closeContextsAfterEach, signIn } from './support'

closeContextsAfterEach()

test('iteration 27: a «?» opens its guide at its section, served by the instance, in Italian around the English', async ({
  browser,
}) => {
  const context = await browser.newContext({ locale: 'it-IT' })
  const page = await context.newPage()
  await signIn(page, 'editor', '/views/new')
  // No language of their own: the browser's (another test may have left one).
  expect((await api(page.request, 'PUT', '/api/auth/me/locale', { locale: null })).ok()).toBe(true)
  await page.reload()
  await expect(page.getByRole('link', { name: 'Aiuto', exact: true })).toHaveAttribute(
    'href',
    '/help',
  )

  // The view editor's first «?»: named by what it explains, it opens a new tab.
  const help = page.locator('main a.help-link').first()
  await expect(help).toBeVisible()
  await expect(help).toHaveAttribute('aria-label', /^Aiuto: .+ \(si apre in una nuova scheda\)$/)
  const box = (await help.boundingBox())!
  expect(Math.min(box.width, box.height)).toBeGreaterThanOrEqual(24)
  const [guide, section] = (await help.getAttribute('data-help'))!.split('#') as [string, string]

  const origin = new URL(page.url()).origin
  const elsewhere: string[] = []
  context.on('request', (request) => {
    const url = new URL(request.url())
    if (/^https?:$/.test(url.protocol) && url.origin !== origin) elsewhere.push(request.url())
  })
  const [shown] = await Promise.all([context.waitForEvent('page'), help.click()])
  await shown.waitForLoadState()
  expect(new URL(shown.url()).pathname).toBe(`/help/${guide}`)
  const article = shown.locator(`article[data-guide="${guide}"]`)
  await expect(article).toHaveAttribute('lang', 'en')
  await expect(article.locator('h1')).toBeVisible()
  if (section) {
    const heading = article.locator(`[id="${section}"]`)
    await expect(heading).toBeInViewport()
    await expect(heading).toBeFocused()
  }
  await expect(shown.locator('[data-in-english]')).toHaveText('Le guide sono in inglese.')
  await expect(shown).toHaveTitle(/ · Guide · FloorMesh$/)

  // A link to another guide stays in the help.
  const other = article.locator('a[href^="/help/"]').first()
  if (await other.count()) {
    const href = (await other.getAttribute('href'))!
    await other.click()
    const [path, hash] = href.split('#')
    await expect(shown).toHaveURL((url) => url.pathname === path)
    const next = shown.locator(`article[data-guide="${path!.slice('/help/'.length)}"]`)
    await expect(next).toBeVisible()
    if (hash) await expect(next.locator(`[id="${hash}"]`)).toBeInViewport()
  }

  // The index: the guides, then the decisions.
  await shown.getByRole('link', { name: 'Tutte le guide' }).click()
  await expect(shown.getByRole('heading', { level: 1 })).toHaveText('Guide')
  await expect(shown.locator('[data-guides] a[href="/help/views"]')).toBeVisible()
  await expect.poll(() => shown.locator('[data-decisions] a').count()).toBeGreaterThanOrEqual(70)
  expect(elsewhere).toEqual([])
})
