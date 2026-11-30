/**
 * Iteration 27 (the whole interface in Italian): the pages of views, widgets, connectors and
 * administration, and the help, in English and in Italian, have no serious or critical
 * accessibility violation (WCAG 2.2 AA, axe-core); i26-accessibility checks making a map.
 * Moderate and minor ones are left to the audits.
 */
import { expect, test, type Page } from '@playwright/test'

import { api, closeContextsAfterEach, RUN, signIn, violations } from './support'

closeContextsAfterEach()

/** A map's canvas: axe cannot judge what it draws. */
const CANVAS = ['canvas']

/** Sign in, with the browser's language and none of the person's own. */
async function signedIn(page: Page, user: string, next: string): Promise<void> {
  await signIn(page, user, next)
  expect((await api(page.request, 'PUT', '/api/auth/me/locale', { locale: null })).ok()).toBe(true)
  await page.reload()
}

/** The page at `path`, once its first heading shows, checked whole. */
async function check(page: Page, path: string, what: string): Promise<void> {
  await page.goto(path)
  await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible()
  expect(await violations(page), what).toEqual([])
}

for (const [locale, words] of [
  ['en-US', { search: 'Search', alarms: 'Alarms' }],
  ['it-IT', { search: 'Cerca', alarms: 'Allarmi' }],
] as const) {
  test(`iteration 27: views, ${locale}, have no serious accessibility violation`, async ({
    browser,
  }) => {
    test.setTimeout(180_000)
    const view = `axe-vista-${locale.slice(0, 2)}-${RUN}`
    const page = await (await browser.newContext({ locale })).newPage()
    await signedIn(page, 'editor', '/views')
    try {
      expect(await violations(page), 'the views').toEqual([])
      await check(page, '/views/new', 'a new view')
      const created = await api(page.request, 'POST', '/api/views', {
        id: view,
        title: 'Axe',
        maps: ['demo-plant'],
        floors: ['A1'],
        visibility: 'private',
      })
      expect(created.status(), await created.text()).toBe(201)
      // Its editor, with who sees it and its share links.
      await check(page, `/views/${view}/edit`, "the view's editor")

      // Live, with the search's and the alarms' windows open.
      await page.goto(`/v/${view}`)
      await expect(page.locator('.live-map .status[data-status=live]')).toBeVisible({
        timeout: 30_000,
      })
      expect(await violations(page, undefined, CANVAS), 'the live view').toEqual([])
      const search = page.locator('.live-map .toolbar button[name=search]')
      await expect(search).toHaveText(words.search)
      await search.click()
      await page.locator('.search-panel input[name=search]').fill('agv')
      await expect(page.locator('section[data-provider=entities] li').first()).toBeVisible()
      const alarms = page.locator('.live-map .toolbar button[name=alarms]')
      await expect(alarms).toContainText(words.alarms)
      await alarms.click()
      await expect(page.locator('.entity-window[data-tool=alarms]')).toBeVisible()
      expect(await violations(page, undefined, CANVAS), 'the live view, its windows open').toEqual(
        [],
      )
    } finally {
      await api(page.request, 'DELETE', `/api/views/${view}`)
    }
  })

  test(`iteration 27: widgets, connectors, administration and the help, ${locale}, have no serious accessibility violation`, async ({
    browser,
  }) => {
    test.setTimeout(180_000)
    const page = await (await browser.newContext({ locale })).newPage()
    await signedIn(page, 'admin', '/widgets')
    expect(await violations(page), 'the widgets').toEqual([])
    await check(page, '/widgets/cart/edit', "a widget's editor")
    for (const [path, what] of [
      ['/connectors', 'the connectors'],
      ['/integrations', 'the integrations'],
      ['/alarms', 'the alarm rules'],
      ['/people', 'the people'],
      ['/assets', 'the assets'],
      ['/admin/users', 'users and teams'],
      ['/tokens', 'the API tokens'],
      ['/system', 'the system'],
      ['/help', 'the guides'],
    ] as const) {
      await check(page, path, what)
    }
    await page.goto('/help/views#share-links')
    await expect(page.locator('article[data-guide=views] h1')).toBeVisible()
    expect(await violations(page), 'a guide').toEqual([])
  })
}
