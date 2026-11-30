import { afterEach, describe, expect, it } from 'vitest'

import { setLocale } from '@/i18n'
import {
  RANGES,
  amount,
  baselineBy,
  carrierName,
  change,
  formula,
  latest,
  leastMeasured,
  quality,
  rangeQuery,
  rateUnit,
  total,
} from '../energy'

describe('energy', () => {
  it('asks for a range up to now', () => {
    const now = new Date(2026, 9, 7, 15, 30)
    expect(rangeQuery('today', now)).toEqual({
      since: new Date(2026, 9, 7),
      until: null,
      by: 'hour',
    })
    expect(rangeQuery('week', now).since).toEqual(new Date(2026, 9, 1))
    expect(rangeQuery('month', now)).toMatchObject({ since: new Date(2026, 8, 8), by: 'day' })
    expect(rangeQuery('year', now)).toMatchObject({ since: new Date(2025, 10, 1), by: 'month' })
    expect(rangeQuery('shifts', now)).toMatchObject({
      since: new Date(2026, 9, 4, 15, 30),
      by: 'shift',
    })
  })

  it('adds up and compares what is known', () => {
    expect(total([1, null, 2.5])).toBe(3.5)
    expect(total([null, null])).toBeNull()
    expect(latest([3, 4, null])).toEqual({ value: 4, index: 1 })
    expect(change([2, null, 3, null])).toBeCloseTo(0.5)
    expect(change([null, 3])).toBeNull()
    expect(leastMeasured([1, 0.8, null])).toBe(0.8)
    expect(leastMeasured([null])).toBeNull()
  })

  it('says amounts and rates as people read them', () => {
    expect(amount(1284.4)).toBe('1,284')
    expect(amount(12_940)).toBe('12.9K')
    expect(amount(4_210_000)).toBe('4.21M')
    expect(amount(0.04236)).toBe('0.0424')
    expect(amount(null)).toBe('–')
    expect(rateUnit('kWh')).toBe('kW')
    expect(rateUnit('Nm3')).toBe('Nm3/h')
  })

  it('says the model of a baseline and how well it fits', () => {
    const fit = {
      model: 'regression' as const,
      intercept: 206.8,
      slope: 0.02497,
      days: 365,
      r2: 0.8484,
      cv_rmse: 0.04849,
    }
    expect(formula(fit, 'kWh', 'pieces')).toBe('207 kWh a day + 0.025 kWh a piece')
    expect(formula({ ...fit, model: 'ratio' }, 'kWh', 'pieces')).toBe('0.025 kWh a piece')
    expect(quality(fit)).toBe('R² 0.85 · CV(RMSE) 4.8 %')
    expect(quality({ ...fit, r2: null })).toBe('CV(RMSE) 4.8 %')
    expect(baselineBy('year')).toBe('month')
    expect(baselineBy('today')).toBe('day')
  })

  it('speaks Italian: carriers, ranges, amounts and models', () => {
    setLocale('it', false)
    expect(['electricity', 'compressed_air', 'district_steam'].map(carrierName)).toEqual([
      'elettricità',
      'aria compressa',
      'district steam', // a carrier newer than this client
    ])
    expect(RANGES.map((r) => r.label)).toEqual([
      'Oggi, ora per ora',
      'Ultimi 3 giorni, turno per turno',
      'Ultimi 7 giorni, giorno per giorno',
      'Ultimi 30 giorni, giorno per giorno',
      'Ultimi 12 mesi, mese per mese',
    ])
    expect([amount(1284.4), amount(12_940), amount(4_210_000), amount(0.04236)]).toEqual([
      '1284',
      '12,9K',
      '4,21M',
      '0,0424',
    ])
    const fit = {
      model: 'regression' as const,
      intercept: 206.8,
      slope: 0.02497,
      days: 365,
      r2: 0.8484,
      cv_rmse: 0.04849,
    }
    expect(formula(fit, 'kWh', 'pieces')).toBe('207 kWh/giorno + 0,025 kWh/piece')
    expect(formula({ ...fit, model: 'ratio' }, 'kWh', 'pieces')).toBe('0,025 kWh/piece')
    expect(quality(fit)).toBe('R² 0,85 · CV(RMSE) 4,8 %')
  })
})

afterEach(() => setLocale('en', false))
