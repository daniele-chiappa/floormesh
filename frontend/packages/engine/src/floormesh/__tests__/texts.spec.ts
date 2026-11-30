import { afterEach, describe, expect, it } from 'vitest'

import { slotProblems } from '../containers'
import { formatArea, formatLength } from '../editor/measure'
import { countLabel } from '../editor/stairs-tool'
import { describe as describeHandle } from '../editor/vertical'
import { ENGLISH, setEngineTexts, texts } from '../texts'

afterEach(() => setEngineTexts({}))

describe("the engine's words", () => {
  it('are English by default', () => {
    expect(texts()).toEqual(ENGLISH)
    expect(formatLength(3.2)).toBe('3.20 m')
    expect(formatArea(12.5)).toBe('12.50 m²')
    expect(countLabel({ kind: 'stairs', rise: null } as never)).toEqual({
      text: 'no floor above to reach',
      warning: true,
    })
    expect(describeHandle({ property: 'levels', value: 1 } as never)).toBe('1 level')
    expect(slotProblems([{ id: 'sw1', slot: 40, units: 4 }], 42)).toEqual([
      'sw1 does not fit: U40–U43 of 42',
    ])
  })

  it("are an application's where it gives them, English elsewhere", () => {
    setEngineTexts({
      number: (value, digits) => value.toFixed(digits).replace('.', ','),
      noFloorAbove: () => 'nessun piano di sopra da raggiungere',
    })
    expect(formatLength(3.2)).toBe('3,20 m')
    expect(countLabel({ kind: 'stairs', rise: null } as never)?.text).toBe(
      'nessun piano di sopra da raggiungere',
    )
    expect(describeHandle({ property: 'sill', value: 0.9 } as never)).toBe('sill 0,90 m')
    setEngineTexts({})
    expect(formatLength(3.2)).toBe('3.20 m')
  })
})
