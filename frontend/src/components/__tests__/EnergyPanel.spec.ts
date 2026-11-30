import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { BaselineInfo, BaselineReport, EnergyReport } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import EnergyPanel from '../EnergyPanel.vue'

const report: EnergyReport = {
  timezone: 'Europe/Rome',
  by: 'day',
  periods: [
    { start: '2026-10-04T22:00:00Z', end: '2026-10-05T22:00:00Z', label: '2026-10-05' },
    { start: '2026-10-05T22:00:00Z', end: '2026-10-06T22:00:00Z', label: '2026-10-06' },
    { start: '2026-10-06T22:00:00Z', end: '2999-01-01T00:00:00Z', label: '2026-10-07' },
  ],
  meters: [
    {
      id: 'M-CA1',
      carrier: 'electricity',
      unit: 'kWh',
      parent: 'M-ASM',
      measures: 'cell-a1',
      values: [100, 80, null],
      measured: [1, 0.8, null],
      unmetered: null,
    },
    {
      id: 'M-ASM',
      carrier: 'electricity',
      unit: 'kWh',
      parent: null,
      measures: 'assembly',
      values: [300, 280, null],
      measured: [1, 1, null],
      unmetered: [200, 200, null],
    },
  ],
  places: [
    {
      place: 'assembly',
      carrier: 'electricity',
      unit: 'kWh',
      meters: ['M-ASM'],
      values: [300, 280, null],
      measured: [1, 1, null],
      co2e: null,
      toe: [0.0561, 0.0524, null],
    },
  ],
  factors: [{ carrier: 'electricity', co2e: null, toe: 0.000187, source: 'AEEG EEN 3/08' }],
  indicators: [
    {
      id: 'kwh-per-piece',
      name: 'Energy per piece',
      place: 'assembly',
      unit: 'kWh/piece',
      values: [0.05, 0.04, 0.09],
      energy: [300, 280, 9],
      per: [6000, 7000, 100],
      measured: [1, 1, 1],
    },
  ],
}

const fetchEnergy = vi.hoisted(() =>
  vi.fn<(target: unknown, asked: { by: string }) => Promise<EnergyReport>>(async () => report),
)
const info: BaselineInfo = {
  id: 'before',
  name: 'Before switching off',
  indicator: 'kwh-per-piece',
  place: 'assembly',
  unit: 'kWh',
  production: 'pieces',
  since: '2025-09-07',
  until: '2026-09-07',
  full_year: true,
  fit: {
    model: 'regression',
    intercept: 206.8,
    slope: 0.025,
    days: 365,
    r2: 0.848,
    cv_rmse: 0.048,
  },
  problem: null,
}
const told: BaselineReport = {
  baseline: info,
  timezone: 'Europe/Rome',
  by: 'day',
  periods: report.periods,
  expected: [330, 320, null],
  measured: [300, 280, null],
  production: [6000, 7000, null],
  saving: [30, 40, null],
  cusum: [30, 70, 70],
  idle: [null, null, 25],
  expected_total: 650,
  measured_total: 580,
  saving_total: 70,
  saving_share: 0.1077,
  idle_total: 25,
}
const fetchBaselines = vi.hoisted(() =>
  vi.fn<(target: unknown) => Promise<BaselineInfo[]>>(async () => []),
)
const fetchBaselineReport = vi.hoisted(() =>
  vi.fn<(target: unknown, id: string, asked: { by: string }) => Promise<BaselineReport>>(),
)
vi.mock('@/api/energy', () => ({
  fetchBaselines,
  fetchBaselineReport,
  fetchEnergy,
  energyCsvUrl: () => '/api/views/production/energy?format=csv',
}))

describe('EnergyPanel', () => {
  it('shows indicators with their trend, places and meters with their branches', async () => {
    const panel = mount(EnergyPanel, { props: { target: { view: 'production' } } })
    await flushPromises()

    const [target, asked] = fetchEnergy.mock.calls[0]!
    expect(target).toEqual({ view: 'production' })
    expect(asked.by).toBe('day') // the last 30 days by default
    const tile = panel.get('[data-indicator="kwh-per-piece"]')
    expect(tile.get('.value').text()).toBe('0.04 kWh/piece')
    expect(tile.get('.delta').text()).toBe('−20% on the period before')
    // The headline is the last day over; today, under way, is drawn fainter.
    const bars = tile.findAll('path')
    expect(bars).toHaveLength(3)
    expect(bars[1]!.classes()).toContain('current')
    expect(bars[2]!.classes()).toContain('partial')
    expect(bars[2]!.get('title').text()).toBe('Oct 7, 2026: 0.09 kWh/piece (so far)')
    expect(bars[0]!.get('title').text()).toBe('Oct 5, 2026: 0.05 kWh/piece')
    expect(
      panel
        .get('tr[data-place="assembly"]')
        .findAll('td')
        .map((c) => c.text()),
    ).toEqual(['assembly', 'electricity', '580 kWh', '0.108', '100%'])
    expect(panel.get('.factors').text()).toBe('electricity: AEEG EEN 3/08.')
    const meters = panel.findAll('[data-meter]')
    expect(meters.map((m) => m.attributes('data-meter'))).toEqual(['M-ASM', 'M-CA1'])
    expect(meters[0]!.get('.unmetered').text()).toBe('unmetered 400 kWh')
    expect(meters[1]!.get('.short').text()).toBe('measured 80%') // a branch, short of readings
    expect(panel.get('a.csv').attributes('href')).toContain('format=csv')
  })

  it('asks again for another range, and tells which place to show', async () => {
    const panel = mount(EnergyPanel, { props: { target: { view: 'production' } } })
    await flushPromises()
    await panel.get('select[name=energy-range]').setValue('year')
    await flushPromises()
    const calls = fetchEnergy.mock.calls
    const asked = calls[calls.length - 1]!
    expect(asked[1].by).toBe('month')
    await panel.get('tr[data-place="assembly"] button').trigger('click')
    expect(panel.emitted('locate')).toEqual([['assembly']])
  })
})

describe('EnergyPanel baselines', () => {
  it('tell their model, how well it fits and what was saved, with a report to print', async () => {
    fetchBaselines.mockResolvedValueOnce([info, { ...info, id: 'short', fit: null,
      problem: '3 days measured whole: a baseline needs 14' }]) // prettier-ignore
    fetchBaselineReport.mockResolvedValueOnce(told)
    const panel = mount(EnergyPanel, { props: { target: { view: 'production' } } })
    await flushPromises()

    const [, id, asked] = fetchBaselineReport.mock.calls[0]!
    expect([id, asked.by]).toEqual(['before', 'day'])
    const baseline = panel.get('[data-baseline="before"]')
    expect(baseline.get('.model').text()).toBe('207 kWh a day + 0.025 kWh a piece')
    expect(baseline.text()).toContain('R² 0.85 · CV(RMSE) 4.8 %')
    expect(baseline.get('.saving').text()).toBe('Saved 70 kWh (10.8 % of what was expected)')
    expect(baseline.get('.idle').text().replace(/\s+/g, ' ')).toBe(
      '25 kWh on days nothing was made, not in the saving',
    )
    expect(baseline.get('a.report').attributes('href')).toMatch(
      /^\/v\/production\/baselines\/before\?from=.+&by=day$/,
    )
    expect(baseline.findAll('polyline')).toHaveLength(1)
    expect(panel.get('[data-baseline="short"] .short').text()).toContain('needs 14')
  })
})

describe('EnergyPanel in Italian', () => {
  afterEach(() => setLocale('en', false))

  it('names carriers and ranges, and writes numbers, as Italian does', async () => {
    setLocale('it', false)
    fetchBaselines.mockResolvedValueOnce([info])
    fetchBaselineReport.mockResolvedValueOnce(told)
    const panel = mount(EnergyPanel, { props: { target: { view: 'production' } } })
    await flushPromises()

    const options = panel.get('select[name=energy-range]').findAll('option')
    expect(options.map((o) => o.text())).toEqual([
      'Oggi, ora per ora',
      'Ultimi 3 giorni, turno per turno',
      'Ultimi 7 giorni, giorno per giorno',
      'Ultimi 30 giorni, giorno per giorno',
      'Ultimi 12 mesi, mese per mese',
    ])
    const tile = panel.get('[data-indicator="kwh-per-piece"]')
    expect(tile.get('.value').text()).toBe('0,04 kWh/piece')
    expect(tile.get('.delta').text()).toBe('−20% rispetto al periodo precedente')
    expect(tile.findAll('path')[2]!.get('title').text()).toBe(
      '7 ott 2026: 0,09 kWh/piece (in corso)',
    )
    expect(panel.findAll('[aria-label="Luoghi"] th').map((th) => th.text())).toEqual([
      'Luogo',
      'Vettore',
      'Consumo',
      'tep',
      'Misurato',
    ])
    expect(
      panel
        .get('tr[data-place="assembly"]')
        .findAll('td')
        .map((c) => c.text()),
    ).toEqual(['assembly', 'elettricità', '580 kWh', '0,108', '100%'])
    const baseline = panel.get('[data-baseline="before"]')
    expect(baseline.text()).toContain('dal 2025-09-07 al 2026-09-07')
    expect(baseline.get('.model').text()).toBe('207 kWh/giorno + 0,025 kWh/piece')
    expect(baseline.text()).toContain('R² 0,85 · CV(RMSE) 4,8 %')
    expect(baseline.get('.saving').text()).toBe('Risparmiati 70 kWh (10,8 % del previsto)')
    expect(baseline.get('.idle').text()).toBe(
      '25 kWh nei giorni senza produzione, esclusi dal risparmio',
    )
    const meters = panel.findAll('[data-meter]')
    expect(meters[0]!.get('.unmetered').text()).toBe('non ripartito 400 kWh')
    expect(meters[1]!.get('.short').text()).toBe('misurato 80%')
  })
})
