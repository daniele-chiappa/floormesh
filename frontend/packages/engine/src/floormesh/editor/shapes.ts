/**
 * Editing a sketch geometry (GeoJSON `Point`, `LineString`, `Polygon`) without
 * mutating it: every function returns a new geometry. Polygon rings stay
 * closed, so moving a ring's first vertex moves its closing copy too.
 */

import type { SketchGeometry, SketchPosition } from '@floormesh/contracts'
import {
  closestOnSegment,
  midpoint,
  openRing,
  rotatePoint,
  type Pt,
} from '../../core/editor/geometry'

/** A vertex: its ring (0 for points and lines, then outline and holes) and index. */
export interface VertexPath {
  ring: number
  index: number
}

export interface Vertex {
  path: VertexPath
  point: Pt
}

export interface Edge {
  /** Inserting a vertex on this edge puts it at `path` (between `a` and `b`). */
  path: VertexPath
  a: Pt
  b: Pt
}

/** Minimum distinct vertices: 2 for a line, 3 for a ring. */
const MIN_LINE = 2
const MIN_RING = 3

type Position = SketchPosition

function pt(position: Position): Pt {
  return [position[0], position[1]]
}

/** Keeps a position's z (fixtures' height) when its x and y change. */
function moved(position: Position, point: Pt): Position {
  return position.length === 3 ? [point[0], point[1], position[2]] : [point[0], point[1]]
}

function rings(geometry: SketchGeometry): Position[][] {
  switch (geometry.type) {
    case 'Point':
      return [[geometry.coordinates]]
    case 'LineString':
      return [geometry.coordinates]
    case 'Polygon':
      return geometry.coordinates
  }
}

function rebuild(geometry: SketchGeometry, next: Position[][]): SketchGeometry {
  switch (geometry.type) {
    case 'Point':
      return { type: 'Point', coordinates: next[0]![0]! }
    case 'LineString':
      return { type: 'LineString', coordinates: next[0] as never }
    case 'Polygon':
      return { type: 'Polygon', coordinates: next.map(close) as never }
  }
}

function close(ring: Position[]): Position[] {
  const open =
    ring.length > 1 && samePoint(ring[0]!, ring[ring.length - 1]!) ? ring.slice(0, -1) : ring
  return [...open, open[0]!]
}

function samePoint(a: Position, b: Position): boolean {
  return a[0] === b[0] && a[1] === b[1]
}

/** Editable vertices (a ring's closing copy is not one). */
export function vertices(geometry: SketchGeometry): Vertex[] {
  return rings(geometry).flatMap((ring, r) =>
    (geometry.type === 'Polygon' ? ring.slice(0, -1) : ring).map((position, index) => ({
      path: { ring: r, index },
      point: pt(position),
    })),
  )
}

/** Segments, with the insertion path of a vertex placed on them. */
export function edges(geometry: SketchGeometry): Edge[] {
  if (geometry.type === 'Point') return []
  return rings(geometry).flatMap((ring, r) => {
    const points = ring.map(pt)
    const result: Edge[] = []
    for (let i = 1; i < points.length; i++) {
      result.push({ path: { ring: r, index: i }, a: points[i - 1]!, b: points[i]! })
    }
    return result
  })
}

/** Points to snap to: vertices and edge midpoints. */
export function midpoints(geometry: SketchGeometry): Pt[] {
  return edges(geometry).map((edge) => midpoint(edge.a, edge.b))
}

export function allPoints(geometry: SketchGeometry): Pt[] {
  return rings(geometry).flatMap((ring) => ring.map(pt))
}

/** To the nanometre: what moves and turns leave of floats (a drag's steps add up to
 * 16.999999999999822, a quarter turn to 6e-17) goes. */
const nano = (v: number) => Math.round(v * 1e9) / 1e9 + 0

export function translate(geometry: SketchGeometry, dx: number, dy: number): SketchGeometry {
  return rebuild(
    geometry,
    rings(geometry).map((ring) => ring.map((p) => moved(p, [nano(p[0] + dx), nano(p[1] + dy)]))),
  )
}

/** Turned about `pivot`, to the nanometre. */
export function rotate(geometry: SketchGeometry, pivot: Pt, radians: number): SketchGeometry {
  return rebuild(
    geometry,
    rings(geometry).map((ring) =>
      ring.map((p) => {
        const [x, y] = rotatePoint(pt(p), pivot, radians)
        return moved(p, [nano(x), nano(y)])
      }),
    ),
  )
}

export function setVertex(geometry: SketchGeometry, path: VertexPath, point: Pt): SketchGeometry {
  const next = rings(geometry).map((ring) => [...ring])
  const ring = next[path.ring]
  const position = ring?.[path.index]
  if (!ring || !position) throw new RangeError(`no vertex ${path.ring}/${path.index}`)
  ring[path.index] = moved(position, point)
  if (geometry.type === 'Polygon' && path.index === 0) ring[ring.length - 1] = ring[0]!
  return rebuild(geometry, next)
}

export function insertVertex(
  geometry: SketchGeometry,
  path: VertexPath,
  point: Pt,
): SketchGeometry {
  if (geometry.type === 'Point') throw new RangeError('a point has no edges')
  const next = rings(geometry).map((ring) => [...ring])
  const ring = next[path.ring]
  if (
    !ring ||
    path.index < 1 ||
    path.index >= ring.length + (geometry.type === 'Polygon' ? 0 : 1)
  ) {
    throw new RangeError(`cannot insert at ${path.ring}/${path.index}`)
  }
  ring.splice(path.index, 0, [point[0], point[1]])
  return rebuild(geometry, next)
}

/** `null` if the shape would have too few vertices left. */
export function removeVertex(geometry: SketchGeometry, path: VertexPath): SketchGeometry | null {
  if (geometry.type === 'Point') return null
  const next = rings(geometry).map((ring) => [...ring])
  const ring = next[path.ring]
  if (!ring) return null
  if (geometry.type === 'LineString') {
    if (ring.length <= MIN_LINE) return null
    ring.splice(path.index, 1)
    return rebuild(geometry, next)
  }
  const open = ring.slice(0, -1)
  if (open.length <= MIN_RING) return null
  open.splice(path.index, 1)
  next[path.ring] = [...open, open[0]!]
  return rebuild(geometry, next)
}

/** Where a vertex would go if inserted on the nearest edge within `tolerance`. */
export function nearestEdge(
  geometry: SketchGeometry,
  p: Pt,
  tolerance: number,
): { path: VertexPath; point: Pt; distance: number } | null {
  let best: { path: VertexPath; point: Pt; distance: number } | null = null
  for (const edge of edges(geometry)) {
    const closest = closestOnSegment(p, edge.a, edge.b)
    if (closest.distance <= tolerance && (!best || closest.distance < best.distance)) {
      best = { path: edge.path, point: closest.point, distance: closest.distance }
    }
  }
  return best
}

/** The centre of a geometry's vertices (the default rotation pivot). */
export function centroid(geometry: SketchGeometry): Pt {
  const points =
    geometry.type === 'Polygon' ? openRing(rings(geometry)[0]!.map(pt)) : allPoints(geometry)
  const sum = points.reduce<[number, number]>((s, p) => [s[0] + p[0], s[1] + p[1]], [0, 0])
  return [sum[0] / points.length, sum[1] / points.length]
}

/** Geometry as plain points: `[[x, y]]`, the line, or the rings (closed). */
export function ringsOf(geometry: SketchGeometry): Pt[][] {
  return rings(geometry).map((ring) => ring.map(pt))
}
