import { afterEach, describe, expect, it } from 'vitest'

import type { Loss } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import { band, duration, lossLabel, paretoRows, percent, waterfall } from '../oee'

describe('oee', () => {
  it('bands an OEE: 85 % and over is good, under 60 % poor', () => {
    expect([band(0.9), band(0.85), band(0.7), band(0.59), band(null)]).toEqual([
      'good',
      'good',
      'fair',
      'poor',
      null,
    ])
    expect([percent(0.6333, 1), percent(0.6333), percent(null)]).toEqual(['63.3%', '63%', '–'])
  })

  it('says hours as people do', () => {
    expect([duration(0.75), duration(3 + 1 / 3), duration(8), duration(128.4)]).toEqual([
      '45 min',
      '3 h 20 min',
      '8 h',
      '128 h',
    ])
  })

  it('draws the losses as a waterfall, each loss off what is left above it', () => {
    const losses: Loss[] = [
      { kind: 'planned', category: null, hours: 16 },
      { kind: 'stop', category: 'material', hours: 2 },
      { kind: 'stop', category: 'unspecified', hours: 1 },
      { kind: 'unaccounted', category: null, hours: 1 },
      { kind: 'run', category: null, hours: 12 },
      { kind: 'speed', category: null, hours: 2 },
      { kind: 'ideal', category: null, hours: 10 },
      { kind: 'scrap', category: null, hours: 0.5 },
      { kind: 'good', category: null, hours: 9.5 },
    ]
    const steps = waterfall(losses)
    expect(steps.map((s) => [s.label, s.level, s.from * 16, s.to * 16])).toEqual([
      ['Planned', true, 0, 16],
      ['Stops: material', false, 14, 16],
      ['Stops: no reason given', false, 13, 14],
      ['No state', false, 12, 13],
      ['Run', true, 0, 12],
      ['Speed', false, 10, 12],
      ['At the ideal cycle', true, 0, 10],
      ['Scrap', false, 9.5, 10],
      ['Good pieces', true, 0, 9.5],
    ])
    expect(waterfall([])).toEqual([])
    expect(lossLabel({ kind: 'stop', category: 'breakdown' })).toBe('Stops: breakdowns')
  })

  it('adds up the reasons, the longest first', () => {
    const rows = paretoRows([
      { reason: 'jam', label: 'Jam', category: 'breakdown', hours: 3, stops: 4 },
      { reason: null, label: 'No reason', category: 'unspecified', hours: 1, stops: 2 },
    ])
    expect(rows.map((r) => [r.share, r.running])).toEqual([
      [0.75, 0.75],
      [0.25, 1],
    ])
  })

  it('speaks Italian: losses, categories and shares', () => {
    setLocale('it', false)
    expect([percent(0.6333, 1), percent(1.05), percent(null)]).toEqual(['63,3%', '105%', '–'])
    expect(lossLabel({ kind: 'stop', category: 'breakdown' })).toBe('Fermi: guasti')
    expect(lossLabel({ kind: 'short_stops', category: null })).toBe('Piccole fermate')
    // A category newer than this client: as the server names it.
    expect(lossLabel({ kind: 'stop', category: 'energy' as Loss['category'] })).toBe(
      'Fermi: energy',
    )
    const rows = paretoRows([
      { reason: 'jam', label: 'Jam', category: 'breakdown', hours: 3, stops: 4 },
      { reason: null, label: 'No reason', category: 'unspecified', hours: 1, stops: 2 },
    ])
    expect(rows.map((r) => r.label)).toEqual(['Jam', 'Nessuna causa'])
  })
})

afterEach(() => setLocale('en', false))
