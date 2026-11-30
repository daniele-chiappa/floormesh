import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Engine } from '@floormesh/engine'
import { setLocale } from '@/i18n'
import type { MapWindow, Rect } from '@/lib/windows'
import EntityWindow from '../EntityWindow.vue'

const WINDOW: MapWindow = {
  key: 'agv-1',
  kind: 'entity',
  id: 'agv-1',
  template: 'popup.html',
  rect: { x: 10, y: 10, width: 240, height: 160 },
  dock: null,
  collapsed: false,
  z: 1,
} as MapWindow

function open(riding: { id: string; car: boolean; shown: boolean } | null) {
  const engine = { project: () => null, on: () => () => undefined } as unknown as Engine
  return mount(EntityWindow, {
    props: {
      engine,
      window: WINDOW,
      place: { rect: WINDOW.rect, hidden: false, area: null },
      offset: { x: 0, y: 0 },
      bounds: { width: 800, height: 600 },
      clear: 40,
      current: false,
      gone: false,
      canDetach: true,
      collapsible: false,
      title: 'agv-1',
      zIndex: 20,
      riding,
    },
  })
}

describe('an entity window in an elevator (ADR-0068)', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe() {}
        disconnect() {}
      },
    )
  })
  afterEach(() => vi.unstubAllGlobals())

  it("says the car its entity is in, and opens the car's window", async () => {
    const window = open({ id: 'lift-car', car: true, shown: true })

    expect(window.find('.riding-note').text()).toBe('In lift-car')
    await window.find('button[name=riding]').trigger('click')
    expect(window.emitted('open')).toEqual([['lift-car']])
  })

  it('says the car the view leaves out, with no window to open', () => {
    const window = open({ id: 'lift-car', car: true, shown: false })
    expect(window.find('.riding-note').text()).toBe('In lift-car')
    expect(window.find('button[name=riding]').exists()).toBe(false)
  })

  it('says the shaft, in one no car is reported for', () => {
    const note = open({ id: 'lift', car: false, shown: false }).find('.riding-note')
    expect(note.text()).toBe('In the shaft lift')
  })

  it('says nothing out of a car', () => {
    expect(open(null).find('.riding-note').exists()).toBe(false)
  })
})

describe('an entity window in Italian', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe() {}
        disconnect() {}
      },
    )
    setLocale('it', false)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    setLocale('en', false)
  })

  it('names its buttons and says where its entity is', () => {
    const window = open({ id: 'lift-car', car: true, shown: true })
    expect(window.get('button[name=locate]').attributes('title')).toBe('Mostra sulla mappa')
    expect(window.get('button[name=follow]').attributes('title')).toBe(
      'Seguila, da un piano all’altro',
    )
    expect(window.get('button.close').attributes('aria-label')).toBe('Chiudi')
    // The signs (⌖, ⇢) are no names: a screen reader says what each does.
    expect(window.get('button[name=locate]').attributes('aria-label')).toBe('Mostra sulla mappa')
    expect(window.get('button[name=follow]').attributes('aria-label')).toBe(
      'Seguila, da un piano all’altro',
    )
    expect(window.find('.riding-note').text()).toBe('Nella cabina lift-car')
    expect(window.get('button[name=riding]').attributes('title')).toBe('La sua finestra')
    expect(open({ id: 'lift', car: false, shown: false }).find('.riding-note').text()).toBe(
      'Nel vano lift',
    )
  })
})

describe('an anchored window', () => {
  let frame: (() => void) | undefined
  const size = { width: 280, height: 160 }

  beforeEach(() => {
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe() {}
        disconnect() {}
      },
    )
    // jsdom lays nothing out: the window measures as a popup would.
    vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(size.width)
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(size.height)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  function anchored(avoid: Rect[], bottom = 0) {
    const engine = {
      project: () => ({ x: 500, y: 400 }),
      on: (_: string, handler: () => void) => {
        frame = handler
        return () => undefined
      },
    } as unknown as Engine
    return mount(EntityWindow, {
      props: {
        engine,
        window: { ...WINDOW, rect: null },
        place: { rect: null, hidden: false, area: null },
        offset: { x: 0, y: 0 },
        bounds: { width: 1000, height: 600 },
        clear: 50,
        bottom,
        avoid,
        current: true,
        gone: false,
        canDetach: true,
        collapsible: false,
        title: 'agv-1',
        zIndex: 20,
      },
    })
  }

  it('opens above its entity, or below it to leave a kept window uncovered', () => {
    const free = anchored([])
    expect(free.element.style.transform).toBe('translate(360px, 224px)')
    expect(free.attributes('data-side')).toBe('above')

    const kept = { x: 300, y: 180, width: 300, height: 200 }
    const beside = anchored([kept])
    expect(beside.element.style.transform).toBe('translate(360px, 416px)')
    expect(beside.attributes('data-side')).toBe('below')
    frame?.() // the same on every frame
    expect(beside.attributes('data-side')).toBe('below')
  })

  it('is never taller than the map leaves it, under the toolbar and over the alarm bar', () => {
    expect(anchored([], 42).element.style.maxHeight).toBe(`${600 - 50 - 42 - 16}px`)
  })
})
