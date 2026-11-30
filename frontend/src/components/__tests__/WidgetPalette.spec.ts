import { mount } from '@vue/test-utils'
import * as THREE from 'three/webgpu'
import { describe, expect, it } from 'vitest'

import { iconSvg, WidgetLibrary } from '@floormesh/engine'
import type { WidgetEntry, WidgetInfo } from '@floormesh/contracts'
import { WIDGET_DRAG_TYPE } from '@/lib/sketch-layers'
import WidgetPalette from '../WidgetPalette.vue'

function info(id: string, kind: string | null, parts: Record<string, string> = {}): WidgetInfo {
  const match = { kind, tags_any: [], where: null }
  return {
    id,
    version: '0.1.0',
    name: `${id} widget`,
    match,
    parts: ['body'],
    spec: {
      id,
      type: 'entity',
      version: '0.1.0',
      name: `${id} widget`,
      match,
      attributes_schema: {},
      parts: ['body'],
      base: {
        view2d: {
          icon: 'icon.svg',
          size: [1, 1],
          rotate: null,
          trail: null,
          opacity: null,
          badge: null,
          size_from: null,
          route_from: null,
        },
        view3d: null,
        templates: null,
        line: null,
        parts: Object.fromEntries(
          Object.entries(parts).map(([p, color]) => [p, { color, effect: null }]),
        ),
      },
      states: [],
      events: [],
      relations: [],
      endpoints: [],
      history: null,
      actions: [],
      metrics: [],
      totals: [],
      meter: null,
      aas: null,
      station: null,
      presence: null,
      probes: [],
      oee: null,
      interaction: null,
    },
    meshes: { 'icon.svg': `/api/widgets/${id}/meshes/icon.svg.glb` },
    assets: {},
  }
}

/** Two triangles: one of part `body` (index 0), one without a part, both mid grey (linear). */
function mesh() {
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute(
    'position',
    new THREE.BufferAttribute(
      new Float32Array([0, 0, 0, 1, 0, 0, 0, 0, 1, 1, 0, 0, 1, 0, 1, 0, 0, 1]),
      3,
    ),
  )
  geometry.setAttribute('color', new THREE.BufferAttribute(new Float32Array(18).fill(0.2140411), 3))
  geometry.setAttribute(
    '_part',
    new THREE.BufferAttribute(new Float32Array([0, 0, 0, -1, -1, -1]), 1),
  )
  return { geometry, size: [1, 1] as [number, number] }
}

function library(): WidgetLibrary {
  return WidgetLibrary.from(
    [info('agv', 'agv', { body: '#ff0000' }), info('extinguisher', null), info('generic', null)],
    {
      'agv/icon.svg': mesh(),
      'extinguisher/icon.svg': mesh(),
      'generic/icon.svg': mesh(),
    },
  )
}

describe('widget thumbnails', () => {
  it('draw the icon mesh with the base part colours, in sRGB', () => {
    const svg = iconSvg(library(), 'agv')!

    expect(svg.match(/<polygon /g)).toHaveLength(2)
    expect(svg).toContain('fill="#ff0000"') // the part's base colour
    expect(svg).toContain('fill="#808080"') // linear 0.214 is sRGB #80
    expect(svg).toMatch(/viewBox="-0.05 -0.05 1.1 1.1"/)
    expect(iconSvg(library(), 'unknown-falls-back-to-generic')).toContain('<polygon')
  })
})

describe('the widget palette', () => {
  it('filters by name and kind, picks and drags widgets', async () => {
    const wrapper = mount(WidgetPalette, {
      props: { library: library(), draggable: true, hideGeneric: true },
    })
    const names = () => wrapper.findAll('li[data-widget]').map((li) => li.attributes('data-widget'))

    expect(names()).toEqual(['agv', 'extinguisher'])
    await wrapper.get('select[name=widget-kind]').setValue(':fixtures')
    expect(names()).toEqual(['extinguisher'])
    await wrapper.get('select[name=widget-kind]').setValue('')
    await wrapper.get('input[name=widget-search]').setValue('ag')
    expect(names()).toEqual(['agv'])

    await wrapper.get('li[data-widget=agv]').trigger('click')
    expect(wrapper.emitted('select')).toEqual([['agv']])
    const data = new Map<string, string>()
    await wrapper.get('li[data-widget=agv]').trigger('dragstart', {
      dataTransfer: { setData: (type: string, value: string) => data.set(type, value) },
    })
    expect(data.get(WIDGET_DRAG_TYPE)).toBe('agv')
  })
})

describe('the widget catalog', () => {
  const entry = (id: string, fields: Partial<WidgetEntry> = {}): WidgetEntry => ({
    id,
    name: null,
    kind: null,
    type: 'entity',
    system: true,
    custom: false,
    published: null,
    draft: null,
    updated_at: null,
    ...fields,
  })
  const entries = [
    entry('agv', { custom: true, published: 2, draft: 3 }),
    entry('bin', { system: false, custom: true, draft: 1, name: 'Bin', kind: 'bin' }),
    entry('extinguisher'),
    entry('generic'),
  ]

  it('shows origins and drafts, and widgets not published yet', async () => {
    const wrapper = mount(WidgetPalette, { props: { library: library(), entries } })
    const names = () => wrapper.findAll('li[data-widget]').map((li) => li.attributes('data-widget'))
    const badges = (id: string) =>
      wrapper.findAll(`li[data-widget=${id}] .badge`).map((b) => b.text())

    expect(names()).toEqual(['agv', 'bin', 'extinguisher', 'generic'])
    expect(badges('agv')).toEqual(['replaces system', 'draft'])
    expect(badges('bin')).toEqual(['custom', 'draft only'])
    expect(badges('extinguisher')).toEqual([])
    expect(wrapper.get('li[data-widget=bin]').text()).toContain('Bin')
    expect(wrapper.find('li[data-widget=bin] img').exists()).toBe(false)
    expect(wrapper.find('li[data-widget=bin] .no-icon').exists()).toBe(true)

    const origin = wrapper.get('select[name=widget-origin]')
    await origin.setValue('custom')
    expect(names()).toEqual(['agv', 'bin'])
    await origin.setValue('system')
    expect(names()).toEqual(['agv', 'extinguisher', 'generic'])
    await origin.setValue('draft')
    expect(names()).toEqual(['agv', 'bin'])
    await wrapper.get('select[name=widget-kind]').setValue('bin')
    expect(names()).toEqual(['bin'])
  })

  it('lists link widgets in the studio only: they have nothing to place', () => {
    const wifi = info('wifi', 'ap')
    const links = WidgetLibrary.from(
      [info('agv', 'agv'), { ...wifi, spec: { ...wifi.spec, type: 'link' }, meshes: {} }],
      { 'agv/icon.svg': mesh() },
    )
    const names = (props: InstanceType<typeof WidgetPalette>['$props']) =>
      mount(WidgetPalette, { props })
        .findAll('li[data-widget]')
        .map((li) => li.attributes('data-widget'))

    expect(names({ library: links })).toEqual(['agv'])
    const studio = mount(WidgetPalette, {
      props: { library: links, entries: [entry('agv'), entry('wifi', { type: 'link' })] },
    })
    expect(studio.findAll('li[data-widget=wifi] .badge').map((b) => b.text())).toEqual(['link'])
  })

  it('has no origin filter without a catalog', () => {
    const wrapper = mount(WidgetPalette, { props: { library: library() } })
    expect(wrapper.find('select[name=widget-origin]').exists()).toBe(false)
  })
})
