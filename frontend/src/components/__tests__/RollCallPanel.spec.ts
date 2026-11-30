import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Evacuation } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import RollCallPanel from '../RollCallPanel.vue'

afterEach(() => {
  vi.unstubAllGlobals()
  setLocale('en', false)
})

const UNDER_WAY: Evacuation = {
  active: true,
  started_at: '2026-09-29T08:00:00Z',
  started_by: 'Operator',
  ended_at: null,
  note: 'drill',
  roll_call: [
    { place: 'all', name: null, level: null, present: 3, arrived: 2, missing: 1 },
    {
      place: 'assembly',
      name: 'Assembly',
      level: 'department',
      present: 2,
      arrived: 1,
      missing: 1,
    },
  ],
  missing_on: [{ floor: 'A2', missing: 1 }],
  people: [
    {
      badge: 'B-1',
      name: 'Operator 1',
      places: ['assembly'],
      clocked_in_at: '2026-09-29T06:00:00Z',
      floor: 'A1',
      arrived: true,
    },
    {
      badge: 'B-2',
      name: 'Operator 2',
      places: ['assembly'],
      clocked_in_at: '2026-09-28T06:00:00Z',
      floor: 'A2',
      arrived: false,
    },
  ],
  can_call: true,
}

describe('the roll call', () => {
  it('counts by place, names who is missing, and ends the evacuation', async () => {
    const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () =>
      Response.json({ ...UNDER_WAY, active: false }),
    )
    vi.stubGlobal('fetch', fetch)
    vi.stubGlobal('confirm', () => true)
    const panel = mount(RollCallPanel, { props: { evacuation: UNDER_WAY, view: 'plant' } })
    expect(panel.get('[role=alert]').text()).toContain('called by Operator')
    const assembly = panel.get('tr[data-place="assembly"]')
    expect(assembly.findAll('td').map((c) => c.text())).toEqual(['Assembly', '2', '1', '1'])
    expect(assembly.attributes('data-missing')).toBe('')
    const missing = panel.get('.people li[data-badge="B-2"]')
    expect(missing.get('.name').text()).toBe('Operator 2')
    expect(missing.get('.since').text()).toContain('in since')
    expect(missing.get('.since').attributes('data-old')).toBe('') // a day before: worth a look
    expect(missing.get('.floor').text()).toBe('on A2') // still upstairs (ADR-0065)
    expect(panel.get('.where [data-floor="A2"]').text()).toBe('A2 1')
    expect(panel.findAll('.people li')).toHaveLength(1)
    await panel.get('button[name=end-evacuation]').trigger('click')
    await flushPromises()
    const [url, init] = fetch.mock.calls[0]!
    expect([url, init?.method]).toEqual(['/api/views/plant/evacuation', 'DELETE'])
    expect(panel.emitted('changed')).toHaveLength(1)
  })

  it('checks out someone counted who is not inside', async () => {
    const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () =>
      Response.json({ ...UNDER_WAY, people: UNDER_WAY.people!.slice(0, 1) }),
    )
    vi.stubGlobal('fetch', fetch)
    const asked: string[] = []
    vi.stubGlobal('confirm', (question: string) => (asked.push(question), true))
    const panel = mount(RollCallPanel, { props: { evacuation: UNDER_WAY, view: 'plant' } })

    await panel.get('.people li[data-badge="B-2"] button[name=check-out]').trigger('click')
    await flushPromises()

    expect(asked).toEqual([
      'Is Operator 2 not inside? They leave the roll call, and are no longer clocked in.',
    ])
    const [url, init] = fetch.mock.calls[0]!
    expect([url, init?.method]).toEqual(['/api/views/plant/evacuation/people/B-2/out', 'POST'])
    expect(panel.emitted('changed')).toHaveLength(1)
  })

  it('offers no check-out once the evacuation is over, nor to those who may not call one', () => {
    for (const evacuation of [
      { ...UNDER_WAY, active: false },
      { ...UNDER_WAY, can_call: false },
    ]) {
      const panel = mount(RollCallPanel, { props: { evacuation, view: 'plant' } })
      expect(panel.find('button[name=check-out]').exists()).toBe(false)
    }
  })

  it('shows only counts to those who do not see people as they are', () => {
    const panel = mount(RollCallPanel, {
      props: { evacuation: { ...UNDER_WAY, people: null, can_call: false }, view: 'plant' },
    })
    expect(panel.find('.people').exists()).toBe(false)
    expect(panel.find('.actions').exists()).toBe(false)
    expect(panel.get('.where').text()).toBe('Seen last: A2 1') // where to look, counted
  })

  it('speaks Italian', async () => {
    setLocale('it', false)
    const asked: string[] = []
    vi.stubGlobal('confirm', (question: string) => (asked.push(question), false))
    const panel = mount(RollCallPanel, {
      props: {
        evacuation: {
          ...UNDER_WAY,
          missing_on: [...UNDER_WAY.missing_on, { floor: null, missing: 2 }],
        },
        view: 'plant',
      },
    })
    expect(panel.get('[role=alert]').text()).toMatch(
      /^Evacuazione dalle \S+ \(avviata da Operator\): drill$/,
    )
    expect(panel.get('table').attributes('aria-label')).toBe('Appello')
    expect(panel.findAll('th').map((th) => th.text())).toEqual([
      'Luogo',
      'Presenti',
      'Arrivati',
      'Mancanti',
    ])
    expect(panel.get('tr[data-place="all"] td').text()).toBe('Tutti')
    expect(panel.get('.where').text()).toMatch(/^Visti l'ultima volta: /)
    expect(panel.findAll('.where span').map((w) => w.text())).toEqual(['A2 1', 'senza posizione 2'])
    const missing = panel.get('.people li[data-badge="B-2"]')
    expect(missing.get('.floor').text()).toBe('al piano A2')
    expect(missing.get('.since').text()).toMatch(/^entrata: /)
    const out = missing.get('button[name=check-out]')
    expect([out.text(), out.attributes('title')]).toEqual(['Fuori', 'Operator 2 non è dentro'])
    await out.trigger('click')
    await panel.get('button[name=end-evacuation]').trigger('click')
    expect(asked).toEqual([
      "Operator 2 non è dentro? Esce dall'appello e la sua presenza si chiude.",
      "Vuoi terminare l'evacuazione? Le sirene si fermano.",
    ])
    expect(panel.get('button[name=end-evacuation]').text()).toBe("Termina l'evacuazione")

    await panel.setProps({
      evacuation: { ...UNDER_WAY, active: false, ended_at: '2026-09-29T08:20:00Z' },
    })
    expect(panel.get('.state').text()).toMatch(/^L'ultima evacuazione: dalle \S+ alle \S+$/)
    expect(panel.get('input[name=evacuation-note]').attributes('placeholder')).toBe(
      "Perché (un'esercitazione…)",
    )
    expect(panel.get('button[name=call-evacuation]').text()).toBe('Evacua')
  })
})
