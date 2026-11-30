import { mount } from '@vue/test-utils'
import { flushPromises } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { ConnectorHealth, LiveEvent } from '@floormesh/contracts'
import { entity, widget } from '@floormesh/engine/fixtures'
import { declarationsOf } from '@/__tests__/style-rules'
import { setLocale } from '@/i18n'
import SidePanel from '../SidePanel.vue'
import source from '../SidePanel.vue?raw'

const t = '2026-09-26T12:00:00Z'
const entities = [
  entity('agv-02', 0, 0, t, { widget: widget({ states: ['low-battery'] }) }),
  entity('agv-01', 0, 0, t),
  entity('temp-01', 0, 0, t, { kind: 'sensor', status: 'alarm' }),
]

vi.mock('@/api/links', () => ({
  cableReport: vi.fn<() => Promise<unknown>>(() =>
    Promise.resolve({
      slack: 0.1,
      materials: [{ kind: 'ethernet', cables: 2, length: 120.5, with_slack: 132.55 }],
      cables: [
        {
          id: 'long',
          name: null,
          kind: 'ethernet',
          status: 'installed',
          a: 'SW-1',
          a_port: null,
          b: 'AP-1',
          b_port: null,
          length: 95,
          with_slack: 104.5,
          too_long: true,
          problem: null,
        },
        {
          id: 'short',
          name: 'Uplink',
          kind: 'ethernet',
          status: 'installed',
          a: 'SW-1',
          a_port: null,
          b: 'AP-2',
          b_port: null,
          length: 25.5,
          with_slack: 28.05,
          too_long: false,
          problem: null,
        },
      ],
    }),
  ),
  reportUrls: (view: string) => ({
    csv: `/api/views/${view}/links/report.csv`,
    materials: `/api/views/${view}/links/materials.csv`,
    geojson: `/api/views/${view}/links/report.geojson`,
  }),
}))

function panel(props: Partial<InstanceType<typeof SidePanel>['$props']> = {}) {
  return mount(SidePanel, {
    props: { entities, selected: null, counts: null, events: [], connectors: null, ...props },
  })
}

const events: LiveEvent[] = [
  {
    ts: t,
    name: 'zone.entered',
    entity_id: 'agv-01',
    zone: { id: 'press', name: 'Press area', type: 'danger' },
  },
]

const connectors: ConnectorHealth[] = [
  {
    id: 'fleet',
    type: 'mqtt',
    direction: 'inbound',
    state: 'connected',
    last_error: null,
    last_message_at: t,
    messages_total: 100,
    rejected_total: 0,
    dropped_total: 0,
    coalesced_total: 0,
    messages_per_second: 12.25,
  },
]

async function openTab(wrapper: ReturnType<typeof panel>, name: string) {
  await wrapper
    .findAll('[role=tab]')
    .find((tab) => tab.text().startsWith(name))!
    .trigger('click')
  await flushPromises()
}

afterEach(() => setLocale('en', false))

describe('SidePanel', () => {
  it('lists entities sorted, filterable by text and kind', async () => {
    const wrapper = panel()
    expect(wrapper.findAll('.list .id').map((e) => e.text())).toEqual([
      'agv-01',
      'agv-02',
      'temp-01',
    ])

    await wrapper.get('input[type=search]').setValue('low')
    expect(wrapper.findAll('.list .id').map((e) => e.text())).toEqual(['agv-02'])

    await wrapper.get('input[type=search]').setValue('')
    await wrapper.get('select').setValue('sensor')
    expect(wrapper.findAll('.list .id').map((e) => e.text())).toEqual(['temp-01'])
  })

  it('asks to focus an entity when clicked', async () => {
    const wrapper = panel()
    await wrapper.findAll('.list li')[1]!.trigger('click')
    expect(wrapper.emitted('select')).toEqual([['agv-02']])
  })

  it('shows head counts, and connectors only when given', () => {
    const wrapper = panel({
      counts: [
        { floor: 'A1', zone: null, count: 10 },
        { floor: 'A1', zone: 'picking-area', count: 2 },
      ],
    })
    expect(wrapper.get('.people').text()).toContain('10 on A1')
    expect(wrapper.get('.people').text()).toContain('picking-area: 2')
    expect(wrapper.text()).not.toContain('Connectors')
  })

  it('reports the cables of the view, the materials and the downloads', async () => {
    const wrapper = panel({ cablesOf: 'network' })
    const tab = wrapper.findAll('[role=tab]').find((t) => t.text() === 'Cables')!
    await tab.trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-kind=ethernet]').text()).toContain('120.5 m')
    expect(wrapper.find('[data-cable=long]').attributes('data-too-long')).toBe('true')
    expect(wrapper.find('[data-cable=long]').text()).toContain('over 90 m')
    expect(wrapper.find('[data-cable=short]').text()).toContain('Uplink')
    expect(wrapper.findAll('.downloads a').map((a) => a.attributes('href'))).toEqual([
      '/api/views/network/links/report.csv',
      '/api/views/network/links/materials.csv',
      '/api/views/network/links/report.geojson',
    ])
    expect(
      panel()
        .findAll('[role=tab]')
        .map((t) => t.text()),
    ).not.toContain('Cables')
  })

  it('lets the keyboard reach its scrolling lists, each named (WCAG 2.1.1)', async () => {
    const wrapper = panel({ events, cablesOf: 'network', connectors })
    const named = () => {
      const list = wrapper.get('ul.list')
      return [list.attributes('tabindex'), list.attributes('aria-label')]
    }
    expect(named()).toEqual(['0', 'Entities'])
    await openTab(wrapper, 'Events')
    expect(named()).toEqual(['0', 'Zone events'])
    expect(wrapper.get('ul.list li').text()).toMatch(/agv-01\s+entered\s+Press area/)
    await openTab(wrapper, 'Connectors')
    expect(named()).toEqual(['0', 'Connectors'])
    expect(wrapper.get('ul.list .status').text()).toBe('connected · 12.3/s')
    await openTab(wrapper, 'Cables')
    expect(named()).toEqual(['0', 'Cables of the view'])
  })

  it('speaks Italian', async () => {
    setLocale('it', false)
    const wrapper = panel({
      events,
      connectors,
      cablesOf: 'network',
      counts: [{ floor: 'A1', zone: null, count: 10 }],
    })
    expect(wrapper.findAll('[role=tab]').map((tab) => tab.text())).toEqual([
      'Entità 3',
      'Eventi',
      'Connettori',
      'Cavi',
    ])
    expect(wrapper.get('.people').text()).toContain('Persone')
    expect(wrapper.get('.people').text()).toContain('10 in A1')
    expect(wrapper.get('input[type=search]').attributes('placeholder')).toBe(
      'Filtra per id, stato, segnalazione',
    )
    expect(wrapper.get('select option').text()).toBe('Tutti i tipi')
    expect(wrapper.get('ul.list').attributes('aria-label')).toBe('Entità')

    await wrapper.get('input[type=search]').setValue('nothing-like-it')
    expect(wrapper.get('.list .empty').text()).toBe('Nessuna entità')

    await openTab(wrapper, 'Eventi')
    expect(wrapper.get('ul.list').attributes('aria-label')).toBe('Eventi di zona')
    const line = wrapper.get('ul.list li')
    expect(line.text()).toMatch(/agv-01\s+entra in\s+Press area/)
    expect(line.get('.zone').attributes('data-type')).toBe('danger')

    await openTab(wrapper, 'Connettori')
    expect(wrapper.get('ul.list .status').text()).toBe('connesso · 12,3/s')

    await openTab(wrapper, 'Cavi')
    expect(wrapper.find('[data-kind=ethernet]').text()).toContain('120,5 m')
    expect(wrapper.find('[data-cable=long]').text()).toContain('SW-1 → AP-1 · 95,0 m')
    expect(wrapper.find('[data-cable=long]').text()).toContain('oltre 90 m')
    expect(wrapper.findAll('.downloads a').map((a) => a.text())).toEqual([
      'Cavi (CSV)',
      'Materiali (CSV)',
      'Percorsi (GeoJSON)',
    ])
  })
})

describe("an entity's state badge", () => {
  it('keeps its contrast on a selected row: its background is opaque', () => {
    const background = declarationsOf(source, '.state').background ?? ''
    expect(background).toContain('var(--fm-surface)')
    expect(background).not.toContain('transparent')
  })
})
