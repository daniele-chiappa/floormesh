/**
 * Iteration 26 (making a map without a manual): a map made from nothing in Italian, its
 * building and room said as the walls close, checked, published and live (ADR-0074).
 *
 * The browser speaks Italian and the person has not chosen a language: the interface
 * follows the browser. The editor fits the floor in view as the engine does
 * (`ViewState.fit`, 5 % margins), so site points become screen points the same way here.
 */
import { expect, test, type Page } from '@playwright/test'

import { api, closeContextsAfterEach, RUN, signIn } from './support'

closeContextsAfterEach()

const MAP = `mappa-${RUN}`
const FLOOR = `${MAP}-g` // the ground floor a new map is drawn on
const VIEW = `${MAP}-vista`
const FIT = { min: [0, 0], max: [40, 25] } as const

type Point = [number, number]

/** A click on a site point of the floor fitted in view. */
async function click(page: Page, [x, y]: Point): Promise<void> {
  const stage = await page.locator('.stage').evaluate((el) => {
    const rect = el.getBoundingClientRect()
    return {
      left: rect.left + el.clientLeft,
      top: rect.top + el.clientTop,
      width: el.clientWidth,
      height: el.clientHeight,
    }
  })
  const [w, h] = [FIT.max[0] - FIT.min[0], FIT.max[1] - FIT.min[1]]
  const scale = Math.min((stage.width * 0.9) / w, (stage.height * 0.9) / h)
  const [cx, cy] = [(FIT.min[0] + FIT.max[0]) / 2, (FIT.min[1] + FIT.max[1]) / 2]
  await page.mouse.click(
    stage.left + stage.width / 2 + (x - cx) * scale,
    stage.top + stage.height / 2 - (y - cy) * scale,
  )
  await page.waitForTimeout(120)
}

test('iteration 26: a map made from nothing in Italian, its building and room said, checked, published, a floor added and live', async ({
  browser,
}) => {
  test.setTimeout(240_000)
  const page = await (await browser.newContext({ locale: 'it-IT' })).newPage()
  const dialogs: string[] = []
  page.on('dialog', (dialog) => {
    dialogs.push(dialog.message())
    void dialog.accept()
  })
  await signIn(page, 'editor', '/')
  // No language of their own: the browser's (another test may have left one).
  expect((await api(page.request, 'PUT', '/api/auth/me/locale', { locale: null })).ok()).toBe(true)
  await page.reload()

  try {
    // From the home page, the map's title, its address and the floor's size.
    await expect(page.getByRole('navigation').getByRole('link', { name: 'Viste' })).toBeVisible()
    await page.getByRole('link', { name: 'Crea una mappa' }).click()
    await expect(page).toHaveTitle(/Nuova mappa/)
    await page.fill('input[name=title]', `Mappa ${RUN}`)
    await page.getByRole('button', { name: 'cambia' }).click()
    await page.fill('input[name=slug]', MAP)
    await page.check('input[name=visibility][value=workspace]')
    await page.check('input[name=start][value=draw]')
    await page.fill('input[name=width]', '40')
    await page.fill('input[name=depth]', '25')
    await page.getByRole('button', { name: 'Crea e disegna' }).click()
    await page.waitForURL(`**/maps/${MAP}/edit/${FLOOR}`)

    // The editor: its tools in Italian, a line saying how the one chosen is used.
    const tools = page.getByRole('toolbar', { name: 'Strumenti' })
    await expect(tools.getByRole('button').first()).toBeEnabled()
    await expect(page.locator('p.hint')).toHaveText(/^Seleziona: /)
    await expect(page.getByRole('complementary', { name: 'Proprietà' })).toContainText(
      'Seleziona una forma per vederne le proprietà',
    )

    // Walls closed round: a building, then its room, said under the toolbar.
    await page.keyboard.press('w')
    await expect(tools.getByRole('button', { name: 'Muro' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await expect(page.getByRole('region', { name: 'Muro' })).toContainText('Stesso spessore')
    for (const point of [
      [10, 5],
      [30, 5],
      [30, 20],
      [10, 20],
      [10, 5],
    ] as Point[])
      await click(page, point)
    await expect(page.locator('p.banner[role=status]')).toHaveText(
      /Edificio 1: 1 locale \(1\.01\)\. Selezionalo tutto con B/,
      { timeout: 20_000 },
    )
    await expect(page.locator('span.status[data-state]')).toHaveText('Tutte le modifiche salvate', {
      timeout: 15_000,
    })

    // The check: what it finds, in Italian words where they are the interface's.
    await page.keyboard.press('Escape')
    const check = page.getByRole('region', { name: 'Controllo' })
    await check.getByRole('button', { name: 'Controlla la bozza' }).click()
    await expect(check.locator('li[data-severity=warning] .severity').first()).toHaveText('avviso')

    // Published, past the warnings, asked in Italian; the map's page says so.
    await page.getByRole('button', { name: 'Pubblica' }).click()
    await page.waitForURL(`**/maps/${MAP}`)
    expect(dialogs[0]).toBe(
      'Pubblicare la bozza? Tutte le viste di questa mappa passano alla nuova versione.',
    )
    expect(dialogs[1]).toMatch(
      /^Il controllo ha trovato \d+ avvis[oi] \(elencat[oi] a destra\)\. Pubblicare comunque\?$/,
    )
    await expect(page.getByRole('status').filter({ hasText: 'Pubblicata.' })).toBeVisible()

    // Published, no draft: a floor is still added from the map's page, in one gesture.
    const floors = page.getByRole('region', { name: 'Piani' })
    await expect(floors).toContainText('La versione pubblicata ha 1 piano.')
    await floors.getByRole('button', { name: '+ Aggiungi un piano' }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByLabel('Nome')).toHaveValue('Piano 1')
    await dialog.getByRole('button', { name: 'Aggiungi il piano' }).click()
    await expect(page.getByRole('status').filter({ hasText: 'Piano 1 aggiunto' })).toBeVisible()
    await expect(floors.getByRole('row')).toHaveCount(3) // the header, the ground floor, the new one

    // Live, in a view of it.
    const created = await api(page.request, 'POST', '/api/views', {
      id: VIEW,
      title: `Vista ${RUN}`,
      maps: [MAP],
      visibility: 'workspace',
    })
    expect(created.status()).toBe(201)
    await page.goto(`/v/${VIEW}`)
    const status = page.locator('.live-map .status[data-status]')
    await expect(status).toHaveAttribute('data-status', 'live')
    await expect(status).toHaveText('dal vivo') // the live map speaks Italian too (iteration 27)
  } finally {
    await api(page.request, 'DELETE', `/api/views/${VIEW}`)
    await api(page.request, 'DELETE', `/api/maps/${MAP}`)
  }
})
