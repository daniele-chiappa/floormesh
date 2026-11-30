import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import type { OeeReport, OeeSeries } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import OeeReportPage from '../OeeReportPage.vue'

const whole = { planned: 16, availability: 0.8, performance: 0.9, quality: 0.97, oee: 0.6984 }

function series(id: string, kind: string | null): OeeSeries {
  return {
    id,
    kind,
    planned: [8, 8],
    availability: [0.75, 0.85],
    performance: [0.9, 0.9],
    quality: [0.97, 0.97],
    oee: [0.6548, 0.742],
    whole,
  }
}

const report: OeeReport = {
  timezone: 'Europe/Rome',
  by: 'day',
  periods: [
    { start: '2026-10-04T22:00:00Z', end: '2026-10-05T22:00:00Z', label: '2026-10-05' },
    { start: '2026-10-05T22:00:00Z', end: '2026-10-06T22:00:00Z', label: '2026-10-06' },
  ],
  entities: [series('PR-1', 'machine')],
  places: [series('presses', null)],
  subject: 'presses',
  overall: {
    planned: [8, 8],
    availability: [0.75, 0.85],
    performance: [0.9, 0.9],
    quality: [0.97, 0.97],
    oee: [0.6548, 0.88],
    whole,
  },
  losses: [
    { kind: 'planned', category: null, hours: 16 },
    { kind: 'stop', category: 'tooling', hours: 2.4 },
    { kind: 'unaccounted', category: null, hours: 0.8 },
    { kind: 'run', category: null, hours: 12.8 },
    { kind: 'speed', category: null, hours: 1.28 },
    { kind: 'ideal', category: null, hours: 11.52 },
    { kind: 'scrap', category: null, hours: 0.35 },
    { kind: 'good', category: null, hours: 11.17 },
  ],
  pareto: [
    { reason: 'tooling', label: 'Tooling', category: 'tooling', hours: 1.6, stops: 2 },
    { reason: null, label: 'No reason', category: 'unspecified', hours: 0.8, stops: 1 },
  ],
}

const fetchOee = vi.hoisted(() =>
  vi.fn<(target: unknown, asked: { by: string; subject?: string | null }) => Promise<OeeReport>>(
    async () => report,
  ),
)
vi.mock('@/api/oee', () => ({ fetchOee, oeeCsvUrl: () => '/api/views/production/oee?format=csv' }))

async function open() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/v/:viewId/oee', component: OeeReportPage }],
  })
  await router.push('/v/production/oee?from=2026-10-05T00:00:00Z&by=day&subject=presses')
  const page = mount(OeeReportPage, { global: { plugins: [router] } })
  await flushPromises()
  return page
}

afterEach(() => setLocale('en', false))

describe('OeeReportPage', () => {
  it("reports a place's OEE, its losses and stop reasons, ready to print", async () => {
    const page = await open()

    const [target, asked] = fetchOee.mock.calls[0]!
    expect(target).toEqual({ view: 'production' })
    expect(asked).toMatchObject({ by: 'day', subject: 'presses', until: null })
    expect(page.get('h1').text()).toBe('OEE · presses')
    expect(page.get('header').text()).toContain('place · view production')
    const figures = page.findAll('.summary .value').map((v) => v.text())
    expect(figures).toEqual(['69.8%', '80%', '90%', '97%', '16 h'])
    expect(page.get('.summary .figure').attributes('data-band')).toBe('fair')
    expect(page.findAll('.chart rect').map((r) => r.attributes('data-band'))).toEqual([
      'fair',
      'good',
    ])
    const losses = page.findAll('.losses tr')
    expect(losses[1]!.text()).toContain('Stops: tooling')
    expect(losses[1]!.text()).toContain('2.4 h')
    expect(losses[1]!.text()).toContain('15%') // of the hours planned
    const reasons = page.findAll('[aria-label="Stop reasons"] tbody tr')
    expect(reasons.map((r) => r.findAll('td').map((c) => c.text()))).toEqual([
      ['Tooling', 'tooling', '1.6', '2', '67%', '67%'],
      ['No reason', 'no reason given', '0.8', '1', '33%', '100%'],
    ])
    const days = page.findAll('[data-period]')
    expect(days[1]!.findAll('td').map((c) => c.text())).toEqual([
      'Oct 6, 2026',
      '8',
      '85%',
      '90%',
      '97%',
      '88%',
    ])
    expect(page.find('[aria-label="Entities"]').exists()).toBe(false) // a place's report
    expect(page.get('a[download]').attributes('href')).toBe('/api/views/production/oee?format=csv')
    const printed = vi.spyOn(window, 'print').mockImplementation(() => {})
    await page.get('button[name="print"]').trigger('click')
    expect(printed).toHaveBeenCalled()
  })

  it('reads well in Italian, on paper too', async () => {
    setLocale('it', false)
    const page = await open()
    expect(page.get('h1').text()).toBe('OEE · presses')
    expect(page.get('header p').text()).toBe(
      'luogo · vista production · dal 5 ott 2026 al 6 ott 2026, giorno per giorno (Europe/Rome)',
    )
    expect(page.findAll('.summary .label').map((l) => l.text())).toEqual([
      'OEE',
      'Disponibilità',
      'Prestazioni',
      'Qualità',
      'Tempo pianificato',
    ])
    expect(page.findAll('.summary .value').map((v) => v.text())).toEqual([
      '69,8%',
      '80%',
      '90%',
      '97%',
      '16 h',
    ])
    const stops = page.findAll('.losses tr')[1]!.findAll('td')
    expect(stops.map((c) => c.text())).toEqual(['Fermi: attrezzature', '', '2,4 h', '15%'])
    const reasons = page.findAll('[aria-label="Cause di fermo"] tbody tr')
    expect(reasons.map((r) => r.findAll('td').map((c) => c.text()))).toEqual([
      ['Tooling', 'attrezzature', '1,6', '2', '67%', '67%'],
      ['Nessuna causa', 'nessuna causa indicata', '0,8', '1', '33%', '100%'],
    ])
    expect(page.findAll('[aria-label="Periodi"] th').map((th) => th.text())).toEqual([
      'Periodo',
      'Pianificato (h)',
      'Disponibilità',
      'Prestazioni',
      'Qualità',
      'OEE',
    ])
    expect(page.get('button[name="print"]').text()).toBe('Stampa')
    expect(page.get('.method h2').text()).toBe('Metodo')
    expect(page.get('.method p').text()).toMatch(/^L'OEE segue la ISO 22400-2\. /)
  })
})
