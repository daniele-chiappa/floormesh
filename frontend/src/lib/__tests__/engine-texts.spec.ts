import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { setEngineTexts, slotProblems } from '@floormesh/engine'
import { setLocale } from '@/i18n'
import { ENGINE_TEXTS, giveEngineTexts } from '../engine-texts'

beforeEach(() => giveEngineTexts())
afterEach(() => {
  setEngineTexts({})
  setLocale('en', false)
})

describe("the engine's words, from the app", () => {
  it('are the same English as the engine writes by itself', () => {
    expect(ENGINE_TEXTS.number(3.2, 2)).toBe('3.20')
    expect(ENGINE_TEXTS.slope('8.5', 2)).toBe('slope 8.5 % · 2 runs')
    expect(ENGINE_TEXTS.onlyOnFloors(['g', 'f1'])).toBe('only on floor g or f1')
    expect(ENGINE_TEXTS.patternBrace()).toBe(
      'a brace outside a part: parts are like {level} or {column:02}',
    )
    expect(slotProblems([{ id: 'sw1', slot: 40, units: 4 }], 42)).toEqual([
      'sw1 does not fit: U40–U43 of 42',
    ])
  })

  it('follow the person to Italian, numbers too', () => {
    setLocale('it', false)
    expect(ENGINE_TEXTS.number(3.2, 2)).toBe('3,20')
    expect(ENGINE_TEXTS.handle('sill', ENGINE_TEXTS.number(0.9, 2))).toBe('davanzale 0,90 m')
    expect(ENGINE_TEXTS.risers(1, '17,5', '30')).toBe('1 alzata · 17,5 × 30 cm')
    expect(ENGINE_TEXTS.risers(18, '17,5', '30')).toBe('18 alzate · 17,5 × 30 cm')
    expect(ENGINE_TEXTS.onlyOnFloors(['g'])).toBe('solo al piano g')
    expect(ENGINE_TEXTS.onlyOnFloors(['g', 'f1'])).toBe('solo ai piani g o f1')
    expect(ENGINE_TEXTS.patternUnknownPart('row', 'bay, level')).toBe(
      'parte sconosciuta {row}: usa bay, level',
    )
    expect(ENGINE_TEXTS.codesShared("'A1'", 2)).toBe("codici dati a più posti: 'A1' e altri 2")
    expect(slotProblems([{ id: 'sw1', slot: 40, units: 4 }], 42)).toEqual([
      'sw1 non ci sta: U40–U43 su 42',
    ])
  })
})
