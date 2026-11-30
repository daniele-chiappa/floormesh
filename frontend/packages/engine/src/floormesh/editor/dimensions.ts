/**
 * Walls' dimensions (iteration 18, ADR-0062): each segment's length on the wall's line, and
 * a segment made as long as a number typed: its end moves along it, and the walls and
 * buildings with a corner there follow.
 */

import { Replace } from './commands'
import type { EditorDocument, EditorItem } from './document'
import { distance, type Pt } from '../../core/editor/geometry'
import { formatLength } from './measure'
import { arcLength, arcMiddle, bulgesOf } from './arcs'
import type { OverlayLabel } from './overlay-model'
import { edges, setVertex, vertices, type VertexPath } from './shapes'

/** Points closer than this are one corner (metres). */
const SAME = 1e-6

/** A wall's segment: its ends, and the path of the end that moves. */
export interface Segment {
  a: Pt
  b: Pt
  end: VertexPath
}

export function isWall(item: EditorItem): boolean {
  return item.properties.generator === 'wall' && item.geometry.type !== 'Point'
}

/** The segments of a wall's line (of an outline's outer ring), in the order drawn. */
export function segmentsOf(item: EditorItem): Segment[] {
  const polygon = item.geometry.type === 'Polygon'
  return edges(item.geometry)
    .filter((edge) => edge.path.ring === 0)
    .map((edge) => {
      // A ring's closing vertex is its first.
      const index = polygon && edge.path.index === ringLength(item) - 1 ? 0 : edge.path.index
      return { a: edge.a, b: edge.b, end: { ring: 0, index } }
    })
}

function ringLength(item: EditorItem): number {
  const coordinates = item.geometry.coordinates as unknown as unknown[][]
  return item.geometry.type === 'Polygon' ? coordinates[0]!.length : coordinates.length
}

/** A wall's segments' lengths, at their middles: a click on a straight one asks for another;
 * an arc's is its length along it. */
export function wallDimensions(item: EditorItem): OverlayLabel[] {
  const bulges = bulgesOf(item)
  return segmentsOf(item).map((segment, index) => {
    const bulge = bulges?.[index] ?? 0
    const label: OverlayLabel = {
      at: arcMiddle(segment.a, segment.b, bulge),
      text: formatLength(arcLength(segment.a, segment.b, bulge)),
    }
    return bulge === 0 ? { ...label, dimension: { item: item.id, segment: index } } : label
  })
}

/**
 * Segment `segment` of wall `id` made `length` metres long: its end moves along it, and
 * so do the corners of other walls and of buildings at that end. `null` when there is no
 * such segment, or the length is none.
 */
export function setSegmentLength(
  document: EditorDocument,
  id: string,
  segment: number,
  length: number,
): Replace | null {
  const item = document.get(id)
  const found = item ? segmentsOf(item)[segment] : undefined
  if (!item || !found || !(length > 0)) return null
  const run = distance(found.a, found.b)
  if (run === 0) return null
  const to: Pt = [
    round(found.a[0] + ((found.b[0] - found.a[0]) / run) * length),
    round(found.a[1] + ((found.b[1] - found.a[1]) / run) * length),
  ]
  const before: EditorItem[] = []
  const after: EditorItem[] = []
  for (const other of document.ids().flatMap((i) => document.get(i) ?? [])) {
    const follows = other.id === id || isWall(other) || other.properties.generator === 'building'
    if (!follows) continue
    let geometry = other.geometry
    for (const vertex of vertices(other.geometry)) {
      const own = other.id === id && vertex.path.index === found.end.index && vertex.path.ring === 0
      if (own || distance(vertex.point, found.b) <= SAME)
        geometry = setVertex(geometry, vertex.path, to)
    }
    if (geometry !== other.geometry) {
      before.push(other)
      after.push({ ...other, geometry })
    }
  }
  return new Replace('Set length', before, after)
}

/** To a tenth of a millimetre, as drawn elements are. */
const round = (n: number) => Math.round(n * 1e4) / 1e4 + 0
