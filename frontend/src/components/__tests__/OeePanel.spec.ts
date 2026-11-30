import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { OeeReport, OeeSeries } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import OeePanel from '../OeePanel.vue'

function series(id: string, kind: string | null, oee: number, availability: number): OeeSeries {
  const whole = { planned: 16, availability, performance: 0.9, quality: 0.98, oee }
  return {
    id,
    kind,
    planned: [8, 8],
    availability: [availability, availability],
    performance: [0.9, 0.9],
    quality: [0.98, 0.98],
    oee: [oee, oee],
    whole,
  }
}

const report: OeeReport = {
  timezone: 'Europe/Rome',
  by: 'day',
  periods: [
    { start: '2026-10-04T22:00:00Z', end: '2026-10-05T22:00:00Z', label: '2026-10-05' },
    { start: '2026-10-05T22:00:00Z', end: '2999-01-01T00:00:00Z', label: '2026-10-06' },
  ],
  entities: [series('PR-1', 'machine', 0.88, 0.99), series('wb-02', 'workbench', 0.42, 0.5)],
  places: [series('assembly', null, 0.6333, 0.7)],
  subject: null,
  overall: {
    planned: [16, 16],
    availability: [0.75, 0.65],
    performance: [0.9, 0.9],
    quality: [0.98, 0.98],
    oee: [0.7, 0.55],
    whole: { planned: 32, availability: 0.7, performance: 0.9, quality: 0.98, oee: 0.6333 },
  },
  losses: [
    { kind: 'planned', category: null, hours: 32 },
    { kind: 'stop', category: 'breakdown', hours: 6 },
    { kind: 'stop', category: 'unspecified', hours: 2 },
    { kind: 'unaccounted', category: null, hours: 1.6 },
    { kind: 'run', category: null, hours: 22.4 },
    { kind: 'speed', category: null, hours: 2.24 },
    { kind: 'ideal', category: null, hours: 20.16 },
    { kind: 'scrap', category: null, hours: 0.4 },
    { kind: 'good', category: null, hours: 19.76 },
  ],
  pareto: [
    { reason: 'jam', label: 'Jam', category: 'breakdown', hours: 6, stops: 5 },
    { reason: null, label: 'No reason', category: 'unspecified', hours: 2, stops: 3 },
  ],
}

const fetchOee = vi.hoisted(() =>
  vi.fn<(target: unknown, asked: { by: string; subject?: string | null }) => Promise<OeeReport>>(),
)
vi.mock('@/api/oee', () => ({
  fetchOee,
  oeeCsvUrl: (_: unknown, asked: { by: string }) => `/api/views/production/oee?by=${asked.by}`,
}))

describe('OeePanel', () => {
  it('shows the OEE, where the time went, why it stopped, and the worst first', async () => {
    fetchOee.mockResolvedValue(report)
    const panel = mount(OeePanel, { props: { target: { view: 'production' } } })
    await flushPromises()
    const [target, asked] = fetchOee.mock.calls[0]!
    expect(target).toEqual({ view: 'production' })
    expect([asked.by, asked.subject]).toEqual(['day', null])
    const headline = panel.get('.headline')
    expect(headline.attributes('data-band')).toBe('fair')
    expect(headline.get('.oee').text()).toBe('63.3%')
    expect(headline.text()).toContain('32 h planned')
    expect(headline.findAll('dd').map((d) => d.text())).toEqual(['70%', '90%', '98%'])
    expect(panel.findAll('.trend rect').map((r) => r.attributes('data-band'))).toEqual([
      'fair',
      'poor',
    ])
    expect(panel.findAll('.trend rect')[1]!.classes()).toContain('partial') // under way
    const steps = panel.findAll('.steps li')
    expect(steps.map((s) => s.get('.name').text())).toContain('Stops: no reason given')
    expect(steps[0]!.classes()).toContain('level')
    const reasons = panel.findAll('.reasons li')
    expect(reasons.map((r) => r.get('.name').text())).toEqual(['Jam', 'No reason'])
    expect(reasons[0]!.text()).toContain('5 stops')
    expect(reasons[1]!.classes()).toContain('unspecified')
    const rows = panel.findAll('section[aria-label="entities"] tbody tr')
    expect(rows.map((r) => r.attributes('data-subject'))).toEqual(['wb-02', 'PR-1'])
    expect(rows[0]!.findAll('td')[1]!.attributes('data-band')).toBe('poor')
    expect(panel.get('a.csv').attributes('href')).toBe('/api/views/production/oee?by=day')
    expect(panel.get('a.report').attributes('href')).toMatch(
      /^\/v\/production\/oee\?from=.*&by=day$/,
    )
  })

  it('asks for a subject, and tells which place to show and which entity to open', async () => {
    fetchOee.mockReset()
    fetchOee.mockResolvedValue(report)
    const panel = mount(OeePanel, { props: { target: { view: 'production' } } })
    await flushPromises()
    await panel.get('tr[data-subject="assembly"] button.link').trigger('click')
    await flushPromises()
    expect(fetchOee.mock.lastCall![1].subject).toBe('assembly')
    expect(panel.get('a.report').attributes('href')).toContain('&subject=assembly')
    expect(panel.get('select[name="oee-subject"]').element).toHaveProperty('value', 'assembly')
    await panel.get('tr[data-subject="assembly"] button.show').trigger('click')
    await panel.get('tr[data-subject="PR-1"] button.show').trigger('click')
    expect(panel.emitted('locate')).toEqual([['assembly']])
    expect(panel.emitted('open')).toEqual([['PR-1']])
    await panel.get('select[name="oee-range"]').setValue('year')
    await flushPromises()
    expect(fetchOee.mock.lastCall![1]).toMatchObject({ by: 'month', subject: 'assembly' })
  })

  it('says when the view shows nothing that produces', async () => {
    fetchOee.mockResolvedValue({ ...report, entities: [], places: [], losses: [], pareto: [] })
    const panel = mount(OeePanel, { props: { target: { view: 'production' } } })
    await flushPromises()
    expect(panel.text()).toContain('This view shows nothing that produces.')
  })

  it('speaks Italian, its shares as Italian writes them', async () => {
    // During the report's last day, still under way.
    vi.useFakeTimers({ now: new Date('2026-10-06T10:00:00Z'), toFake: ['Date'] })
    setLocale('it', false)
    fetchOee.mockResolvedValue(report)
    const panel = mount(OeePanel, { props: { target: { view: 'production' } } })
    await flushPromises()
    const options = panel.get('select[name="oee-range"]').findAll('option')
    expect(options.map((o) => o.text())).toContain('Ultimi 7 giorni, giorno per giorno')
    const headline = panel.get('.headline')
    expect(headline.get('.label').text()).toBe('Tutta la vista')
    expect(headline.get('.oee').text()).toBe('63,3%')
    expect(headline.text()).toContain('OEE · tempo pianificato 32 h')
    expect(headline.findAll('dt').map((d) => d.text())).toEqual([
      'Disponibilità',
      'Prestazioni',
      'Qualità',
    ])
    expect(panel.findAll('.trend rect')[1]!.get('title').text()).toBe('6 ott 2026: 55% (in corso)')
    expect(panel.findAll('.steps .name').map((n) => n.text())).toEqual([
      'Pianificato',
      'Fermi: guasti',
      'Fermi: nessuna causa indicata',
      'Senza stato',
      'In marcia',
      'Velocità ridotta',
      'Al ciclo ideale',
      'Scarti',
      'Pezzi buoni',
    ])
    expect(panel.get('[aria-label="Cause di fermo"] h4').text()).toBe('Cause di fermo')
    const reasons = panel.findAll('.reasons li')
    expect(reasons.map((r) => r.get('.name').text())).toEqual(['Jam', 'Nessuna causa'])
    expect(reasons[0]!.text()).toContain('5 fermi')
    const entities = panel.get('section[aria-label="entità"]')
    expect(entities.findAll('th').map((th) => th.text())).toEqual([
      'Entità',
      'OEE',
      'D',
      'P',
      'Q',
      '',
    ])
    expect(entities.get('button.show').text()).toBe('Apri')
    expect(panel.get('.note').text()).toBe('Europe/Rome · dal 5 ott 2026 al 6 ott 2026')
  })
})

afterEach(() => {
  vi.useRealTimers()
  setLocale('en', false)
})
