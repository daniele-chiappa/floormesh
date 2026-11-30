import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import type { WallType } from '@floormesh/contracts'
import WallPanel from '../editor/WallPanel.vue'

const GLASS: WallType = {
  id: 'glass',
  name: 'Glass',
  thickness: 0.1,
  height: 3,
  opacity: 0.4,
  keep_whole: true,
}

const settings = { thickness: 0.1, side: 'centre' as const, height: 3, sameThickness: true }

describe('the Wall tool’s bar (iteration 19)', () => {
  it('keeps a type of the map with what it lets show and how views cut it down', async () => {
    const panel = mount(WallPanel, {
      props: { modelValue: { ...settings, type: 'glass' }, types: [GLASS], own: ['glass'] },
    })

    expect((panel.find('[name="wall-type-opacity"]').element as HTMLInputElement).value).toBe('0.4')
    expect((panel.find('[name="wall-type-cut"]').element as HTMLSelectElement).value).toBe('never')
    await panel.find('[name="wall-type-opacity"]').setValue('1')
    await panel.find('[name="wall-type-cut"]').setValue('always')
    await panel.find('[name="wall-type-update"]').trigger('click')

    expect(panel.emitted('save-type')![0]![0]).toMatchObject({
      id: 'glass',
      opacity: null, // as solid as a wall
      keep_whole: false,
      always_low: true,
    })
  })
})
