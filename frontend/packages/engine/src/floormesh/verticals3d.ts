/**
 * Stairs and ramps in 3D (ADR-0064), from what the build says of them:
 *
 * - stairs: each flight's steps, risers and treads, on a sloping slab between two steel
 *   stringers, and a handrail on posts along each side, `HANDRAIL` above the nosings;
 * - a ramp: each run a sloping slab, with a handrail along each side when it is for people
 *   (`max_slope` up to 8 %), a kerb when it is for vehicles;
 * - their landings: slabs at their height.
 *
 * Each stairs or ramp gives its body (drawn in the primitive's fill) and its steel (in its
 * stroke), which the floor merges by layer, kind and material: a few draw calls a floor.
 * Lengths are metres, z above the floor the stairs start from.
 */
import * as THREE from 'three/webgpu'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'

import type { PolygonPrimitive } from '@floormesh/contracts'
import type { Merged } from './primitives'
import { flightsOf, points, type Pt, unit } from './verticals2d'

/** How far a stairs' slab goes under its nosings, measured upright. */
export const WAIST = 0.3
/** Landings' and ramps' slabs. */
export const SLAB = 0.2
/** A stringer: its thickness, how far it stands over the nosings and goes under them. */
export const STRINGER = 0.04
export const STRINGER_ABOVE = 0.05
export const STRINGER_BELOW = 0.35
/** A handrail's top over the nosings (a ramp's surface), its section, its posts. */
export const HANDRAIL = 0.9
export const RAIL = 0.05
export const POST = 0.04
export const POSTS_EVERY = 1.2
/** A vehicles' ramp's kerbs: as high as they are wide. */
export const KERB = 0.1
/** The steepest ramp for people: steeper, it is for vehicles. */
export const FOR_PEOPLE = 0.08

/** The volumes of a stairs or a ramp: its body, and its steel (stringers, handrails). */
export interface FlightParts {
  body: THREE.BufferGeometry[]
  steel: THREE.BufferGeometry[]
}

/** Where a flight or a run stands: its foot on the axis and the way it climbs. */
interface Frame {
  at: Pt
  along: Pt
}

/** A profile across a flight: (metres along it, z) points of a polygon. */
type Profile = (readonly [number, number])[]

/** A stairs' or a ramp's volumes; `null` for anything else, or one the build drew flat. */
export function flightParts(primitive: PolygonPrimitive): FlightParts | null {
  const said = primitive.properties
  const width = Number(said.width)
  if (!(width > 0)) return null
  const parts =
    primitive.kind === 'stairs'
      ? stairsParts(said, width)
      : primitive.kind === 'ramp'
        ? rampParts(said, width)
        : null
  return parts && parts.body.length ? parts : null
}

function stairsParts(said: Record<string, unknown>, width: number): FlightParts | null {
  const flights = flightsOf(said.flights)
  const riser = Number(said.riser)
  const going = Number(said.going)
  if (!flights.length || !(riser > 0) || !(going > 0)) return null
  const parts: FlightParts = { body: [], steel: [] }
  const half = width / 2
  for (const flight of flights) {
    const along = unit(flight.start, flight.end)
    if (!along || flight.risers < 2) continue
    const frame = { at: flight.start, along }
    const { risers, base } = flight
    const length = (risers - 1) * going
    // Under a flight from a landing, the landing's slab; under the first, the floor.
    const lowest = base > 0 ? Math.max(0, base - SLAB) : 0
    const nosing = (s: number) => base + riser + (s * riser) / going
    const steps: Profile = [[0, base]]
    for (let j = 0; j < risers; j++) {
      steps.push([j * going, base + (j + 1) * riser])
      if (j < risers - 1) steps.push([(j + 1) * going, base + (j + 1) * riser])
    }
    steps.push([length, nosing(length) - WAIST], [0, nosing(0) - WAIST])
    parts.body.push(across(clipped(steps, lowest), frame, -half + STRINGER, half - STRINGER))
    const stringer = clipped(
      band(
        length,
        (s) => nosing(s) - STRINGER_BELOW,
        (s) => nosing(s) + STRINGER_ABOVE,
      ),
      lowest,
    )
    for (const side of [-1, 1]) {
      const outer = side * half
      const inner = side * (half - STRINGER)
      parts.steel.push(across(stringer, frame, Math.min(outer, inner), Math.max(outer, inner)))
      const centre = side * (half - RAIL / 2) // the rail on the stringer, flush with its face
      parts.steel.push(
        ...handrail(length, (s) => nosing(s) + STRINGER_ABOVE, nosing, frame, centre),
      )
    }
  }
  for (const landing of landingsOf(said.landings)) parts.body.push(landingSlab(landing))
  return parts
}

function rampParts(said: Record<string, unknown>, width: number): FlightParts | null {
  const runs = runsOf(said.runs)
  if (!runs.length) return null
  const maxSlope = said.max_slope === undefined ? FOR_PEOPLE : Number(said.max_slope)
  const forPeople = maxSlope <= FOR_PEOPLE + 1e-9
  const parts: FlightParts = { body: [], steel: [] }
  const half = width / 2
  for (const run of runs) {
    const along = unit(run.start, run.end)
    if (!along) continue
    const frame = { at: run.start, along }
    const length = Math.hypot(run.end[0] - run.start[0], run.end[1] - run.start[1])
    const surface = (s: number) => run.base + ((run.top - run.base) * s) / length
    const lowest = run.base > 0 ? Math.max(0, run.base - SLAB) : 0
    const slab = clipped(
      band(length, (s) => surface(s) - SLAB, surface),
      lowest,
    )
    parts.body.push(across(slab, frame, -half, half))
    for (const side of [-1, 1]) {
      if (forPeople) {
        const centre = side * (half - RAIL / 2)
        parts.steel.push(...handrail(length, surface, surface, frame, centre))
      } else {
        const kerb = band(length, surface, (s) => surface(s) + KERB)
        const [a, b] = [side * half, side * (half - KERB)]
        parts.body.push(across(kerb, frame, Math.min(a, b), Math.max(a, b)))
      }
    }
  }
  for (const landing of landingsOf(said.landings)) parts.body.push(landingSlab(landing))
  return parts
}

/** A handrail along a flight `length` long, `centre` from its axis: posts from `foot`
 * up to the rail, the rail's top `HANDRAIL` over `line`. */
function handrail(
  length: number,
  foot: (s: number) => number,
  line: (s: number) => number,
  frame: Frame,
  centre: number,
): THREE.BufferGeometry[] {
  const top = (s: number) => line(s) + HANDRAIL
  const rail = band(length, (s) => top(s) - RAIL, top)
  const found = [across(rail, frame, centre - RAIL / 2, centre + RAIL / 2)]
  // Posts from just inside each end, as many as keep them `POSTS_EVERY` apart at most.
  const [first, last] = length > 4 * POST ? [POST, length - POST] : [length / 2, length / 2]
  const count = last > first ? Math.ceil((last - first) / POSTS_EVERY) + 1 : 1
  for (let i = 0; i < count; i++) {
    const s = count > 1 ? first + ((last - first) * i) / (count - 1) : first
    const post: Profile = [
      [s - POST / 2, foot(s)],
      [s + POST / 2, foot(s)],
      [s + POST / 2, top(s) - RAIL],
      [s - POST / 2, top(s) - RAIL],
    ]
    found.push(across(post, frame, centre - POST / 2, centre + POST / 2))
  }
  return found
}

/** A profile between two lines over a flight `length` long, ends upright. */
function band(length: number, low: (s: number) => number, high: (s: number) => number): Profile {
  return [
    [0, low(0)],
    [length, low(length)],
    [length, high(length)],
    [0, high(0)],
  ]
}

/** What of a profile is at `lowest` or above (Sutherland-Hodgman, one plane). */
function clipped(profile: Profile, lowest: number): Profile {
  const kept: Profile = []
  for (let i = 0; i < profile.length; i++) {
    const [a, b] = [profile[(i + profile.length - 1) % profile.length]!, profile[i]!]
    const [inA, inB] = [a[1] >= lowest, b[1] >= lowest]
    if (inA !== inB) {
      const t = (lowest - a[1]) / (b[1] - a[1])
      kept.push([a[0] + (b[0] - a[0]) * t, lowest])
    }
    if (inB) kept.push(b)
  }
  return kept
}

/**
 * A profile (along, z) drawn across a flight, from `from` to `to` metres to the left of its
 * axis: extruded, then set in the world (y up, site y as −z).
 */
function across(profile: Profile, frame: Frame, from: number, to: number): THREE.BufferGeometry {
  const shape = new THREE.Shape(profile.map(([s, z]) => new THREE.Vector2(s, z)))
  const geometry = new THREE.ExtrudeGeometry(shape, {
    depth: Math.max(to - from, 1e-3),
    bevelEnabled: false,
  })
  // The extrusion goes from the left side `to` towards `from`: the frame is not mirrored.
  const [ax, ay] = frame.along
  const [nx, ny] = [-ay, ax] // to the left of the axis
  const [x, y] = [frame.at[0] + nx * to, frame.at[1] + ny * to]
  const matrix = new THREE.Matrix4().set(ax, 0, -nx, x, 0, 1, 0, 0, -ay, 0, ny, -y, 0, 0, 0, 1)
  return geometry.applyMatrix4(matrix)
}

/** A landing's slab under its height, down to the floor at most; none on the floor. */
function landingSlab(landing: { shape: Pt[]; z: number }): THREE.BufferGeometry {
  const bottom = Math.max(0, landing.z - SLAB)
  const shape = new THREE.Shape(landing.shape.map(([x, y]) => new THREE.Vector2(x, y)))
  const geometry = new THREE.ExtrudeGeometry(shape, {
    depth: Math.max(landing.z - bottom, 1e-3),
    bevelEnabled: false,
  })
  return geometry.rotateX(-Math.PI / 2).translate(0, bottom, 0)
}

function landingsOf(value: unknown): { shape: Pt[]; z: number }[] {
  if (!Array.isArray(value)) return []
  return value.flatMap((item) => {
    const { shape, z } = (item ?? {}) as { shape?: unknown; z?: unknown }
    const ring = points(shape)
    return ring.length >= 3 && Number(z) > 0 ? [{ shape: ring, z: Number(z) }] : []
  })
}

function runsOf(value: unknown): { start: Pt; end: Pt; base: number; top: number }[] {
  if (!Array.isArray(value)) return []
  return value.flatMap((item) => {
    const r = (item ?? {}) as Record<string, unknown>
    const [start, end] = [points([r.start])[0], points([r.end])[0]]
    const [base, top] = [Number(r.base), Number(r.top)]
    return start && end && Number.isFinite(base) && Number.isFinite(top)
      ? [{ start, end, base, top }]
      : []
  })
}

/**
 * A floor's stairs and ramps, merged by layer, kind and material: one mesh each, which
 * knows the primitive each vertex is part of (`Merged`) for picking.
 */
export class FlightBatches {
  /** Stairs and ramps drawn, and their meshes once built. */
  drawn = 0
  meshes = 0
  private readonly batches = new Map<
    string,
    {
      layer: string
      kind: string
      material: THREE.Material
      parts: [string, THREE.BufferGeometry][]
    }
  >()

  add(
    primitive: PolygonPrimitive,
    parts: FlightParts,
    body: THREE.Material,
    steel: THREE.Material,
  ): void {
    this.drawn++
    for (const [geometries, material] of [
      [parts.body, body],
      [parts.steel, steel],
    ] as const) {
      const key = `${primitive.layer}\u0000${primitive.kind}\u0000${material.uuid}`
      const batch = this.batches.get(key) ?? {
        layer: primitive.layer,
        kind: primitive.kind,
        material,
        parts: [],
      }
      for (const geometry of geometries) batch.parts.push([primitive.id, geometry])
      this.batches.set(key, batch)
    }
  }

  build(): THREE.Mesh[] {
    const meshes: THREE.Mesh[] = []
    for (const { layer, kind, material, parts } of this.batches.values()) {
      if (!parts.length) continue
      const geometries = parts.map(([, geometry]) => geometry)
      const merged = mergeGeometries(geometries)
      for (const geometry of geometries) geometry.dispose()
      if (!merged) continue
      const ids: string[] = []
      const starts: number[] = []
      let vertex = 0
      for (const [id, geometry] of parts) {
        if (ids[ids.length - 1] !== id) {
          ids.push(id)
          starts.push(vertex)
        }
        vertex += geometry.getAttribute('position').count
      }
      const mesh = new THREE.Mesh(merged, material)
      mesh.name = `${kind}:${layer}`
      mesh.castShadow = true
      mesh.receiveShadow = true
      mesh.userData = { layer, kind, ids, starts: Uint32Array.from(starts) } satisfies Merged & {
        layer: string
        kind: string
      }
      meshes.push(mesh)
    }
    this.meshes = meshes.length
    return meshes
  }
}
