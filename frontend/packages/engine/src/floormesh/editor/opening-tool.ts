/**
 * The Opening tool (`D`, ADR-0062): doors, gates and windows placed on walls with a click.
 *
 * Its bar says what (a door, a gate, a sectional door, a window) and how wide (its kind's
 * standard widths). Over a wall's straight segment, the opening follows the pointer along
 * the wall's axis, within the segment, with its distances from the segment's corners; it
 * opens towards the side of the wall the pointer is on (`Tab` turns it), hinged on the left
 * (`H`: on the right). A distance typed is from the nearer corner to the nearer jamb; `Enter`
 * or a click places it, naming its wall in `wall`. In 3D (iteration 19) it follows the wall
 * face the pointer is over, whatever the height there.
 */

import type { WallType } from '@floormesh/contracts'
import { closestOnSegment, signedArea, type Pt } from '../../core/editor/geometry'
import { bulgesOf } from './arcs'
import { Add } from './commands'
import { isWall, segmentsOf } from './dimensions'
import { idPrefix, type EditorItem } from './document'
import type { OpeningGenerator } from './hosting'
import { formatLength } from './measure'
import type { OverlayLabel, OverlayLine, OverlayModel } from './overlay-model'
import type { Tool, ToolContext, ToolInput } from './tools'

export interface OpeningSettings {
  generator: OpeningGenerator
  /** Metres from jamb to jamb. */
  width: number
}

export const DEFAULT_OPENING: OpeningSettings = { generator: 'door', width: 0.9 }

/** Metres of wall an opening's cut spans by default (`depth`): thicker walls get more. */
const DEPTH = 0.6

/** Where the opening would go: on a wall's segment, on its axis. */
interface Spot {
  wall: EditorItem
  /** The segment's ends moved onto the wall's axis. */
  a: Pt
  b: Pt
  length: number
  /** Metres from the segment's start to the opening's middle. */
  along: number
  /** The side of the wall the pointer is on, along the segment: where it opens. */
  front: 'left' | 'right'
  thickness: number
}

export class OpeningTool implements Tool {
  readonly name = 'opening'
  settings: OpeningSettings = { ...DEFAULT_OPENING }
  /** The map's kinds of walls, for a wall's thickness. */
  types: ReadonlyMap<string, WallType> = new Map()
  private spot: Spot | null = null
  private flipped = false
  private hinge: 'left' | 'right' = 'left'
  /** A distance typed from the nearer corner to the nearer jamb. */
  private typed = ''

  constructor(private readonly context: ToolContext) {}

  down(input: ToolInput): boolean {
    this.spot = this.find(this.pointOf(input))
    if (!this.spot) return false
    this.place(this.spot)
    return true
  }

  move(input: ToolInput): void {
    if (!this.typed) this.spot = this.find(this.pointOf(input))
  }

  /** The wall the opening would go on, if any. */
  get target(): string | null {
    return (this.typed ? this.typedSpot() : this.spot)?.wall.id ?? null
  }

  up(): void {}

  key(key: string): boolean {
    if (this.spot && /^[0-9.,]$/.test(key)) {
      this.typed += key
      return true
    }
    if (this.typed) {
      if (key === 'Backspace') this.typed = this.typed.slice(0, -1)
      else if (key === 'Escape') this.typed = ''
      else if (key === 'Enter') {
        const at = this.typedSpot()
        if (at) this.place(at)
        this.typed = ''
      } else return false
      return true
    }
    if (key === 'Tab' && this.spot) {
      this.flipped = !this.flipped
      return true
    }
    if (key === 'h' || key === 'H') {
      this.hinge = this.hinge === 'left' ? 'right' : 'left'
      return true
    }
    return false
  }

  cancel(): void {
    this.spot = null
    this.typed = ''
  }

  overlay(): Partial<OverlayModel> {
    const spot = this.typed ? this.typedSpot() : this.spot
    if (!spot) return {}
    const [a, b] = this.jambs(spot)
    const ux = (spot.b[0] - spot.a[0]) / spot.length
    const uy = (spot.b[1] - spot.a[1]) / spot.length
    const half = Math.max(spot.thickness, 0.1) / 2
    const across = (p: Pt, k: number): Pt => [p[0] - uy * half * k, p[1] + ux * half * k]
    const lines: OverlayLine[] = [
      {
        points: [across(a, 1), across(b, 1), across(b, -1), across(a, -1)],
        closed: true,
        style: 'drawing',
      },
    ]
    // Where it opens: a tick from its middle towards its front.
    const middle: Pt = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
    const towards = (spot.front === 'left') !== this.flipped ? 1 : -1
    lines.push({ points: [middle, across(middle, towards * 3)], closed: false, style: 'guide' })
    const width = this.settings.width
    const before = spot.along - width / 2
    const after = spot.length - spot.along - width / 2
    const at = (t: number): Pt => [spot.a[0] + ux * t, spot.a[1] + uy * t]
    const labels: OverlayLabel[] = [
      { at: at(before / 2), text: formatLength(before) },
      { at: at(spot.length - after / 2), text: formatLength(after) },
    ]
    if (this.typed) labels.push({ at: middle, text: `${this.typed}▏` })
    return { lines, labels }
  }

  /** Where the pointer is in plan: in 3D over a wall, the point of its face it is on (not
   * the floor's, behind the wall); else on the floor. */
  private pointOf(input: ToolInput): Pt {
    const hit = input.hit ? this.context.document.get(input.hit) : undefined
    return hit && isWall(hit) && input.hitPoint
      ? [input.hitPoint[0], input.hitPoint[1]]
      : input.point
  }

  /** The wall's straight segment nearest the pointer, on the wall's body. */
  private find(point: Pt): Spot | null {
    const { context } = this
    const width = this.settings.width
    let best: (Spot & { d: number }) | null = null
    for (const id of context.document.ids()) {
      const wall = context.document.get(id)!
      if (!isWall(wall) || context.locked(wall) || wall.geometry.type === 'Point') continue
      const thickness = this.thicknessOf(wall)
      const shift = this.axisShift(wall, thickness)
      const bulges = bulgesOf(wall)
      segmentsOf(wall).forEach((segment, index) => {
        if (bulges && bulges[index] !== 0) return // openings go on straight segments
        const length = Math.hypot(segment.b[0] - segment.a[0], segment.b[1] - segment.a[1])
        if (length < width) return
        const ux = (segment.b[0] - segment.a[0]) / length
        const uy = (segment.b[1] - segment.a[1]) / length
        const a: Pt = [segment.a[0] - uy * shift, segment.a[1] + ux * shift]
        const b: Pt = [segment.b[0] - uy * shift, segment.b[1] + ux * shift]
        const near = closestOnSegment(point, a, b)
        if (near.distance > thickness / 2 + context.tolerance()) return
        if (best && near.distance >= best.d) return
        const side = ux * (point[1] - a[1]) - uy * (point[0] - a[0])
        const along = Math.min(Math.max(near.t * length, width / 2), length - width / 2)
        best = {
          wall,
          a,
          b,
          length,
          along,
          front: side > 0 ? 'left' : 'right',
          thickness,
          d: near.distance,
        }
      })
    }
    return best
  }

  /** The spot the typed distance says: from the nearer corner to the nearer jamb. */
  private typedSpot(): Spot | null {
    const spot = this.spot
    const distance = Number(this.typed.replace(',', '.'))
    if (!spot || !Number.isFinite(distance) || this.typed === '') return spot
    const width = this.settings.width
    const fromStart = spot.along <= spot.length / 2
    const along = fromStart ? distance + width / 2 : spot.length - distance - width / 2
    return { ...spot, along: Math.min(Math.max(along, width / 2), spot.length - width / 2) }
  }

  /** Its jambs, from left to right seen from its front. */
  private jambs(spot: Spot): [Pt, Pt] {
    const ux = (spot.b[0] - spot.a[0]) / spot.length
    const uy = (spot.b[1] - spot.a[1]) / spot.length
    // Its front is on the right of its line: running the segment's way, it opens to its right.
    const front = this.flipped ? (spot.front === 'left' ? 'right' : 'left') : spot.front
    const sign = front === 'right' ? 1 : -1
    const half = this.settings.width / 2
    const mx = spot.a[0] + ux * spot.along
    const my = spot.a[1] + uy * spot.along
    return [
      [round(mx - ux * half * sign), round(my - uy * half * sign)],
      [round(mx + ux * half * sign), round(my + uy * half * sign)],
    ]
  }

  private place(spot: Spot): void {
    const { document, history } = this.context
    const id = document.newId(idPrefix('openings'))
    const properties = {
      id,
      layer: 'openings',
      generator: this.settings.generator,
      wall: spot.wall.id,
      ...(this.hinge === 'right' ? { hinge: 'right' } : {}),
      ...(spot.thickness > DEPTH - 0.05 ? { depth: round(spot.thickness + 0.05) } : {}),
    } as EditorItem['properties']
    const [a, b] = this.jambs(spot)
    history.execute(
      new Add(
        [{ id, geometry: { type: 'LineString', coordinates: [a, b] as never }, properties }],
        'Add opening',
      ),
    )
  }

  private thicknessOf(wall: EditorItem): number {
    const p = wall.properties
    const type = typeof p.type === 'string' ? this.types.get(p.type) : undefined
    const own = Number(p.thickness)
    return Number.isFinite(own) && own > 0 ? own : (type?.thickness ?? 0.2)
  }

  /** How far the wall's axis is from its line, to the left (its `side`). */
  private axisShift(wall: EditorItem, thickness: number): number {
    const side = wall.properties.side
    if (wall.geometry.type === 'Polygon') {
      const ring = wall.geometry.coordinates[0]!.map((p): Pt => [p[0]!, p[1]!])
      const inward = Math.sign(signedArea(ring)) * (thickness / 2)
      return side === 'inside' ? inward : side === 'outside' ? -inward : 0
    }
    return side === 'left' ? thickness / 2 : side === 'right' ? -thickness / 2 : 0
  }
}

const round = (n: number) => Math.round(n * 1e4) / 1e4 + 0
