import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { ReplayEvent } from '@floormesh/contracts'

import { setLocale } from '@/i18n'
import NorthCompass from '../NorthCompass.vue'
import ReplayBar from '../ReplayBar.vue'

const SPAN = { since: Date.UTC(2026, 10, 25, 8), until: Date.UTC(2026, 10, 25, 9) }

function bar(replaying: boolean) {
  return mount(ReplayBar, {
    props: {
      replaying,
      time: replaying ? SPAN.since : null,
      state: 'playing',
      speed: 1,
      span: SPAN,
      length: 60 * 60_000,
      events: [],
    },
  })
}

afterEach(() => {
  setLocale('en', false)
  vi.unstubAllGlobals()
})

describe('the replay bar and the compass', () => {
  it('speak English, as the acceptance suite finds them', () => {
    expect(bar(false).get('button[name=replay]').text()).toBe('⟲ Replay')
    const replaying = bar(true)
    expect(replaying.get('button[name=go-live]').text()).toBe('● Live')
    expect(replaying.get('button[name=replay-play]').attributes('aria-label')).toBe('Pause')
    const compass = mount(NorthCompass, { props: { northOnScreen: -Math.PI / 2 } })
    expect(compass.get('.compass').attributes('aria-label')).toBe('North points 90° from up')
  })

  it('follow the language as it changes', async () => {
    const replaying = bar(true)
    const compass = mount(NorthCompass, { props: { northOnScreen: -Math.PI / 2 } })
    setLocale('it', false)
    await replaying.vm.$nextTick()
    expect(replaying.get('.replay-bar').attributes('aria-label')).toBe('Linea del tempo')
    expect(replaying.get('button[name=go-live]').text()).toBe('● Dal vivo')
    expect(replaying.get('button[name=replay-play]').attributes('aria-label')).toBe('Pausa')
    expect(replaying.get('select[name=replay-speed]').attributes('aria-label')).toBe('Velocità')
    expect(compass.get('.compass').attributes('aria-label')).toBe("Il nord punta a 90° dall'alto")
    expect(compass.get('.compass').attributes('title')).toBe('Nord')
    expect(bar(false).get('button[name=replay]').text()).toBe('⟲ Rivedi')
  })
})

describe("the timeline's markers", () => {
  /** A forced door each minute of the hour shown: sixty critical events. */
  const events: ReplayEvent[] = Array.from({ length: 60 }, (_, i) => ({
    ts: new Date(SPAN.since + i * 60_000 + 1000).toISOString(),
    type: 'door.forced',
    entity_id: `door-${i}`,
    subject: null,
    data: {},
  }))

  async function lefts(width: number | null): Promise<number[]> {
    let report: ((entries: { contentRect: { width: number } }[]) => void) | undefined
    if (width !== null) {
      vi.stubGlobal(
        'ResizeObserver',
        class {
          constructor(callback: typeof report) {
            report = callback
          }
          observe() {
            report?.([{ contentRect: { width } }])
          }
          disconnect() {}
        },
      )
    }
    const wrapper = mount(ReplayBar, {
      props: {
        replaying: true,
        time: SPAN.since,
        state: 'paused',
        speed: 1,
        span: SPAN,
        length: 60 * 60_000,
        events,
      },
    })
    await flushPromises()
    return wrapper
      .findAll('.marker')
      .map((m) =>
        Number.parseFloat((m.attributes('style') ?? '').replace(/^.*left: ([\d.]+)%.*$/, '$1')),
      )
  }

  it('never cover one another on a short track: the events between go in one', async () => {
    // A track of 181 px (a 900 px window): 45 slots of 4 px, so 46 places at most.
    const shown = await lefts(181)
    expect(shown.length).toBeLessThanOrEqual(46)
    const gaps = shown.slice(1).map((left, i) => ((left - shown[i]!) / 100) * 181)
    expect(Math.min(...gaps)).toBeGreaterThanOrEqual(4) // a marker's width: touching at most
  })

  it('keep one for each minute on a long one', async () => {
    expect(await lefts(null)).toHaveLength(60) // not measured (no layout): 120 slots
    expect(await lefts(561)).toHaveLength(60) // a 1280 px window: all 120 slots
  })
})
