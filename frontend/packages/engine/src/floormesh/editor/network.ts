/**
 * Walls that go with a wall (iteration 18, ADR-0062): when walls move, the walls and the
 * buildings with a corner where theirs were move that corner along, and a wall standing at
 * a T on a moved wall keeps its end on it, where it was along it. Moving one wall of a
 * building stretches its neighbours, as in CAD.
 *
 * Also a wall cut in two where it is clicked with Alt, and walls drawn before the Wall tool
 * made a building of.
 */

import type { SketchGeometry } from '@floormesh/contracts'
import { Add, Batch, Replace, type Command } from './commands'
import type { EditorDocument, EditorItem } from './document'
import {
  closestOnSegment,
  distance,
  pointInRing,
  signedArea,
  type Pt,
} from '../../core/editor/geometry'
import { arcCut, bulgesOf } from './arcs'
import { heightsOf, keptHeights } from './heights'
import { isWall, segmentsOf } from './dimensions'
import { setVertex, vertices } from './shapes'
import { offsetEach } from './faces'
import { followed, hostedOn, isOpening } from './hosting'

/** Points closer than this are one corner (metres). */
const SAME = 1e-6
/** An end this close to a wall's line stands on it, at a T. */
const ON_LINE = 1e-4

const follows = (item: EditorItem) => isWall(item) || item.properties.generator === 'building'

/** A wall's end standing at a T on another wall's segment: where along it. */
export interface Attachment {
  wall: string
  /** The end's vertex: 0, or the line's last. */
  end: number
  host: string
  segment: number
  t: number
}

/** The ends of `document`'s walls standing at a T on segments of `host`. */
export function attachedTo(document: EditorDocument, host: EditorItem): Attachment[] {
  if (!isWall(host)) return []
  const segments = segmentsOf(host)
  const found: Attachment[] = []
  for (const id of document.ids()) {
    const wall = document.get(id)
    if (!wall || wall.id === host.id || !isWall(wall) || wall.geometry.type !== 'LineString')
      continue
    const points = wall.geometry.coordinates
    for (const end of [0, points.length - 1]) {
      const p: Pt = [points[end]![0], points[end]![1]]
      segments.forEach((segment, index) => {
        const near = closestOnSegment(p, segment.a, segment.b)
        if (near.distance <= ON_LINE && near.t > 1e-6 && near.t < 1 - 1e-6)
          found.push({ wall: wall.id, end, host: host.id, segment: index, t: near.t })
      })
    }
  }
  return found
}

/**
 * `change` with the walls that go with it: corners of walls and buildings where the
 * changed walls' corners were, and ends at a T on their segments; and the doors, gates and
 * windows of all of them, kept on their walls. One command still. An end at a T keeps its
 * share of the segment (`share`), or stays where it was, across from the segment as it
 * moves (`across`: a face pulled in 3D, iteration 19).
 */
export function withFollowers(
  document: EditorDocument,
  change: Replace | null,
  tees: 'share' | 'across' = 'share',
): Replace | null {
  return withOpenings(document, withNeighbours(document, change, tees))
}

/** `change` with the openings of the walls it changes kept on them (ADR-0062). */
function withOpenings(document: EditorDocument, change: Replace | null): Replace | null {
  if (!change) return null
  const before = new Map(change.before.map((item) => [item.id, item]))
  const after = new Map(change.after.map((item) => [item.id, item]))
  const moved = followed(document, before, after, new Set(after.keys()))
  if (!moved.length) return change
  return new Replace(
    change.label,
    [...change.before, ...moved.map((item) => document.get(item.id)!)],
    [...change.after, ...moved],
    change.mergeKey,
  )
}

function withNeighbours(
  document: EditorDocument,
  change: Replace | null,
  tees: 'share' | 'across',
): Replace | null {
  if (!change) return null
  const changed = new Map(
    change.before.map((item, i) => [item.id, { before: item, after: change.after[i]! }]),
  )
  const moves: [Pt, Pt][] = []
  const attachments: { attachment: Attachment; before: EditorItem; after: EditorItem }[] = []
  for (const { before, after } of changed.values()) {
    if (!follows(before)) continue
    const old = vertices(before.geometry)
    const now = vertices(after.geometry)
    if (old.length === now.length)
      old.forEach((v, i) => {
        if (distance(v.point, now[i]!.point) > SAME) moves.push([v.point, now[i]!.point])
      })
    if (segmentsOf(before).length === segmentsOf(after).length)
      for (const attachment of attachedTo(document, before))
        attachments.push({ attachment, before, after })
  }
  if (!moves.length && !attachments.length) return change
  const edited = new Map<string, EditorItem>()
  const current = (id: string) => edited.get(id) ?? document.get(id)!
  for (const id of document.ids()) {
    const item = document.get(id)!
    if (changed.has(id) || !follows(item)) continue
    let geometry = item.geometry
    for (const vertex of vertices(item.geometry))
      for (const [from, to] of moves)
        if (distance(vertex.point, from) <= SAME) geometry = setVertex(geometry, vertex.path, to)
    if (geometry !== item.geometry) edited.set(id, { ...item, geometry })
  }
  for (const { attachment, before, after } of attachments) {
    if (changed.has(attachment.wall)) continue
    const segment = segmentsOf(after)[attachment.segment]
    const old = segmentsOf(before)[attachment.segment]
    if (!segment || !old) continue
    const share = (s: { a: Pt; b: Pt }): Pt => [
      s.a[0] + (s.b[0] - s.a[0]) * attachment.t,
      s.a[1] + (s.b[1] - s.a[1]) * attachment.t,
    ]
    const at =
      tees === 'across' ? closestOnSegment(share(old), segment.a, segment.b).point : share(segment)
    const to: Pt = [round(at[0]), round(at[1])]
    const wall = current(attachment.wall)
    const end = (wall.geometry.coordinates as unknown as number[][])[attachment.end]!
    if (distance([end[0]!, end[1]!], to) <= SAME) continue // where it was: it stays as it is
    const geometry = setVertex(wall.geometry, { ring: 0, index: attachment.end }, to)
    edited.set(wall.id, { ...wall, geometry })
  }
  if (!edited.size) return change
  const before = [...change.before, ...[...edited.keys()].map((id) => document.get(id)!)]
  const after = [...change.after, ...edited.values()]
  return new Replace(change.label, before, after, change.mergeKey)
}

/** The point of `host`'s segment nearest `p`, for an end at a T sliding along it. */
export function onHost(host: EditorItem, segment: number, p: Pt): Pt | null {
  const found = segmentsOf(host)[segment]
  return found ? closestOnSegment(p, found.a, found.b).point : null
}

// --- cutting a wall ----------------------------------------------------------------------

/**
 * Wall `id` cut in two at the point of its line nearest `p` (on the arc, for an arc): the
 * first part keeps its id, the second is a new wall with its properties. A closed wall
 * opens there instead, its two ends meeting. `null` when `p` is at a corner.
 */
export function cutWall(
  document: EditorDocument,
  id: string,
  p: Pt,
  newId: string,
): Command | null {
  const wall = document.get(id)
  if (!wall || !isWall(wall)) return null
  const segments = segmentsOf(wall)
  const bulges = bulgesOf(wall) ?? segments.map(() => 0)
  let best: { index: number; point: Pt; first: number; second: number; d: number } | null = null
  segments.forEach((segment, index) => {
    const cut = arcCut(segment.a, segment.b, bulges[index] ?? 0, p)
    const d = distance(cut.point, p)
    if (!best || d < best.d) best = { index, ...cut, d }
  })
  const at = best as { index: number; point: Pt; first: number; second: number } | null
  if (!at) return null
  const cut: Pt = [round(at.point[0]), round(at.point[1])]
  const segment = segments[at.index]!
  if (distance(cut, segment.a) <= SAME || distance(cut, segment.b) <= SAME) return null
  const properties = (more: Record<string, unknown>) => {
    const next: Record<string, unknown> = { ...wall.properties, ...more }
    for (const key of Object.keys(next)) if (next[key] === undefined) delete next[key]
    return next as EditorItem['properties']
  }
  const arcs = (some: number[]) => (some.some((b) => b !== 0) ? some : undefined)
  // Each part of the segment cut as high as it was (iteration 19).
  const heights = heightsOf(wall) ?? segments.map(() => null)
  if (wall.geometry.type === 'Polygon') {
    const ring = wall.geometry.coordinates[0]!.slice(0, -1).map((q): Pt => [q[0], q[1]])
    const n = ring.length
    const line = [cut, ...Array.from({ length: n }, (_, k) => ring[(at.index + 1 + k) % n]!), cut]
    const turning = signedArea(ring) > 0
    const side = wall.properties.side
    const lineSide =
      side === 'inside'
        ? turning
          ? 'left'
          : 'right'
        : side === 'outside'
          ? turning
            ? 'right'
            : 'left'
          : side
    // The cut segment's second part first, the whole others, its first part last.
    const turned = [
      at.second,
      ...Array.from({ length: n - 1 }, (_, k) => bulges[(at.index + 1 + k) % n]!),
      at.first,
    ]
    const high = heights[at.index]!
    const tops = [
      high,
      ...Array.from({ length: n - 1 }, (_, k) => heights[(at.index + 1 + k) % n]!),
      high,
    ]
    const opened: EditorItem = {
      ...wall,
      geometry: { type: 'LineString', coordinates: line as never },
      properties: properties({ side: lineSide, bulges: arcs(turned), heights: keptHeights(tops) }),
    }
    return new Replace('Cut wall', [wall], [opened])
  }
  const points = (wall.geometry.coordinates as unknown as number[][]).map((q): Pt => [q[0]!, q[1]!])
  const first: EditorItem = {
    ...wall,
    geometry: { type: 'LineString', coordinates: [...points.slice(0, at.index + 1), cut] as never },
    properties: properties({
      bulges: arcs([...bulges.slice(0, at.index), at.first]),
      heights: keptHeights(heights.slice(0, at.index + 1)),
    }),
  }
  const second: EditorItem = {
    id: newId,
    geometry: { type: 'LineString', coordinates: [cut, ...points.slice(at.index + 1)] as never },
    properties: properties({
      id: newId,
      bulges: arcs([at.second, ...bulges.slice(at.index + 1)]),
      heights: keptHeights(heights.slice(at.index)),
    }),
  }
  // Its openings stay where they are, on the part they are nearer (ADR-0062).
  const moved = document.ids().flatMap((other) => {
    const opening = document.get(other)!
    if (!isOpening(opening) || opening.properties.wall !== id) return []
    const near = (part: EditorItem) => Math.abs(hostedOn(opening, part)?.offset ?? Infinity)
    const distanceTo = (part: EditorItem) => {
      const hosted = hostedOn(opening, part)
      if (!hosted) return Infinity
      const s = segmentsOf(part)[hosted.segment]!
      const length = distance(s.a, s.b)
      const beyond = Math.max(0, -hosted.along, hosted.along - length)
      return Math.hypot(beyond, near(part))
    }
    if (distanceTo(second) >= distanceTo(first)) return []
    return [{ ...opening, properties: { ...opening.properties, wall: newId } }]
  })
  return new Batch('Cut wall', [
    new Replace('Cut wall', [wall, ...moved.map((o) => document.get(o.id)!)], [first, ...moved]),
    new Add([second], 'Cut wall'),
  ])
}

// --- walls made a building ---------------------------------------------------------------

/**
 * The building walls drawn before the Wall tool make, when they close a ring: lines whose
 * ends meet in one loop, or one closed wall. Its floor runs along their outer faces; the
 * walls say they are its. `null`, with why, otherwise.
 */
export function makeBuilding(
  document: EditorDocument,
  ids: readonly string[],
  buildingId: string,
  number: number,
): { command: Command } | { problem: string } {
  const walls = ids.flatMap((id) => document.get(id) ?? []).filter(isWall)
  if (!walls.length || walls.length !== ids.length) return { problem: 'Select walls only.' }
  if (walls.some((w) => w.properties.building))
    return { problem: 'Some of these walls are a building’s already.' }
  const loop = ringOf(walls)
  if (!loop) return { problem: 'These walls do not close one ring.' }
  const ccw = signedArea(loop.points) > 0
  // How far out of the line each segment's outer face is.
  const outward = loop.walls.map(({ wall, reversed }) => {
    const thickness = Number(wall.properties.thickness ?? 0.2)
    const side = wall.properties.side ?? 'axis'
    if (side === 'axis' || side === undefined) return thickness / 2
    if (wall.geometry.type === 'Polygon') return side === 'inside' ? 0 : thickness
    // A line's side, against the ring's way round: outwards is the ring's right.
    const left = (side === 'left') !== reversed
    return left === ccw ? 0 : thickness
  })
  const face = offsetEach(
    loop.points,
    outward.map((d) => (ccw ? -d : d)),
    true,
  ).map(([x, y]): Pt => [round(x), round(y)])
  const building: EditorItem = {
    id: buildingId,
    geometry: { type: 'Polygon', coordinates: [[...face, face[0]!]] } as unknown as SketchGeometry,
    properties: {
      layer: 'buildings',
      generator: 'building',
      id: buildingId,
      number: String(number),
    } as EditorItem['properties'],
  }
  const after = walls.map((wall) => {
    const properties: Record<string, unknown> = { ...wall.properties, building: buildingId }
    delete properties.join
    return { ...wall, properties: properties as EditorItem['properties'] }
  })
  return {
    command: new Batch('Make a building', [
      new Add([building], 'Make a building'),
      new Replace('Make a building', walls, after),
    ]),
  }
}

/** The ring the walls close, a segment each in order, or `null`. */
function ringOf(
  walls: readonly EditorItem[],
): { points: Pt[]; walls: { wall: EditorItem; reversed: boolean }[] } | null {
  if (walls.length === 1 && walls[0]!.geometry.type === 'Polygon') {
    const ring = walls[0]!.geometry.coordinates[0]!.slice(0, -1).map((q): Pt => [q[0], q[1]])
    return { points: ring, walls: ring.map(() => ({ wall: walls[0]!, reversed: false })) }
  }
  if (walls.some((w) => w.geometry.type !== 'LineString')) return null
  const lines = walls.map((wall) => ({
    wall,
    points: (wall.geometry.coordinates as number[][]).map((q): Pt => [q[0]!, q[1]!]),
  }))
  const points: Pt[] = []
  const owners: { wall: EditorItem; reversed: boolean }[] = []
  const left = [...lines]
  let current = left.shift()!
  let reversed = false
  for (;;) {
    const run: Pt[] = reversed ? [...current.points].reverse() : current.points
    points.push(...run.slice(0, -1))
    for (let k = 0; k < run.length - 1; k++) owners.push({ wall: current.wall, reversed })
    const end: Pt = run[run.length - 1]!
    if (!left.length) return distance(end, points[0]!) <= SAME ? { points, walls: owners } : null
    const next = left.findIndex(
      (l) =>
        distance(l.points[0]!, end) <= SAME ||
        distance(l.points[l.points.length - 1]!, end) <= SAME,
    )
    if (next < 0) return null
    current = left.splice(next, 1)[0]!
    reversed = distance(current.points[0]!, end) > SAME
  }
}

/** To a tenth of a millimetre, as drawn elements are. */
const round = (n: number) => Math.round(n * 1e4) / 1e4 + 0

/**
 * Which face of a building's wall looks into it: `left` or `right` of its line, as drawn
 * (of its outline's, for a closed wall); `null` for a wall of no building, or when its
 * building does not tell.
 */
export function insideFace(document: EditorDocument, wall: EditorItem): 'left' | 'right' | null {
  const building = wall.properties.building
  const outline = typeof building === 'string' ? document.get(building) : undefined
  if (outline?.geometry.type !== 'Polygon') return null
  const ring = outline.geometry.coordinates[0]!.map((q): Pt => [q[0], q[1]])
  const [segment] = segmentsOf(wall)
  if (!segment) return null
  const length = distance(segment.a, segment.b)
  if (length === 0) return null
  // A point beyond the wall's left face, off its first segment's middle.
  const reach = Number(wall.properties.thickness ?? 0.3) + 0.05
  const probe: Pt = [
    (segment.a[0] + segment.b[0]) / 2 - ((segment.b[1] - segment.a[1]) / length) * reach,
    (segment.a[1] + segment.b[1]) / 2 + ((segment.b[0] - segment.a[0]) / length) * reach,
  ]
  return pointInRing(probe, ring) ? 'left' : 'right'
}
