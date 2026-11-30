import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { WidgetLibrary, type Engine } from '@floormesh/engine'
import { entity, widget } from '@floormesh/engine/fixtures'
import type { EntityShell, LiveEntity, WidgetInfo } from '@floormesh/contracts'
import { declarationsOf } from '@/__tests__/style-rules'
import { setLocale } from '@/i18n'
import EntityPanel from '../EntityPanel.vue'
import source from '../EntityPanel.vue?raw'

const AGV = {
  id: 'agv',
  version: '0.1.0',
  name: 'AGV',
  match: { kind: 'agv', tags_any: [], where: null },
  parts: [],
  spec: {
    id: 'agv',
    version: '0.1.0',
    name: 'AGV',
    match: { kind: 'agv', tags_any: [], where: null },
    attributes_schema: { target: 'location', source: 'location', mission: 'string' },
    parts: [],
    base: { view2d: null, view3d: null, templates: null, parts: null },
    states: [],
    events: [],
    interaction: null,
  },
  meshes: {},
  assets: {},
} as unknown as WidgetInfo

function mountPanel(
  attributes: Record<string, unknown>,
  assetIn: string | null = null,
  extra: Partial<LiveEntity> = {},
) {
  const agv = entity('agv-1', 20, 15, '2026-10-03T12:00:00Z', {
    attributes,
    widget: widget({ widget: 'agv' }),
    ...extra,
  })
  const engine = {
    entity: (id: string) => (id === agv.id ? agv : undefined),
    children: () => [],
    model: { entities: new Map() },
  } as unknown as Engine
  return mount(EntityPanel, {
    props: {
      engine,
      entityId: 'agv-1',
      template: 'popup',
      widgets: WidgetLibrary.from([AGV], {}),
      version: 0,
      actionsIn: null,
      assetIn,
    },
  })
}

const SHELL: EntityShell = {
  id: 'urn:example:aas:agv-1',
  id_short: 'Agv1',
  global_asset_id: 'urn:example:asset:agv-1',
  source: 'upload',
  environment: {
    assetAdministrationShells: [],
    submodels: [
      {
        modelType: 'Submodel',
        id: 'urn:sm:tech',
        idShort: 'TechnicalData',
        submodelElements: [{ modelType: 'Property', idShort: 'MaxSpeed', value: '1.5' }],
      },
      {
        modelType: 'Submodel',
        id: 'urn:sm:nameplate',
        idShort: 'Nameplate',
        submodelElements: [
          { modelType: 'Property', idShort: 'ManufacturerName', value: 'Robotica Srl' },
          {
            modelType: 'File',
            idShort: 'Manual',
            contentType: 'application/pdf',
            value: '/aasx/m.pdf',
          },
          {
            modelType: 'File',
            idShort: 'Sheet',
            contentType: 'application/pdf',
            value: '/aasx/gone.pdf',
          },
        ],
      },
    ],
  },
  files: [{ path: '/aasx/m.pdf', content_type: 'application/pdf', size: 10 }],
  updated_at: '2026-10-07T08:00:00Z',
}

describe('an entity’s window', () => {
  it('links the storage locations its attributes name to the map', async () => {
    const wrapper = mountPanel({ target: 'A-03-07-2', source: '', mission: 'M-12' })

    const links = wrapper.findAll('[data-location]')
    expect(links.map((l) => l.attributes('data-location'))).toEqual(['A-03-07-2']) // not empty
    expect(links[0]!.text()).toContain('target')
    await links[0]!.get('button').trigger('click')
    expect(wrapper.emitted('showLocation')).toEqual([['A-03-07-2']])
  })

  it('has none when no attribute names one', () => {
    expect(mountPanel({ mission: 'M-12' }).find('.locations').exists()).toBe(false)
  })

  it('lists who is assigned to it now, as the server shows them to the view', () => {
    const shown = mountPanel({ assigned: ['Ada Lovelace', 'person-3f2a'] })
    expect(shown.get('.assigned').text()).toBe('Assigned Ada Lovelace, person-3f2a')
    expect(mountPanel({ assigned: [] }).find('.assigned').exists()).toBe(false)
    expect(mountPanel({}).find('.assigned').exists()).toBe(false)
  })
})

describe('an entity’s Asset tab', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('shows its shell: the nameplate first and open, its files through the server', async () => {
    const fetch = vi.fn<(url: string) => Response>(() => Response.json(SHELL))
    vi.stubGlobal('fetch', fetch)
    const wrapper = mountPanel({ asset_id: 'urn:example:asset:agv-1' }, 'plant')
    expect(wrapper.find('[data-submodel]').exists()).toBe(false) // read when the tab opens
    expect(fetch).not.toHaveBeenCalled()

    await wrapper.get('button[name=tab-asset]').trigger('click')
    await flushPromises()

    expect(fetch.mock.calls[0]![0]).toBe('/api/views/plant/entities/agv-1/shell')
    const sections = wrapper.findAll('details')
    expect(sections.map((d) => d.attributes('data-submodel'))).toEqual([
      'Nameplate',
      'TechnicalData',
    ])
    expect(sections[0]!.attributes('open')).toBeDefined()
    expect(sections[1]!.attributes('open')).toBeUndefined()
    expect(sections[0]!.text()).toContain('Manufacturer nameRobotica Srl')
    expect(sections[0]!.get('a').attributes('href')).toBe(
      '/api/views/plant/entities/agv-1/shell/file?path=%2Faasx%2Fm.pdf',
    )
    expect(sections[0]!.text()).toContain('gone.pdf (not held)')
    expect(wrapper.find('.locations').exists()).toBe(false) // the Now tab's

    await wrapper.get('button[name=tab-now]').trigger('click')
    expect(wrapper.find('details').exists()).toBe(false)
  })

  it('says when there is no shell yet', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Response.json({ detail: 'none' }, { status: 404 })),
    )
    const wrapper = mountPanel({ asset_id: 'urn:example:asset:agv-1' }, 'plant')
    await wrapper.get('button[name=tab-asset]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No Asset Administration Shell for this asset yet')
  })

  it('has no tab without an asset, or without a view to read it in', () => {
    expect(mountPanel({}, 'plant').find('[role=tablist]').exists()).toBe(false)
    expect(mountPanel({ asset_id: 'urn:a' }).find('[role=tablist]').exists()).toBe(false)
  })
})

describe('an entity’s window in Italian', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    setLocale('en', false)
  })

  it('names its tabs, who is assigned and its storage locations', () => {
    setLocale('it', false)
    const wrapper = mountPanel(
      { target: 'A-03-07-2', assigned: ['Ada Lovelace'], asset_id: 'urn:a' },
      'plant',
    )
    expect(wrapper.findAll('[role=tab]').map((tab) => tab.text())).toEqual(['Adesso', 'Asset'])
    expect(wrapper.get('.assigned').text()).toBe('Assegnati Ada Lovelace')
    expect(wrapper.get('.locations').attributes('aria-label')).toBe('Ubicazioni')
    expect(wrapper.get('.locations button').text()).toBe('Mostra sulla mappa')
  })

  it('says since when its entity has not been heard from', () => {
    setLocale('it', false)
    const presence = { offline_since: '2026-10-03T11:00:00Z', expected: false, status_before: null }
    const silent = mountPanel({}, null, { presence })
    expect(silent.get('.silent').text()).toMatch(/^Nessun segnale dalle .+ \(ora non è previsto\)$/)
  })

  it('says, in the Asset tab, where the shell came from and what it does not hold', async () => {
    setLocale('it', false)
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Response.json(SHELL)),
    )
    const wrapper = mountPanel({ asset_id: 'urn:example:asset:agv-1' }, 'plant')
    await wrapper.get('button[name=tab-asset]').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('summary').map((s) => s.text())).toEqual(['Targhetta', 'Dati tecnici'])
    expect(wrapper.text()).toContain('gone.pdf (non incluso)')
    expect(wrapper.get('.from').text()).toMatch(/^Da un pacchetto importato, /)
  })
})

describe("EntityPanel's targets", () => {
  it('its tabs: 24 px tall at least', () => {
    expect(declarationsOf(source, '.tabs button')['min-height']).toBe('24px')
  })
})
