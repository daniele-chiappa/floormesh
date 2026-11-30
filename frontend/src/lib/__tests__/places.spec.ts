import { describe, expect, it } from 'vitest'

import type { FloorScene } from '@floormesh/contracts'

import {
  depthFirst,
  describeContents,
  describeEnergy,
  describeIndicator,
  describeMetrics,
  placesOfScene,
} from '../places'

function zone(id: string, properties: Record<string, unknown>) {
  return {
    type: 'polygon',
    id,
    floor: 'A1',
    layer: 'zones',
    kind: 'zone',
    tags: [],
    properties: { type: 'area', ...properties },
    style: {},
    draw_order: 0,
    shape: [],
    holes: [],
  }
}

const SCENE = {
  primitives: [
    zone('hall', { level: 'department', name: 'Hall' }),
    zone('wc-b', { level: 'work_centre', parent: 'hall', name: 'Bending' }),
    zone('wc-a', { level: 'work_centre', parent: 'hall', name: 'Assembly' }),
    zone('cell', { level: 'work_unit', parent: 'wc-a' }),
    zone('press', { parent: 'wc-b' }),
    zone('aisle', {}),
    zone('dock', { level: 'department' }),
    { ...zone('rack-1', {}), kind: 'rack' },
  ],
} as unknown as Pick<FloorScene, 'primitives'>

describe('places', () => {
  it('come from the zones with a level or a parent, root first', () => {
    const rows = depthFirst(placesOfScene(SCENE))
    expect(rows.map((r) => [r.id, r.depth])).toEqual([
      ['dock', 0],
      ['hall', 0],
      ['wc-a', 1],
      ['cell', 2],
      ['wc-b', 1],
      ['press', 2],
    ])
    expect(rows.find((r) => r.id === 'press')).toMatchObject({ level: null, parent: 'wc-b' })
  })

  it('stand as roots when their parent is not there', () => {
    const rows = depthFirst([
      { id: 'a', name: null, level: 'x', parent: 'gone' },
      { id: 'b', name: null, level: 'x', parent: 'a' },
    ])
    expect(rows.map((r) => [r.id, r.depth])).toEqual([
      ['a', 0],
      ['b', 1],
    ])
  })

  it('say their metrics, to three digits', () => {
    expect(describeMetrics({ rate: 150.25, running_share: 0.7, none: null })).toBe(
      'rate 150 · running share 0.7',
    )
  })

  it('say what they use now, by carrier, as a rate', () => {
    expect(
      describeEnergy([
        { carrier: 'electricity', unit: 'kWh', rate: 42.123, meters: 2 },
        { carrier: 'compressed_air', unit: 'Nm3', rate: 6.5, meters: 1 },
        { carrier: 'gas', unit: 'Sm3', rate: null, meters: 1 },
      ]),
    ).toBe('electricity 42.1 kW · compressed air 6.5 Nm3/h')
    expect(describeEnergy([])).toBe('')
  })

  it('say their indicators, or a dash when they cannot be told', () => {
    const indicator = {
      id: 'kwh_per_piece',
      name: 'Energy per piece',
      unit: 'kWh/piece',
      value: 0.4236,
      energy: 423.6,
      per: 1000,
    }
    expect(describeIndicator(indicator)).toBe('Energy per piece 0.424 kWh/piece')
    expect(describeIndicator({ ...indicator, name: null, value: null })).toBe('kwh per piece –')
  })

  it('say what they hold', () => {
    expect(describeContents({ agv: 2, cart: 1 })).toBe('2 agv · 1 cart')
    expect(describeContents({})).toBe('')
  })
})
