import { shallowRef } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Engine } from '@floormesh/engine'
import { useOrientation } from '@/lib/orientation'

function fakeEngine(north: number | null) {
  let rotation = 0
  return {
    north,
    turn: vi.fn<(r: number) => void>((r) => {
      rotation = r
    }),
    northOnScreen: () => (north === null ? null : north + rotation),
  }
}

describe('which way a map is turned', () => {
  afterEach(() => localStorage.clear())

  it('turns north up, remembers it for the key, and the compass follows', () => {
    const engine = fakeEngine(0.5)
    const way = useOrientation(shallowRef(engine as unknown as Engine), () => 'k')

    way.follow()
    expect(way.northOnScreen.value).toBe(0.5)
    way.orient('north')
    way.follow()

    expect(engine.turn).toHaveBeenCalledWith(-0.5)
    expect(way.northOnScreen.value).toBe(0) // straight up
    expect(way.remembered()).toBe('north')
    way.orient('drawing', false) // not remembered
    expect(engine.turn).toHaveBeenLastCalledWith(0)
    expect(way.remembered()).toBe('north')
  })

  it('has no compass without a north, and lives without storage', () => {
    const way = useOrientation(shallowRef(fakeEngine(null) as unknown as Engine), () => 'k')
    const refused = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied')
    })

    way.follow()

    expect(way.northOnScreen.value).toBeNull()
    expect(way.remembered()).toBe('drawing')
    refused.mockRestore()
  })
})
