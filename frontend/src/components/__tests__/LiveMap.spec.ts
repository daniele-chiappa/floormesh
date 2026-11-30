/**
 * The live map with a stand-in engine and live connection: what its own markup does with the
 * view's messages, without drawing.
 */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { AlarmOccurrence, WsMessage, WsView } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import { alarm } from '@/lib/__tests__/alarm-fixtures'
import LiveMap from '../LiveMap.vue'

/** The live connection's handlers, to send the map messages. */
const live = vi.hoisted(() => ({ message: (_message: unknown): void => undefined }))

vi.mock('@/api/live', () => ({
  LiveClient: class {
    constructor(_target: unknown, handlers: { message: (message: unknown) => void }) {
      live.message = handlers.message
    }
    start(): void {}
    stop(): void {}
  },
}))

vi.mock('@floormesh/engine', async (original) => {
  const engine = await original<typeof import('@floormesh/engine')>()
  /** An engine that draws nothing: every method does nothing and answers nothing. */
  const standIn = () => {
    const methods = new Map<PropertyKey, () => undefined>()
    const known: Record<PropertyKey, unknown> = {
      renderMode: '2d',
      north: null,
      floorScene: null,
      view: { center: { x: 0, y: 0 }, scale: 1, rotation: 0 },
      links: { links: new Map() },
    }
    return new Proxy(
      {},
      {
        get: (_, key) => {
          if (key === 'then') return undefined // not a promise
          if (key in known) return known[key]
          if (!methods.has(key)) methods.set(key, () => undefined)
          return methods.get(key)
        },
      },
    )
  }
  return {
    ...engine,
    Engine: { create: async () => standIn() },
    WidgetLibrary: { load: async () => ({ ids: [], info: () => undefined }) },
    enableDragging: () => () => undefined,
  }
})

const VIEW = {
  view: 'plant',
  title: 'Plant',
  floors: [],
  can_acknowledge_alarms: true,
  can_shelve_alarms: true,
} as unknown as WsView

function snapshot(alarms: AlarmOccurrence[]): WsMessage {
  return {
    type: 'snapshot',
    protocol: 1,
    seq: 1,
    view: VIEW,
    entities: [],
    persons: null,
    links: [],
    alarms,
    locations: [],
  }
}

async function liveMap(alarms: AlarmOccurrence[]) {
  const map = mount(LiveMap, {
    props: {
      target: { view: 'plant' },
      layers: null,
      camera: null,
      loadScene: vi.fn<() => Promise<never>>(),
    },
    attachTo: document.body,
  })
  await flushPromises()
  live.message(snapshot(alarms))
  await flushPromises()
  return map
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe(): void {}
      disconnect(): void {}
    },
  )
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json({ active: false, roll_call: [], missing_on: [] })),
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
  setLocale('en', false)
  document.body.innerHTML = ''
})

describe('the live map', () => {
  it('leads the keyboard to the alarms while some wait, first of all', async () => {
    const map = await liveMap([alarm('a0', { acknowledged: true }), alarm('a1')])
    const link = map.get('a.to-alarms')
    expect(link.text()).toBe('Go to the alarms')
    // The first the keyboard reaches in the live map.
    const first = map.element.querySelector('a[href], button, input, select, textarea')
    expect(first).toBe(link.element)

    await link.trigger('click')
    await flushPromises()
    const panel = map.get('.entity-window[data-tool=alarms]')
    expect(document.activeElement).toBe(
      panel.get('[data-alarm="a1"] button[name=acknowledge]').element,
    )
  })

  it('has no link to the alarms while none waits', async () => {
    const map = await liveMap([alarm('a0', { acknowledged: true })])
    expect(map.find('a.to-alarms').exists()).toBe(false)
  })

  it('says the link in Italian', async () => {
    setLocale('it', false)
    const map = await liveMap([alarm('a1')])
    expect(map.get('a.to-alarms').text()).toBe('Vai agli allarmi')
  })
})
