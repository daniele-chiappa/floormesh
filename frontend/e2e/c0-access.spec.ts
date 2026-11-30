import { expect, test } from '@playwright/test'

import { api, closeContextsAfterEach, signIn } from './support'

closeContextsAfterEach()

test.describe('criterion 0: sample users and their permissions @smoke', () => {
  for (const [user, name] of [
    ['admin', 'Administrator'],
    ['editor', 'Editor'],
    ['viewer', 'Viewer'],
  ] as const) {
    test(`${user} signs in and sees the demo views`, async ({ page }) => {
      await signIn(page, user, '/views')
      // The person's own menu bears their name.
      await expect(page.locator('header').getByRole('button', { name, exact: true })).toBeVisible()
      for (const view of ['Logistics', 'Safety', 'Plant wallboard']) {
        await expect(page.locator('main table')).toContainText(view)
      }
    })
  }

  test('a viewer reads maps but cannot create them; an editor can', async ({ browser }) => {
    const viewer = await (await browser.newContext()).newPage()
    await signIn(viewer, 'viewer', '/maps')
    await expect(viewer.locator('main table')).toContainText('Demo plant')
    await expect(viewer.getByText('New map')).toHaveCount(0)
    const refused = await api(viewer.request, 'POST', '/api/maps', { slug: 'nope', title: 'Nope' })
    expect(refused.status()).toBe(403)

    const editor = await (await browser.newContext()).newPage()
    await signIn(editor, 'editor', '/maps')
    await expect(editor.getByRole('link', { name: 'New map' })).toBeVisible()
  })

  test('a wrong password is refused, and pages need a session', async ({ page }) => {
    await page.goto('/v/logistics-agv')
    await expect(page).toHaveURL(/\/login\?next=/)
    await page.fill('input[name=identifier]', 'viewer')
    await page.fill('input[name=password]', 'wrong')
    await page.click('button[type=submit]')
    await expect(page.getByRole('alert')).toBeVisible()
  })
})
