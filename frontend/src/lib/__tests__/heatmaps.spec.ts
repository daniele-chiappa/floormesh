import { afterEach, describe, expect, it } from 'vitest'

import type { Heatmap } from '@floormesh/contracts'
import { setLocale } from '@/i18n'

import { formatValue, HEATMAP_METRICS, legendOf, metricLabel } from '../heatmaps'

function heatmap(fields: Partial<Heatmap>): Heatmap {
  return {
    floor: 'A1',
    metric: 'occupancy',
    since: '2026-09-28T10:00:00Z',
    until: '2026-09-28T11:00:00Z',
    origin: [0, 0],
    cell: 1,
    columns: 2,
    rows: 1,
    values: [60, null],
    low: 60,
    high: 3600,
    unit: 's',
    threshold: null,
    positions: 10,
    ...fields,
  }
}

describe('heatmaps', () => {
  it('reads values with their unit', () => {
    expect(formatValue(45, 'occupancy')).toBe('45 s')
    expect(formatValue(720, 'occupancy')).toBe('12 min')
    expect(formatValue(5400, 'occupancy')).toBe('1.5 h')
    expect(formatValue(-67.4, 'rssi')).toBe('-67 dBm')
    expect(formatValue(0.4, 'dead_zones')).toBe('40 %')
    expect(formatValue(1, 'roaming')).toBe('1 roam')
    expect(metricLabel('rssi')).toBe('WiFi signal')
  })

  it('makes a legend of the scale', () => {
    const time = legendOf(heatmap({}))
    expect(time.title).toBe('Time spent')
    expect(time.ticks).toEqual(['0 s', '15 min', '60 min']) // square root: a quarter halfway
    expect(time.note).toBeNull()
    const dead = legendOf(heatmap({ metric: 'dead_zones', threshold: -75 }))
    expect(dead.ticks).toEqual(['0 %', '50 %', '100 %'])
    expect(dead.note).toBe('Share of the time below -75 dBm')
    expect(legendOf(heatmap({ metric: 'rssi', values: [null, null] })).note).toBe(
      'Nothing recorded here then',
    )
    expect(legendOf(heatmap({ metric: 'rssi' })).gradient).toMatch(
      /^linear-gradient\(to right, #d7191c/,
    )
  })

  it('colours places and machines by their OEE on one scale, poor to good', () => {
    const oee = legendOf(heatmap({ metric: 'oee', values: [0.42, 0.91], low: 0.42, high: 0.91 }))
    expect(oee.title).toBe('OEE')
    expect(oee.ticks).toEqual(['0 %', '50 %', '100 %']) // whatever the values
    expect(oee.note).toBe(
      'Each place: the OEE of what produces in it; each machine, a disc, its own',
    )
    expect(legendOf(heatmap({ metric: 'oee', values: [null, null] })).note).toBe(
      'Nothing here had time planned then',
    )
    expect(formatValue(0.6333, 'oee')).toBe('63 %')
  })
})

describe('heatmaps in Italian', () => {
  afterEach(() => setLocale('en', false))

  it('name the metrics, their values and their legends in the language spoken', () => {
    const rssi = HEATMAP_METRICS.find((m) => m.metric === 'rssi')!
    expect(rssi.label).toBe('WiFi signal')
    setLocale('it', false)
    expect(rssi.label).toBe('Segnale WiFi') // read again, in the language spoken now
    expect(metricLabel('occupancy')).toBe('Tempo trascorso')
    expect(formatValue(5400, 'occupancy')).toBe('1,5 h')
    expect(formatValue(1, 'roaming')).toBe('1 roaming')
    expect(formatValue(0.0123, 'energy')).toBe('0,012 kWh/m²')
    const dead = legendOf(heatmap({ metric: 'dead_zones', threshold: -75 }))
    expect(dead.title).toBe("Zone d'ombra")
    expect(dead.note).toBe('Quota del tempo sotto -75 dBm')
    expect(legendOf(heatmap({ metric: 'power', values: [null, null] })).note).toBe(
      'Nessun contatore misura questi luoghi',
    )
  })

  it('write numbers as before in English: ungrouped, no -0', () => {
    expect(formatValue(1234, 'power')).toBe('1200 W/m²')
    expect(formatValue(0.00012, 'energy')).toBe('0.00012 kWh/m²')
    expect(formatValue(-0.2, 'rssi')).toBe('0 dBm')
    expect(formatValue(3, 'roaming')).toBe('3 roams')
  })
})
