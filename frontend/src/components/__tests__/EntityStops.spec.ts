import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { StopInfo, StopJournal } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import EntityStops from '../EntityStops.vue'

const going: StopInfo = {
  id: '11111111-1111-1111-1111-111111111111',
  started_at: '2026-10-11T08:30:00Z',
  ended_at: null,
  seconds: 300,
  reason: null,
  label: null,
  category: null,
  given_by: null,
  short: false,
}
const ended: StopInfo = {
  id: '22222222-2222-2222-2222-222222222222',
  started_at: '2026-10-11T07:00:00Z',
  ended_at: '2026-10-11T08:05:00Z',
  seconds: 3900,
  reason: 'material',
  label: 'Material',
  category: 'material',
  given_by: 'operator',
  short: false,
}
const reasons = [
  { id: 'material', label: 'Material', category: 'material' as const },
  { id: 'tooling', label: 'Tooling', category: 'tooling' as const },
]

const fetchStops = vi.hoisted(() => vi.fn<(view: string, id: string) => Promise<StopJournal>>())
const giveReason = vi.hoisted(() =>
  vi.fn<(view: string, id: string, stop: string, reason: string) => Promise<StopInfo>>(),
)
vi.mock('@/api/entities', () => ({ fetchStops, giveReason }))

describe('EntityStops', () => {
  it('lists the stops, the one going on first, and gives one its reason', async () => {
    fetchStops.mockResolvedValue({ stops: [going, ended], reasons, can_give: true })
    giveReason.mockResolvedValue({ ...going, reason: 'tooling' })
    const stops = mount(EntityStops, {
      props: { view: 'plant', entityId: 'PR-1', status: 'not_executing' },
    })
    await flushPromises()
    expect(fetchStops).toHaveBeenCalledWith('plant', 'PR-1')
    const rows = stops.findAll('li')
    expect(rows[0]!.classes()).toContain('going')
    expect(rows[0]!.text()).toContain('5 min so far')
    expect(rows[1]!.text()).toContain('1 h 5 min')
    expect(rows[1]!.text()).toContain('by operator')
    await rows[0]!.get('select').setValue('tooling')
    await flushPromises()
    expect(giveReason).toHaveBeenCalledWith('plant', 'PR-1', going.id, 'tooling')
    expect(stops.emitted('done')).toBeTruthy()
  })

  it('in a popup, the stop going on only, and how many there were', async () => {
    fetchStops.mockResolvedValue({ stops: [going, ended], reasons, can_give: true })
    const stops = mount(EntityStops, {
      props: { view: 'plant', entityId: 'PR-1', status: 'not_executing', brief: true },
    })
    await flushPromises()
    expect(stops.findAll('li').map((li) => li.attributes('data-stop'))).toEqual([going.id])
    expect(stops.get('h4').text()).toContain('2, all in its window')
    fetchStops.mockResolvedValue({ stops: [ended], reasons, can_give: true })
    await stops.setProps({ status: 'executing' })
    await flushPromises()
    expect(stops.text()).toContain('None going on.')
  })

  it('shows the reasons to those who may not give them', async () => {
    fetchStops.mockResolvedValue({ stops: [ended], reasons, can_give: false })
    const stops = mount(EntityStops, {
      props: { view: 'plant', entityId: 'PR-1', status: 'executing' },
    })
    await flushPromises()
    expect(stops.find('select').exists()).toBe(false)
    expect(stops.get('.why').text()).toBe('Material')
  })
})

describe('EntityStops in Italian', () => {
  afterEach(() => setLocale('en', false))

  it('says how long each stop lasted, who gave its reason, and how many there were', async () => {
    setLocale('it', false)
    fetchStops.mockResolvedValue({ stops: [going, ended], reasons, can_give: false })
    const stops = mount(EntityStops, {
      props: { view: 'plant', entityId: 'PR-1', status: 'not_executing' },
    })
    await flushPromises()
    expect(stops.get('h4').text()).toBe('Fermi · ultimo giorno')
    const rows = stops.findAll('li')
    expect(rows[0]!.get('.long').text()).toBe('da 5 min')
    expect(rows[1]!.get('.long').text()).toBe('1 h 5 min')
    expect(rows[1]!.text()).toContain('da operator')

    const brief = mount(EntityStops, {
      props: { view: 'plant', entityId: 'PR-1', status: 'not_executing', brief: true },
    })
    await flushPromises()
    expect(brief.get('h4').text()).toBe('Fermi · ultimo giorno: 2, tutti nella sua finestra')
    fetchStops.mockResolvedValue({ stops: [ended], reasons, can_give: false })
    await brief.setProps({ status: 'executing' })
    await flushPromises()
    expect(brief.text()).toContain('Nessuno in corso.')
  })
})
