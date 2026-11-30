import { describe, expect, it } from 'vitest'

import { duration, fromLocalInput, toCsv, toLocalInput } from '../analysis'

describe('analysis', () => {
  it('reads durations', () => {
    expect(duration(45)).toBe('45 s')
    expect(duration(100)).toBe('1 min 40 s')
    expect(duration(720)).toBe('12 min')
    expect(duration(7500)).toBe('2 h 05 min')
    expect(duration(null)).toBe('—')
  })

  it('goes to and from the form, in the browser time zone', () => {
    const at = new Date(2026, 8, 28, 10, 30).getTime()
    expect(toLocalInput(at)).toBe('2026-09-28T10:30')
    expect(fromLocalInput('2026-09-28T10:30')).toBe(at)
    expect(fromLocalInput('')).toBeNull()
  })

  it('quotes CSV cells that need it', () => {
    expect(
      toCsv([
        ['a', 'b'],
        ['x, y', 'say "hi"'],
        [null, 3],
      ]),
    ).toBe('a,b\r\n"x, y","say ""hi"""\r\n,3\r\n')
  })
})
