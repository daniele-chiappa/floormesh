import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { entity, widget } from '@floormesh/engine/fixtures'
import type { LiveEntity } from '@floormesh/contracts'

import { setLocale } from '@/i18n'
import CabinetFront from '../CabinetFront.vue'

const T = '2026-10-02T10:00:00Z'
const slots = (count: number) => ({
  origin: [0, 0, 0.1] as [number, number, number],
  pitch: 0.0445,
  count,
})
const cabinet = (id: string, count: number): LiveEntity =>
  entity(id, 0, 0, T, {
    kind: 'cabinet',
    widget: widget({
      widget: 'cabinet',
      view3d: {
        model: null,
        rotation_offset: 0,
        fallback: null,
        bindings: {},
        slots: slots(count),
      },
    }),
  })
const device = (id: string, attributes: Record<string, unknown>, manual = true): LiveEntity =>
  entity(id, 0, 0, T, { kind: 'switch', manual, attributes, parent: 'CAB-A' })

function front(devices: LiveEntity[], moveIn: string | null = 'network') {
  return mount(CabinetFront, {
    props: {
      cabinet: cabinet('CAB-A', 12),
      devices,
      cabinets: [cabinet('CAB-A', 12), cabinet('CAB-B', 12)],
      moveIn,
    },
  })
}

afterEach(() => vi.unstubAllGlobals())

describe('CabinetFront', () => {
  it('shows the units from the top, the devices at their height, and what does not fit', () => {
    const wrapper = front([
      device('SW-1', { slot: 10, units: 2 }),
      device('SW-2', { slot: 11 }), // shares U11 with SW-1
      device('PDU', { slot: 12, units: 2 }), // beyond U12
      device('LOOSE', {}),
    ])

    expect(wrapper.findAll('.unit').map((u) => u.attributes('data-unit'))[0]).toBe('12')
    const sw1 = wrapper.find('[data-device="SW-1"]')
    expect(sw1.attributes('style')).toContain('grid-row: 2 / 4') // U11–U10
    expect(sw1.find('span').text()).toBe('U10–U11')
    expect(sw1.classes()).toContain('wrong')
    expect(wrapper.find('[data-device="PDU"]').classes()).toContain('wrong')
    expect(wrapper.find('.loose').text()).toBe('Not in a unit: LOOSE')
  })

  it('moves a device dropped on another unit, or sent to another cabinet', async () => {
    const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(() =>
      Promise.resolve(Response.json({ entity: {}, revision: 2 })),
    )
    vi.stubGlobal('fetch', fetch)
    const wrapper = front([device('SW-1', { slot: 10 }), device('FIXED', { slot: 1 }, false)])

    expect(wrapper.find('[data-device="FIXED"]').attributes('draggable')).toBe('false')
    await wrapper.find('[data-device="SW-1"]').trigger('dragstart')
    await wrapper.find('[data-unit="4"]').trigger('drop')
    await flushPromises()
    await wrapper.find('button[name="move-SW-1"]').trigger('click')
    await wrapper.find('input[name=unit]').setValue(6)
    await wrapper.find('form.move').trigger('submit')
    await flushPromises()

    const sent = fetch.mock.calls.map(([url, init]) => [url, JSON.parse(String(init?.body))])
    expect(sent).toEqual([
      ['/api/views/network/entities/SW-1/slot', { container: 'CAB-A', slot: 4 }],
      ['/api/views/network/entities/SW-1/slot', { container: 'CAB-B', slot: 6 }],
    ])
    expect(wrapper.emitted('done')).toEqual([['SW-1: CAB-A U4'], ['SW-1: CAB-B U6']])
  })

  it('moves nothing without entities:move', () => {
    const wrapper = front([device('SW-1', { slot: 10 })], null)
    expect(wrapper.find('[data-device="SW-1"]').attributes('draggable')).toBe('false')
    expect(wrapper.find('button[name="move-SW-1"]').exists()).toBe(false)
  })
})

describe('CabinetFront in Italian', () => {
  afterEach(() => setLocale('en', false))

  it('says what is in no unit, and where a device goes', async () => {
    setLocale('it', false)
    const wrapper = front([device('SW-1', { slot: 10 }), device('LOOSE', {})])
    expect(wrapper.get('.loose').text()).toBe('Fuori dalle unità: LOOSE')
    await wrapper.get('button[name="move-SW-1"]').trigger('click')
    expect(wrapper.get('.move .what').text()).toMatch(/^SW-1 in/)
    expect(wrapper.get('select[name=cabinet]').attributes('aria-label')).toBe('Armadio')
    expect(wrapper.get('button[name=rack]').text()).toBe('Sposta')
  })
})
