/**
 * What is under the pointer: vertices and edges of a shape, and whole items.
 *
 * Tolerances are in metres (the host converts from pixels with the zoom). Of
 * several items under the pointer (inside, or within the tolerance of their
 * outline), points win, then the smallest shape: lines count as no area, so a
 * wall or a zone is picked before the floor around it, even when the pointer
 * is just outside the zone's outline, or inside a wall only a few pixels thick.
 */

import type { EditorDocument, EditorItem } from './document'
import {
  closestOnSegment,
  distance,
  inRect,
  pointInPolygon,
  polygonArea,
  segmentTouchesRect,
  type Pt,
  type Rect,
} from '../../core/editor/geometry'
import { edges, ringsOf, vertices, type VertexPath } from './shapes'
import { curvedGeometry } from './arcs'

export interface ItemHit {
  id: string
  /** `body`: inside an area; `edge`: on a line or an outline; `point`: on a point. */
  part: 'point' | 'edge' | 'body'
  distance: number
}

export interface HitOptions {
  /** Half-size of a point's footprint (fixtures), metres; the tolerance by default. */
  pointRadius?: (item: EditorItem) => number
  /** Items that cannot be picked (locked or hidden layers). */
  skip?: (item: EditorItem) => boolean
}

/** What hit-testing reads: items in drawing order (the sketch, or read-only drawings). */
export type ItemSource = Pick<EditorDocument, 'ids' | 'get'>

export function hitItem(
  document: ItemSource,
  p: Pt,
  tolerance: number,
  options: HitOptions = {},
): ItemHit | null {
  let best: { hit: ItemHit; rank: number; score: number; order: number } | null = null
  const ids = document.ids()
  for (let order = ids.length - 1; order >= 0; order--) {
    const item = document.get(ids[order]!)
    if (!item || options.skip?.(item)) continue
    const found = hitOne(item, p, tolerance, options)
    if (!found) continue
    const rank = found.hit.part === 'point' ? 0 : 1
    if (
      !best ||
      rank < best.rank ||
      (rank === best.rank && found.score < best.score - 1e-9) // ties: the one on top
    ) {
      best = { hit: found.hit, rank, score: found.score, order }
    }
  }
  return best?.hit ?? null
}

function hitOne(
  item: EditorItem,
  p: Pt,
  tolerance: number,
  options: HitOptions,
): { hit: ItemHit; score: number } | null {
  const geometry = item.geometry
  if (geometry.type === 'Point') {
    const d = distance(p, [geometry.coordinates[0], geometry.coordinates[1]])
    const radius = Math.max(tolerance, options.pointRadius?.(item) ?? 0)
    return d <= radius ? { hit: { id: item.id, part: 'point', distance: d }, score: d } : null
  }
  let nearest = Infinity
  const drawn = curvedGeometry(item) // a wall's arcs as chords
  for (const edge of edges(drawn)) {
    nearest = Math.min(nearest, closestOnSegment(p, edge.a, edge.b).distance)
  }
  const rings = drawn.type === 'Polygon' ? ringsOf(drawn) : null
  const area = rings ? polygonArea(rings) : 0
  // The distance only separates shapes of the same size (parallel lines).
  const score = area + Math.min(nearest, tolerance) * 1e-3
  if (nearest <= tolerance) {
    return { hit: { id: item.id, part: 'edge', distance: nearest }, score }
  }
  if (rings && pointInPolygon(p, rings)) {
    return { hit: { id: item.id, part: 'body', distance: 0 }, score }
  }
  return null
}

/** The vertex of `item` within `tolerance` of `p`, closest first. */
export function hitVertex(
  item: EditorItem,
  p: Pt,
  tolerance: number,
): { path: VertexPath; point: Pt } | null {
  let best: { path: VertexPath; point: Pt; d: number } | null = null
  for (const vertex of vertices(item.geometry)) {
    const d = distance(p, vertex.point)
    if (d <= tolerance && (!best || d < best.d)) best = { ...vertex, d }
  }
  return best ? { path: best.path, point: best.point } : null
}

/**
 * Items in a selection box. `contain` (dragging left to right in CAD programs)
 * wants every vertex inside; `touch` any part.
 */
export function itemsInRect(
  document: ItemSource,
  rect: Rect,
  mode: 'contain' | 'touch',
  options: HitOptions = {},
): string[] {
  return document.ids().filter((id) => {
    const item = document.get(id)
    if (!item || options.skip?.(item)) return false
    const points = vertices(item.geometry).map((v) => v.point)
    if (mode === 'contain') return points.every((point) => inRect(point, rect))
    if (points.some((point) => inRect(point, rect))) return true
    if (edges(item.geometry).some((edge) => segmentTouchesRect(edge.a, edge.b, rect))) return true
    // The box may lie entirely inside an area.
    return (
      item.geometry.type === 'Polygon' &&
      pointInPolygon([rect.minX, rect.minY], ringsOf(item.geometry))
    )
  })
}
