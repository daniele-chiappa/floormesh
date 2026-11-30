import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import type { BaselineReport } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import BaselineReportPage from '../BaselineReportPage.vue'

const report: BaselineReport = {
  baseline: {
    id: 'before',
    name: 'Before switching off',
    indicator: 'kwh-per-piece',
    place: 'assembly',
    unit: 'kWh',
    production: 'pieces',
    since: '2026-04-01',
    until: '2026-09-07',
    full_year: false,
    fit: { model: 'regression', intercept: 200, slope: 0.025, days: 150, r2: 0.9, cv_rmse: 0.04 },
    problem: null,
  },
  timezone: 'Europe/Rome',
  by: 'week',
  periods: [
    { start: '2026-09-06T22:00:00Z', end: '2026-09-13T22:00:00Z', label: '2026-W37' },
    { start: '2026-09-13T22:00:00Z', end: '2026-09-20T22:00:00Z', label: '2026-W38' },
  ],
  expected: [3178, 3133],
  measured: [2838, 2820],
  production: [42000, 41000],
  saving: [340, 313],
  cusum: [340, 653],
  idle: [null, 150],
  expected_total: 6311,
  measured_total: 5658,
  saving_total: 653,
  saving_share: 0.1035,
  idle_total: 150,
}

const fetchBaselineReport = vi.hoisted(() =>
  vi.fn<
    (target: unknown, id: string, asked: { by: string; since: Date }) => Promise<BaselineReport>
  >(async () => report),
)
vi.mock('@/api/energy', () => ({ fetchBaselineReport, baselineCsvUrl: () => '/report.csv' }))

async function open() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/v/:viewId/baselines/:baseline', component: BaselineReportPage }],
  })
  await router.push('/v/production/baselines/before?from=2026-09-07T00:00:00Z&by=week')
  const page = mount(BaselineReportPage, { global: { plugins: [router] } })
  await flushPromises()
  return page
}

afterEach(() => setLocale('en', false))

describe('BaselineReportPage', () => {
  it('reports what a baseline expected and what was saved, ready to print', async () => {
    const page = await open()

    const [target, id, asked] = fetchBaselineReport.mock.calls[0]!
    expect([target, id, asked.by]).toEqual([{ view: 'production' }, 'before', 'week'])
    expect(asked.since.toISOString()).toBe('2026-09-07T00:00:00.000Z')
    expect(page.get('h1').text()).toBe('Before switching off')
    expect(page.get('.summary').text()).toContain('653 kWh')
    expect(page.get('.summary').text().replace(/\s+/g, ' ')).toContain(
      '10.4 % of what was expected',
    )
    // A day of week 38 the plant was shut: its energy apart, in no saving.
    const idle = page.get('.summary .idle')
    expect(idle.get('.value').text().replace(/\s+/g, ' ')).toBe('150 kWh')
    expect(idle.get('.muted').text()).toBe('used on days nothing was made, not in the saving')
    expect(page.get('.model').text()).toContain('less than a year, seasons are not in it')
    expect(page.get('.model').text()).toContain('200 kWh a day + 0.025 kWh a piece')
    const week = page.get('tr[data-period="2026-W38"]')
    expect(week.findAll('td').map((c) => c.text())).toEqual([
      'week 38 of 2026', '41K', '3,133', '2,820', '313', '653', '150',
    ]) // prettier-ignore
    expect(page.findAll('circle')).toHaveLength(2)
    expect(page.get('.method').text()).toContain('does not certify one')
    const print = vi.spyOn(window, 'print').mockImplementation(() => {})
    await page.get('button[name=print]').trigger('click')
    expect(print).toHaveBeenCalled()
  })

  it('reads well in Italian, on paper too', async () => {
    setLocale('it', false)
    const page = await open()
    expect(page.get('header p').text()).toBe(
      'assembly · indicatore kwh-per-piece · dal 7 set 2026 al 20 set 2026 (Europe/Rome)',
    )
    expect(page.findAll('.summary .label').map((l) => l.text())).toEqual([
      'Previsto',
      'Misurato',
      'Risparmiato',
      'Senza produzione',
    ])
    expect(page.get('.summary').text().replace(/\s+/g, ' ')).toContain('10,4 % del previsto')
    expect(page.findAll('.model p').map((p) => p.text())).toEqual([
      'Periodo di riferimento dal 2026-04-01 al 2026-09-07: meno di un anno, le stagioni non sono comprese.',
      'Regressione lineare, al giorno: 200 kWh/giorno + 0,025 kWh/piece, su 150 giorni misurati per intero. R² 0,90 · CV(RMSE) 4,0 %.',
    ])
    expect(page.get('.model strong').text()).toBe('meno di un anno, le stagioni non sono comprese')
    expect(page.findAll('thead th').map((th) => th.text())).toEqual([
      'Periodo',
      'Prodotto (pieces)',
      'Previsto (kWh)',
      'Misurato (kWh)',
      'Risparmiato (kWh)',
      'Cumulato',
      'Senza produzione (kWh)',
    ])
    const week = page.get('tr[data-period="2026-W38"]')
    expect(week.findAll('td').map((c) => c.text())).toEqual([
      'settimana 38 del 2026', '41K', '3133', '2820', '313', '653', '150',
    ]) // prettier-ignore
    expect(page.get('button[name=print]').text()).toBe('Stampa')
    expect(page.get('.method strong').text()).toBe(
      'FloorMesh misura e documenta un risparmio; non lo certifica.',
    )
  })
})
