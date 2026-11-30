import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Analysis } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import { duration } from '@/lib/analysis'
import AnalysisPanel from '../AnalysisPanel.vue'

const analysis: Analysis = {
  since: '2026-09-28T10:00:00Z',
  until: '2026-09-28T11:00:00Z',
  zones: [
    {
      zone: 'press-area',
      name: 'Press area',
      type: 'danger',
      stays: 2,
      entities: 1,
      total: 130,
      mean: 65,
      median: 65,
      longest: 100,
    },
  ],
  stays: [
    {
      zone: 'press-area',
      entity_id: 'agv-01',
      entered: '2026-09-28T10:00:10Z',
      left: '2026-09-28T10:00:40Z',
      seconds: 30,
    },
    {
      zone: 'press-area',
      entity_id: 'agv-01',
      entered: '2026-09-28T10:58:20Z',
      left: null,
      seconds: 100,
    },
  ],
  roaming: [{ a: 'AP-01', b: 'AP-02', roams: 3, ping_pongs: 1, entities: 1 }],
  ping_pong: 30,
  openings: [
    {
      opening: 'bay-1',
      kind: 'sectional_door',
      opened: 3,
      forced: 1,
      faults: 1,
      open_seconds: 90,
      longest_open: 50,
      mean_open: 30,
    },
  ],
  alarms: [
    {
      rule: 'stuck',
      title: 'An AGV stuck',
      priority: 'high',
      raised: 3,
      acknowledged: 2,
      mean_to_acknowledge: 95,
      longest_to_acknowledge: 130,
      active: 600,
      escalated: 1,
      shelved: 0,
      subjects: 2,
    },
  ],
  siren_faults: 1,
  truncated: false,
}

const fetchAnalysis = vi.hoisted(() =>
  vi.fn<(...args: unknown[]) => Promise<Analysis>>(() => Promise.resolve(analysis)),
)
vi.mock('@/api/replay', () => ({ fetchAnalysis }))

describe('AnalysisPanel', () => {
  it('analyses the last hour and shows stays, roaming and doors', async () => {
    const panel = mount(AnalysisPanel, { props: { target: { view: 'logistics-agv' } } })
    await flushPromises()

    const [target, since, until] = fetchAnalysis.mock.calls[0]!
    expect(target).toEqual({ view: 'logistics-agv' })
    expect((until as Date).getTime() - (since as Date).getTime()).toBe(60 * 60_000)
    const zone = panel.get('tr[data-zone="press-area"]')
    expect(zone.findAll('td').map((c) => c.text())).toEqual([
      'Press area',
      '2',
      '1 min 5 s',
      '1 min 40 s',
      '2 min 10 s',
    ])
    expect(panel.get('tr[data-pair="AP-01/AP-02"]').attributes('data-ping-pong')).toBe('true')
    expect(panel.get('tr[data-opening="bay-1"] [data-forced]').text()).toBe('1')
    const alarms = panel.get('tr[data-rule="stuck"]')
    expect(alarms.findAll('td').map((c) => c.text())).toEqual([
      'An AGV stuck',
      '3',
      '2',
      duration(95),
      duration(600),
    ])
    expect(alarms.get('[data-untaken]').text()).toBe('2')
    expect(panel.get('.siren-faults').text()).toBe('Sirens did not answer 1 time(s).')
    const csv = decodeURIComponent(
      panel.get('a[name=stays-csv]').attributes('href')!.split(',').slice(1).join(','),
    )
    expect(csv.split('\r\n')[0]).toBe('zone,zone_name,entity,entered,left,seconds')
    expect(csv.split('\r\n')[2]).toBe('press-area,Press area,agv-01,2026-09-28T10:58:20Z,,100')
  })

  it('asks for the heatmap of the range, and a range the right way round', async () => {
    const panel = mount(AnalysisPanel, { props: { target: { share: 'abc' } } })
    await flushPromises()
    await panel.get('select[name=analysis-metric]').setValue('rssi')
    await panel.get('button[name=analysis-heatmap]').trigger('click')
    const [metric, since, until] = panel.emitted('heatmap')![0]! as [string, number, number]
    expect(metric).toBe('rssi')
    expect(until - since).toBe(60 * 60_000)

    await panel.get('input[name=analysis-from]').setValue('2026-09-28T12:00')
    await panel.get('input[name=analysis-to]').setValue('2026-09-28T11:00')
    await panel.get('form').trigger('submit')
    expect(panel.get('[role=alert]').text()).toBe('Choose a start before the end.')
  })

  it('speaks Italian', async () => {
    setLocale('it', false)
    const panel = mount(AnalysisPanel, { props: { target: { view: 'logistics-agv' } } })
    await flushPromises()
    expect(panel.get('section').attributes('aria-label')).toBe('Analisi')
    expect(panel.get('button[name=analyse]').text()).toBe('Analizza')
    expect(panel.get('button[name=analysis-heatmap]').text()).toBe('Mostra sulla mappa')
    expect(panel.findAll('table.zones th').map((th) => th.text())).toEqual([
      'Zona',
      'Permanenze',
      'Media',
      'Massima',
      'Totale',
    ])
    expect(panel.get('tr[data-zone="press-area"] td').attributes('title')).toBe('1 entità')
    expect(panel.get('tr[data-pair="AP-01/AP-02"] td').text()).toBe('AP-01 ↔ AP-02')
    const alarm = panel.get('tr[data-rule="stuck"]').findAll('td')
    expect(alarm[0]!.attributes('title')).toBe('priorità alta, su 2 soggetti')
    expect(alarm[1]!.attributes('title')).toBe('livelli saliti: 1, sospensioni: 0')
    expect(panel.get('.siren-faults').text()).toBe('Le sirene non hanno risposto 1 volta.')

    await panel.get('input[name=analysis-from]').setValue('2026-09-28T12:00')
    await panel.get('input[name=analysis-to]').setValue('2026-09-28T11:00')
    await panel.get('form').trigger('submit')
    expect(panel.get('[role=alert]').text()).toBe('Scegli un inizio prima della fine.')
  })
})

afterEach(() => setLocale('en', false))
