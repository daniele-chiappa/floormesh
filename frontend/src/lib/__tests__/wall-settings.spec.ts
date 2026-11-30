import { beforeEach, describe, expect, it } from 'vitest'

import { DEFAULT_WALL } from '@floormesh/engine/editor'
import { rememberedWall, rememberWall, wallSettingsOf } from '../wall-settings'

describe('the Wall tool’s bar, as this browser left it', () => {
  beforeEach(() => localStorage.clear())

  it('starts up to the floor above, then keeps what was last used', () => {
    expect(rememberedWall()).toEqual(DEFAULT_WALL)
    rememberWall({ thickness: 0.12, side: 'centre', height: 2.7, sameThickness: false, type: null })
    expect(rememberedWall()).toEqual({
      thickness: 0.12,
      side: 'centre',
      height: 2.7,
      sameThickness: false,
      type: null,
    })
  })

  it('takes the default for what is missing or wrong', () => {
    expect(wallSettingsOf({ thickness: -1, side: 'diagonal', height: 'tall' })).toEqual(
      DEFAULT_WALL,
    )
    localStorage.setItem('floormesh.editor.wall', '{not json')
    expect(rememberedWall()).toEqual(DEFAULT_WALL)
  })
})
