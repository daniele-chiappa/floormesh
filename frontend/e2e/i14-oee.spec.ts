/**
 * Iteration 14, part K (OEE): acceptance criteria on the demo plant's production hall, its
 * workbenches simulated (`sim-asm`, `sim-mac`) in three shifts a day, its presses read over
 * OPC UA. Their OEE is worked out from the time they spend in each state, kept by the hour
 * from a fresh stack's start (docs/oee.md).
 *
 * Covered by the backend's tests instead: a shift worked out by hand (criterion 9,
 * tests/oee/test_acceptance.py), places as ratios of their sums (10,
 * tests/oee/test_report.py, tests/oee/test_heatmap.py), 13 months by day and by month
 * (12, tests/api/test_oee_year.py), and the demo's alarm rules on the shift's OEE and on
 * stops without a reason (15, tests/alarms/test_engine.py: they wait 15 and 10 minutes).
 */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import { api, broker, closeContextsAfterEach, eventually, gql, RUN, signIn } from './support'

closeContextsAfterEach()

interface Inspection {
  heatmap: { metric: string; cells: number; visible: boolean } | null
}

function inspect(page: Page): Promise<Inspection> {
  return page
    .locator('.live-map .stage')
    .evaluate((el) => (el as unknown as { engine: { inspect(): Inspection } }).engine.inspect())
}

interface Reason {
  reason: string | null
  hours: number
  stops: number
}

/** How long an entity has been stopped with no reason (`null`: it is not, or it has one;
 * `undefined`: the view does not show it). */
async function unexplained(
  request: APIRequestContext,
  entity: string,
): Promise<number | null | undefined> {
  const data = await gql<{
    view: { live: { entities: { id: string; metrics: Record<string, number | null> }[] } }
  }>(request, 'query($view: String!) { view(slug: $view) { live { entities { id metrics } } } }', {
    view: 'production',
  })
  const found = data.view.live.entities.find((e) => e.id === entity)
  return found === undefined ? undefined : (found.metrics.unexplained ?? null)
}

/** The stop reasons of an entity today, as the OEE API tells them. */
async function reasons(request: APIRequestContext, entity: string): Promise<Reason[]> {
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  const query = new URLSearchParams({ from: today.toISOString(), by: 'hour', subject: entity })
  const answer = await api(request, 'GET', `/api/views/production/oee?${query}`)
  expect(answer.ok(), await answer.text()).toBeTruthy()
  return ((await answer.json()) as { pareto: Reason[] }).pareto
}

test('iteration 14 criteria 13 and 14: the OEE panel tells the OEE, where the time went and why, of the view, a place or an entity, with a report to print and a spreadsheet; the map colours places and machines by their OEE @smoke', async ({
  page,
  context,
}) => {
  await signIn(page, 'viewer', '/v/production')
  await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
  await page.click('button[name=oee]')
  const panel = page.locator('.entity-window[data-tool=oee]')
  await expect(panel).toBeVisible()

  // The last 7 days by day: the view's OEE and its factors, where its time went.
  const headline = panel.locator('.headline')
  await expect(headline.locator('.oee')).toHaveText(/^\d+(\.\d)?%$/, { timeout: 90_000 })
  await expect(headline).toHaveAttribute('data-band', /^(good|fair|poor)$/)
  for (const factor of ['Availability', 'Performance', 'Quality'])
    await expect(headline).toContainText(factor)
  await expect(panel.locator('.steps li[data-loss=planned]')).toBeVisible()
  await expect(panel.locator('.steps li[data-loss=good]')).toBeVisible()
  await expect(panel.locator('tr[data-subject=assembly]')).toBeVisible()
  await expect(panel.locator('tr[data-subject=wb-a1]')).toBeVisible()

  // A place as the subject: asked for again, and its report to print.
  const assembly = page.waitForResponse((r) => /\/oee\?.*subject=assembly/.test(r.url()) && r.ok())
  await panel.locator('tr[data-subject=assembly] td:first-child button').click()
  await assembly
  await expect(headline.locator('.label')).toHaveText('assembly')
  const opened = context.waitForEvent('page')
  await panel.locator('a.report').click()
  const report = await opened
  await expect(report.locator('article.oee-report h1')).toHaveText('OEE · assembly')
  const summary = report.locator('section.summary[aria-label=Summary]')
  for (const figure of ['OEE', 'Availability', 'Performance', 'Quality', 'Planned'])
    await expect(summary).toContainText(figure)
  await expect(report.locator('section[aria-label=Periods] tbody tr').first()).toBeVisible()
  await expect(report.locator('section.method')).toContainText('ISO 22400-2')
  await expect(report.locator('button[name=print]')).toBeVisible()
  await report.close()

  // The same as a spreadsheet: a line a subject and period.
  const csv = await page.request.get((await panel.locator('a.csv').getAttribute('href'))!)
  expect(csv.ok()).toBeTruthy()
  const lines = (await csv.text()).trim().split(/\r?\n/)
  expect(lines[0]).toBe('subject,kind,period,start,planned_h,availability,performance,quality,oee')
  expect(lines.some((l) => l.startsWith('assembly,place,'))).toBe(true)
  expect(lines.some((l) => l.startsWith('wb-a1,workbench,'))).toBe(true)

  // On the map: places and machines coloured by their OEE, on one scale.
  await page.selectOption('select[name=heatmap-metric]', 'oee')
  const legend = page.locator('.heatmap-legend[data-metric=oee][data-loading=false]')
  await expect(legend).toBeVisible()
  await expect(legend).toContainText('100 %')
  await expect
    .poll(async () => (await inspect(page)).heatmap, { timeout: 30_000 })
    .toMatchObject({ metric: 'oee', visible: true })
  expect((await inspect(page)).heatmap!.cells).toBeGreaterThan(0)
})

test('iteration 14 criterion 11: a stop without a reason counts as such until someone gives it one afterwards, from the entity window', async ({
  page,
}) => {
  test.setTimeout(240_000)
  const bench = `E2E-WB-${RUN}`
  const topic = `floormesh/demo-plant/entities/workbench/${bench}`
  const mqtt = await broker()
  try {
    // A workbench of its own, running, then stopped with no reason.
    await mqtt.publishAsync(topic, JSON.stringify({ x: 22, y: 4, floor: 'P1', phase: 'running' }), {
      qos: 1,
    })
    await signIn(page, 'operator', '/v/production')
    await eventually(async () => (await unexplained(page.request, bench)) !== undefined, 30_000)
    await mqtt.publishAsync(topic, JSON.stringify({ x: 22, y: 4, floor: 'P1', phase: 'stopped' }), {
      qos: 1,
    })
    // Its metrics say how long it has been stopped with no reason.
    await eventually(
      async () => typeof (await unexplained(page.request, bench)) === 'number',
      30_000,
    )
    // Counted as stopped for no reason, once the totals of the minute are written.
    await eventually(
      async () =>
        (await reasons(page.request, bench)).some((r) => r.reason === null && r.stops === 1),
      120_000,
      2_000,
    )

    // Its window lists the stop going on; the operator gives it its reason.
    await page.locator('.side-panel .list li', { hasText: bench }).first().click()
    await expect(page.locator('.entity-popup.popup')).toHaveAttribute('data-entity', bench)
    await page.locator('.entity-popup.popup button[name=detach]').dispatchEvent('click')
    const window = page.locator(`.entity-window.kept[data-entity="${bench}"]`)
    const going = window.locator('.entity-stops li.going')
    await expect(going).toContainText('so far')
    await going.locator('select').selectOption('material')
    await expect(going.locator('select')).toHaveValue('material')
    await eventually(async () => (await unexplained(page.request, bench)) === null, 30_000)

    // The Pareto moves the stop, all of its time, to the reason given.
    await eventually(
      async () => {
        const told = await reasons(page.request, bench)
        return told.length === 1 && told[0]!.reason === 'material' && told[0]!.stops === 1
      },
      120_000,
      2_000,
    )
  } finally {
    await mqtt.publishAsync(topic, '', { qos: 1 })
    await mqtt.endAsync()
  }
})
