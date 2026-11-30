/**
 * Editing a cable's route in a view (ADR-0021), without UI: its waypoints as an
 * editor document, so that the editor core's commands and history (undo, redo)
 * apply to them, and where a point clicked on the route goes among them.
 */

import {
  History,
  SketchModel,
  type Command,
  type EditorDocument,
  type EditorItem,
} from '@floormesh/engine/editor'
import type { FloorScene, LinkSegment, LiveEntity, Waypoint } from '@floormesh/contracts'

type Pt = [number, number]

/** A cable's waypoints, in order, as points of an editor document. */
export function waypointModel(waypoints: readonly Waypoint[]): SketchModel {
  return SketchModel.from({
    type: 'FeatureCollection',
    features: waypoints.map((w, i) => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [w.at[0], w.at[1]] },
      properties: {
        layer: 'waypoints',
        id: `wp-${i + 1}`,
        z: w.at[2],
        floor: w.floor,
        leg: w.leg,
        tray: w.tray,
      },
    })),
  })
}

/** The waypoints of the document, in its order. */
export function waypointsOf(document: EditorDocument): Waypoint[] {
  return document.ids().map((id) => {
    const item = document.get(id)!
    const [x, y] = item.geometry.coordinates as Pt
    const p = item.properties
    return {
      at: [x, y, Number(p.z ?? 0)],
      floor: (p.floor as string | null | undefined) ?? null,
      leg: (p.leg as Waypoint['leg'] | undefined) ?? 'inherit',
      tray: (p.tray as string | null | undefined) ?? null,
    }
  })
}

/** A new waypoint, put at `index` among the others (the editor core's `Add` puts it last). */
export class InsertAt implements Command {
  readonly label = 'Add a point'

  constructor(
    readonly item: EditorItem,
    readonly index: number,
  ) {}

  apply(document: EditorDocument): void {
    document.insert(this.item, this.index)
  }

  revert(document: EditorDocument): void {
    document.remove(this.item.id)
  }
}

/** The floor of each waypoint: its own, or the one of the point before (end `a` first). */
export function waypointFloors(start: string, waypoints: readonly Waypoint[]): string[] {
  let floor = start
  return waypoints.map((w) => (floor = w.floor ?? floor))
}

/** All the waypoints at once, replaced by others ("follow walls"): one entry in the history. */
export class ReplaceAll implements Command {
  private before: EditorItem[] = []

  constructor(
    readonly items: readonly EditorItem[],
    readonly label = 'Replace the points',
  ) {}

  apply(document: EditorDocument): void {
    this.before = document.ids().map((id) => document.get(id)!)
    for (const item of this.before) document.remove(item.id)
    for (const item of this.items) document.insert(item)
  }

  revert(document: EditorDocument): void {
    for (const item of this.items) document.remove(item.id)
    for (const item of this.before) document.insert(item)
  }
}

/** The height of a route where it passes closest to a point of a floor (0 when it does not). */
export function heightAt(segments: readonly LinkSegment[], floor: string | null, at: Pt): number {
  let best = 0
  let bestDistance = Infinity
  for (const segment of segments) {
    if (floor !== null && segment.floor !== floor) continue
    for (let i = 1; i < segment.points.length; i++) {
      const [a, b] = [segment.points[i - 1]!, segment.points[i]!]
      const [dx, dy] = [b[0] - a[0], b[1] - a[1]]
      const length2 = dx * dx + dy * dy
      const t = length2
        ? Math.max(0, Math.min(1, ((at[0] - a[0]) * dx + (at[1] - a[1]) * dy) / length2))
        : 1 // a riser seen from above: where it arrives
      const distance = Math.hypot(at[0] - (a[0] + t * dx), at[1] - (a[1] + t * dy))
      if (distance < bestDistance - 1e-9) {
        best = a[2] + t * (b[2] - a[2])
        bestDistance = distance
      }
    }
  }
  return best
}

/**
 * A waypoint where the route was clicked, as a command for the history; on
 * `floor` when given (a cable between floors), else on the floor of the point before.
 */
export function addWaypoint(
  history: History,
  a: Pt,
  b: Pt,
  at: Pt,
  z: number,
  floor: string | null = null,
): string {
  const document = history.document
  const points = document.ids().map((id) => document.get(id)!.geometry.coordinates as Pt)
  const id = document.newId('wp-')
  const item: EditorItem = {
    id,
    geometry: { type: 'Point', coordinates: [at[0], at[1]] },
    properties: { layer: 'waypoints', id, z, floor, leg: 'inherit', tray: null },
  }
  history.execute(new InsertAt(item, insertionIndex(a, b, points, at)))
  return id
}

/** Where a point goes among the waypoints: on the leg (a, …waypoints, b) nearest to it. */
export function insertionIndex(a: Pt, b: Pt, waypoints: readonly Pt[], at: Pt): number {
  const stops = [a, ...waypoints, b]
  let best = 0
  let bestDistance = Infinity
  for (let i = 1; i < stops.length; i++) {
    const distance = toSegment(at, stops[i - 1]!, stops[i]!)
    if (distance < bestDistance) {
      best = i - 1
      bestDistance = distance
    }
  }
  return best
}

function toSegment(p: Pt, a: Pt, b: Pt): number {
  const [dx, dy] = [b[0] - a[0], b[1] - a[1]]
  const length2 = dx * dx + dy * dy
  const t = length2
    ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
    : 0
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))
}

/** The ports an entity lists in `attributes.ports` (keys of an object, or a list). */
export function portsOf(entity: LiveEntity | undefined): string[] {
  const ports = entity?.attributes.ports
  if (Array.isArray(ports)) return ports.filter((p): p is string => typeof p === 'string')
  if (ports && typeof ports === 'object') return Object.keys(ports)
  return []
}

/** An id for a new cable between two entities, free among `taken`. */
export function suggestId(a: string, b: string, taken: ReadonlySet<string>): string {
  const base = `${a}-${b}`
    .toLowerCase()
    .replace(/[^a-z0-9._:-]+/g, '-')
    .slice(0, 120)
  if (!taken.has(base)) return base
  for (let n = 2; ; n++) if (!taken.has(`${base}-${n}`)) return `${base}-${n}`
}

/** The volume of the floor (a wall, a rack, a column) at a site point, for "follow walls". */
export function volumeAt(scene: FloorScene | null, x: number, y: number): string | null {
  for (const primitive of scene?.primitives ?? []) {
    if (primitive.type !== 'extrusion' || primitive.kind === 'tray') continue
    if (inside([x, y], primitive.shape as Pt[])) return primitive.id
  }
  return null
}

function inside(p: Pt, ring: readonly Pt[]): boolean {
  let hit = false
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i]!
    const [xj, yj] = ring[j]!
    if (yi > p[1] !== yj > p[1] && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) hit = !hit
  }
  return hit
}
