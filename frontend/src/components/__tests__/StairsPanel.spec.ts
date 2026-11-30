import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { DEFAULT_STAIRS } from '@floormesh/engine/editor'
import StairsPanel from '../editor/StairsPanel.vue'

const ABOVE = [
  { id: 'F1', name: 'First floor' },
  { id: 'F2', name: null },
]

const flight = { start: [0, 0], end: [5.32, 0], risers: 20, base: 0 } as never

describe('the Stairs tool’s panel (ADR-0064)', () => {
  it('sets their width, line, highest riser and the floor they reach', async () => {
    const panel = mount(StairsPanel, {
      props: { modelValue: { ...DEFAULT_STAIRS }, above: ABOVE, drawn: null },
    })

    const options = panel.findAll('[name="stairs-to"] option').map((o) => o.text())
    expect(options).toEqual(['The next floor up', 'First floor', 'F2'])
    await panel.find('[name="stairs-width"]').setValue('1,5')
    const last = () => {
      const updates = panel.emitted('update:modelValue')!
      return updates[updates.length - 1]![0]
    }
    await panel.setProps({ modelValue: last() as never })
    await panel.find('[name="stairs-to"]').setValue('F2')

    expect(last()).toEqual({
      ...DEFAULT_STAIRS,
      width: 1.5,
      to: 'F2',
    })
  })

  it('counts the steps of the stairs drawn, and says when they are too steep', async () => {
    const stairs = {
      risers: 20,
      riser: 0.175,
      going: 0.28,
      flights: [flight],
      landings: [],
      ends: [
        [0, 0],
        [5.32, 0],
      ] as never,
      steep: false,
      length: null,
    }
    const panel = mount(StairsPanel, {
      props: {
        modelValue: { ...DEFAULT_STAIRS },
        above: ABOVE,
        drawn: { kind: 'stairs', rise: 3.5, stairs, ramp: null },
      },
    })

    expect(panel.find('.count').text()).toBe(
      '20 risers of 17.5 cm, treads of 28 cm, climbing 350 cm.',
    )
    expect(panel.find('.count').classes()).not.toContain('warning')
    await panel.setProps({
      drawn: {
        kind: 'stairs',
        rise: 3.5,
        stairs: { ...stairs, steep: true, length: 5.32 },
        ramp: null,
      },
    })
    expect(panel.find('.count').text()).toContain('Too steep: 5.32 m of line needed.')
    expect(panel.find('.count').classes()).toContain('warning')
  })

  it('draws a ramp for vehicles, its steepest slope its own, and counts its slope', async () => {
    const panel = mount(StairsPanel, {
      props: { modelValue: { ...DEFAULT_STAIRS }, above: ABOVE, drawn: null },
    })
    const last = () => {
      const updates = panel.emitted('update:modelValue')!
      return updates[updates.length - 1]![0] as typeof DEFAULT_STAIRS
    }
    await panel.find('[name="stairs-kind"]').setValue('ramp')
    await panel.setProps({ modelValue: last() })
    expect(last()).toMatchObject({ kind: 'ramp', width: 1.5 })
    expect(panel.find('[name="stairs-riser-max"]').exists()).toBe(false)
    await panel.find('[name="ramp-for"]').setValue('vehicles')
    await panel.setProps({ modelValue: last() })
    await panel.find('[name="ramp-max-slope"]').setValue('20')
    expect(last()).toMatchObject({ kind: 'ramp', maxSlope: 0.2 })

    const run = { start: [0, 0], end: [6.25, 0], base: 0, top: 0.5 } as never
    const ramp = {
      slope: 0.08,
      runs: [run],
      landings: [],
      ends: [] as never,
      steep: false,
      length: null,
    }
    await panel.setProps({ drawn: { kind: 'ramp', rise: 0.5, stairs: null, ramp } })
    expect(panel.find('.count').text()).toBe('A slope of 8 %, climbing 50 cm in 1 run.')
  })
})
