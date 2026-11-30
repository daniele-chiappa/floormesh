/**
 * Editor tools: small state machines fed with pointer positions in site
 * metres. They execute commands on the history and describe what to show
 * while they work (ghost shapes, a selection box, snap guides, measures).
 */

import type { SketchGeometry } from '@floormesh/contracts'
import * as commands from './commands'
import type { History } from './commands'
import { idPrefix, type EditorDocument, type EditorItem } from './document'
import {
  boundsOf,
  distance,
  heading,
  midpoint,
  pathLength,
  polygonArea,
  rectFrom,
  type Pt,
  type Rect,
} from '../../core/editor/geometry'
import { hitItem, hitVertex, itemsInRect } from './hittest'
import { mountOn, mountProperties, type Surface } from '../../core/editor/mount'
import { formatAngle, formatArea, formatLength } from './measure'
import type { OverlayLabel, OverlayLine, OverlayModel } from './overlay-model'
import type { Selection } from '../../core/editor/selection'
import { centroid, vertices, type VertexPath } from './shapes'
import type { Snapper, SnapResult } from './snap'
import { bulgeThrough, bulgesOf, curvedGeometry, itemMidpoints } from './arcs'
import { isWall, segmentsOf } from './dimensions'
import { attachedTo, cutWall, onHost, withFollowers } from './network'
import { buildingCentre, buildingGroup, buildingOf } from './buildings'
import { hostedBy, hostedOn, isOpening, slid, widened, type Hosted } from './hosting'

export type ToolName =
  | 'select'
  | 'rectangle'
  | 'polygon'
  | 'polyline'
  | 'wall'
  | 'stairs'
  | 'opening'
  | 'point'
  | 'fill'
  | 'measure'
export type DrawKind = 'polygon' | 'line' | 'point'

export interface ToolInput {
  point: Pt
  shift: boolean
  alt: boolean
  /** Ctrl or Cmd. */
  mod: boolean
  /** Milliseconds, for double clicks. */
  time: number
  /**
   * In 3D (ADR-0020): the item the pointer's ray hits first (`null`: none),
   * used instead of hit-testing `point`, which lies on the floor plane.
   */
  hit?: string | null
  /** In 3D: drags from empty space orbit the camera, so the select tool leaves them. */
  orbit?: boolean
  /** In 3D: the surface under the pointer (what is selected aside), for fixtures on walls. */
  surface?: Surface | null
  /** In 3D: where the pointer's ray meets what it hits first (site metres, z above the
   * floor); `null`: nothing. */
  hitPoint?: readonly [number, number, number] | null
}

export interface ToolContext {
  readonly document: EditorDocument
  readonly history: History
  readonly selection: Selection
  readonly snapper: Snapper
  /** Hit and snap tolerance in metres (a few pixels at the current zoom). */
  tolerance(): number
  /** Whether snapping is on (the Alt key turns it off while held). */
  snapping(): boolean
  /** Properties of a new item of this kind on the active layer; `null` if it cannot be drawn. */
  create(kind: DrawKind, geometry: SketchGeometry): Omit<EditorItem, 'id'> | null
  /** Items that cannot be selected or changed (hidden or locked layers). */
  locked(item: EditorItem): boolean
  /** A click that selects nothing in the sketch: pick an element of the drawings, if any. */
  pickDrawing?(point: Pt, tolerance: number, additive: boolean): void
  /** A box that holds no shape of the sketch: pick the elements of the drawings in it. */
  pickDrawingsIn?(rect: Rect, mode: 'contain' | 'touch', additive: boolean): void
  /** A click of the fill tool: the host works out the area around `point`. */
  fill?(point: Pt): void
  /** A wall's height as built: what its segments that say none stand for (iteration 19). */
  wallHeight?(item: EditorItem): number
  /** How high stairs drawn on this floor climb to the floor `to`, else the next one up;
   * `null` when there is none (ADR-0064). */
  rise?(to: string | null): number | null
  /** The walls' faces as built, lines on the plan: what the Stairs tool snaps to too. */
  wallFaces?(): readonly (readonly Pt[])[]
}

export interface Tool {
  readonly name: ToolName
  down(input: ToolInput): boolean
  move(input: ToolInput): void
  up(input: ToolInput): void
  /** `true` if the key was used. */
  key(key: string): boolean
  overlay(): Partial<OverlayModel>
  cancel(): void
}

export const DOUBLE_CLICK_MS = 350
const ROTATE_HANDLE_PX = 24

/** Snap a pointer position, or keep it as it is when snapping is off. */
export function snapped(
  context: ToolContext,
  input: ToolInput,
  anchor?: Pt,
  exclude?: ReadonlySet<string>,
): SnapResult {
  if (!context.snapping() || input.alt) return { point: input.point, kind: 'none', guides: [] }
  const angleStep = input.shift ? 45 : null
  const options = context.snapper.options
  context.snapper.options = { ...options, angleStep }
  try {
    return context.snapper.snap(input.point, { tolerance: context.tolerance(), anchor, exclude })
  } finally {
    context.snapper.options = options
  }
}

export function snapOverlay(result: SnapResult | null): Partial<OverlayModel> {
  if (!result || result.kind === 'none') return {}
  return {
    snap: { point: result.point, kind: result.kind },
    lines: result.guides.map((g) => ({ points: [g.from, g.to], closed: false, style: 'guide' })),
  }
}

/** Add a new item of the active layer and select it; its id, or `null` if it cannot be drawn. */
export function add(
  context: ToolContext,
  kind: DrawKind,
  geometry: SketchGeometry,
  /** Properties of a fixture placed on a surface (height, mount, rotation). */
  mounted?: Record<string, unknown>,
): string | null {
  const created = context.create(kind, geometry)
  if (!created) return null
  const id = context.document.newId(idPrefix(created.properties.layer))
  const extra = created.properties.generator === 'fixture' ? mounted : undefined
  const properties: Record<string, unknown> = { ...created.properties, ...extra, id }
  for (const key of Object.keys(properties)) {
    if (properties[key] === undefined) delete properties[key]
  }
  const item = { ...created, id, properties: properties as EditorItem['properties'] }
  context.history.execute(new commands.Add([item]))
  context.selection.set([id])
  return id
}

/**
 * Where a typed segment from the last of `points` ends: its length (a comma or a point for
 * decimals) towards `toward`, or, after `<`, turned that many degrees from the segment before
 * (left when positive; the first from the drawing's axis). `null` while it means nothing yet.
 */
export function typedPoint(points: readonly Pt[], typed: string, toward?: Pt): Pt | null {
  const last = points[points.length - 1]
  const match = /^(\d+(?:[.,]\d*)?)(?:<(-?\d+(?:[.,]\d*)?))?$/.exec(typed)
  if (!last || !match) return null
  const length = Number(match[1]!.replace(',', '.'))
  if (!(length > 0)) return null
  const before = points[points.length - 2]
  const along = before ? Math.atan2(last[1] - before[1], last[0] - before[0]) : 0
  let heading = along
  if (match[2] !== undefined) {
    heading = along + (Number(match[2].replace(',', '.')) * Math.PI) / 180
  } else if (toward && distance(toward, last) > 1e-9) {
    heading = Math.atan2(toward[1] - last[1], toward[0] - last[0])
  }
  // To a tenth of a millimetre, as converted elements are (`convert.ts`).
  const round = (n: number) => Math.round(n * 1e4) / 1e4 + 0
  return [round(last[0] + Math.cos(heading) * length), round(last[1] + Math.sin(heading) * length)]
}

export function segmentLabel(a: Pt, b: Pt): { at: Pt; text: string } {
  return {
    at: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2],
    text: `${formatLength(distance(a, b))} · ${formatAngle(heading(a, b))}`,
  }
}

/**
 * A move or a turn, the walls and buildings with a corner where it was going with it; not
 * for a selection with a building in it, which moves as one and leaves its neighbours
 * where they are (ADR-0062).
 */
function followed(context: ToolContext, command: commands.Replace | null): commands.Replace | null {
  const { document, selection } = context
  const building = selection.ids.some((id) => document.get(id)?.properties.generator === 'building')
  return building ? command : withFollowers(document, command)
}

// --- select, move, rotate, vertices ------------------------------------------------------------

type Gesture =
  /** `done`: moved by a typed distance, the pointer moves it no more; `slide`: a door or
   * window sliding along its wall (ADR-0062). */
  | {
      type: 'move'
      start: Pt
      last: Pt
      moved: boolean
      done?: boolean
      slide?: { id: string; wall: string; hosted: Hosted }
    }
  | { type: 'bend'; id: string; segment: number }
  | { type: 'vertex'; id: string; path: VertexPath; host?: { id: string; segment: number } }
  | { type: 'rotate'; pivot: Pt; startAngle: number; applied: number }
  | { type: 'box'; start: Pt; end: Pt; additive: boolean; pressed: string | null }

export class SelectTool implements Tool {
  readonly name = 'select'
  private gesture: Gesture | null = null
  private snap: SnapResult | null = null
  private hover: string | null = null
  private key_ = 0
  /** A distance typed while moving the selection, and an angle after `<`: `5,5<90`. */
  private typed = ''

  constructor(private readonly context: ToolContext) {}

  down(input: ToolInput): boolean {
    const { context } = this
    const tolerance = context.tolerance()
    const ids = context.selection.ids
    const single = ids.length === 1 ? context.document.get(ids[0]!) : undefined
    this.key_++
    // Handles of the selected shape come first.
    const rotate = this.rotateHandle()
    if (rotate && distance(input.point, rotate.handle) <= tolerance * 1.5) {
      this.gesture = {
        type: 'rotate',
        pivot: rotate.pivot,
        startAngle: heading(rotate.pivot, input.point),
        applied: 0,
      }
      return true
    }
    if (single && !context.locked(single)) {
      const vertex = hitVertex(single, input.point, tolerance)
      if (vertex) {
        if (input.alt) {
          const own = context.wallHeight?.(single)
          context.history.execute(
            commands.removeVertex(context.document, single.id, vertex.path, own),
          )
          return true
        }
        this.gesture = {
          type: 'vertex',
          id: single.id,
          path: vertex.path,
          host: this.hostOf(single, vertex.path),
        }
        return true
      }
      // An opening's line has no middle to bend or split: it is its jambs.
      const midpoint = isOpening(single) ? null : this.midpointAt(single, input.point, tolerance)
      if (
        midpoint &&
        input.alt &&
        single.properties.generator === 'wall' &&
        midpoint.segment !== null
      ) {
        // Alt on a wall's segment's middle bends it into an arc, or straightens it back.
        this.gesture = { type: 'bend', id: single.id, segment: midpoint.segment }
        return true
      }
      if (midpoint) {
        context.history.execute(
          commands.insertVertex(context.document, single.id, midpoint.path, midpoint.point),
        )
        this.gesture = { type: 'vertex', id: single.id, path: midpoint.path }
        return true
      }
      if (
        input.alt &&
        isWall(single) &&
        hitItem(context.document, input.point, tolerance)?.id === single.id
      ) {
        // Alt on a wall's line cuts it there in two (ADR-0062).
        const id = context.document.newId(idPrefix(single.properties.layer))
        const cut = cutWall(context.document, single.id, input.point, id)
        if (cut) context.history.execute(cut)
        return true
      }
    }
    const hit = this.hitAt(input, tolerance)
    if (!hit && input.orbit) return false
    // Inside an area that is not selected (the floor, most of the time), a drag draws a
    // selection box and a click selects the area.
    if (hit?.part === 'body' && !context.selection.has(hit.id)) {
      this.gesture = {
        type: 'box',
        start: input.point,
        end: input.point,
        additive: input.shift,
        pressed: hit.id,
      }
      return true
    }
    if (hit) {
      if (input.shift) context.selection.toggle(hit.id)
      else if (!context.selection.has(hit.id)) context.selection.set([hit.id])
      if (context.selection.has(hit.id)) {
        this.gesture = {
          type: 'move',
          start: input.point,
          last: input.point,
          moved: false,
          slide: this.slideOf(),
        }
      }
      return true
    }
    this.gesture = {
      type: 'box',
      start: input.point,
      end: input.point,
      additive: input.shift,
      pressed: null,
    }
    return true
  }

  move(input: ToolInput): void {
    const { context } = this
    const gesture = this.gesture
    if (!gesture) {
      const hit = this.hitAt(input, context.tolerance())
      this.hover = hit?.id ?? null
      this.snap = null
      return
    }
    const merge = `select-${this.key_}`
    switch (gesture.type) {
      case 'move': {
        if (gesture.done) return
        if (!gesture.moved && distance(gesture.start, input.point) < context.tolerance() / 2) return
        gesture.moved = true
        if (this.stickToSurface(input, merge)) break
        // The pointer snaps (Shift: along 45° directions from where the drag began), and the
        // selection follows it.
        this.snap = snapped(context, input, gesture.start, new Set(context.selection.ids))
        const target = this.snap.point
        const slide = gesture.slide
        const host = slide && !input.alt ? context.document.get(slide.wall) : undefined
        const opening = slide ? context.document.get(slide.id) : undefined
        const segment = host ? segmentsOf(host)[slide!.hosted.segment] : undefined
        if (host && opening && segment) {
          // A door or window slides along its wall, within its segment; Alt lets it go.
          const length = distance(segment.a, segment.b) || 1
          const shift =
            ((target[0] - gesture.start[0]) * (segment.b[0] - segment.a[0]) +
              (target[1] - gesture.start[1]) * (segment.b[1] - segment.a[1])) /
            length
          const next = slid(host, opening, slide!.hosted, shift)
          if (next) context.history.execute(new commands.Replace('Move', [opening], [next], merge))
          gesture.last = target
          break
        }
        const dx = target[0] - gesture.last[0]
        const dy = target[1] - gesture.last[1]
        context.history.execute(
          followed(
            context,
            commands.translate(context.document, context.selection.ids, dx, dy, merge),
          ),
        )
        gesture.last = target
        break
      }
      case 'bend': {
        const item = context.document.get(gesture.id)
        const segment = item ? segmentsOf(item)[gesture.segment] : undefined
        if (!item || !segment) break
        const count = segmentsOf(item).length
        const bulges = bulgesOf(item) ?? Array.from({ length: count }, () => 0)
        bulges[gesture.segment] = bulgeThrough(segment.a, input.point, segment.b)
        const patch = { bulges: bulges.some((b) => b !== 0) ? bulges : undefined }
        context.history.execute(
          commands.setProperties(context.document, [gesture.id], patch, merge),
        )
        break
      }
      case 'vertex': {
        this.snap = snapped(context, input, undefined, new Set([gesture.id]))
        const item = context.document.get(gesture.id)
        const wall =
          item && isOpening(item) && typeof item.properties.wall === 'string'
            ? context.document.get(item.properties.wall)
            : undefined
        if (item && wall && item.geometry.type === 'LineString') {
          // A door's or window's jamb: on its wall, at its kind's standard widths (Alt: any).
          const moving = gesture.path.index === 0 ? 0 : 1
          const next = widened(wall, item, moving, this.snap.point, input.alt)
          if (next) context.history.execute(new commands.Replace('Resize', [item], [next], merge))
          break
        }
        // A wall's end at a T slides along the wall it stands on; Alt lets it go.
        const host = gesture.host && !input.alt ? context.document.get(gesture.host.id) : undefined
        const point =
          (host && onHost(host, gesture.host!.segment, this.snap.point)) ?? this.snap.point
        context.history.execute(
          withFollowers(
            context.document,
            commands.setVertex(context.document, gesture.id, gesture.path, point, merge),
          ),
        )
        break
      }
      case 'rotate': {
        let angle = heading(gesture.pivot, input.point) - gesture.startAngle
        angle = ((angle + 540) % 360) - 180
        if (input.shift) angle = Math.round(angle / 15) * 15
        const delta = angle - gesture.applied
        context.history.execute(
          followed(
            context,
            commands.rotate(context.document, context.selection.ids, gesture.pivot, delta, merge),
          ),
        )
        gesture.applied = angle
        break
      }
      case 'box':
        gesture.end = input.point
        break
    }
  }

  up(input: ToolInput): void {
    const gesture = this.gesture
    this.gesture = null
    this.snap = null
    this.typed = ''
    this.context.history.seal()
    if (!gesture) return
    if (gesture.type === 'box') {
      const rect = rectFrom(gesture.start, input.point)
      if (distance(gesture.start, input.point) < this.context.tolerance() / 2) {
        if (gesture.pressed && gesture.additive) this.context.selection.toggle(gesture.pressed)
        else if (gesture.pressed) this.context.selection.set([gesture.pressed])
        else {
          if (!gesture.additive) this.context.selection.clear()
          this.context.pickDrawing?.(input.point, this.context.tolerance(), gesture.additive)
        }
        return
      }
      // Left to right: what is fully inside; right to left: what it touches (as in CAD programs).
      const mode = input.point[0] >= gesture.start[0] ? 'contain' : 'touch'
      const found = itemsInRect(this.context.document, rect, mode, {
        skip: (item) => this.context.locked(item),
      })
      if (!found.length && this.context.pickDrawingsIn) {
        // Nothing of the sketch: the drawings' elements in the box, to convert or hide.
        if (!gesture.additive) this.context.selection.clear()
        this.context.pickDrawingsIn(rect, mode, gesture.additive)
        return
      }
      if (gesture.additive) this.context.selection.add(found)
      else this.context.selection.set(found)
    }
  }

  /**
   * In 3D, a fixture on a wall or a ceiling moves along the surfaces under the
   * pointer, facing away from them; `true` if it did.
   */
  private stickToSurface(input: ToolInput, merge: string): boolean {
    const { context } = this
    const ids = context.selection.ids
    const item = ids.length === 1 ? context.document.get(ids[0]!) : undefined
    const mounted = item?.properties.mount === 'wall' || item?.properties.mount === 'ceiling'
    if (!item || !mounted || item.geometry.type !== 'Point' || !input.surface) return false
    const placement = mountOn(input.surface)
    const command = commands.place(
      context.document,
      item.id,
      placement.point,
      mountProperties(placement),
      merge,
    )
    if (command) context.history.execute(command)
    return true
  }

  /** What the pointer is on: the ray's hit in 3D (always a click on it), the point in 2D. */
  private hitAt(input: ToolInput, tolerance: number): { id: string; part: string } | null {
    const { context } = this
    if (input.hit !== undefined) {
      const item = input.hit ? context.document.get(input.hit) : undefined
      return item && !context.locked(item) ? { id: item.id, part: 'edge' } : null
    }
    return hitItem(context.document, input.point, tolerance, {
      skip: (item) => context.locked(item),
    })
  }

  key(key: string): boolean {
    const { context } = this
    const gesture = this.gesture
    if (gesture?.type === 'move' && gesture.moved && !gesture.done) {
      // A distance typed while dragging: the selection goes that far (ADR-0062).
      if (/^[0-9.,<-]$/.test(key)) {
        this.typed += key
        return true
      }
      if (this.typed) {
        if (key === 'Backspace') this.typed = this.typed.slice(0, -1)
        else if (key === 'Escape') this.typed = ''
        else if (key === 'Enter') this.moveTyped(gesture)
        else return false
        return true
      }
    }
    if (!gesture && (key === 'b' || key === 'B')) return this.selectBuilding()
    if (!gesture && (key === ',' || key === '.') && context.selection.size) {
      // Quarter turns, as in The Sims: `,` to the left, `.` to the right.
      const pivot = this.rotateHandle()?.pivot
      const turn = commands.rotate(
        context.document,
        context.selection.ids,
        pivot ?? [0, 0],
        key === ',' ? 90 : -90,
      )
      if (!pivot || !turn) return false
      context.history.execute(followed(context, turn))
      return true
    }
    if (key === 'Delete' || key === 'Backspace') {
      if (!context.selection.size) return false
      // A wall's doors and windows go with it (ADR-0062).
      const ids = [...context.selection.ids]
      context.history.execute(new commands.Remove([...ids, ...hostedBy(context.document, ids)]))
      context.selection.clear()
      return true
    }
    if (key === 'Escape') {
      if (this.gesture) this.cancel()
      else context.selection.clear()
      return true
    }
    return false
  }

  cancel(): void {
    this.gesture = null
    this.snap = null
    this.typed = ''
    this.context.history.seal()
  }

  /** Where the one selected door or window is on its wall, for it to slide along it. */
  private slideOf(): { id: string; wall: string; hosted: Hosted } | undefined {
    const { document, selection } = this.context
    if (selection.size !== 1) return undefined
    const opening = document.get(selection.ids[0]!)
    const wall =
      typeof opening?.properties.wall === 'string'
        ? document.get(opening.properties.wall)
        : undefined
    const hosted = opening && wall && isOpening(opening) ? hostedOn(opening, wall) : null
    return opening && wall && hosted ? { id: opening.id, wall: wall.id, hosted } : undefined
  }

  /** The building of a selected item, selected whole (ADR-0062); `false` when none. */
  selectBuilding(): boolean {
    const { document, selection } = this.context
    const building = selection.ids.map((id) => buildingOf(document, id)).find((b) => b !== null)
    if (!building) return false
    selection.set(buildingGroup(document, building))
    return true
  }

  /** The selection moved as far as typed from where the drag began: towards the pointer,
   * or after `<` at that angle (degrees, counter-clockwise from the drawing's axis). */
  private moveTyped(gesture: Gesture & { type: 'move' }): void {
    const match = /^(\d+(?:[.,]\d*)?)(?:<(-?\d+(?:[.,]\d*)?))?$/.exec(this.typed)
    if (!match) return
    const length = Number(match[1]!.replace(',', '.'))
    const [sx, sy] = gesture.start
    const [lx, ly] = gesture.last
    const heading =
      match[2] !== undefined
        ? (Number(match[2].replace(',', '.')) * Math.PI) / 180
        : Math.hypot(lx - sx, ly - sy) > 1e-9
          ? Math.atan2(ly - sy, lx - sx)
          : 0
    // To a tenth of a millimetre, as a typed wall: a pointer a hair off the axis moves nothing
    // sideways.
    const tenth = (v: number) => Math.round(v * 1e4) / 1e4 + 0
    const target: Pt = [
      sx + tenth(Math.cos(heading) * length),
      sy + tenth(Math.sin(heading) * length),
    ]
    const { context } = this
    const ids = context.selection.ids
    const merge = `select-${this.key_}`
    context.history.execute(
      followed(
        context,
        commands.translate(context.document, ids, target[0] - lx, target[1] - ly, merge),
      ),
    )
    gesture.last = target
    gesture.done = true
    this.typed = ''
  }

  overlay(): Partial<OverlayModel> {
    const lines: OverlayLine[] = []
    const gesture = this.gesture
    if (gesture?.type === 'box') {
      const r = rectFrom(gesture.start, gesture.end)
      lines.push({
        points: [
          [r.minX, r.minY],
          [r.maxX, r.minY],
          [r.maxX, r.maxY],
          [r.minX, r.maxY],
        ],
        closed: true,
        style: 'box',
      })
    }
    const hover = this.hover ? this.context.document.get(this.hover) : undefined
    if (hover && !this.context.selection.has(hover.id) && !gesture) {
      lines.push(...outline(hover, 'hover'))
    }
    const rotate = this.rotateHandle()
    const snap = snapOverlay(this.snap)
    const typing = gesture?.type === 'move' && this.typed
    return {
      lines: [...lines, ...(snap.lines ?? [])],
      handles: rotate ? [{ point: rotate.handle, kind: 'rotate' }] : [],
      snap: snap.snap ?? null,
      ...(typing ? { labels: [{ at: gesture.last, text: `${this.typed}▏` }] } : {}),
    }
  }

  /** The rotation handle above the selection, and the pivot it turns about. */
  private rotateHandle(): { handle: Pt; pivot: Pt } | null {
    const items = this.context.selection.ids.flatMap((id) => this.context.document.get(id) ?? [])
    if (!items.length || items.some((i) => this.context.locked(i))) return null
    const bounds = boundsOf(items.flatMap((i) => vertices(i.geometry).map((v) => v.point)))
    if (!bounds) return null
    // A building turns about its middle, whatever goes with it (ADR-0062).
    const building = items.find((i) => i.properties.generator === 'building')
    const pivot: Pt =
      (building && buildingCentre(this.context.document, building.id)) ??
      (items.length === 1
        ? centroid(items[0]!.geometry)
        : [(bounds.minX + bounds.maxX) / 2, (bounds.minY + bounds.maxY) / 2])
    const offset = (this.context.tolerance() / 8) * ROTATE_HANDLE_PX
    return { handle: [pivot[0], bounds.maxY + offset], pivot }
  }

  /** The wall a wall's end stands on at a T, when `path` is one of its ends. */
  private hostOf(item: EditorItem, path: VertexPath): { id: string; segment: number } | undefined {
    if (!isWall(item) || item.geometry.type !== 'LineString' || path.ring !== 0) return undefined
    const last = item.geometry.coordinates.length - 1
    if (path.index !== 0 && path.index !== last) return undefined
    for (const id of this.context.document.ids()) {
      const other = this.context.document.get(id)
      if (!other || other.id === item.id) continue
      const found = attachedTo(this.context.document, other).find(
        (a) => a.wall === item.id && a.end === path.index,
      )
      if (found) return { id: other.id, segment: found.segment }
    }
    return undefined
  }

  /** The middle handle of one of `item`'s segments at `p` (an arc's on the arc), and which
   * segment of a wall's line it is (`null` for an inner ring's). */
  private midpointAt(
    item: EditorItem,
    p: Pt,
    tolerance: number,
  ): { path: VertexPath; point: Pt; segment: number | null } | null {
    const handles = itemMidpoints(item)
    let best: { path: VertexPath; point: Pt; segment: number | null; d: number } | null = null
    for (const handle of handles) {
      const d = distance(handle.point, p)
      if (d <= tolerance && (!best || d < best.d)) best = { ...handle, d }
    }
    return best ? { path: best.path, point: best.point, segment: best.segment } : null
  }
}

// --- drawing -----------------------------------------------------------------------------------

export class RectangleTool implements Tool {
  readonly name = 'rectangle'
  private start: Pt | null = null
  private current: SnapResult | null = null
  private pressed = false

  constructor(private readonly context: ToolContext) {}

  down(input: ToolInput): boolean {
    const point = snapped(this.context, input).point
    this.pressed = true
    if (!this.start) this.start = point
    return true
  }

  move(input: ToolInput): void {
    this.current = snapped(this.context, input)
  }

  up(input: ToolInput): void {
    this.pressed = false
    const start = this.start
    if (!start) return
    const end = snapped(this.context, input).point
    // A click sets the first corner; a drag or a second click the opposite one.
    if (Math.abs(end[0] - start[0]) < 1e-6 || Math.abs(end[1] - start[1]) < 1e-6) return
    this.start = null
    add(this.context, 'polygon', rectangle(start, end))
  }

  key(key: string): boolean {
    if (key === 'Escape' && this.start) {
      this.cancel()
      return true
    }
    return false
  }

  cancel(): void {
    this.start = null
    this.pressed = false
  }

  overlay(): Partial<OverlayModel> {
    const snap = snapOverlay(this.current)
    if (!this.start || !this.current) return snap
    const ring = rectangle(this.start, this.current.point).coordinates[0].slice(0, -1) as Pt[]
    const width = Math.abs(this.current.point[0] - this.start[0])
    const height = Math.abs(this.current.point[1] - this.start[1])
    return {
      ...snap,
      lines: [...(snap.lines ?? []), { points: ring, closed: true, style: 'ghost' }],
      labels: [
        {
          at: this.current.point,
          text: `${formatLength(width)} × ${formatLength(height)} · ${formatArea(width * height)}`,
        },
      ],
    }
  }
}

export function rectangle(a: Pt, b: Pt): SketchGeometry & { type: 'Polygon' } {
  const [x0, x1] = [Math.min(a[0], b[0]), Math.max(a[0], b[0])]
  const [y0, y1] = [Math.min(a[1], b[1]), Math.max(a[1], b[1])]
  return {
    type: 'Polygon',
    coordinates: [
      [
        [x0, y0],
        [x1, y0],
        [x1, y1],
        [x0, y1],
        [x0, y0],
      ],
    ],
  }
}

/** Polygons (closed) and polylines (open, e.g. walls): one click per vertex. */
export class PathTool implements Tool {
  private points: Pt[] = []
  private current: SnapResult | null = null
  private lastDown = { time: -Infinity, point: [0, 0] as Pt }

  constructor(
    private readonly context: ToolContext,
    readonly name: 'polygon' | 'polyline',
  ) {}

  private get closed(): boolean {
    return this.name === 'polygon'
  }

  private get minimum(): number {
    return this.closed ? 3 : 2
  }

  down(input: ToolInput): boolean {
    const point = snapped(this.context, input, this.points[this.points.length - 1]).point
    const double =
      input.time - this.lastDown.time < DOUBLE_CLICK_MS &&
      distance(point, this.lastDown.point) <= this.context.tolerance()
    this.lastDown = { time: input.time, point }
    if (double) {
      this.finish()
      return true
    }
    const first = this.points[0]
    if (this.closed && first && this.points.length >= 3) {
      if (distance(point, first) <= this.context.tolerance()) {
        this.finish()
        return true
      }
    }
    const last = this.points[this.points.length - 1]
    if (!last || distance(last, point) > 1e-6) this.points.push(point)
    return true
  }

  move(input: ToolInput): void {
    this.current = snapped(this.context, input, this.points[this.points.length - 1])
  }

  up(): void {}

  key(key: string): boolean {
    if (key === 'Enter') {
      this.finish()
      return true
    }
    if (key === 'Backspace' && this.points.length) {
      this.points.pop()
      return true
    }
    if (key === 'Escape' && this.points.length) {
      this.cancel()
      return true
    }
    return false
  }

  cancel(): void {
    this.points = []
  }

  finish(): void {
    const points = this.points
    this.points = []
    if (points.length < this.minimum) return
    if (this.closed) {
      if (Math.abs(polygonArea([points])) < 1e-9) return
      add(this.context, 'polygon', {
        type: 'Polygon',
        coordinates: [[...points, points[0]!]] as never,
      })
    } else {
      add(this.context, 'line', { type: 'LineString', coordinates: points as never })
    }
  }

  overlay(): Partial<OverlayModel> {
    const snap = snapOverlay(this.current)
    if (!this.points.length) return snap
    const cursor = this.current?.point
    const points = cursor ? [...this.points, cursor] : this.points
    const labels = []
    const last = this.points[this.points.length - 1]!
    if (cursor) labels.push(segmentLabel(last, cursor))
    if (this.closed && points.length >= 3) {
      labels.push({ at: points[0]!, text: formatArea(Math.abs(polygonArea([points]))) })
    }
    return {
      ...snap,
      lines: [
        ...(snap.lines ?? []),
        { points, closed: this.closed && points.length >= 3, style: 'ghost' },
      ],
      handles: this.points.map((point) => ({ point, kind: 'vertex' as const })),
      labels,
    }
  }
}

// --- measure -----------------------------------------------------------------------------

/**
 * Distances and areas, drawn nowhere (iteration 15): click points, snapped as when drawing.
 * Each segment shows its length, the path its total, and three points or more the area they
 * enclose. A double click or `Enter` ends the measure, which stays shown until a click starts
 * the next; a click on the first point closes it; `Escape` clears it.
 */
export class MeasureTool implements Tool {
  readonly name = 'measure'
  private points: Pt[] = []
  private closed = false
  private done = false
  private current: SnapResult | null = null
  private lastDown = { time: -Infinity, point: [0, 0] as Pt }

  constructor(private readonly context: ToolContext) {}

  down(input: ToolInput): boolean {
    if (this.done) this.cancel()
    const point = snapped(this.context, input, this.points[this.points.length - 1]).point
    const double =
      input.time - this.lastDown.time < DOUBLE_CLICK_MS &&
      distance(point, this.lastDown.point) <= this.context.tolerance()
    this.lastDown = { time: input.time, point }
    if (double) {
      this.done = true
      return true
    }
    const first = this.points[0]
    if (first && this.points.length >= 3 && distance(point, first) <= this.context.tolerance()) {
      this.closed = this.done = true
      return true
    }
    const last = this.points[this.points.length - 1]
    if (!last || distance(last, point) > 1e-6) this.points.push(point)
    return true
  }

  move(input: ToolInput): void {
    this.current = snapped(
      this.context,
      input,
      this.done ? undefined : this.points[this.points.length - 1],
    )
  }

  up(): void {}

  key(key: string): boolean {
    if (key === 'Enter' && this.points.length && !this.done) {
      this.done = true
      return true
    }
    if (key === 'Backspace' && this.points.length && !this.done) {
      this.points.pop()
      return true
    }
    if (key === 'Escape' && this.points.length) {
      this.cancel()
      return true
    }
    return false
  }

  cancel(): void {
    this.points = []
    this.closed = this.done = false
  }

  /** The path measured so far, the pointer's position included while measuring. */
  get path(): { points: Pt[]; closed: boolean } {
    const last = this.points[this.points.length - 1]
    const cursor = this.done || !last ? undefined : this.current?.point
    const moved = cursor && distance(cursor, last!) > 1e-6
    return { points: moved ? [...this.points, cursor] : [...this.points], closed: this.closed }
  }

  overlay(): Partial<OverlayModel> {
    const snap = snapOverlay(this.current)
    const { points, closed } = this.path
    if (points.length < 2) return snap
    const labels: OverlayLabel[] = []
    const ends = closed ? [...points, points[0]!] : points
    for (let i = 1; i < ends.length; i++) {
      const [a, b] = [ends[i - 1]!, ends[i]!]
      // The segment being drawn also gives its direction.
      const drawing = !this.done && i === ends.length - 1
      labels.push(
        drawing ? segmentLabel(a, b) : { at: midpoint(a, b), text: formatLength(distance(a, b)) },
      )
    }
    if (ends.length > 2) {
      labels.push({
        at: points[points.length - 1]!,
        text: `total ${formatLength(pathLength(points, closed))}`,
      })
    }
    if (points.length >= 3) {
      const sum = points.reduce<[number, number]>((s, p) => [s[0] + p[0], s[1] + p[1]], [0, 0])
      labels.push({
        at: [sum[0] / points.length, sum[1] / points.length],
        text: formatArea(Math.abs(polygonArea([points]))),
      })
    }
    return {
      ...snap,
      lines: [...(snap.lines ?? []), { points, closed: points.length >= 3, style: 'guide' }],
      handles: this.points.map((point) => ({ point, kind: 'vertex' as const })),
      labels,
    }
  }
}

export class PointTool implements Tool {
  readonly name = 'point'
  private current: SnapResult | null = null

  constructor(private readonly context: ToolContext) {}

  down(input: ToolInput): boolean {
    // In 3D, a fixture goes on the surface under the pointer (a wall, a ceiling).
    const placement = input.surface ? mountOn(input.surface) : null
    const point = placement?.point ?? snapped(this.context, input).point
    add(
      this.context,
      'point',
      { type: 'Point', coordinates: [point[0], point[1]] },
      placement ? mountProperties(placement) : undefined,
    )
    return true
  }

  move(input: ToolInput): void {
    this.current = snapped(this.context, input)
  }

  up(): void {}

  key(): boolean {
    return false
  }

  cancel(): void {}

  overlay(): Partial<OverlayModel> {
    return snapOverlay(this.current)
  }
}

// --- fill an area -------------------------------------------------------------------------

/**
 * A click inside a space closed by what is drawn around it (iteration 15): the host works
 * the area out, on the server, and shows it with `EditorController.showFill` to be kept.
 */
export class FillTool implements Tool {
  readonly name = 'fill'

  constructor(private readonly context: ToolContext) {}

  down(input: ToolInput): boolean {
    this.context.fill?.(input.point)
    return true
  }

  move(): void {}

  up(): void {}

  key(): boolean {
    return false
  }

  cancel(): void {}

  overlay(): Partial<OverlayModel> {
    return {}
  }
}

/** The outline of an item, as overlay lines. */
export function outline(item: EditorItem, style: OverlayLine['style']): OverlayLine[] {
  const g = curvedGeometry(item) // a wall's arcs as chords
  switch (g.type) {
    case 'Point':
      return []
    case 'LineString':
      return [{ points: g.coordinates.map((p) => [p[0], p[1]] as Pt), closed: false, style }]
    case 'Polygon':
      return g.coordinates.map((ring) => ({
        points: ring.slice(0, -1).map((p) => [p[0], p[1]] as Pt),
        closed: true,
        style,
      }))
  }
}
