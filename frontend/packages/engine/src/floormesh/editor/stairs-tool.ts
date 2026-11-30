/**
 * The Stairs tool (ADR-0064): stairs, or a ramp, drawn by their walking line, segment by
 * segment, as the Wall tool draws a wall, on the floor they start from. Their steps are
 * worked out as the line is drawn (`stairsLayout`): how many risers, how high and how deep;
 * a ramp's slope (`rampLayout`); or that the line is too short for the floor they climb to.
 *
 * - A click adds a point; `Enter` or a double click ends the stairs (two points or more);
 *   `Backspace` takes the last point back; `Escape` gives them up; `Tab` moves the line
 *   from the stairs' axis to their right edge (they lie to its left), their left edge, and
 *   back.
 * - A length typed (`3,5`, or `3,5<90` turned from the segment before) and `Enter` place
 *   the next point.
 * - Besides what every tool snaps to, the walls' faces as built: stairs drawn by an edge
 *   stand against the wall.
 */

import * as commands from './commands'
import { idPrefix, type EditorItem } from './document'
import { distance, type Pt } from '../../core/editor/geometry'
import { formatLength } from './measure'
import type { OverlayLabel, OverlayModel } from './overlay-model'
import type { SnapResult } from './snap'
import {
  rampLayout,
  RISER_MAX,
  SLOPE_MAX,
  stairsLayout,
  stairsOutline,
  type Ramp,
  type Stairs,
  type StairsSide,
} from './stairs'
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

/** What new stairs or a new ramp are: the tool's panel, which the host keeps. */
export interface StairsSettings {
  kind: 'stairs' | 'ramp'
  width: number
  /** Where the line drawn is: their axis, or their left or right edge. */
  side: StairsSide
  /** The highest riser allowed (`riser_max`). */
  riserMax: number
  /** A ramp's steepest slope (`max_slope`): 8 % for people, a vehicles' ramp its own. */
  maxSlope: number
  /** The floor they reach; `null`: the next floor up. */
  to: string | null
}

export const DEFAULT_STAIRS: StairsSettings = {
  kind: 'stairs',
  width: 1.2,
  side: 'axis',
  riserMax: RISER_MAX,
  maxSlope: SLOPE_MAX,
  to: null,
}

/** How wide a ramp is when it does not say, as the server's `WIDTHS`. */
export const RAMP_WIDTH = 1.5

/** What the stairs or the ramp being drawn come to: how high they climb, and their steps
 * or slope if any. */
export interface StairsDrawn {
  kind: StairsSettings['kind']
  rise: number | null
  stairs: Stairs | null
  ramp: Ramp | null
}

/** Snaps that a face of a wall does not take over: a point is better than a line. */
const KEPT: ReadonlySet<SnapResult['kind']> = new Set(['vertex', 'midpoint', 'intersection'])
const SIDES: readonly StairsSide[] = ['axis', 'left', 'right']

export class StairsTool implements Tool {
  readonly name = 'stairs'
  settings: StairsSettings = { ...DEFAULT_STAIRS }
  private points: Pt[] = []
  private current: SnapResult | null = null
  private side: StairsSide | null = null
  private lastDown = { time: -Infinity, point: [0, 0] as Pt }
  /** A length typed for the next segment, and an angle after `<`: `3,5<90`. */
  private typed = ''

  constructor(private readonly context: ToolContext) {}

  /** The stairs being drawn, up to the pointer: what the panel counts; `null` before. */
  get drawn(): StairsDrawn | null {
    const points = this.withCursor()
    if (points.length < 2) return null
    const rise = this.context.rise?.(this.settings.to) ?? null
    const { kind, width, riserMax, maxSlope } = this.settings
    const side = this.sideNow()
    const stairs =
      rise && kind === 'stairs' ? stairsLayout(points, width, side, rise, riserMax) : null
    const ramp = rise && kind === 'ramp' ? rampLayout(points, width, side, rise, maxSlope) : null
    return { kind, rise, stairs, ramp }
  }

  down(input: ToolInput): boolean {
    const point = this.snap(input).point
    const double =
      input.time - this.lastDown.time < DOUBLE_CLICK_MS &&
      distance(point, this.lastDown.point) <= this.context.tolerance()
    this.lastDown = { time: input.time, point }
    if (double) {
      this.finish()
      return true
    }
    this.place(point)
    return true
  }

  move(input: ToolInput): void {
    this.current = this.snap(input)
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
        const point = typedPoint(this.points, this.typed, this.current?.point)
        if (point) this.place(point)
      } else return false
      return true
    }
    if (key === 'Tab' && this.points.length) {
      const side = this.sideNow()
      this.side = SIDES[(SIDES.indexOf(side) + 1) % SIDES.length]!
      return true
    }
    if (key === 'Enter' && this.points.length) {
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
    this.typed = ''
    this.side = null
  }

  /** The stairs drawn so far, one step to undo, selected; the tool stays for the next. */
  finish(): void {
    const points = this.points
    const side = this.sideNow()
    this.cancel()
    if (points.length < 2) return
    const { kind, width, riserMax, maxSlope, to } = this.settings
    const { document } = this.context
    const ramp = kind === 'ramp'
    const layer = ramp ? 'ramps' : 'stairs'
    const id = document.newId(idPrefix(layer))
    // What they say is only what differs from the generator's defaults.
    const properties = {
      layer,
      generator: ramp ? 'ramp' : 'stairs',
      id,
      ...(width !== (ramp ? RAMP_WIDTH : DEFAULT_STAIRS.width) ? { width } : {}),
      ...(side !== 'axis' ? { side } : {}),
      ...(!ramp && riserMax !== RISER_MAX ? { riser_max: riserMax } : {}),
      ...(ramp && maxSlope !== SLOPE_MAX ? { max_slope: maxSlope } : {}),
      ...(to ? { to } : {}),
    }
    const item: EditorItem = {
      id,
      geometry: { type: 'LineString', coordinates: points as never },
      properties: properties as EditorItem['properties'],
    }
    this.context.history.execute(new commands.Add([item], ramp ? 'Add a ramp' : 'Add stairs'))
    this.context.selection.set([id])
  }

  private place(point: Pt): void {
    const last = this.points[this.points.length - 1]
    this.typed = ''
    if (last && distance(last, point) <= 1e-6) return
    this.points.push(point)
  }

  /** The panel's side, until `Tab` moves the line. */
  private sideNow(): StairsSide {
    return this.side ?? this.settings.side
  }

  private withCursor(): Pt[] {
    const typed = this.typed ? typedPoint(this.points, this.typed, this.current?.point) : null
    const cursor = typed ?? this.current?.point
    return cursor && this.points.length ? [...this.points, cursor] : [...this.points]
  }

  /** What every tool snaps to, else a wall's face within reach: a corner of it first. */
  private snap(input: ToolInput): SnapResult {
    const found = snapped(this.context, input, this.points[this.points.length - 1])
    if (KEPT.has(found.kind) || !this.context.snapping() || input.alt) return found
    const face = onFace(input.point, this.context.wallFaces?.() ?? [], this.context.tolerance())
    return face ? { point: face, kind: 'edge', guides: [] } : found
  }

  overlay(): Partial<OverlayModel> {
    const snap = snapOverlay(this.current)
    if (!this.points.length) return snap
    const points = this.withCursor()
    const lines = [...(snap.lines ?? []), { points, closed: false, style: 'guide' as const }]
    const outline = stairsOutline(points, this.settings.width, this.sideNow())
    if (outline) lines.push({ points: outline, closed: true, style: 'ghost' as const })
    // The segments drawn so far, measured; the one being drawn, with what is typed.
    const labels: OverlayLabel[] = this.points.slice(1).map((b, i) => ({
      at: middle(this.points[i]!, b),
      text: formatLength(distance(this.points[i]!, b)),
    }))
    const last = this.points[this.points.length - 1]!
    const cursor = points[points.length - 1]!
    if (points.length > this.points.length) labels.push(segmentLabel(last, cursor))
    if (this.typed) labels.push({ at: cursor, text: `${this.typed}▏` })
    const count = countLabel(this.drawn)
    if (count) labels.push({ at: cursor, ...count })
    return {
      ...snap,
      lines,
      handles: this.points.map((point) => ({ point, kind: 'vertex' as const })),
      labels,
    }
  }
}

/** What the stairs or the ramp being drawn come to, for the label at the pointer. */
export function countLabel(drawn: StairsDrawn | null): Omit<OverlayLabel, 'at'> | null {
  if (!drawn) return null
  if (drawn.rise === null) return { text: texts().noFloorAbove(), warning: true }
  if (drawn.kind === 'ramp') {
    const ramp = drawn.ramp
    if (!ramp) return { text: texts().noRoomToSlope(), warning: true }
    if (ramp.steep && ramp.length !== null)
      return { text: texts().tooSteep(formatLength(ramp.length)), warning: true }
    const runs = ramp.runs.length
    return { text: texts().slope(percent(ramp.slope), runs) }
  }
  const stairs = drawn.stairs
  if (!stairs) return { text: texts().noRoomForFlight(), warning: true }
  if (stairs.steep && stairs.length !== null)
    return { text: texts().tooSteep(formatLength(stairs.length)), warning: true }
  const cm = (m: number) => tenths(Math.round(m * 1000) / 10)
  return { text: texts().risers(stairs.risers, cm(stairs.riser), cm(stairs.going)) }
}

/** A number to a tenth, its decimal only when it has one: `8`, `8.5`. */
const tenths = (value: number): string => texts().number(value, Number.isInteger(value) ? 0 : 1)

/** A slope in percent, to a tenth. */
export const percent = (slope: number): string => tenths(Math.round(slope * 1000) / 10)

/** The nearest point of the faces within `tolerance` of `point`: a corner first. */
export function onFace(point: Pt, faces: readonly (readonly Pt[])[], tolerance: number): Pt | null {
  let best: Pt | null = null
  let nearest = tolerance
  for (const face of faces)
    for (const corner of face) {
      const away = distance(point, corner)
      if (away <= nearest) [best, nearest] = [corner, away]
    }
  if (best) return best
  for (const face of faces)
    for (let i = 1; i < face.length; i++) {
      const found = closest(point, face[i - 1]!, face[i]!)
      const away = distance(point, found)
      if (away <= nearest) [best, nearest] = [found, away]
    }
  return best
}

function closest(p: Pt, a: Pt, b: Pt): Pt {
  const [dx, dy] = [b[0] - a[0], b[1] - a[1]]
  const squared = dx * dx + dy * dy
  const t = squared > 0 ? ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / squared : 0
  const k = Math.max(0, Math.min(1, t))
  return [a[0] + dx * k, a[1] + dy * k]
}

const middle = (a: Pt, b: Pt): Pt => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
