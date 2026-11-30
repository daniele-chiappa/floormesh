import { beforeEach, describe, expect, it } from 'vitest'

import {
  anchoredAt,
  anchoredHeight,
  clampRect,
  fromViewLayout,
  layoutKey,
  loadLayout,
  MAX_WINDOWS,
  parseLayout,
  preferAutoOpen,
  preferMode,
  preferredAutoOpen,
  preferredMode,
  storeLayout,
  toViewLayout,
  WindowSet,
} from '../windows'

const BOUNDS = { width: 1000, height: 700 }
const anchored = { mode: 'anchored' as const, bounds: BOUNDS }
const floating = { mode: 'floating' as const, bounds: BOUNDS }

describe('clampRect', () => {
  it('keeps a window within the map', () => {
    expect(clampRect({ x: -40, y: 900, width: 300, height: 200 }, BOUNDS)).toEqual({
      x: 0,
      y: 500,
      width: 300,
      height: 200,
    })
  })

  it('shrinks a window larger than the map, but not below the smallest size', () => {
    expect(clampRect({ x: 10, y: 10, width: 2000, height: 20 }, BOUNDS)).toEqual({
      x: 0,
      y: 10,
      width: 1000,
      height: 80,
    })
  })

  it('does what it can on a map smaller than a window', () => {
    const rect = clampRect({ x: 50, y: 50, width: 300, height: 200 }, { width: 150, height: 60 })
    expect(rect).toEqual({ x: 0, y: 0, width: 150, height: 60 })
  })
})

describe('anchoredAt', () => {
  const map = { width: 1000, height: 600 }
  const size = { width: 280, height: 160 }
  const TOOLBAR = 50

  it('puts a window above its entity, centred, its gap away', () => {
    expect(anchoredAt({ x: 500, y: 400 }, size, map, TOOLBAR)).toEqual({
      x: 360,
      y: 400 - 16 - 160,
      side: 'above',
    })
  })

  it('puts it below when the toolbar leaves no room above, and above again when it does', () => {
    expect(anchoredAt({ x: 500, y: 150 }, size, map, TOOLBAR)).toEqual({
      x: 360,
      y: 150 + 16,
      side: 'below',
    })
    expect(anchoredAt({ x: 500, y: 50 + 8 + 160 + 16 }, size, map, TOOLBAR).side).toBe('above')
  })

  it('stays between the toolbar and the bottom, on the side it moves least, when it fits on none', () => {
    const small = { width: 400, height: 300 } // too narrow for a window beside the entity
    const high = anchoredAt({ x: 200, y: 120 }, size, small, TOOLBAR) // more room below
    expect(high).toMatchObject({ y: 300 - 8 - 160, side: 'below' }) // moved up, on the map
    const low = anchoredAt({ x: 200, y: 230 }, size, small, TOOLBAR) // more room above
    expect(low).toMatchObject({ y: TOOLBAR + 8, side: 'above' }) // pushed down, under the bar
  })

  it('stays within the map at its sides', () => {
    expect(anchoredAt({ x: 20, y: 400 }, size, map).x).toBe(8)
    expect(anchoredAt({ x: 990, y: 400 }, size, map).x).toBe(1000 - 8 - 280)
    expect(anchoredAt({ x: 100, y: 400 }, size, { width: 200, height: 600 }).x).toBe(8) // wider
  })

  it('stays above the alarm bar at the bottom of the map', () => {
    const BAR = 12 + 30 // the bar's offset from the bottom, and its height
    const tall = { width: 280, height: 340 }
    const entity = { x: 500, y: 220 }
    // Without the bar, below its entity, down to the map's bottom margin.
    expect(anchoredAt(entity, tall, map, TOOLBAR)).toEqual({ x: 360, y: 236, side: 'below' })
    // With it, below would reach into the bar's band: it goes beside the entity, over the bar.
    const at = anchoredAt(entity, tall, map, TOOLBAR, BAR)
    expect(at).toEqual({ x: 516, y: TOOLBAR + 8, side: 'right' })
    expect(at.y + tall.height).toBeLessThanOrEqual(600 - BAR - 8)
    // No room beside it either: below, moved up over the bar.
    const narrow = { width: 400, height: 600 }
    expect(anchoredAt({ x: 200, y: 220 }, tall, narrow, TOOLBAR, BAR)).toEqual({
      x: 60,
      y: 600 - BAR - 8 - 340,
      side: 'below',
    })
  })

  it('goes to the right of its entity, or to its left, when it fits neither above nor below', () => {
    const tall = { width: 280, height: 300 }
    const right = anchoredAt({ x: 300, y: 300 }, tall, map, TOOLBAR)
    expect(right).toEqual({ x: 300 + 16, y: 300 - 150, side: 'right' })
    const left = anchoredAt({ x: 900, y: 300 }, tall, map, TOOLBAR)
    expect(left).toEqual({ x: 900 - 16 - 280, y: 300 - 150, side: 'left' })
    // Near the toolbar, it slides down along the entity's side, still beside it.
    const taller = { width: 280, height: 400 }
    expect(anchoredAt({ x: 300, y: 200 }, taller, map, TOOLBAR)).toEqual({
      x: 316,
      y: TOOLBAR + 8,
      side: 'right',
    })
  })

  it('does not cover a window kept on the map when there is room beside it', () => {
    const kept = { x: 300, y: 180, width: 300, height: 200 } // floating just above the entity
    const at = anchoredAt({ x: 500, y: 400 }, size, map, TOOLBAR, 0, [kept])
    expect(at).toEqual({ x: 360, y: 400 + 16, side: 'below' })
    // Docked at the right and at the bottom: it opens on the left of its entity.
    const docked = [
      { x: 680, y: 0, width: 320, height: 600 },
      { x: 0, y: 420, width: 680, height: 180 },
    ]
    expect(anchoredAt({ x: 600, y: 200 }, size, map, TOOLBAR, 0, docked)).toMatchObject({
      side: 'left',
      x: 600 - 16 - 280,
    })
  })

  it('covers kept windows as little as it can when there is no room beside them', () => {
    const everywhere = [{ x: 0, y: 0, width: 1000, height: 600 }]
    const at = anchoredAt({ x: 500, y: 400 }, size, map, TOOLBAR, 0, everywhere)
    expect(at).toEqual({ x: 360, y: 224, side: 'above' }) // all cover it alike: the first
    const most = [
      { x: 0, y: 0, width: 1000, height: 380 }, // above the entity
      { x: 0, y: 420, width: 1000, height: 20 }, // a strip below it
    ]
    expect(anchoredAt({ x: 500, y: 400 }, size, map, TOOLBAR, 0, most).side).toBe('below')
  })

  it('sits at the top of the usable area when taller than it, beside its entity', () => {
    const huge = { width: 280, height: 900 }
    const at = anchoredAt({ x: 300, y: 300 }, huge, map, TOOLBAR, 42)
    expect(at).toEqual({ x: 316, y: TOOLBAR + 8, side: 'right' })
    expect(anchoredHeight(map, TOOLBAR, 42)).toBe(600 - 50 - 42 - 16)
  })
})

describe('WindowSet', () => {
  let windows: WindowSet

  beforeEach(() => {
    windows = new WindowSet()
  })

  it('opens the current popup on its entity, and replaces it with the next one', () => {
    const first = windows.open('agv-01', 'popup', anchored)
    expect(first?.rect).toBeNull()
    const second = windows.open('agv-02', 'popup', anchored)
    expect(windows.current).toBe(second)
    expect(windows.all.map((w) => w.id)).toEqual(['agv-02'])
    expect(second?.key).not.toBe(first?.key)
  })

  it('opens a popup an event opened next to the current one, one at a time, never remembered', () => {
    const mine = windows.open('agv-01', 'popup', anchored)!
    const danger = windows.openAside('agv-04', 'popup', { bounds: BOUNDS, occurrence: 'e-1' })!
    expect(windows.current).toBe(mine) // the one opened by hand stays
    expect([danger.id, danger.occurrence, danger.rect !== null]).toEqual(['agv-04', 'e-1', true])
    const next = windows.openAside('agv-05', 'popup', { bounds: BOUNDS, occurrence: 'e-2' })!
    expect(windows.kept.map((w) => w.id)).toEqual(['agv-05']) // in the place of the one before
    expect(next.z).toBeGreaterThan(mine.z)
    expect(windows.save().windows).toEqual([]) // an event's window is not part of a layout
    // An entity already in a window rises instead; kept by hand, it stays kept.
    windows.detach(null, BOUNDS)
    expect(windows.openAside('agv-01', 'popup', { bounds: BOUNDS, occurrence: 'e-3' })).toBeNull()
    expect(windows.kept.map((w) => [w.id, w.occurrence])).toEqual([
      ['agv-05', 'e-2'],
      ['agv-01', undefined],
    ])
  })

  it('opens no popup of an event when every window is taken', () => {
    for (let i = 0; i < MAX_WINDOWS; i++) windows.openTool(`tool-${i}`, BOUNDS)
    expect(windows.openAside('agv-04', 'popup', { bounds: BOUNDS, occurrence: 'e-1' })).toBeNull()
  })

  it("opens a link's window floating, and never remembers it in a layout", () => {
    const cable = windows.openLink('C-12', BOUNDS)!
    expect([cable.kind, cable.id, cable.rect !== null]).toEqual(['link', 'C-12', true])
    windows.detach(null, BOUNDS)
    windows.openTool('alarms', BOUNDS)
    expect(windows.openLink('C-12', BOUNDS)).toBeNull() // kept already: brought up
    expect(windows.save().windows.map((w) => w.kind)).toEqual(['tool'])
  })

  it('opens the current popup in a window, where the last one was put', () => {
    const first = windows.open('agv-01', 'popup', floating)!
    expect(first.rect).toEqual({ x: 688, y: 56, width: 300, height: 220 })
    windows.place(first.key, { x: 100, y: 120, width: 320, height: 240 }, BOUNDS)
    const second = windows.open('agv-02', 'popup', floating)!
    expect(second.rect).toEqual({ x: 100, y: 120, width: 320, height: 240 })
  })

  it('keeps a detached popup where it is, with its key, and opens the next one apart', () => {
    const current = windows.open('agv-01', 'popup', anchored)!
    const kept = windows.detach({ x: 200, y: 150, width: 280, height: 160 }, BOUNDS)!
    expect(kept.key).toBe(current.key)
    expect(kept.rect).toEqual({ x: 200, y: 150, width: 280, height: 160 })
    expect(kept.occurrence).toBeUndefined()
    expect(windows.current).toBeNull()
    windows.open('agv-02', 'popup', anchored)
    expect(windows.all.map((w) => w.id)).toEqual(['agv-01', 'agv-02'])
    windows.closeCurrent()
    expect(windows.all.map((w) => w.id)).toEqual(['agv-01'])
  })

  it('raises the kept window of an entity clicked again, instead of opening another', () => {
    windows.open('agv-01', 'popup', anchored)
    const kept = windows.detach(null, BOUNDS)!
    windows.open('agv-02', 'popup', anchored)
    windows.detach(null, BOUNDS)
    expect(windows.open('agv-01', 'popup', anchored)).toBeNull()
    expect(windows.current).toBeNull()
    expect(Math.max(...windows.all.map((w) => w.z))).toBe(windows.find(kept.key)!.z)
    // another template of the same entity is another window
    expect(windows.open('agv-01', 'details', anchored)).not.toBeNull()
  })

  it('cascades popups detached without a place of their own', () => {
    for (const id of ['a', 'b']) {
      windows.open(id, 'popup', anchored)
      windows.detach(null, BOUNDS)
    }
    const [a, b] = windows.kept
    expect(b!.rect!.x).toBe(a!.rect!.x - 24)
    expect(b!.rect!.y).toBe(a!.rect!.y + 24)
  })

  it(`keeps at most ${MAX_WINDOWS} windows`, () => {
    for (let i = 0; i < MAX_WINDOWS; i++) {
      windows.open(`e${i}`, 'popup', anchored)
      expect(windows.detach(null, BOUNDS)).not.toBeNull()
    }
    expect(windows.full).toBe(true)
    windows.open('one-more', 'popup', anchored)
    expect(windows.detach(null, BOUNDS)).toBeNull()
    expect(windows.current?.id).toBe('one-more')
    expect(windows.kept).toHaveLength(MAX_WINDOWS)
  })

  it('raises, closes and fits windows', () => {
    windows.open('a', 'popup', anchored)
    const a = windows.detach({ x: 900, y: 600, width: 300, height: 200 }, BOUNDS)!
    windows.open('b', 'popup', anchored)
    const b = windows.detach(null, BOUNDS)!
    windows.raise(a.key)
    expect(windows.find(a.key)!.z).toBeGreaterThan(windows.find(b.key)!.z)
    windows.fit({ width: 800, height: 500 })
    expect(windows.find(a.key)!.rect).toEqual({ x: 500, y: 300, width: 300, height: 200 })
    windows.close(b.key)
    expect(windows.kept.map((w) => w.id)).toEqual(['a'])
    windows.open('a', 'details', anchored)
    windows.closeEntity('a')
    expect(windows.all).toEqual([])
  })

  it('makes an anchored current popup float when it is placed', () => {
    const current = windows.open('agv-01', 'popup', anchored)!
    windows.place(current.key, { x: 10, y: 20, width: 250, height: 150 }, BOUNDS)
    expect(windows.current?.rect).toEqual({ x: 10, y: 20, width: 250, height: 150 })
    expect(windows.lastFloating).toEqual({ x: 10, y: 20, width: 250, height: 150 })
  })
})

describe('dock areas', () => {
  let windows: WindowSet

  /** Kept windows of entities `ids`, docked in `area` in that order. */
  function docked(ids: string[], area: 'left' | 'right' | 'bottom'): string[] {
    return ids.map((id) => {
      windows.open(id, 'popup', anchored)
      const kept = windows.detach({ x: 100, y: 100, width: 250, height: 150 }, BOUNDS)!
      windows.dock(kept.key, area, 99)
      return kept.key
    })
  }

  beforeEach(() => {
    windows = new WindowSet()
  })

  it('stack their windows in a column, and leave the rest of the map to the floor', () => {
    const [a, b, c] = docked(['a', 'b', 'c'], 'right')
    const layout = windows.layout(BOUNDS)
    expect(layout.viewport).toEqual({ x: 0, y: 0, width: 680, height: 700 })
    expect(layout.areas).toEqual([
      {
        area: 'right',
        rect: { x: 680, y: 0, width: 320, height: 700 },
        mode: 'column',
        keys: [a, b, c],
        active: null,
      },
    ])
    expect([a, b, c].map((k) => layout.places.get(k!)!.rect!.y)).toEqual([28, 252, 476])
    expect(layout.places.get(c!)).toEqual({
      rect: { x: 680, y: 476, width: 320, height: 224 },
      hidden: false,
      area: 'right',
    })
  })

  it('collapse windows of a side column to their header', () => {
    const [a, b, c] = docked(['a', 'b', 'c'], 'left')
    windows.toggleCollapsed(b!)
    const places = windows.layout(BOUNDS).places
    expect([a, b, c].map((k) => places.get(k!)!.rect)).toEqual([
      { x: 0, y: 28, width: 320, height: 323 },
      { x: 0, y: 351, width: 320, height: 26 },
      { x: 0, y: 377, width: 320, height: 323 },
    ])
  })

  it('show one window at a time as tabs', () => {
    const [a, b] = docked(['a', 'b'], 'right')
    windows.setMode('right', 'tabs')
    let layout = windows.layout(BOUNDS)
    expect(layout.areas[0]!.active).toBe(b) // the last one docked
    expect(layout.places.get(a!)).toMatchObject({ hidden: true })
    expect(layout.places.get(b!)).toEqual({
      rect: { x: 680, y: 28, width: 320, height: 672 },
      hidden: false,
      area: 'right',
    })
    windows.bringUp(a!)
    layout = windows.layout(BOUNDS)
    expect(layout.areas[0]!.active).toBe(a)
    expect(layout.places.get(b!)!.hidden).toBe(true)
  })

  it('put windows side by side at the bottom, under the side areas', () => {
    const [a, b] = docked(['a', 'b'], 'bottom')
    docked(['c'], 'left')
    const layout = windows.layout(BOUNDS)
    expect(layout.viewport).toEqual({ x: 320, y: 0, width: 680, height: 460 })
    expect(layout.places.get(a!)!.rect).toEqual({ x: 0, y: 488, width: 500, height: 212 })
    expect(layout.places.get(b!)!.rect).toEqual({ x: 500, y: 488, width: 500, height: 212 })
    expect(layout.areas.find((x) => x.area === 'left')!.rect.height).toBe(460)
  })

  it('show every docked window at the bottom, as tabs, on a narrow map', () => {
    const [a] = docked(['a'], 'left')
    const [b] = docked(['b'], 'right')
    const layout = windows.layout({ width: 600, height: 700 })
    expect(layout.areas).toHaveLength(1)
    expect(layout.areas[0]).toMatchObject({ area: 'bottom', mode: 'tabs', keys: [a, b] })
    expect(layout.viewport.width).toBe(600)
    expect(windows.docked('left').map((w) => w.key)).toEqual([a]) // the layout itself is kept
  })

  it('resize within limits', () => {
    docked(['a'], 'right')
    windows.resizeArea('right', 900, BOUNDS)
    expect(windows.areas.right.size).toBe(400)
    windows.resizeArea('right', 50, BOUNDS)
    expect(windows.areas.right.size).toBe(200)
  })

  it('say where a window dragged would dock: between two others, or at an edge', () => {
    docked(['a', 'b', 'c'], 'right')
    windows.open('d', 'popup', anchored)
    const d = windows.detach(null, BOUNDS)!
    expect(windows.dropTarget(d.key, { x: 990, y: 300 }, BOUNDS)).toEqual({
      area: 'right',
      index: 1,
      preview: { x: 680, y: 0, width: 320, height: 700 },
      marker: { x: 680, y: 251, width: 320, height: 3 },
    })
    expect(windows.dropTarget(d.key, { x: 10, y: 300 }, BOUNDS)).toMatchObject({
      area: 'left',
      index: 0,
      preview: { x: 0, y: 0, width: 320, height: 700 },
    })
    expect(windows.dropTarget(d.key, { x: 500, y: 690 }, BOUNDS)).toMatchObject({
      area: 'bottom',
      preview: { x: 0, y: 460, width: 1000, height: 240 },
    })
    expect(windows.dropTarget(d.key, { x: 500, y: 300 }, BOUNDS)).toBeNull()
    windows.setMode('right', 'tabs')
    expect(windows.dropTarget(d.key, { x: 990, y: 300 }, BOUNDS)).toMatchObject({
      index: 3,
      marker: null,
    })
  })

  it('reorder, move and give back windows', () => {
    const [a, b, c] = docked(['a', 'b', 'c'], 'right')
    windows.dock(c!, 'right', 0)
    expect(windows.docked('right').map((w) => w.key)).toEqual([c, a, b])
    windows.dock(a!, 'left', 0)
    expect(windows.docked('right').map((w) => w.dock!.order)).toEqual([0, 1])
    windows.undock(b!, { x: 50, y: 60, width: 300, height: 200 }, BOUNDS)
    expect(windows.find(b!)).toMatchObject({ dock: null, rect: { x: 50, y: 60 } })
    expect(windows.docked('right').map((w) => w.key)).toEqual([c])
    windows.close(c!)
    expect(windows.layout(BOUNDS).areas.map((x) => x.area)).toEqual(['left'])
  })

  it('open tool panels docked, once', () => {
    const places = windows.openTool('places', BOUNDS)!
    expect(places).toMatchObject({ kind: 'tool', id: 'places', dock: { area: 'right' } })
    windows.openTool('alarms', BOUNDS, 'left')
    expect(windows.openTool('places', BOUNDS)).toBe(windows.find(places.key))
    expect(windows.kept).toHaveLength(2)
    windows.closeEntity('places') // not an entity
    expect(windows.kept).toHaveLength(2)
  })
})

describe('layouts', () => {
  it('are remembered and opened again', () => {
    const windows = new WindowSet()
    windows.open('agv-01', 'popup', anchored)
    windows.detach({ x: 10, y: 20, width: 260, height: 180 }, BOUNDS)
    windows.openTool('alarms', BOUNDS)
    windows.open('agv-02', 'popup', anchored)
    const second = windows.detach(null, BOUNDS)!
    windows.dock(second.key, 'right', 0)
    windows.setMode('right', 'tabs')
    windows.resizeArea('right', 360, BOUNDS)
    windows.open('agv-03', 'popup', anchored) // the current one is not remembered
    const saved = windows.save()

    const again = new WindowSet()
    expect(again.restore(JSON.parse(JSON.stringify(saved)), BOUNDS)).toBe(true)
    expect(again.current).toBeNull()
    expect(again.kept.map((w) => [w.kind, w.id, w.dock?.area ?? null])).toEqual([
      ['entity', 'agv-01', null],
      ['tool', 'alarms', 'right'],
      ['entity', 'agv-02', 'right'],
    ])
    expect(again.kept[0]!.rect).toEqual({ x: 10, y: 20, width: 260, height: 180 })
    expect(again.areas.right).toMatchObject({ mode: 'tabs', size: 360 })
    expect(again.areas.right.active).toBe(again.kept[2]!.key)
    expect(again.save()).toEqual(saved)
  })

  it('are checked: what is not one is left alone', () => {
    expect(parseLayout(null)).toBeNull()
    expect(parseLayout({ version: 2, areas: {}, windows: [] })).toBeNull()
    const layout = parseLayout({
      version: 1,
      areas: { right: { mode: 'tabs', size: 'wide' } },
      windows: [
        { kind: 'entity', id: 'agv-01', rect: { x: 1, y: 2, width: 3 } },
        { kind: 'script', id: 'x' },
        { kind: 'tool', id: 'alarms', dock: { area: 'top', order: 0 } },
        'nonsense',
      ],
    })!
    expect(layout.areas.right).toEqual({ mode: 'tabs', size: 320 })
    expect(layout.areas.left).toEqual({ mode: 'column', size: 320 })
    expect(layout.windows).toEqual([
      {
        kind: 'entity',
        id: 'agv-01',
        template: 'popup',
        rect: null,
        dock: null,
        collapsed: false,
        active: false,
      },
      {
        kind: 'tool',
        id: 'alarms',
        template: '',
        rect: null,
        dock: null,
        collapsed: false,
        active: false,
      },
    ])
    expect(new WindowSet().restore('{', BOUNDS)).toBe(false)
  })

  it('stay in the browser, per viewer and view', () => {
    const key = layoutKey('u1', 'logistics-agv')
    expect(key).toBe('floormesh.layout.u1.logistics-agv')
    localStorage.removeItem(key)
    expect(loadLayout(key)).toBeNull()
    const windows = new WindowSet()
    windows.openTool('alarms', BOUNDS)
    storeLayout(key, windows.save())
    expect(parseLayout(loadLayout(key))?.windows.map((w) => w.id)).toEqual(['alarms'])
  })
})

describe("a view's default layout", () => {
  it('opens as a layout remembered, and is made from one', () => {
    const windows = new WindowSet()
    const restored = windows.restore(
      fromViewLayout({
        areas: { right: { mode: 'tabs', size: 360 } },
        windows: [
          {
            entity: 'SIREN-01',
            template: 'popup',
            tool: null,
            dock: 'bottom',
            rect: null,
            collapsed: false,
            active: false,
          },
          {
            entity: null,
            template: 'popup',
            tool: 'alarms',
            dock: 'right',
            rect: null,
            collapsed: false,
            active: true,
          },
          {
            entity: 'SIREN-02',
            template: 'popup',
            tool: null,
            dock: 'bottom',
            rect: null,
            collapsed: false,
            active: false,
          },
          {
            entity: 'agv-01',
            template: 'popup',
            tool: null,
            dock: null,
            rect: { x: 10.4, y: 20, width: 300, height: 200 },
            collapsed: false,
            active: false,
          },
        ],
      }),
      BOUNDS,
    )
    expect(restored).toBe(true)
    expect(windows.docked('bottom').map((w) => w.id)).toEqual(['SIREN-01', 'SIREN-02'])
    expect(windows.docked('right').map((w) => [w.kind, w.id])).toEqual([['tool', 'alarms']])
    expect(windows.areas.right).toMatchObject({ mode: 'tabs', size: 360 })
    expect(windows.areas.left).toMatchObject({ mode: 'column', size: 320 })

    windows.dock(windows.docked('bottom')[1]!.key, 'bottom', 0) // SIREN-02 first now
    const layout = toViewLayout(windows.save())
    expect(layout.windows.map((w) => [w.entity ?? w.tool, w.dock])).toEqual([
      ['alarms', 'right'],
      ['SIREN-02', 'bottom'],
      ['SIREN-01', 'bottom'],
      ['agv-01', null],
    ])
    expect(layout.windows[3]!.rect).toEqual({ x: 10, y: 20, width: 300, height: 200 })
    expect(layout.areas.right).toEqual({ mode: 'tabs', size: 360 })
  })
})

describe('the popup mode', () => {
  it('is remembered by the browser', () => {
    localStorage.removeItem('floormesh.popups')
    expect(preferredMode()).toBe('anchored')
    preferMode('floating')
    expect(preferredMode()).toBe('floating')
    preferMode('anchored')
    expect(preferredMode()).toBe('anchored')
  })
})

describe('popups that events open by themselves', () => {
  it('are on unless the browser was told otherwise', () => {
    localStorage.removeItem('floormesh.auto-open')
    expect(preferredAutoOpen()).toBe(true)
    preferAutoOpen(false)
    expect(preferredAutoOpen()).toBe(false)
    preferAutoOpen(true)
    expect(preferredAutoOpen()).toBe(true)
  })
})
