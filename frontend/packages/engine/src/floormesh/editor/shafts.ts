/**
 * Elevators' shafts in the editor (ADR-0064), as the build's `floormesh.mapping.verticals`
 * makes them: their walls inside their outline on every floor they join, `wall` thick, and
 * on every floor they serve a landing door, two leaves sliding apart in the middle of the
 * side it says, its sides numbered from the outline's first point. Which side is a floor's:
 * `door` for every floor, `doors` for the floors that differ (`"F1:2, F2:none"`).
 */
import type { Primitive } from '@floormesh/contracts'
import { signedArea, type Pt } from '../../core/editor/geometry'
import { resolveWalls } from './walls'

export const SHAFT_WALL = 0.2
export const DOOR_WIDTH = 0.9
export const DOOR_HEIGHT = 2.1
const SHAFT_STYLE = { fill: '#a9a59d', stroke: null, stroke_width: null, opacity: 1, pattern: null }
const DOOR_STYLE = {
  fill: '#c9ccd1',
  stroke: '#5d6773',
  stroke_width: null,
  opacity: 1,
  pattern: null,
}

/** What `doors` says, floor by floor: a side's number or `none`. */
export function doorsOf(value: unknown): Map<string, string> {
  const items =
    typeof value === 'string'
      ? value.split(',')
      : Array.isArray(value)
        ? value.map((item) => String(item))
        : []
  const found = new Map<string, string>()
  for (const item of items) {
    const at = item.indexOf(':')
    if (at < 0) continue
    const floor = item.slice(0, at).trim()
    if (floor && !found.has(floor)) found.set(floor, item.slice(at + 1).trim())
  }
  return found
}

/** `doors` as a sketch keeps it, text; `undefined` when no floor differs. */
export function doorsText(doors: ReadonlyMap<string, string>): string | undefined {
  const text = [...doors].map(([floor, side]) => `${floor}:${side}`).join(', ')
  return text || undefined
}

/** The floors an elevator says it serves (`serves`, text or a list); none: all it joins. */
export function servesOf(value: unknown): string[] {
  const listed =
    typeof value === 'string'
      ? value.split(',')
      : Array.isArray(value)
        ? value.map((item) => String(item))
        : []
  return listed.map((floor) => floor.trim()).filter(Boolean)
}

/** The side of a shaft of `sides` sides its door is on, on `floor`; `null`: no door. A side
 * it does not have is side 0, as the build says. */
export function doorSide(
  said: Readonly<Record<string, unknown>>,
  floor: string,
  sides: number,
): number | null {
  const value: unknown = doorsOf(said.doors).get(floor) ?? said.door ?? 0
  if (value === null || value === false || (typeof value === 'string' && value.trim() === 'none'))
    return null
  const side =
    typeof value === 'number'
      ? Math.trunc(value)
      : typeof value === 'string' && /^\d+$/.test(value.trim())
        ? Number(value.trim())
        : -1
  return side >= 0 && side < sides ? side : 0
}

/**
 * A shaft's walls and, where it serves `floor`, its landing door, as the build makes them on
 * the floor it is drawn on: `corners` its outline as drawn, open.
 */
export function shaftParts(
  id: string,
  layer: string,
  said: Readonly<Record<string, unknown>>,
  corners: readonly Pt[],
  floor: string,
  storey: number,
): Primitive[] {
  if (corners.length < 3) return []
  const given = Number(said.wall)
  const thickness = Number.isFinite(given) && given > 0 ? given : SHAFT_WALL
  const inside = signedArea(corners) > 0 ? 1 : -1
  const parts: Primitive[] = []
  const base = { floor, layer, tags: [] }
  if (said.walls !== false) {
    const runs = resolveWalls([
      {
        key: 'shaft',
        points: corners,
        thickness,
        side: inside > 0 ? 'left' : 'right',
        closed: true,
        top: storey,
      },
    ]).get('shaft')!
    runs.forEach((run, n) =>
      parts.push({
        ...base,
        id: n === 0 ? `${id}:shaft` : `${id}:shaft:r${n + 1}`,
        kind: 'wall',
        type: 'extrusion',
        shape: run.ring as never,
        holes: [],
        base_z: 0,
        height: run.top,
        style: SHAFT_STYLE,
        draw_order: 30,
        properties: { thickness, side: 'inside', wall: `${id}:shaft`, elevator: id },
      }),
    )
  }
  const served = servesOf(said.serves)
  if (served.length >= 2 && !served.includes(floor)) return parts
  const side = doorSide(said, floor, corners.length)
  if (side === null) return parts
  const [a, b] = [corners[side]!, corners[(side + 1) % corners.length]!]
  const length = Math.hypot(b[0] - a[0], b[1] - a[1])
  if (length <= 0) return parts
  // Seen from the landing, left to right: its front is outside the shaft.
  const [ux, uy] = [((b[0] - a[0]) / length) * inside, ((b[1] - a[1]) / length) * inside]
  const room = length - 2 * thickness
  const asked = Number(said.door_width)
  const wanted = Number.isFinite(asked) ? asked : DOOR_WIDTH
  const width = wanted > 0 && wanted <= room ? wanted : Math.max(Math.min(DOOR_WIDTH, room), 0.3)
  const high = Number(said.door_height)
  const middle: Pt = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
  parts.push({
    ...base,
    id: `${id}:door:${floor}`,
    kind: 'door',
    type: 'opening',
    // On its walls' axis, half their thickness in: to the left of the front's direction.
    center: [middle[0] - (uy * thickness) / 2, middle[1] + (ux * thickness) / 2] as never,
    theta: Math.atan2(uy, ux),
    width,
    depth: Math.max(0.6, thickness * 3),
    sill: 0,
    head: Number.isFinite(high) && high > 0 ? high : DOOR_HEIGHT,
    motion: 'slide',
    leaves: 2,
    hinge: 'left',
    leaf: 0.04,
    panels: 1,
    columns: 1,
    rows: 1,
    sources: [],
    timeout: 30,
    style: DOOR_STYLE,
    draw_order: 32,
    properties: { elevator: id, landing: floor },
  })
  return parts
}

/** Where each side of an outline is, to number it: its middle, a little outside. */
export function sideMarks(corners: readonly Pt[], away: number): Pt[] {
  const outward = signedArea(corners) > 0 ? -1 : 1 // right of a counter-clockwise ring
  return corners.map((a, i) => {
    const b = corners[(i + 1) % corners.length]!
    const length = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1
    const [nx, ny] = [-(b[1] - a[1]) / length, (b[0] - a[0]) / length] // its left
    return [(a[0] + b[0]) / 2 + nx * away * outward, (a[1] + b[1]) / 2 + ny * away * outward]
  })
}
