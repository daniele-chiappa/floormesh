import { afterEach, describe, expect, it, vi } from 'vitest'

import { setLocale } from '@/i18n'
import { formatPeriod, formatSpan } from '../format'

// Periods as the server labels them, in Rome's time (UTC+1 in November).
const day = { start: '2026-11-17T23:00:00Z', label: '2026-11-18' }
const hour = { start: '2026-11-18T13:00:00Z', label: '2026-11-18 14:00' }
const shift = { start: '2026-11-18T05:00:00Z', label: '2026-11-18 morning' }
const week = { start: '2026-11-15T23:00:00Z', label: '2026-W47' }
const month = { start: '2026-10-31T23:00:00Z', label: '2026-11' }
const ROME = 'Europe/Rome'

describe("a report's period", () => {
  afterEach(() => setLocale('en', false))

  it('is written in English', () => {
    expect(formatPeriod(day, 'day', ROME)).toBe('Nov 18, 2026')
    expect(formatPeriod(hour, 'hour', ROME)).toBe('Nov 18, 02:00 PM')
    expect(formatPeriod(shift, 'shift', ROME)).toBe('Nov 18 morning')
    expect(formatPeriod(week, 'week', ROME)).toBe('week 47 of 2026')
    expect(formatPeriod(month, 'month', ROME)).toBe('November 2026')
  })

  it('is written in Italian, in the site’s time zone', () => {
    setLocale('it', false)
    expect(formatPeriod(day, 'day', ROME)).toBe('18 nov 2026')
    expect(formatPeriod(hour, 'hour', ROME)).toBe('18 nov, 14:00')
    expect(formatPeriod(shift, 'shift', ROME)).toBe('18 nov morning')
    expect(formatPeriod(week, 'week', ROME)).toBe('settimana 47 del 2026')
    expect(formatPeriod(month, 'month', ROME)).toBe('novembre 2026')
    // The same day, from a site in UTC.
    expect(formatPeriod({ ...day, start: '2026-11-18T00:00:00Z' }, 'day', 'UTC')).toBe(
      '18 nov 2026',
    )
  })

  it('keeps the label of a grouping, or a time zone, it does not know', () => {
    expect(formatPeriod(day, 'fortnight', ROME)).toBe('2026-11-18')
    expect(formatPeriod(day, 'day', 'Mars/Olympus')).toBe('2026-11-18')
    expect(formatPeriod({ ...week, label: 'W47' }, 'week', ROME)).toBe('W47')
  })
})

describe('the time a report covers', () => {
  const weeks = [
    { start: '2026-11-08T23:00:00Z', end: '2026-11-15T23:00:00Z', label: '2026-W46' },
    { start: '2026-11-15T23:00:00Z', end: '2026-11-22T23:00:00Z', label: '2026-W47' },
  ]
  afterEach(() => {
    vi.useRealTimers()
    setLocale('en', false)
  })

  it('goes from the first day to the last one, whatever the grouping', () => {
    vi.useFakeTimers({ now: new Date('2026-11-25T14:30:00Z'), toFake: ['Date'] })
    expect(formatSpan(weeks, 'week', ROME)).toEqual({ from: 'Nov 9, 2026', to: 'Nov 22, 2026' })
    setLocale('it', false)
    expect(formatSpan(weeks, 'week', ROME)).toEqual({ from: '9 nov 2026', to: '22 nov 2026' })
  })

  it('stops at now while its last period goes on, at the hour when grouped by hour', () => {
    vi.useFakeTimers({ now: new Date('2026-11-25T14:30:00Z'), toFake: ['Date'] })
    setLocale('it', false)
    const november = [
      { start: '2026-10-31T23:00:00Z', end: '2026-11-30T23:00:00Z', label: '2026-11' },
    ]
    expect(formatSpan(november, 'month', ROME)).toEqual({ from: '1 nov 2026', to: '25 nov 2026' })
    const hours = [
      { start: '2026-11-25T13:00:00Z', end: '2026-11-25T14:00:00Z', label: '2026-11-25 14:00' },
      { start: '2026-11-25T14:00:00Z', end: '2026-11-25T15:00:00Z', label: '2026-11-25 15:00' },
    ]
    expect(formatSpan(hours, 'hour', ROME)).toEqual({ from: '25 nov, 14:00', to: '25 nov, 15:30' })
  })

  it('is empty with no period, and keeps the labels in a time zone it does not know', () => {
    expect(formatSpan([], 'day', ROME)).toEqual({ from: '', to: '' })
    expect(formatSpan(weeks, 'week', 'Mars/Olympus')).toEqual({ from: '2026-W46', to: '2026-W47' })
  })
})
