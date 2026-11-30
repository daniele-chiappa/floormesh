import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'

import FlightPanel from '../editor/FlightPanel.vue'
import { setLocale } from '@/i18n'
import { profilesOf } from '@/lib/routes'

const RAMP = {
  id: 'r1',
  geometry: { type: 'LineString', coordinates: [] },
  properties: { layer: 'ramps', generator: 'ramp', id: 'r1', width: 1.5 },
} as never

describe('a stairs’ or a ramp’s panel (ADR-0066)', () => {
  it('says how steep a ramp is as built, and who takes it', () => {
    const info = {
      id: 'r1',
      kind: 'ramp' as const,
      slope: 0.075,
      width: 1.6,
      use: null,
      capacity: null,
      takes: [
        { profile: 'person', refused: null },
        { profile: 'wheelchair', refused: null },
        { profile: 'agv', refused: 'steep' as const },
      ],
    }
    const panel = mount(FlightPanel, {
      props: { item: RAMP, info, profiles: profilesOf({ profiles: [{ id: 'agv', width: 0.8 }] }) },
    })

    expect(panel.find('h2').text()).toBe('Ramp')
    expect(panel.text()).toContain('1.60 m wide')
    expect(panel.find('.slope').text()).toBe('Its slope: 7.5 %')
    expect(panel.findAll('li').map((li) => li.attributes('data-refused') ?? 'takes')).toEqual([
      'takes',
      'takes',
      'steep',
    ])
  })

  it('before the preview, its width as drawn and nothing about who takes it', () => {
    const panel = mount(FlightPanel, { props: { item: RAMP, info: null, profiles: [] } })

    expect(panel.text()).toContain('1.50 m wide')
    expect(panel.find('.slope').exists()).toBe(false)
    expect(panel.text()).toContain('Build the preview to see who takes it.')
  })
})

describe('a stairs’ or a ramp’s panel in Italian (ADR-0074)', () => {
  afterEach(() => setLocale('en', false))

  it('says what it is and how wide, in the interface’s language', () => {
    setLocale('it', false)
    const panel = mount(FlightPanel, { props: { item: RAMP, info: null, profiles: [] } })

    expect(panel.find('h2').text()).toBe('Rampa')
    expect(panel.text()).toContain('1,50 m di larghezza')
    expect(panel.text()).toContain('Costruisci l’anteprima per vedere chi ci passa.')
  })
})
