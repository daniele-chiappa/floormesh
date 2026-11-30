/**
 * Iteration 13, part E (energy): acceptance criteria on the demo plant's production
 * hall. Its departments' meters are simulated (`sim-asm`, `sim-mac`); its utilities'
 * are read over Modbus TCP from `modbus-emulator`. Their past of hourly totals is made up
 * at a fresh stack's first start (FLOORMESH_HISTORY_TOTALS_BACKFILL: two months in CI,
 * thirteen in the development stack), with machines switched off between shifts from a
 * month ago: what the demo's baselines show.
 *
 * Covered by the backend's tests instead: an hour's total across a meter's reset and a
 * restart of the server (criterion 2, tests/widgets/test_totals.py), hours without
 * readings (3), the days the hour changes (4, tests/storage/test_totals.py), indicators
 * as ratios of sums (5, tests/energy/test_report.py), a year's baseline finding the
 * saving the demo's past was made with (6, tests/energy/test_backfill.py), the demo's
 * rule on electricity used out of work (7, tests/alarms/test_engine.py: it waits for a
 * planned stop), and 500 meters every 10 s and a year of a place by day (8,
 * tests/energy/test_performance.py, tests/api/test_energy_year.py).
 */
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

import { api, closeContextsAfterEach, eventually, RUN, signIn, viewEntities } from './support'

closeContextsAfterEach()

interface Inspection {
  heatmap: { metric: string; cells: number; visible: boolean } | null
}

function inspect(page: Page): Promise<Inspection> {
  return page
    .locator('.live-map .stage')
    .evaluate((el) => (el as unknown as { engine: { inspect(): Inspection } }).engine.inspect())
}

interface Device {
  id: string
  host: string
  port: number
  unit: number
  sunspec?: boolean
  attributes?: Record<string, unknown>
  floor?: string
  at?: [number, number]
}

const INSTANCE = `i13-meters-${RUN}`
const METER = `E2E-M-${RUN}`

/** A meter of its own, read as the demo's compressor is (its emulated SunSpec meter). */
async function meterInstance(request: APIRequestContext, port?: number) {
  const utilities = await request.get('/api/connectors/instances/utilities')
  expect(utilities.ok()).toBeTruthy()
  const { definition } = (await utilities.json()) as {
    definition: { config: { devices: Device[] } }
  }
  const compressor = definition.config.devices.find((d) => d.sunspec)!
  return {
    id: INSTANCE,
    type: 'modbus',
    config: {
      every: '10s',
      timeout: 2,
      devices: [
        {
          ...compressor,
          id: METER,
          port: port ?? compressor.port,
          attributes: { carrier: 'electricity' },
          floor: 'P1',
          at: [76, 4],
        },
      ],
    },
  }
}

async function meterIn(request: APIRequestContext) {
  return (await viewEntities(request, 'production')).entities.find((e) => e.id === METER) ?? null
}

async function health(request: APIRequestContext, id: string) {
  const response = await request.get('/api/connectors')
  expect(response.ok()).toBeTruthy()
  const all = (await response.json()) as { id: string; state: string; last_error: string | null }[]
  return all.find((c) => c.id === id) ?? null
}

test('iteration 13 criterion 1: a SunSpec meter read over Modbus shows its power and energy within 15 s; its device gone, the instance is in error and the meter offline', async ({
  page,
}) => {
  test.setTimeout(360_000)
  await signIn(page, 'admin', '/v/production')
  await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
  expect(await meterIn(page.request)).toBeNull()

  const made = await api(
    page.request,
    'POST',
    '/api/connectors/instances',
    await meterInstance(page.request),
  )
  expect(made.status(), await made.text()).toBe(201)
  const madeAt = Date.now()
  try {
    const meter = await eventually(
      async () => {
        const found = await meterIn(page.request)
        return found && typeof found.attributes.energy === 'number' ? found : null
      },
      20_000,
      250,
    )
    expect(Date.now() - madeAt).toBeLessThan(15_000)
    expect(meter.kind).toBe('meter')
    expect(meter.attributes.power).toEqual(expect.any(Number))
    expect(meter.attributes.energy as number).toBeGreaterThan(0)

    // On the map: its window says what it read, and the power it reads now.
    const popup = page.locator('.entity-popup.popup')
    await expect(async () => {
      await page.locator('.side-panel .list li', { hasText: METER }).click()
      await expect(popup).toHaveAttribute('data-entity', METER, { timeout: 2000 })
    }).toPass({ timeout: 30_000 })
    await expect(popup).toContainText(/Reading\s*[\d.]+ kWh/)
    await expect(popup).toContainText(/Now\s*[\d.]+ kW/)

    // Its device gone (a port where nothing answers): no device answers, the instance is
    // in error at its next read; the meter, silent, goes offline as its widget says (2 min).
    const current = await page.request.get(`/api/connectors/instances/${INSTANCE}`)
    const changed = await page.request.fetch(`/api/connectors/instances/${INSTANCE}`, {
      method: 'PUT',
      headers: { 'X-FloorMesh-Request': '1', 'If-Match': current.headers().etag! },
      data: await meterInstance(page.request, 5099),
    })
    expect(changed.status(), await changed.text()).toBe(200)
    await expect
      .poll(async () => (await health(page.request, INSTANCE))?.state, { timeout: 30_000 })
      .toBe('error')
    expect((await health(page.request, INSTANCE))?.last_error).toBe('no device answered')
    const offline = await eventually(
      async () => {
        const found = await meterIn(page.request)
        return found?.status === 'offline' ? found : null
      },
      200_000,
      2000,
    )
    expect(offline.widget.states).toContain('missing')
    await expect(popup).toContainText(/Status\s*offline/, { timeout: 10_000 })
  } finally {
    await api(page.request, 'DELETE', `/api/connectors/instances/${INSTANCE}`)
  }
  await eventually(async () => (await meterIn(page.request)) === null, 10_000, 250) // gone with it
})

test('iteration 13: the Energy panel tells indicators, baselines with a report to print, places and meters, also as a spreadsheet; the map colours places by their power @smoke', async ({
  page,
  context,
}) => {
  await signIn(page, 'viewer', '/v/production')
  await expect(page.locator('.live-map .status[data-status]')).toHaveText('live')
  await page.click('button[name=energy]')
  const panel = page.locator('.entity-window[data-tool=energy]')
  await expect(panel).toBeVisible()

  // The last 30 days by day: energy per piece of each department, a value for the days over.
  const assembly = panel.locator('.tile[data-indicator=assembly-kwh-per-piece]')
  await expect(assembly.locator('.value')).toContainText(/\d/, { timeout: 30_000 })
  await expect(assembly).toContainText('kWh/piece')
  await expect(panel.locator('.tile[data-indicator=machining-air-per-piece]')).toContainText(
    'Nm3/piece',
  )
  // Places and meters: the assembly hall's main meter, its lines under it, the unmetered rest.
  await expect(panel.locator('tr[data-place=assembly]')).toContainText(
    /electricity\s*[\d,.]+[KM]? kWh/,
  )
  await expect(panel.locator('li[data-meter=M-ASM] .unmetered')).toContainText(/unmetered/)
  await expect(panel.locator('li[data-meter=M-CA1]')).toHaveAttribute('style', /padding-left: 14px/)
  await expect(panel.locator('.factors')).toContainText('0.187 toe/MWh')

  // The same as a spreadsheet: a line a series and period.
  const csv = await page.request.get((await panel.locator('a.csv').getAttribute('href'))!)
  expect(csv.ok()).toBeTruthy()
  const lines = (await csv.text()).trim().split(/\r?\n/)
  expect(lines[0]).toBe('period,start,end,series,id,carrier,unit,value,measured')
  expect(lines.some((l) => l.includes(',indicator,assembly-kwh-per-piece,'))).toBe(true)
  expect(lines.some((l) => l.includes(',meter,M-ASM,electricity,kWh,'))).toBe(true)

  // Another range is asked for again, by hour.
  const today = page.waitForResponse((r) => /\/energy\?.*by=hour/.test(r.url()) && r.ok())
  await panel.locator('select[name=energy-range]').selectOption('today')
  await today

  // A baseline: its model over the reference period, what was saved, and its report.
  const baseline = panel.locator('.baseline[data-baseline=assembly-before-switch-off]')
  await expect(baseline.locator('.model')).toContainText('kWh', { timeout: 30_000 })
  await expect(baseline.locator('.saving')).toContainText(/Saved -?[\d,.]+[KM]? kWh/)
  const opened = context.waitForEvent('page')
  await baseline.locator('a.report').click()
  const report = await opened
  await expect(report.locator('article.baseline-report h1')).toHaveText(
    'Assembly, before switching off between shifts',
  )
  const summary = report.locator('section.summary[aria-label=Summary]')
  for (const figure of ['Expected', 'Measured', 'Saved'])
    await expect(summary).toContainText(figure)
  const periods = await report.locator('tbody tr').count()
  expect(periods).toBeGreaterThan(0)
  await expect(
    report.locator('svg[aria-label="Savings added up, period by period"] circle'),
  ).toHaveCount(periods)
  await expect(report.locator('section.method')).toContainText('it does not certify one')
  await expect(report.locator('button[name=print]')).toBeVisible()
  await report.close()

  // On the map: places coloured by the power their meters draw now.
  await page.selectOption('select[name=heatmap-metric]', 'power')
  await expect(page.locator('.heatmap-legend[data-metric=power][data-loading=false]')).toBeVisible()
  expect((await inspect(page)).heatmap).toMatchObject({ metric: 'power', visible: true })
  expect((await inspect(page)).heatmap!.cells).toBeGreaterThan(0)
})
