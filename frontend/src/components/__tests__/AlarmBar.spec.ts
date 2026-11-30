import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'

import { declarationsOf } from '@/__tests__/style-rules'
import { setLocale } from '@/i18n'
import { alarm } from '@/lib/__tests__/alarm-fixtures'
import AlarmBar from '../AlarmBar.vue'
import source from '../AlarmBar.vue?raw'

const ALARMS = [
  alarm('a1', { priority: 'high', title: 'Bench 4 is slow' }),
  alarm('a2', { priority: 'high' }),
  alarm('a3', { priority: 'medium' }),
  alarm('a4', { priority: 'low', acknowledged: true }), // taken in charge: not waiting
]

afterEach(() => {
  setLocale('en', false)
  localStorage.clear()
})

describe('the alarm bar', () => {
  it('counts the alarms waiting by priority, the most pressing one first', () => {
    const bar = mount(AlarmBar, { props: { alarms: ALARMS } })
    const counts = bar.findAll('.count')
    expect(counts.map((c) => c.text())).toEqual(['2 high', '1 medium'])
    expect(counts[0]!.attributes('title')).toBe('2 high alarm(s) waiting')
    expect(bar.get('.top').text()).toBe('Bench 4 is slow')
    expect(bar.get('button[name=open-alarms]').text()).toBe('Alarms')
    expect(bar.get('button[name=alarm-sound]').text()).toBe('Sound on')
  })

  it('says a priority by its edge, its count in the theme’s text on its surface (WCAG 1.4.3)', () => {
    const bar = mount(AlarmBar, { props: { alarms: ALARMS } })
    const style = bar.get('.count[data-priority=high]').attributes('style') ?? ''
    expect(style).toMatch(/border-color/)
    expect(style).not.toMatch(/background/) // a priority's colour under white text was too faint
  })

  it('speaks Italian', async () => {
    setLocale('it', false)
    const bar = mount(AlarmBar, { props: { alarms: ALARMS } })
    const counts = bar.findAll('.count')
    expect(counts.map((c) => c.text())).toEqual(['2 alta', '1 media'])
    expect(counts[1]!.attributes('title')).toBe('Allarmi di priorità media in attesa: 1')
    expect(bar.get('button[name=open-alarms]').text()).toBe('Allarmi')
    const sound = bar.get('button[name=alarm-sound]')
    expect(sound.text()).toBe('Suono attivo')
    expect(sound.attributes('title')).toBe('Silenzia il tono degli allarmi in questo browser')
    await sound.trigger('click')
    expect(sound.text()).toBe('Suono spento')
  })

  it('shows nothing while no alarm waits', () => {
    const bar = mount(AlarmBar, { props: { alarms: [ALARMS[3]!] } })
    expect(bar.find('.alarm-bar').exists()).toBe(false)
  })
})

describe("AlarmBar's targets", () => {
  it('the top alarm, which takes the map there: 24 px tall at least', () => {
    expect(declarationsOf(source, '.top')['min-height']).toBe('24px')
  })
})
