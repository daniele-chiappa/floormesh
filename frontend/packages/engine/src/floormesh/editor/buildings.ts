/**
 * A building moved as one (ADR-0062): what goes with it, and the move.
 *
 * Its group is the building, what names it in `building` (its walls, rooms and areas
 * outside its walls), the doors and windows its walls host, and what lies wholly inside
 * its outline: racks, locations, fixtures, zones, room separations. What lies across its
 * outline stays, as does another building's. Its neighbours' walls stay where they are:
 * the walls meet again where they still touch. The same as `floormesh.editing.buildings`,
 * checked by shared cases (`contracts/editing/buildings.json`).
 */

import type { Pt } from '../../core/editor/geometry'
import { curvedGeometry } from './arcs'
import * as commands from './commands'
import type { EditorDocument, EditorItem } from './document'
import { allPoints, ringsOf } from './shapes'

/** Metres: a point this close to the outline is on it, so inside. */
const ON_OUTLINE = 1e-6

const isBuilding = (item: EditorItem | undefined): boolean =>
  item?.properties.generator === 'building'

/** The building an item is part of: itself, the one it names, the one its host wall
 * names, or the one it lies wholly in; `null` for none. */
export function buildingOf(
  document: EditorDocument,
  id: string,
  seen = new Set<string>(),
): string | null {
  const item = document.get(id)
  if (!item || seen.has(id)) return null
  seen.add(id)
  if (isBuilding(item)) return item.id
  const named = item.properties.building
  if (typeof named === 'string' && isBuilding(document.get(named))) return named
  const host = item.properties.wall
  if (typeof host === 'string') {
    const hosted = buildingOf(document, host, seen)
    if (hosted) return hosted
  }
  for (const other of document.ids()) {
    const building = document.get(other)
    if (building && isBuilding(building) && whollyIn(item, outlineOf(building))) return other
  }
  return null
}

/** The ids that go with a building, in the document's order (itself first). */
export function buildingGroup(document: EditorDocument, building: string): string[] {
  const own = document.get(building)
  if (!own || !isBuilding(own)) return []
  const outline = outlineOf(own)
  const named = (item: EditorItem): boolean => item.properties.building === building
  const ids = document.ids()
  const walls = new Set(
    ids.filter((id) => {
      const item = document.get(id)!
      return item.properties.generator === 'wall' && named(item)
    }),
  )
  const group = ids.filter((id) => {
    const item = document.get(id)!
    if (id === building || named(item)) return true
    if (isBuilding(item) || typeof item.properties.building === 'string') return false
    const host = item.properties.wall
    if (typeof host === 'string' && walls.has(host)) return true
    return whollyIn(item, outline)
  })
  return [building, ...group.filter((id) => id !== building)]
}

/** The middle of a building's outline's box: what it turns about. */
export function buildingCentre(document: EditorDocument, building: string): Pt | null {
  const own = document.get(building)
  if (!own || !isBuilding(own)) return null
  const points = outlineOf(own)
  if (!points.length) return null
  const xs = points.map((p) => p[0])
  const ys = points.map((p) => p[1])
  return [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2]
}

/** A building and its group turned `degrees` about its centre (counter-clockwise), then
 * moved by `(dx, dy)`, as one step; `null` when nothing moves. */
export function moveBuilding(
  document: EditorDocument,
  building: string,
  dx: number,
  dy: number,
  degrees = 0,
): commands.Command | null {
  const ids = buildingGroup(document, building)
  const centre = buildingCentre(document, building)
  if (!ids.length || !centre) return null
  const steps: commands.Command[] = []
  // Each applied before the next is made: the move starts from the turned building.
  const turned = commands.rotate(document, ids, centre, degrees)
  if (turned) {
    turned.apply(document)
    steps.push(turned)
  }
  const moved = commands.translate(document, ids, dx, dy)
  for (const step of [...steps].reverse()) step.revert(document)
  if (moved) steps.push(moved)
  if (!steps.length) return null
  return steps.length === 1 ? steps[0]! : new commands.Batch('Move building', steps)
}

function outlineOf(building: EditorItem): Pt[] {
  const ring = ringsOf(building.geometry)[0] ?? []
  const [first, last] = [ring[0], ring[ring.length - 1]]
  return ring.length > 1 && first![0] === last![0] && first![1] === last![1]
    ? ring.slice(0, -1)
    : ring
}

/** Whether every point of the item as drawn (a wall's arcs as chords) is in `outline`. */
function whollyIn(item: EditorItem, outline: readonly Pt[]): boolean {
  if (outline.length < 3) return false
  const points = allPoints(curvedGeometry(item))
  return points.length > 0 && points.every((p) => inside([p[0], p[1]], outline))
}

/** Inside the ring, or on it. */
function inside([x, y]: Pt, ring: readonly Pt[]): boolean {
  let within = false
  const n = ring.length
  for (let i = 0; i < n; i++) {
    const [ax, ay] = ring[i]!
    const [bx, by] = ring[(i + n - 1) % n]!
    if (onSegment(x, y, ax, ay, bx, by)) return true
    if (ay > y !== by > y && x < ((bx - ax) * (y - ay)) / (by - ay) + ax) within = !within
  }
  return within
}

function onSegment(px: number, py: number, ax: number, ay: number, bx: number, by: number) {
  const dx = bx - ax
  const dy = by - ay
  const length2 = dx * dx + dy * dy
  const t =
    length2 === 0 ? 0 : Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / length2))
  const ex = px - (ax + t * dx)
  const ey = py - (ay + t * dy)
  return ex * ex + ey * ey <= ON_OUTLINE * ON_OUTLINE
}
