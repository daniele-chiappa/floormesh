/**
 * Dragging entities by hand (ADR-0017), without rendering: where a drag would
 * put the entity, whether the widget allows it there, and the gesture's state.
 *
 * The server decides in the end: these checks only tell the user before they
 * let go (the same rules: floors, zone types, grid). A refused move rolls back.
 */

import type { ResolvedInteraction } from '@floormesh/contracts'
import { texts } from './texts'

export type Point = readonly [number, number]

/** A zone of the floor, as the scene draws it. */
export interface DragZone {
  id: string
  type: string
  /** Outline, then holes; not closed. */
  rings: readonly (readonly Point[])[]
}

export interface Placement {
  x: number
  y: number
  /** Radians, or `null` to keep the entity's heading. */
  theta: number | null
  /** What is wrong with it, or `null` when the server should accept it. */
  problem: string | null
}

export function snapTo(value: number, step: number): number {
  return step > 0 ? Math.round(Math.round(value / step) * step * 1e6) / 1e6 : value
}

function inRing(p: Point, ring: readonly Point[]): boolean {
  let inside = false
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i]!
    const [xj, yj] = ring[j]!
    if (yi > p[1] !== yj > p[1] && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi)
      inside = !inside
  }
  return inside
}

export function zonesAt(p: Point, zones: readonly DragZone[]): DragZone[] {
  return zones.filter((z) => {
    const [outline, ...holes] = z.rings
    return !!outline && inRing(p, outline) && !holes.some((h) => inRing(p, h))
  })
}

/** Where the entity goes for a pointer at `p`, snapped, and whether that is allowed. */
export function place(
  interaction: ResolvedInteraction,
  floor: string,
  p: Point,
  zones: readonly DragZone[],
  theta: number | null = null,
): Placement {
  const x = snapTo(p[0], interaction.snap)
  const y = snapTo(p[1], interaction.snap)
  let problem: string | null = null
  if (interaction.floors.length && !interaction.floors.includes(floor)) {
    problem = texts().onlyOnFloors(interaction.floors)
  } else if (interaction.within.length) {
    const types = new Set(zonesAt([x, y], zones).map((z) => z.type))
    if (!interaction.within.some((t) => types.has(t))) {
      problem = texts().onlyInZones(interaction.within)
    }
  }
  return { x, y, theta: interaction.rotatable ? theta : null, problem }
}

/** Zones a widget may be put in (to highlight them while dragging). */
export function allowedZones(
  interaction: ResolvedInteraction,
  zones: readonly DragZone[],
): DragZone[] {
  return interaction.within.length ? zones.filter((z) => interaction.within.includes(z.type)) : []
}

/** Heading from the entity's centre towards the pointer, in 15° steps with `stepped`. */
export function headingTo(centre: Point, p: Point, stepped = false): number {
  const angle = Math.atan2(p[1] - centre[1], p[0] - centre[0])
  const step = Math.PI / 12
  return stepped ? Math.round(angle / step) * step : angle
}

export type DragMode = 'move' | 'rotate'

/**
 * One drag of one entity. The pointer's offset from the entity's centre is
 * kept, so the entity does not jump under it.
 */
export class DragSession {
  private offset: Point
  current: Placement

  constructor(
    readonly entityId: string,
    readonly interaction: ResolvedInteraction,
    readonly floor: string,
    readonly origin: { x: number; y: number; theta: number | null },
    grab: Point,
    private readonly zones: readonly DragZone[],
    readonly mode: DragMode = 'move',
  ) {
    this.offset = mode === 'move' ? [origin.x - grab[0], origin.y - grab[1]] : [0, 0]
    this.current = { ...origin, problem: null }
  }

  /** The pointer moved to `p` (site metres). */
  update(p: Point, stepped = false): Placement {
    if (this.mode === 'rotate') {
      const theta = headingTo([this.origin.x, this.origin.y], p, stepped)
      this.current = place(
        this.interaction,
        this.floor,
        [this.origin.x, this.origin.y],
        this.zones,
        theta,
      )
    } else {
      const theta = this.current.theta ?? this.origin.theta
      this.current = place(
        this.interaction,
        this.floor,
        [p[0] + this.offset[0], p[1] + this.offset[1]],
        this.zones,
        theta,
      )
    }
    return this.current
  }

  /** Whether the entity actually changed (a click is not a move). */
  get moved(): boolean {
    const c = this.current
    return c.x !== this.origin.x || c.y !== this.origin.y || (c.theta ?? null) !== this.origin.theta
  }
}
