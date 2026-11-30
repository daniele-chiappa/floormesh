/**
 * The windows of a live map (ADR-0024): the popup a click opens (the
 * **current** one), anchored to its entity or floating, and those **kept**:
 * detached from the entity, they stay where they are put while the map moves,
 * until closed. Kept windows float, or sit in a **dock area** at the left,
 * right or bottom of the map, in a column or as tabs. Tool panels (places,
 * alarms, roll call) are kept windows too.
 *
 * Plain state, no Vue: `LiveMap` holds a `reactive(new WindowSet())`, lays it
 * out with `layout()` and keeps each viewer's layout of a view in the browser.
 * A view may have a default layout (`ViewSpec.layout`), for viewers who have
 * none of their own.
 */

import type { ViewLayout } from '@floormesh/contracts'

export const MAX_WINDOWS = 12

/** In the map's pixels, from its top left corner. */
export interface Rect {
  x: number
  y: number
  width: number
  height: number
}

export interface Bounds {
  width: number
  height: number
}

export interface Point {
  x: number
  y: number
}

export type AreaId = 'left' | 'right' | 'bottom'
export const AREAS: readonly AreaId[] = ['left', 'right', 'bottom']

/** Windows stacked (side by side at the bottom), or one at a time behind tabs. */
export type AreaMode = 'column' | 'tabs'

export interface Area {
  mode: AreaMode
  /** Width of a side area, height of the bottom one. */
  size: number
  /** The tab shown. */
  active: string | null
}

export interface Dock {
  area: AreaId
  order: number
}

export interface MapWindow {
  /** Stable while the window lives (a detached popup keeps its own). */
  key: string
  kind: 'entity' | 'tool' | 'link'
  /** The entity's id, the tool's, or the link's. */
  id: string
  /** The entity's template (`''` for a tool). */
  template: string
  /** Where it floats (kept where it was when docked); `null` while anchored to its entity. */
  rect: Rect | null
  /** The dock area holding it, if any. */
  dock: Dock | null
  /** Only its header shows (in a side area's column). */
  collapsed: boolean
  /** Stacking order: the last one raised is on top. */
  z: number
  /** The event that opened it by itself, which closes it when over. */
  occurrence?: string
}

/** How the current popup opens: on its entity, or already in a window. */
export type PopupMode = 'anchored' | 'floating'

export const MIN_SIZE: Readonly<Bounds> = { width: 200, height: 80 }
/** The header of an area (its mode and tabs), and of a window (collapsed, it is all that shows). */
export const AREA_HEADER = 28
export const WINDOW_HEADER = 26
/** Narrower maps show every docked window at the bottom, as tabs. */
export const NARROW = 640
/** A window dragged this close to an edge of the map docks there. */
export const EDGE = 48

const DEFAULT_SIZE: Readonly<Bounds> = { width: 300, height: 220 }
/** Right of the map, below its toolbar. */
const DEFAULT_MARGIN = { right: 12, top: 56 }
const CASCADE = 24
const SIZES: Record<AreaId, { min: number; initial: number; max: number }> = {
  left: { min: 200, initial: 320, max: 0.4 },
  right: { min: 200, initial: 320, max: 0.4 },
  bottom: { min: 120, initial: 240, max: 0.6 },
}

/** A rectangle moved and shrunk to lie within the map, as far as it can. */
export function clampRect(rect: Rect, bounds: Bounds): Rect {
  const width = Math.max(Math.min(rect.width, bounds.width), Math.min(MIN_SIZE.width, bounds.width))
  const height = Math.max(
    Math.min(rect.height, bounds.height),
    Math.min(MIN_SIZE.height, bounds.height),
  )
  return {
    x: Math.round(Math.min(Math.max(0, rect.x), Math.max(0, bounds.width - width))),
    y: Math.round(Math.min(Math.max(0, rect.y), Math.max(0, bounds.height - height))),
    width: Math.round(width),
    height: Math.round(height),
  }
}

/** Between an anchored window and its entity; and between it and the map's edges. */
export const ANCHOR_GAP = 16
export const ANCHOR_MARGIN = 8

/** Which side of its entity an anchored window lies on. */
export type AnchorSide = 'above' | 'below' | 'right' | 'left'
const SIDES: readonly AnchorSide[] = ['above', 'below', 'right', 'left']

/** How much of two rectangles overlaps, in square pixels. */
function overlap(a: Rect, b: Rect): number {
  const width = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x)
  const height = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y)
  return width > 0 && height > 0 ? width * height : 0
}

/**
 * The height an anchored window may take: the map's, less its toolbar (`top`), what lies
 * at its bottom (`bottom`, the alarm bar) and a margin each side. A taller window scrolls.
 */
export function anchoredHeight(bounds: Bounds, top = 0, bottom = 0): number {
  return Math.max(0, bounds.height - top - bottom - 2 * ANCHOR_MARGIN)
}

/**
 * Where a window anchored to an entity at `point` lies, its top-left corner in the map's
 * pixels, and on which side of the entity. It stays in the map's usable area: within its
 * sides, under `top` (the toolbar's bottom) and over `bottom` (what the map shows along its
 * bottom edge, the alarm bar), a margin away from each. Its places, in order: above the
 * entity, centred; below it; to its right, then to its left, vertically centred on it; each
 * slid along that side to stay within the area. The first that lies wholly in the area and
 * covers none of `avoid` (the windows kept on the map) is taken; otherwise the one that
 * covers them least, moved into the area, the one moved least among equals. A window taller
 * than the area sits at its top.
 */
export function anchoredAt(
  point: Point,
  size: Bounds,
  bounds: Bounds,
  top = 0,
  bottom = 0,
  avoid: readonly Rect[] = [],
): { x: number; y: number; side: AnchorSide } {
  const left = ANCHOR_MARGIN
  const ceiling = top + ANCHOR_MARGIN
  const right = Math.max(left, bounds.width - ANCHOR_MARGIN - size.width)
  const floor = Math.max(ceiling, bounds.height - bottom - ANCHOR_MARGIN - size.height)
  const fits =
    size.width <= bounds.width - 2 * ANCHOR_MARGIN &&
    size.height <= anchoredHeight(bounds, top, bottom)
  const ideal: Record<AnchorSide, Point> = {
    above: { x: point.x - size.width / 2, y: point.y - ANCHOR_GAP - size.height },
    below: { x: point.x - size.width / 2, y: point.y + ANCHOR_GAP },
    right: { x: point.x + ANCHOR_GAP, y: point.y - size.height / 2 },
    left: { x: point.x - ANCHOR_GAP - size.width, y: point.y - size.height / 2 },
  }
  const candidates = SIDES.map((side) => {
    const wanted = ideal[side]
    const x = Math.min(Math.max(wanted.x, left), right)
    const y = Math.min(Math.max(wanted.y, ceiling), floor)
    // Slid along its side, it is still on that side; moved off it, it is not.
    const across = side === 'above' || side === 'below' ? y - wanted.y : x - wanted.x
    const rect = { x, y, width: size.width, height: size.height }
    return {
      side,
      x,
      y,
      inside: fits && Math.abs(across) < 0.5,
      covers: avoid.reduce((sum, other) => sum + overlap(rect, other), 0),
      moved: Math.abs(x - wanted.x) + Math.abs(y - wanted.y),
    }
  })
  const best =
    candidates.find((c) => c.inside && c.covers === 0) ??
    candidates.reduce((a, b) =>
      b.covers < a.covers || (b.covers === a.covers && b.moved < a.moved) ? b : a,
    )
  return { x: Math.round(best.x), y: Math.round(best.y), side: best.side }
}

/** Whether `point` lies in `rect`. */
export function inside(point: Point, rect: Rect): boolean {
  return (
    point.x >= rect.x &&
    point.x < rect.x + rect.width &&
    point.y >= rect.y &&
    point.y < rect.y + rect.height
  )
}

export interface AreaLayout {
  area: AreaId
  rect: Rect
  mode: AreaMode
  /** Its windows, in order. */
  keys: string[]
  /** The tab shown (tabs only). */
  active: string | null
}

export interface WindowPlace {
  /** `null`: anchored on its entity. */
  rect: Rect | null
  /** Behind another tab. */
  hidden: boolean
  area: AreaId | null
}

export interface Layout {
  /** What is left of the map for the floor. */
  viewport: Rect
  areas: AreaLayout[]
  places: Map<string, WindowPlace>
}

export interface DropTarget {
  area: AreaId
  /** Where among the area's other windows. */
  index: number
  /** The area, as it is or as it would be. */
  preview: Rect
  /** Where the window would go in a column. */
  marker: Rect | null
}

export class WindowSet {
  current: MapWindow | null = null
  kept: MapWindow[] = []
  areas: Record<AreaId, Area> = {
    left: { mode: 'column', size: SIZES.left.initial, active: null },
    right: { mode: 'column', size: SIZES.right.initial, active: null },
    bottom: { mode: 'column', size: SIZES.bottom.initial, active: null },
  }
  /** Where a floating current popup was last put: the next one opens there. */
  lastFloating: Rect | null = null
  private next = 0

  get all(): MapWindow[] {
    return this.current ? [...this.kept, this.current] : [...this.kept]
  }

  get full(): boolean {
    return this.kept.length >= MAX_WINDOWS
  }

  /**
   * Open an entity's popup as the current one, replacing the one before. An
   * entity already in a kept window brings that window up instead (`null`).
   */
  open(
    entityId: string,
    template: string,
    options: { mode: PopupMode; bounds: Bounds; occurrence?: string },
  ): MapWindow | null {
    const kept = this.kept.find(
      (w) => w.kind === 'entity' && w.id === entityId && w.template === template,
    )
    if (kept) {
      this.current = null
      this.bringUp(kept.key)
      return null
    }
    const floating = options.mode === 'floating'
    this.current = {
      key: this.newKey(),
      kind: 'entity',
      id: entityId,
      template,
      rect: floating
        ? clampRect(this.lastFloating ?? this.defaultRect(options.bounds), options.bounds)
        : null,
      dock: null,
      collapsed: false,
      z: this.top() + 1,
      occurrence: options.occurrence,
    }
    return this.current
  }

  /**
   * Open a link's window (a cable, a relation) as the current popup, replacing the one
   * before; it floats, having no entity to follow. A link already in a kept window
   * brings that window up instead (`null`).
   */
  openLink(linkId: string, bounds: Bounds): MapWindow | null {
    const kept = this.kept.find((w) => w.kind === 'link' && w.id === linkId)
    if (kept) {
      this.current = null
      this.bringUp(kept.key)
      return null
    }
    this.current = {
      key: this.newKey(),
      kind: 'link',
      id: linkId,
      template: 'popup',
      rect: clampRect(this.lastFloating ?? this.defaultRect(bounds), bounds),
      dock: null,
      collapsed: false,
      z: this.top() + 1,
    }
    return this.current
  }

  /**
   * Open an entity's popup that an event opened by itself, next to a current one someone
   * opened, instead of in its place: a kept window, floating, the one an event opened before
   * it closing (one at a time). An entity already in a kept window rises instead (`null`);
   * with every window taken, nothing opens (`null`).
   */
  openAside(
    entityId: string,
    template: string,
    options: { bounds: Bounds; occurrence: string },
  ): MapWindow | null {
    const kept = this.kept.find(
      (w) => w.kind === 'entity' && w.id === entityId && w.template === template,
    )
    if (kept) {
      this.bringUp(kept.key)
      return null
    }
    const before = this.kept.find((w) => w.occurrence !== undefined)
    if (before) this.close(before.key)
    if (this.full) return null
    const aside: MapWindow = {
      key: this.newKey(),
      kind: 'entity',
      id: entityId,
      template,
      rect: this.cascaded(options.bounds),
      dock: null,
      collapsed: false,
      z: this.top() + 1,
      occurrence: options.occurrence,
    }
    this.kept.push(aside)
    return aside
  }

  /** Open a tool panel (docked at the right unless said otherwise), or bring it up. */
  openTool(tool: string, bounds: Bounds, area: AreaId = 'right'): MapWindow | null {
    const open = this.kept.find((w) => w.kind === 'tool' && w.id === tool)
    if (open) {
      this.bringUp(open.key)
      return open
    }
    if (this.full) return null
    const panel: MapWindow = {
      key: this.newKey(),
      kind: 'tool',
      id: tool,
      template: '',
      rect: this.cascaded(bounds),
      dock: null,
      collapsed: false,
      z: this.top() + 1,
    }
    this.kept.push(panel)
    this.dock(panel.key, area, this.docked(area).length)
    return panel
  }

  closeCurrent(): void {
    this.current = null
  }

  /** Keep the current popup open in a window of its own, at `rect` (where it is on the screen). */
  detach(rect: Rect | null, bounds: Bounds): MapWindow | null {
    const current = this.current
    if (!current || this.full) return null
    const kept: MapWindow = {
      key: current.key,
      kind: current.kind,
      id: current.id,
      template: current.template,
      rect: clampRect(rect ?? current.rect ?? this.cascaded(bounds), bounds),
      dock: null,
      collapsed: false,
      z: this.top() + 1,
    }
    this.kept.push(kept)
    this.current = null
    return kept
  }

  close(key: string): void {
    if (this.current?.key === key) this.current = null
    const closing = this.kept.find((w) => w.key === key)
    this.kept = this.kept.filter((w) => w.key !== key)
    if (closing?.dock) this.renumber(closing.dock.area)
  }

  /** Close every window of an entity (it was deleted). */
  closeEntity(entityId: string): void {
    for (const w of this.all.filter((w) => w.kind === 'entity' && w.id === entityId)) {
      this.close(w.key)
    }
  }

  /** Close every kept window (the view is no longer the viewer's to see). */
  closeAll(): void {
    this.current = null
    this.kept = []
    for (const area of AREAS) this.areas[area].active = null
  }

  raise(key: string): void {
    const found = this.find(key)
    if (found && found.z !== this.top()) found.z = this.top() + 1
  }

  /** Show a window: on top when it floats, its tab when docked, open when collapsed. */
  bringUp(key: string): void {
    const found = this.find(key)
    if (!found) return
    this.raise(key)
    if (found.dock) {
      this.areas[found.dock.area].active = key
      found.collapsed = false
    }
  }

  /** A window moved or resized; an anchored current popup becomes a floating one. */
  place(key: string, rect: Rect, bounds: Bounds): void {
    const found = this.find(key)
    if (!found) return
    found.rect = clampRect(rect, bounds)
    if (found === this.current) this.lastFloating = found.rect
  }

  /** The map was resized: keep every floating window within it. */
  fit(bounds: Bounds): void {
    for (const w of this.all) if (w.rect) w.rect = clampRect(w.rect, bounds)
  }

  /** Put a kept window in a dock area, at `index` among the others there. */
  dock(key: string, area: AreaId, index: number): void {
    const found = this.kept.find((w) => w.key === key)
    if (!found) return
    const from = found.dock?.area
    const others = this.docked(area).filter((w) => w !== found)
    others.splice(Math.max(0, Math.min(index, others.length)), 0, found)
    found.dock = { area, order: 0 }
    others.forEach((w, order) => (w.dock = { area, order }))
    this.areas[area].active = key
    if (from && from !== area) this.renumber(from)
  }

  /** Take a window out of its dock area, floating at `rect`. */
  undock(key: string, rect: Rect, bounds: Bounds): void {
    const found = this.kept.find((w) => w.key === key)
    if (!found?.dock) return
    const area = found.dock.area
    found.dock = null
    found.collapsed = false
    found.rect = clampRect(rect, bounds)
    this.renumber(area)
    this.raise(key)
  }

  /** The windows of a dock area, in order. */
  docked(area: AreaId): MapWindow[] {
    return this.kept
      .filter((w) => w.dock?.area === area)
      .sort((a, b) => a.dock!.order - b.dock!.order)
  }

  setMode(area: AreaId, mode: AreaMode): void {
    this.areas[area].mode = mode
  }

  resizeArea(area: AreaId, size: number, bounds: Bounds): void {
    this.areas[area].size = Math.round(clampSize(area, size, bounds))
  }

  toggleCollapsed(key: string): void {
    const found = this.kept.find((w) => w.key === key)
    if (found?.dock) found.collapsed = !found.collapsed
  }

  find(key: string): MapWindow | undefined {
    return this.all.find((w) => w.key === key)
  }

  /**
   * Where everything goes on a map of `bounds`: the dock areas holding
   * windows, the floor in what is left, each window's place. A narrow map
   * shows every docked window at the bottom, as tabs.
   */
  layout(bounds: Bounds): Layout {
    const narrow = bounds.width < NARROW
    const held = new Map<AreaId, MapWindow[]>()
    for (const area of AREAS) {
      const windows = narrow
        ? area === 'bottom'
          ? AREAS.flatMap((a) => this.docked(a))
          : []
        : this.docked(area)
      if (windows.length) held.set(area, windows)
    }
    const size = (area: AreaId) =>
      held.has(area) ? clampSize(area, this.areas[area].size, bounds) : 0
    const bottom = Math.round(size('bottom'))
    const left = Math.round(size('left'))
    const right = Math.round(size('right'))
    const above = bounds.height - bottom
    const rects: Record<AreaId, Rect> = {
      left: { x: 0, y: 0, width: left, height: above },
      right: { x: bounds.width - right, y: 0, width: right, height: above },
      bottom: { x: 0, y: above, width: bounds.width, height: bottom },
    }
    const places = new Map<string, WindowPlace>()
    const areas: AreaLayout[] = []
    for (const [area, windows] of held) {
      const mode = narrow ? 'tabs' : this.areas[area].mode
      const rect = rects[area]
      const keys = windows.map((w) => w.key)
      const wanted = this.areas[area].active
      const active = mode === 'tabs' ? (keys.find((k) => k === wanted) ?? keys[0]!) : null
      areas.push({ area, rect, mode, keys, active })
      const content = {
        x: rect.x,
        y: rect.y + AREA_HEADER,
        width: rect.width,
        height: Math.max(0, rect.height - AREA_HEADER),
      }
      if (mode === 'tabs') {
        for (const w of windows) {
          places.set(w.key, { rect: content, hidden: w.key !== active, area })
        }
      } else if (area === 'bottom') {
        const width = content.width / windows.length
        windows.forEach((w, i) =>
          places.set(w.key, {
            rect: { ...content, x: Math.round(content.x + i * width), width: Math.round(width) },
            hidden: false,
            area,
          }),
        )
      } else {
        const collapsed = windows.filter((w) => w.collapsed).length
        const open = windows.length - collapsed
        const share = open ? (content.height - collapsed * WINDOW_HEADER) / open : 0
        let y = content.y
        for (const w of windows) {
          const height = w.collapsed ? WINDOW_HEADER : Math.max(WINDOW_HEADER, share)
          places.set(w.key, {
            rect: { ...content, y: Math.round(y), height: Math.round(height) },
            hidden: false,
            area,
          })
          y += height
        }
      }
    }
    for (const w of this.all) {
      if (!places.has(w.key)) places.set(w.key, { rect: w.rect, hidden: false, area: null })
    }
    return {
      viewport: { x: left, y: 0, width: bounds.width - left - right, height: above },
      areas,
      places,
    }
  }

  /** Where a window dragged to `pointer` would dock, if anywhere. */
  dropTarget(key: string, pointer: Point, bounds: Bounds): DropTarget | null {
    const { areas, places } = this.layout(bounds)
    const narrow = bounds.width < NARROW
    for (const shown of areas) {
      if (!inside(pointer, shown.rect)) continue
      const others = shown.keys.filter((k) => k !== key)
      if (shown.mode === 'tabs' || narrow) {
        return { area: shown.area, index: others.length, preview: shown.rect, marker: null }
      }
      const along = shown.area === 'bottom' ? 'x' : 'y'
      const extent = shown.area === 'bottom' ? 'width' : 'height'
      let index = 0
      for (const k of others) {
        const r = places.get(k)!.rect!
        if (pointer[along] > r[along] + r[extent] / 2) index++
      }
      const content = shown.rect[along] + (along === 'y' ? AREA_HEADER : 0)
      const before = index > 0 ? places.get(others[index - 1]!)!.rect! : null
      const at = before ? before[along] + before[extent] : content
      const marker =
        along === 'y'
          ? { x: shown.rect.x, y: at - 1, width: shown.rect.width, height: 3 }
          : {
              x: at - 1,
              y: shown.rect.y + AREA_HEADER,
              width: 3,
              height: shown.rect.height - AREA_HEADER,
            }
      return { area: shown.area, index, preview: shown.rect, marker }
    }
    const present = new Set(areas.map((a) => a.area))
    const low = pointer.y > bounds.height - EDGE
    // A narrow map docks at the bottom only.
    const edge: AreaId | null = low
      ? 'bottom'
      : narrow
        ? null
        : pointer.x < EDGE
          ? 'left'
          : pointer.x > bounds.width - EDGE
            ? 'right'
            : null
    if (!edge || present.has(edge)) return null
    const size = clampSize(edge, this.areas[edge].size, bounds)
    const below = present.has('bottom') ? clampSize('bottom', this.areas.bottom.size, bounds) : 0
    const preview: Rect =
      edge === 'bottom'
        ? { x: 0, y: bounds.height - size, width: bounds.width, height: size }
        : {
            x: edge === 'left' ? 0 : bounds.width - size,
            y: 0,
            width: size,
            height: bounds.height - below,
          }
    return { area: edge, index: 0, preview: roundRect(preview), marker: null }
  }

  /** The kept windows and the areas, to remember (the current popup is not, nor links'). */
  save(): SavedLayout {
    return {
      version: 1,
      areas: {
        left: { mode: this.areas.left.mode, size: this.areas.left.size },
        right: { mode: this.areas.right.mode, size: this.areas.right.size },
        bottom: { mode: this.areas.bottom.mode, size: this.areas.bottom.size },
      },
      windows: this.kept.filter(isRemembered).map((w) => ({
        kind: w.kind,
        id: w.id,
        template: w.template,
        rect: w.rect,
        dock: w.dock,
        collapsed: w.collapsed,
        active: w.dock ? this.areas[w.dock.area].active === w.key : false,
      })),
    }
  }

  /** Open again the windows of a layout remembered (nothing, if it is not one). */
  restore(saved: unknown, bounds: Bounds): boolean {
    const layout = parseLayout(saved)
    if (!layout) return false
    this.current = null
    for (const area of AREAS) {
      this.areas[area] = { ...layout.areas[area], active: null }
    }
    this.kept = layout.windows.slice(0, MAX_WINDOWS).map((w, i) => ({
      key: this.newKey(),
      kind: w.kind,
      id: w.id,
      template: w.template,
      rect: clampRect(w.rect ?? this.cascaded(bounds), bounds),
      dock: w.dock,
      collapsed: w.collapsed,
      z: i + 1,
    }))
    layout.windows.slice(0, MAX_WINDOWS).forEach((w, i) => {
      if (w.active && w.dock) this.areas[w.dock.area].active = this.kept[i]!.key
    })
    for (const area of AREAS) this.renumber(area)
    return true
  }

  private renumber(area: AreaId): void {
    this.docked(area).forEach((w, order) => (w.dock = { area, order }))
    const active = this.areas[area].active
    if (active && !this.docked(area).some((w) => w.key === active)) this.areas[area].active = null
  }

  private newKey(): string {
    return `w${++this.next}`
  }

  private top(): number {
    return Math.max(0, ...this.all.map((w) => w.z))
  }

  private defaultRect(bounds: Bounds): Rect {
    return {
      x: bounds.width - DEFAULT_SIZE.width - DEFAULT_MARGIN.right,
      y: DEFAULT_MARGIN.top,
      ...DEFAULT_SIZE,
    }
  }

  /** Next to the last kept window, for one detached without a place of its own. */
  private cascaded(bounds: Bounds): Rect {
    const base = this.defaultRect(bounds)
    const step = CASCADE * (this.kept.length % 8)
    return { ...base, x: base.x - step, y: base.y + step }
  }
}

function clampSize(area: AreaId, size: number, bounds: Bounds): number {
  const { min, max } = SIZES[area]
  const extent = area === 'bottom' ? bounds.height : bounds.width
  return Math.max(Math.min(min, extent * max), Math.min(size, extent * max))
}

function roundRect(rect: Rect): Rect {
  return {
    x: Math.round(rect.x),
    y: Math.round(rect.y),
    width: Math.round(rect.width),
    height: Math.round(rect.height),
  }
}

// --- remembering layouts ---------------------------------------------------------------

/** Windows of entities and tools are remembered; a link's is for the moment. */
/** Kept in a viewer's layout: not a link's window, nor one an event opened by itself. */
function isRemembered(w: MapWindow): w is MapWindow & { kind: SavedWindow['kind'] } {
  return w.kind !== 'link' && w.occurrence === undefined
}

export interface SavedWindow {
  kind: 'entity' | 'tool'
  id: string
  template: string
  rect: Rect | null
  dock: Dock | null
  collapsed: boolean
  active: boolean
}

export interface SavedLayout {
  version: 1
  areas: Record<AreaId, { mode: AreaMode; size: number }>
  windows: SavedWindow[]
}

const isNumber = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)
const isObject = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v)

function parseRect(v: unknown): Rect | null {
  if (!isObject(v)) return null
  const { x, y, width, height } = v
  return isNumber(x) && isNumber(y) && isNumber(width) && isNumber(height)
    ? { x, y, width, height }
    : null
}

/** A layout remembered or written by hand, checked; `null` when it is not one. */
export function parseLayout(v: unknown): SavedLayout | null {
  if (!isObject(v) || v.version !== 1 || !isObject(v.areas) || !Array.isArray(v.windows)) {
    return null
  }
  const areas = {} as SavedLayout['areas']
  for (const area of AREAS) {
    const a = v.areas[area]
    const mode = isObject(a) && a.mode === 'tabs' ? 'tabs' : 'column'
    const size = isObject(a) && isNumber(a.size) ? a.size : SIZES[area].initial
    areas[area] = { mode, size }
  }
  const windows: SavedWindow[] = []
  for (const w of v.windows) {
    if (!isObject(w) || (w.kind !== 'entity' && w.kind !== 'tool') || typeof w.id !== 'string') {
      continue
    }
    const dock =
      isObject(w.dock) && AREAS.includes(w.dock.area as AreaId) && isNumber(w.dock.order)
        ? { area: w.dock.area as AreaId, order: w.dock.order }
        : null
    windows.push({
      kind: w.kind,
      id: w.id,
      template: typeof w.template === 'string' ? w.template : w.kind === 'entity' ? 'popup' : '',
      rect: parseRect(w.rect),
      dock,
      collapsed: w.collapsed === true,
      active: w.active === true,
    })
  }
  return { version: 1, areas, windows }
}

/** A view's default layout, as a layout remembered (tools the page lacks are the caller's). */
export function fromViewLayout(layout: ViewLayout): SavedLayout {
  const next: Record<AreaId, number> = { left: 0, right: 0, bottom: 0 }
  const areas = {} as SavedLayout['areas']
  for (const area of AREAS) {
    const a = layout.areas[area]
    areas[area] = { mode: a?.mode ?? 'column', size: a?.size ?? SIZES[area].initial }
  }
  return {
    version: 1,
    areas,
    windows: layout.windows.map((w) => ({
      kind: w.tool ? 'tool' : 'entity',
      id: w.tool ?? w.entity ?? '',
      template: w.tool ? '' : w.template,
      rect: w.rect,
      dock: w.dock ? { area: w.dock, order: next[w.dock]++ } : null,
      collapsed: w.collapsed,
      active: w.active,
    })),
  }
}

/** A layout as a view's default: the windows of each area in their order. */
export function toViewLayout(saved: SavedLayout): ViewLayout {
  const rank = (w: SavedWindow) =>
    w.dock ? AREAS.indexOf(w.dock.area) * 1000 + w.dock.order : AREAS.length * 1000
  const areas: ViewLayout['areas'] = {}
  for (const area of AREAS) {
    areas[area] = { mode: saved.areas[area].mode, size: Math.round(saved.areas[area].size) }
  }
  return {
    areas,
    windows: [...saved.windows]
      .sort((a, b) => rank(a) - rank(b))
      .map((w) => ({
        entity: w.kind === 'entity' ? w.id : null,
        template: w.kind === 'entity' ? w.template : 'popup',
        tool: w.kind === 'tool' ? w.id : null,
        dock: w.dock?.area ?? null,
        rect: w.rect && roundRect(w.rect),
        collapsed: w.collapsed,
        active: w.active,
      })),
  }
}

/** Where this browser keeps a viewer's layout of a view. */
export function layoutKey(viewer: string, view: string): string {
  return `floormesh.layout.${viewer}.${view}`
}

export function loadLayout(key: string): unknown {
  try {
    const stored = localStorage.getItem(key)
    return stored ? (JSON.parse(stored) as unknown) : null
  } catch {
    return null
  }
}

export function storeLayout(key: string, layout: SavedLayout): void {
  try {
    localStorage.setItem(key, JSON.stringify(layout)) // empty too: all closed on purpose
  } catch {
    // private windows and blocked storage: the layout lasts until the page closes
  }
}

const MODE_KEY = 'floormesh.popups'

/** The popup mode this browser prefers (`anchored` when it cannot tell). */
export function preferredMode(): PopupMode {
  try {
    return localStorage.getItem(MODE_KEY) === 'floating' ? 'floating' : 'anchored'
  } catch {
    return 'anchored'
  }
}

export function preferMode(mode: PopupMode): void {
  try {
    localStorage.setItem(MODE_KEY, mode)
  } catch {
    // private windows and blocked storage: the choice lasts until the page closes
  }
}

const AUTO_OPEN_KEY = 'floormesh.auto-open'

/**
 * Whether this browser lets events open popups by themselves (an AGV entering a danger
 * zone, a door forced): yes unless it said otherwise.
 */
export function preferredAutoOpen(): boolean {
  try {
    return localStorage.getItem(AUTO_OPEN_KEY) !== 'off'
  } catch {
    return true
  }
}

export function preferAutoOpen(on: boolean): void {
  try {
    localStorage.setItem(AUTO_OPEN_KEY, on ? 'on' : 'off')
  } catch {
    // private windows and blocked storage: the choice lasts until the page closes
  }
}
