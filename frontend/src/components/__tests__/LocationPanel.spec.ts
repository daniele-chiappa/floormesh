import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'

import type { LocationCell } from '@floormesh/engine'
import type { LiveLocationState } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import LocationPanel from '../LocationPanel.vue'

const cell: LocationCell = {
  map: 'hall',
  floor: 'W1',
  source: 'A',
  codes: ['A-1-1', 'A-1-2'],
  levels: [1, 2],
  bay: 1,
  slot: 1,
  side: 2,
  corners: [],
  base: 0,
  height: 2.7,
}

const state = {
  map: 'hall',
  code: 'A-1-2',
  occupancy: 'partial',
  items: [{ article: 'SKU-7', description: 'Bolts', qty: 12, unit: 'pc', lot: 'L-9' }],
  attributes: { weight: 120 },
  updated_at: '2026-10-03T12:00:00Z',
  source: 'api:wms',
} as LiveLocationState

describe('a storage location’s window (ADR-0040)', () => {
  it('lists a column’s slots from the top, with what each holds', async () => {
    const panel = mount(LocationPanel, {
      props: {
        cell,
        stateOf: (code: string) => (code === 'A-1-2' ? state : undefined),
        version: 0,
      },
    })

    expect(panel.get('header strong').text()).toBe('2 slots')
    expect(panel.get('header small').text()).toBe('Rack A · bay 1, slot 1, side B')
    const rows = panel.findAll('article')
    expect(rows.map((r) => r.attributes('data-code'))).toEqual(['A-1-2', 'A-1-1'])
    expect(rows[0]!.text()).toContain('partial')
    expect(rows[0]!.get('.items').text()).toContain('SKU-7')
    expect(rows[0]!.get('.items').text()).toContain('12 pc')
    expect(rows[0]!.get('.attributes').text()).toContain('weight120')
    expect(rows[1]!.text()).toContain('no state')

    await panel.get('button.close').trigger('click')
    expect(panel.emitted('close')).toHaveLength(1)
  })

  afterEach(() => setLocale('en', false))

  it('speaks Italian', () => {
    setLocale('it', false)
    const panel = mount(LocationPanel, {
      props: {
        cell,
        stateOf: (code: string) => (code === 'A-1-2' ? state : undefined),
        version: 0,
      },
    })
    expect(panel.get('section').attributes('aria-label')).toBe('Ubicazione')
    expect(panel.get('header strong').text()).toBe('2 posti')
    expect(panel.get('header small').text()).toBe('Scaffale A · campata 1, posto 1, lato B')
    expect(panel.get('button.close').attributes('aria-label')).toBe('Chiudi')
    const [full, empty] = panel.findAll('article')
    expect(full!.get('.occupancy').text()).toBe('parziale')
    expect(full!.get('.items').text()).toContain('lotto L-9')
    expect(empty!.text()).toContain('livello 1')
    expect(empty!.get('.occupancy').text()).toBe('nessuno stato')
    expect(panel.findAll('footer .key').map((k) => k.text())).toEqual([
      'vuota',
      'parziale',
      'piena',
      'bloccata',
      'nessuno stato',
    ])
  })
})
