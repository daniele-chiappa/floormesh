/**
 * The Wall tool (iteration 18, ADR-0062): walls drawn segment by segment with a thickness,
 * a side of the line (inside, on the axis or outside, chosen before the first point) and
 * a height. Closing a wall round makes a building with its floor, unless the wall lies in
 * one already: then it is that building's. An open wall belongs to the building whose wall
 * it starts or ends on, or meets the walls it touches on its own (`join`).
 *
 * - A click adds a point; `Enter` ends an open wall; a double click, or a click on the
 *   first point, closes one of three points or more; `Backspace` takes the last point
 *   back; `Escape` gives the wall up; `Tab` turns it to the other side of its line.
 * - Without the same thickness all along, each segment's end asks the next one's
 *   (`prompt`, answered by `answer`): a thickness change starts another wall at the point.
 * - Until a wall is closed, which side is its inside is a guess: the way it turns so far,
 *   counter-clockwise while it is straight.
 */

import type { SketchGeometry, WallType } from '@floormesh/contracts'
import * as commands from './commands'
import { idPrefix, type EditorItem } from './document'
import { distance, pointInRing, signedArea, type Pt } from '../../core/editor/geometry'
import { formatLength } from './measure'
import { arcLength, arcMiddle, arcPoints, curved, endTangent, tangentBulge } from './arcs'
import { offsetEach } from './faces'
import type { OverlayLabel, OverlayModel } from './overlay-model'
import type { SnapResult } from './snap'
import {
  DOUBLE_CLICK_MS,
  segmentLabel,
  snapOverlay,
  snapped,
  typedPoint,
  type Tool,
  type ToolContext,
  type ToolInput,
} from './tools'
import { texts } from '../texts'

export type WallSideChoice = 'inside' | 'centre' | 'outside'

/** What a new wall is: the tool's bar, which the host keeps. */
export interface WallSettings {
  thickness: number
  side: WallSideChoice
  /** Metres, or up to the floor above. */
  height: number | 'storey'
  /** One thickness all along; else each segment's end asks the next one's. */
  sameThickness: boolean
  /** The kind of wall (ADR-0062): walls say it, and only what differs from it. */
  type?: string | null
}

export const DEFAULT_WALL: WallSettings = {
  thickness: 0.3,
  side: 'inside',
  height: 'storey',
  sameThickness: true,
  type: 'masonry-30',
}

/** The thickness the next segment is asked for, where the last one ended. */
export interface WallPrompt {
  at: Pt
  thickness: number
}

export class WallTool implements Tool {
  readonly name = 'wall'
  settings: WallSettings = { ...DEFAULT_WALL }
  /** The map's kinds of walls, by id. */
  types: ReadonlyMap<string, WallType> = new Map()
  private points: Pt[] = []
  /** Each segment's thickness: segment `i` runs from point `i` to point `i + 1`. */
  private thicknesses: number[] = []
  private next = DEFAULT_WALL.thickness
  private targets: (string | undefined)[] = []
  private current: SnapResult | null = null
  private flipped = false
  private asking: WallPrompt | null = null
  private lastDown = { time: -Infinity, point: [0, 0] as Pt }
  /** A length typed for the next segment, and an angle after `<`: `5,20<90`. */
  private typed = ''
  /** Each segment's arc (a DXF bulge; 0 straight), as `thicknesses`. */
  private bulges: number[] = []
  /** The next segments are arcs, tangent to the segment before (`A`). */
  private arc = false

  constructor(private readonly context: ToolContext) {}

  /** What the tool asks now: the next segment's thickness, or nothing. */
  get prompt(): WallPrompt | null {
    return this.asking
  }

  /** The next segment's thickness, as the prompt was answered. */
  answer(thickness: number): void {
    if (Number.isFinite(thickness) && thickness > 0) this.next = thickness
    this.asking = null
  }

  down(input: ToolInput): boolean {
    const found = snapped(this.context, input, this.points[this.points.length - 1])
    const point = found.point
    const double =
      input.time - this.lastDown.time < DOUBLE_CLICK_MS &&
      distance(point, this.lastDown.point) <= this.context.tolerance()
    this.lastDown = { time: input.time, point }
    if (double) {
      this.finish(this.points.length >= 3)
      return true
    }
    const first = this.points[0]
    if (first && this.points.length >= 3 && distance(point, first) <= this.context.tolerance()) {
      this.finish(true)
      return true
    }
    this.place(point, found.target)
    return true
  }

  /** The wall's next point, clicked or typed. */
  private place(point: Pt, target?: string, typed = false): void {
    const last = this.points[this.points.length - 1]
    if (last && distance(last, point) <= 1e-6) return
    if (!last) this.next = this.settings.thickness
    if (last) {
      this.thicknesses.push(this.thickness())
      this.bulges.push(typed ? 0 : this.nextBulge(point))
    }
    this.points.push(point)
    this.targets.push(target)
    this.typed = ''
    this.asking =
      last && !this.settings.sameThickness ? { at: point, thickness: this.thickness() } : null
  }

  /** Where the typed segment ends (`typedPoint`); `null` while it means nothing yet. */
  private typedPoint(): Pt | null {
    return typedPoint(this.points, this.typed, this.current?.point)
  }

  move(input: ToolInput): void {
    this.current = snapped(this.context, input, this.points[this.points.length - 1])
  }

  up(): void {}

  key(key: string): boolean {
    if (this.points.length && /^[0-9.,<-]$/.test(key)) {
      this.typed += key
      return true
    }
    if (this.typed) {
      if (key === 'Backspace') this.typed = this.typed.slice(0, -1)
      else if (key === 'Escape') this.typed = ''
      else if (key === 'Enter') {
        const point = this.typedPoint()
        if (point) this.place(point, undefined, true)
      } else return false
      return true
    }
    if (key === 'Enter' && this.points.length) {
      this.finish(false)
      return true
    }
    if ((key === 'a' || key === 'A') && this.points.length) {
      this.arc = !this.arc
      return true
    }
    if (key === 'Tab' && this.points.length) {
      this.flipped = !this.flipped
      return true
    }
    if (key === 'Backspace' && this.points.length) {
      this.points.pop()
      this.targets.pop()
      this.thicknesses.pop()
      this.bulges.pop()
      this.asking = null
      return true
    }
    if (key === 'Escape' && this.points.length) {
      this.cancel()
      return true
    }
    return false
  }

  cancel(): void {
    this.typed = ''
    this.points = []
    this.thicknesses = []
    this.bulges = []
    this.arc = false
    this.targets = []
    this.asking = null
    this.flipped = false
  }

  private thickness(): number {
    return this.settings.sameThickness ? this.settings.thickness : this.next
  }

  /** The arc of a segment from the last point to `point`: tangent to the segment before, in
   * arc mode with a segment before; else straight. */
  private nextBulge(point: Pt): number {
    const n = this.points.length
    if (!this.arc || n < 2) return 0
    const before = this.points[n - 2]!
    const last = this.points[n - 1]!
    return tangentBulge(last, endTangent(before, last, this.bulges[n - 2] ?? 0), point)
  }

  finish(closed: boolean): void {
    const points = this.points
    const thicknesses = closed ? [...this.thicknesses, this.thickness()] : this.thicknesses
    const bulges = closed ? [...this.bulges, this.nextBulge(points[0] ?? [0, 0])] : this.bulges
    const items =
      points.length >= 2 ? this.walls(points, thicknesses, bulges, this.targets, closed) : []
    this.cancel()
    if (!items.length) return
    this.context.history.execute(new commands.Add(items, 'Add walls'))
    const walls = items.filter((i) => i.properties.generator === 'wall').map((i) => i.id)
    this.context.selection.set(walls)
  }

  private walls(
    points: Pt[],
    thicknesses: number[],
    bulges: number[],
    targets: (string | undefined)[],
    closed: boolean,
  ): EditorItem[] {
    const arcs = (some: number[]) => (some.some((b) => b !== 0) ? { bulges: some } : {})
    const { document } = this.context
    const taken = new Set<string>()
    const newId = (prefix: string) => {
      const id = document.newId(prefix, taken)
      taken.add(id)
      return id
    }
    const side = this.resolvedSide()
    let building = this.buildingOf(points, targets, closed)
    const items: EditorItem[] = []
    if (closed && building === null) {
      building = newId('building')
      items.push(this.building(building, points, thicknesses, bulges, side))
    }
    // What the wall's type says, it need not: changing the type changes it.
    const type = this.settings.type ? this.types.get(this.settings.type) : undefined
    const typed = type ? { type: type.id } : {}
    const asType =
      type &&
      (this.settings.height === 'storey'
        ? type.to_storey
        : !type.to_storey && type.height === this.settings.height)
    const height = asType
      ? {}
      : this.settings.height === 'storey'
        ? { to_storey: true }
        : { height: this.settings.height }
    const thick = (t: number) => (type && type.thickness === t ? {} : { thickness: t })
    const belonging = building ? { building } : { join: true }
    const base = { layer: 'walls', generator: 'wall', ...typed, ...height, ...belonging }
    if (closed && thicknesses.every((t) => t === thicknesses[0])) {
      // One thickness round: an outline, whose inside is its own whichever way it was drawn.
      const geometry = { type: 'Polygon', coordinates: [[...points, points[0]!]] } as const
      const sideOf = side === 'centre' ? {} : { side }
      return [
        ...items,
        this.item(newId(idPrefix('walls')), geometry as never, {
          ...base,
          ...thick(thicknesses[0]!),
          ...sideOf,
          ...arcs(bulges),
        }),
      ]
    }
    // Lines, a thickness each: the inside on the left of the way they turn, or as closed.
    const turning = insideLeft(curved(points, bulges, closed))
    const lineSide = side === 'centre' ? null : (side === 'inside') === turning ? 'left' : 'right'
    const ring = closed ? [...points, points[0]!] : points
    let from = 0
    for (let i = 1; i <= thicknesses.length; i++) {
      if (i < thicknesses.length && thicknesses[i] === thicknesses[from]) continue
      items.push(
        this.item(
          newId(idPrefix('walls')),
          { type: 'LineString', coordinates: ring.slice(from, i + 1) as never },
          {
            ...base,
            ...thick(thicknesses[from]!),
            ...(lineSide ? { side: lineSide } : {}),
            ...arcs(bulges.slice(from, i)),
          },
        ),
      )
      from = i
    }
    return items
  }

  /** The bar's side, turned over by `Tab`. */
  private resolvedSide(): WallSideChoice {
    const side = this.settings.side
    if (!this.flipped || side === 'centre') return side
    return side === 'inside' ? 'outside' : 'inside'
  }

  private item(
    id: string,
    geometry: SketchGeometry,
    properties: Record<string, unknown>,
  ): EditorItem {
    return { id, geometry, properties: { ...properties, id } as EditorItem['properties'] }
  }

  /** The building a wall belongs to: the one it lies in, or whose wall it starts or ends on. */
  private buildingOf(
    points: Pt[],
    targets: (string | undefined)[],
    closed: boolean,
  ): string | null {
    const { document } = this.context
    const ends = closed ? targets : [targets[0], targets[targets.length - 1]]
    for (const target of ends) {
      const wall = target ? document.get(target) : undefined
      const building = wall?.properties.building
      if (typeof building === 'string' && building) return building
    }
    const middle = closed ? centreOf(points) : between(points[0]!, points[points.length - 1]!)
    for (const id of document.ids()) {
      const item = document.get(id)
      if (item?.properties.generator !== 'building' || item.geometry.type !== 'Polygon') continue
      const ring = item.geometry.coordinates[0] as unknown as Pt[]
      if (pointInRing(middle, ring)) return id
    }
    return null
  }

  /** A new building: its floor up to the walls' outer face, its name and next number. */
  private building(
    id: string,
    points: Pt[],
    thicknesses: number[],
    bulges: number[],
    side: WallSideChoice,
  ): EditorItem {
    const { document } = this.context
    let number = 0
    for (const other of document.ids()) {
      const item = document.get(other)
      if (item?.properties.generator !== 'building') continue
      const n = Number(item.properties.number)
      if (Number.isFinite(n)) number = Math.max(number, n)
    }
    number += 1
    // How far out of the line the wall's outer face is, segment by segment: outwards is
    // to the right of a counter-clockwise ring.
    const outward = thicknesses.map((t) => (side === 'inside' ? 0 : side === 'centre' ? t / 2 : t))
    const drawn = chords(points, bulges, true, outward)
    const sign = signedArea(drawn.points) > 0 ? -1 : 1
    const face = offsetEach(
      drawn.points,
      drawn.values.map((d) => sign * d),
      true,
    )
    const ring = face.map(([x, y]): Pt => [round(x), round(y)])
    return this.item(
      id,
      { type: 'Polygon', coordinates: [[...ring, ring[0]!]] as never },
      {
        layer: 'buildings',
        generator: 'building',
        number: String(number),
      },
    )
  }

  overlay(): Partial<OverlayModel> {
    const snap = snapOverlay(this.current)
    if (!this.points.length) return snap
    const typed = this.typed ? this.typedPoint() : null
    const cursor = typed ?? this.current?.point
    const points = cursor ? [...this.points, cursor] : this.points
    const thicknesses = cursor ? [...this.thicknesses, this.thickness()] : this.thicknesses
    const bulges = cursor ? [...this.bulges, typed ? 0 : this.nextBulge(cursor)] : this.bulges
    const drawn = chords(points, bulges, false, thicknesses)
    const left = insideLeft(drawn.points)
    const lines = [
      ...(snap.lines ?? []),
      { points: drawn.points, closed: false, style: 'guide' as const },
    ]
    if (points.length >= 2) {
      // The wall's two faces, where they will stand.
      const [toLeft, toRight] = facesOf(drawn.values, this.resolvedSide(), left)
      lines.push(
        { points: offsetEach(drawn.points, toLeft, false), closed: false, style: 'ghost' },
        {
          points: offsetEach(
            drawn.points,
            toRight.map((d) => -d),
            false,
          ),
          closed: false,
          style: 'ghost',
        },
      )
    }
    const last = this.points[this.points.length - 1]!
    // The segments drawn so far, measured; the one being drawn, with what is typed.
    const labels: OverlayLabel[] = this.points.slice(1).map((b, i) => {
      const a = this.points[i]!
      const bulge = this.bulges[i] ?? 0
      return { at: arcMiddle(a, b, bulge), text: formatLength(arcLength(a, b, bulge)) }
    })
    if (cursor) {
      const label = segmentLabel(last, cursor)
      labels.push(this.arc ? { ...label, text: `${label.text} · ${texts().arc()}` } : label)
    }
    if (this.typed) labels.push({ at: cursor ?? last, text: `${this.typed}▏` })
    return {
      ...snap,
      lines,
      handles: this.points.map((point) => ({ point, kind: 'vertex' as const })),
      labels,
    }
  }
}

/** Whether a wall's inside is on the left of its line: the way it turns (counter-clockwise
 * while it is straight), or as it is closed. */
function insideLeft(points: readonly Pt[]): boolean {
  const turning = signedArea(points)
  return Math.abs(turning) < 1e-9 || turning > 0
}

/** A line's points with its arcs as chords, and a value of each segment for each of its
 * chords. */
function chords(
  points: readonly Pt[],
  bulges: readonly number[],
  closed: boolean,
  values: readonly number[],
): { points: Pt[]; values: number[] } {
  const drawn: Pt[] = []
  const each: number[] = []
  const n = points.length
  for (let i = 0; i < (closed ? n : n - 1); i++) {
    const a = points[i]!
    const inner = arcPoints(a, points[(i + 1) % n]!, bulges[i] ?? 0)
    drawn.push(a, ...inner)
    for (let k = 0; k <= inner.length; k++) each.push(values[i] ?? 0)
  }
  if (!closed && n) drawn.push(points[n - 1]!)
  return { points: drawn, values: each }
}

/** How far each segment's left and right faces stand from the line. */
function facesOf(thicknesses: readonly number[], side: WallSideChoice, insideLeft: boolean) {
  const toLeft = thicknesses.map((t) =>
    side === 'centre' ? t / 2 : (side === 'inside') === insideLeft ? t : 0,
  )
  const toRight = thicknesses.map((t, i) => t - toLeft[i]!)
  return [toLeft, toRight] as const
}

function centreOf(points: readonly Pt[]): Pt {
  const x = points.reduce((t, p) => t + p[0], 0) / points.length
  const y = points.reduce((t, p) => t + p[1], 0) / points.length
  return [x, y]
}

const between = (a: Pt, b: Pt): Pt => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
/** To a tenth of a millimetre, as converted elements are (`convert.ts`). */
const round = (n: number) => Math.round(n * 1e4) / 1e4 + 0
