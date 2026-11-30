/**
 * A floor's walls in 3D (iteration 19, ADR-0062): the volumes of walls, columns, lintels and
 * sills merged into a buffer a layer, kind and material, so that a floor's walls are a few
 * draw calls however many runs its buildings have. Each vertex knows its run (`_run`, an
 * index into the floor's `WallRuns`), for walls to be cut down together; a lintel or a sill
 * is its wall's run, to go down with it. Picking and inspection read which primitive a vertex
 * is part of as in the plan's merged buffers (`ids`, `starts`, `primitives`). A wall whose
 * type has bricks says on which of its faces in `_brick` (`brickFaces`).
 *
 * Walls are cut down in the vertex shader (`cutDown`): no vertex rises above its run's level,
 * read from a texture the CPU writes (`WallLevels`), so that cutting a run down, or a
 * thousand, costs a texture upload and no new geometry; shadows go down with them. Picking
 * and labels read the same levels (`cutHit`). Where the camera looks into a building, the
 * runs it looks past go down (`lookedPast`), each in `CUT_MS`, and what is cut off stays as
 * a light outline of the whole volume.
 */

import * as THREE from 'three/webgpu'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'
import {
  attribute,
  float,
  int,
  ivec2,
  materialOpacity,
  min,
  positionLocal,
  round,
  select,
  textureLoad,
  vec3,
} from 'three/tsl'

import type { Primitive } from '@floormesh/contracts'
import { pointInRing, type Pt } from '../core/editor/geometry'

type Point = readonly number[]

/** How a floor's walls are drawn in 3D: whole (`high`), cut down to the plinth where the
 * camera looks into a building (`cut`), or all of them down to it (`low`). */
export type WallMode = 'high' | 'cut' | 'low'

export interface WallView {
  mode: WallMode
  /** Metres above the floor that walls cut down keep. */
  plinth: number
  /** Walls standing whole whatever the mode, by id: those selected in the editor. */
  whole?: ReadonlySet<string>
}

export const DEFAULT_WALLS: WallView = { mode: 'high', plinth: 0.3 }

/** The level of a run left whole: higher than any wall. */
export const WHOLE = 1e6

/** Runs a row of the levels' texture. */
const ROW = 1024

/** How long a run takes to go down to its plinth, or back up, ms. */
export const CUT_MS = 300

/** The outline of what is cut off: thin, grey and faint. */
const OUTLINE = '#8a8f98'
const OUTLINE_OPACITY = 0.5

/** Where the camera is and what it looks at, site metres in plan. */
export interface Eye {
  camera: Pt
  target: Pt
}

/** The kinds drawn as walls, and cut down as walls. */
export const WALL_KINDS: ReadonlySet<string> = new Set(['wall', 'column', 'lintel', 'sill'])

/** A run of a floor's walls as drawn: a wall's volume, or a piece of it. */
export interface WallRun3D {
  /** The primitive's id. */
  id: string
  /** The wall it is a run of (`properties.wall`), else its own id. */
  wall: string
  layer: string
  kind: string
  /** Site metres above the floor. */
  base: number
  top: number
  /** The line it is drawn on, site metres: its run's ends (`line`), or a centre line's
   * points; `null` if it does not say. */
  line: readonly Point[] | null
  /** Never cut down (`keep_whole`), or down whenever walls are cut (`always_low`). */
  keepWhole: boolean
  alwaysLow: boolean
  /** Its line's segments, or its outline's long axis when it does not say: what the camera
   * looks past or not. */
  axis: readonly (readonly [Pt, Pt])[]
}

interface Part {
  primitive: Primitive
  geometry: THREE.BufferGeometry
  material: THREE.Material
}

/** The floor's wall runs, in the order of their `_run` indices. */
export class WallRuns {
  readonly runs: WallRun3D[] = []
  private readonly indices = new Map<string, number>()

  /** A run's index, by its primitive's id. */
  indexOf(id: string): number | undefined {
    return this.indices.get(id)
  }

  add(run: WallRun3D): number {
    const index = this.runs.length
    this.runs.push(run)
    this.indices.set(run.id, index)
    return index
  }
}

/**
 * How high a run stands, metres above the floor: whole, or its plinth. `cut` says whether
 * the camera looks past it into a building, in the `cut` mode.
 */
export function levelOf(run: WallRun3D, view: WallView, cut = false): number {
  if (view.mode === 'high' || run.keepWhole || view.whole?.has(run.wall)) return WHOLE
  return view.mode === 'low' || run.alwaysLow || cut ? view.plinth : WHOLE
}

/**
 * The level each run of a floor stands at: a float texture, a run a texel, that the walls'
 * shader reads (`cutDown`), and its copy for the CPU (`levels`).
 */
export class WallLevels {
  readonly levels: Float32Array
  readonly texture: THREE.DataTexture
  private readonly data: Float32Array
  /** Materials of other parts that read these levels (`cutLike`), disposed with them. */
  private readonly readers: THREE.Material[] = []

  constructor(count: number) {
    const rows = Math.max(1, Math.ceil(count / ROW))
    this.levels = new Float32Array(count).fill(WHOLE)
    this.data = new Float32Array(ROW * rows * 4).fill(WHOLE)
    this.texture = new THREE.DataTexture(this.data, ROW, rows, THREE.RGBAFormat, THREE.FloatType)
    this.texture.minFilter = THREE.NearestFilter
    this.texture.magFilter = THREE.NearestFilter
    this.texture.generateMipmaps = false
    this.texture.needsUpdate = true
  }

  /** Put a run at a level; whether that changed it (the texture is then to upload). */
  set(run: number, level: number): boolean {
    if (this.levels[run] === level) return false
    this.levels[run] = level
    this.data[run * 4] = level
    return true
  }

  /** `material` cut down by these levels, a copy of it theirs to dispose of. */
  read(material: THREE.NodeMaterial): THREE.NodeMaterial {
    const copy = cutDown(material.clone(), this.texture)
    this.readers.push(copy)
    return copy
  }

  dispose(): void {
    this.texture.dispose()
    for (const material of this.readers) material.dispose()
  }
}

/** Metres a square of the plan's grid of runs is across, for lines of sight (`hides`). */
const CELL = 4

const cell = (v: number) => Math.floor(v / CELL)

/** A square's key: its column and row, packed. */
const cellKey = (cx: number, cy: number) => (cx + 32768) * 65536 + (cy + 32768)

/**
 * Visit the squares of the grid a segment goes through, in order (Amanatides and Woo), until
 * `visit` says it found what it looks for; whether it did.
 */
function cellsAlong(
  px: number,
  py: number,
  qx: number,
  qy: number,
  visit: (key: number) => boolean,
): boolean {
  let [cx, cy] = [cell(px), cell(py)]
  const [ex, ey] = [cell(qx), cell(qy)]
  const [dx, dy] = [qx - px, qy - py]
  const [sx, sy] = [Math.sign(dx), Math.sign(dy)]
  // How far along the segment (0 to 1) the next column and row are, and one square is.
  const next = (from: number, at: number, d: number, s: number) =>
    d ? ((at + (s > 0 ? 1 : 0)) * CELL - from) / d : Infinity
  let [tx, ty] = [next(px, cx, dx, sx), next(py, cy, dy, sy)]
  const [stepX, stepY] = [dx ? (CELL / dx) * sx : Infinity, dy ? (CELL / dy) * sy : Infinity]
  for (let guard = 0; guard < 100_000; guard++) {
    if (visit(cellKey(cx, cy))) return true
    if ((cx === ex && cy === ey) || Math.min(tx, ty) > 1) return false
    if (tx < ty) [cx, tx] = [cx + sx, tx + stepX]
    else [cy, ty] = [cy + sy, ty + stepY]
  }
  return false
}

/** How wide the band walls are cut down in is on each side at the target, metres: a quarter
 * of the camera's distance in plan, at least 4 m. */
export function bandWidth(eye: Eye): number {
  const [cx, cy] = eye.camera
  const [tx, ty] = eye.target
  return Math.max(4, Math.hypot(tx - cx, ty - cy) / 4)
}

/**
 * The runs the camera looks past into a building: those whose line has the camera on one
 * side and the target on the other, and that cross the band from the camera to the target,
 * `bandWidth` on each side there. None when the camera is right above the target.
 */
export function lookedPast(runs: readonly WallRun3D[], eye: Eye): Set<number> {
  const [cx, cy] = eye.camera
  const [tx, ty] = eye.target
  const length = Math.hypot(tx - cx, ty - cy)
  const past = new Set<number>()
  if (length < 1e-6) return past
  const width = bandWidth(eye)
  const [nx, ny] = [(-(ty - cy) / length) * width, ((tx - cx) / length) * width]
  const band: Pt[] = [eye.camera, [tx + nx, ty + ny], [tx - nx, ty - ny]]
  runs.forEach((run, n) => {
    if (run.keepWhole) return
    const crossed = run.axis.some(
      ([a, b]) =>
        side(a, b, eye.camera) * side(a, b, eye.target) < 0 && segmentInTriangle(a, b, band),
    )
    if (crossed) past.add(n)
  })
  return past
}

/** Which side of the line from `a` to `b` a point is: positive on its left. */
function side(a: Pt, b: Pt, p: Pt): number {
  return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
}

/** Whether a segment meets a triangle: an end inside it, or crossing one of its edges. */
function segmentInTriangle(a: Pt, b: Pt, [p, q, r]: Pt[]): boolean {
  const inside = (x: Pt) => {
    const [s1, s2, s3] = [side(p!, q!, x), side(q!, r!, x), side(r!, p!, x)]
    return (s1 >= 0 && s2 >= 0 && s3 >= 0) || (s1 <= 0 && s2 <= 0 && s3 <= 0)
  }
  const crosses = (c: Pt, d: Pt) =>
    side(a, b, c) * side(a, b, d) <= 0 && side(c, d, a) * side(c, d, b) <= 0
  return inside(a) || inside(b) || crosses(p!, q!) || crosses(q!, r!) || crosses(r!, p!)
}

/** What a floor's merged walls hold for picking them as they are drawn (`cutHit`). */
interface WallCut {
  levels: WallLevels
  /** The floor's runs, by their `_run` index. */
  runs: readonly WallRun3D[]
  starts: Uint32Array
  /** Each part's outline and holes, site metres; `null` for one drawn along a line. */
  outlines: (Pt[][] | null)[]
}

const cuts = new WeakMap<THREE.Object3D, WallCut>()

/** Collects a floor's wall volumes, then merges them into its batches. */
export class WallBatches {
  readonly runs = new WallRuns()
  /** Where each run stands, once built. */
  levels: WallLevels | null = null
  /** Its meshes once built, one a layer, kind and material: the walls' draw calls. */
  meshes = 0
  private readonly parts: Part[] = []
  /** The runs going up or down: the level each set off from and goes to, and when (ms). */
  private from = new Float32Array(0)
  private to = new Float32Array(0)
  private start = new Float64Array(0)
  private readonly moving = new Set<number>()
  private outline: THREE.Material | null = null
  /** The runs in each square of `CELL` metres of the plan they touch, by `cellKey`. */
  private cells = new Map<number, number[]>()
  /** A stamp a query, and the last one each run saw: a run is tested once a line. */
  private stamp = 0
  private seen = new Uint32Array(0)

  /** Whether a primitive is drawn here: a volume of a wall's kind. */
  static takes(primitive: Primitive): boolean {
    if (!WALL_KINDS.has(primitive.kind)) return false
    if (primitive.type === 'extrusion') return true
    // A wall the editor draws as a centre line (not joined to others), `height` high.
    return (
      primitive.type === 'polyline' &&
      primitive.width > 0 &&
      Number(primitive.properties.height ?? 0) > 0
    )
  }

  add(primitive: Primitive, geometry: THREE.BufferGeometry, material: THREE.Material): void {
    this.parts.push({ primitive, geometry, material })
  }

  /** The merged meshes, one a layer, kind and material, in the order they first came. */
  build(): THREE.Mesh[] {
    // Walls first: a lintel or a sill takes the run of the wall it stands in.
    const own = (p: Primitive) => p.kind !== 'lintel' && p.kind !== 'sill'
    const ordered = [...this.parts.filter((p) => own(p.primitive)), ...this.parts]
    const seen = new Set<Part>()
    const batches = new Map<string, Part[]>()
    for (const part of ordered) {
      if (seen.has(part)) continue
      seen.add(part)
      const { primitive, geometry } = part
      const owner = own(primitive) ? undefined : primitive.properties.wall
      const found = typeof owner === 'string' ? this.runs.indexOf(owner) : undefined
      const run = found ?? this.newRun(primitive, geometry)
      tag(geometry, run)
      if (primitive.properties.finish === 'brick') {
        const on = primitive.properties.finish_on
        const faces = brickFaces(
          geometry,
          this.runs.runs[run]!.line,
          on === 'left' || on === 'right' ? on : 'both',
        )
        geometry.setAttribute('_brick', new THREE.BufferAttribute(faces, 1))
      }
      const key = `${primitive.layer}\u0000${primitive.kind}\u0000${part.material.uuid}`
      const batch = batches.get(key)
      if (batch) batch.push(part)
      else batches.set(key, [part])
    }
    const first = new Map(this.parts.map((part, n) => [part, n]))
    const count = this.runs.runs.length
    const levels = (this.levels = new WallLevels(count))
    this.from = new Float32Array(count).fill(WHOLE)
    this.to = new Float32Array(count).fill(WHOLE)
    this.start = new Float64Array(count)
    this.seen = new Uint32Array(count)
    this.cells = new Map()
    this.runs.runs.forEach((run, n) => {
      for (const [[ax, ay], [bx, by]] of run.axis) {
        const [x0, x1] = [cell(Math.min(ax, bx) - 1e-6), cell(Math.max(ax, bx) + 1e-6)]
        const [y0, y1] = [cell(Math.min(ay, by) - 1e-6), cell(Math.max(ay, by) + 1e-6)]
        for (let cx = x0; cx <= x1; cx++)
          for (let cy = y0; cy <= y1; cy++) {
            const key = cellKey(cx, cy)
            const found = this.cells.get(key)
            if (!found) this.cells.set(key, [n])
            else if (found[found.length - 1] !== n) found.push(n)
          }
      }
    })
    const outline = (this.outline = outlineMaterial(levels.texture))
    const meshes = [...batches.values()]
      .sort((a, b) => first.get(a[0]!)! - first.get(b[0]!)!)
      .map((batch) => {
        // The edges of each part as a whole, before its geometry is merged away.
        const edges = mergeGeometries(batch.map(({ geometry }) => edgesOf(geometry)))
        const mesh = merged(batch)
        cuts.set(mesh, {
          levels,
          runs: this.runs.runs,
          starts: mesh.userData.starts as Uint32Array,
          outlines: batch.map(({ primitive }) => outlinesOf(primitive)),
        })
        const lines = new THREE.LineSegments(edges, outline)
        lines.name = 'cut'
        lines.userData.outline = true
        lines.raycast = () => {} // an outline is never picked
        mesh.add(lines)
        return mesh
      })
    for (const material of new Set(meshes.map((m) => m.material as THREE.NodeMaterial)))
      cutDown(material, levels.texture)
    this.meshes = meshes.length
    return meshes
  }

  /**
   * Whether a run, as it stands now, is between two points (site metres, z above the
   * floor): the line between them meets its line in plan between its base and its level.
   * A run counts whole along its line, its doors and windows shut.
   */
  hides(from: readonly number[], to: readonly number[]): boolean {
    const levels = this.levels
    if (!levels) return false
    const [px, py, pz] = from as [number, number, number]
    const [qx, qy, qz] = to as [number, number, number]
    const [dx, dy] = [qx - px, qy - py]
    const runs = this.runs.runs
    const stamp = ++this.stamp
    // The runs of the squares the line goes through, each tested once.
    return cellsAlong(px, py, qx, qy, (key) => {
      for (const n of this.cells.get(key) ?? []) {
        if (this.seen[n] === stamp) continue
        this.seen[n] = stamp
        const run = runs[n]!
        const level = Math.min(levels.levels[n]!, run.top)
        for (const [[ax, ay], [bx, by]] of run.axis) {
          const [ex, ey] = [bx - ax, by - ay]
          const across = dx * ey - dy * ex
          if (Math.abs(across) < 1e-12) continue // parallel
          const t = ((ax - px) * ey - (ay - py) * ex) / across
          const u = ((ax - px) * dy - (ay - py) * dx) / across
          if (t < 0 || t > 1 || u < 0 || u > 1) continue
          const z = pz + (qz - pz) * t
          if (z >= run.base - 1e-3 && z <= level) return true
        }
      }
      return false
    })
  }

  /** The runs set to stand lower than their top, cut down or low, by id (`Engine.inspect`). */
  down(): string[] {
    return this.runs.runs.flatMap((run, n) => (this.to[n]! < run.top - 1e-6 ? [run.id] : []))
  }

  /** The runs the camera looks past into a building (`lookedPast`). */
  lookedPast(eye: Eye): Set<number> {
    return lookedPast(this.runs.runs, eye)
  }

  /**
   * Put each run at its level in `view`, `cut` holding the runs the camera looks past: at
   * once, or from `now` (ms) on, each going up or down in `CUT_MS` (`step`).
   */
  apply(view: WallView, cut: ReadonlySet<number> = new Set(), now: number | null = null): void {
    const levels = this.levels
    if (!levels) return
    let changed = false
    this.runs.runs.forEach((run, n) => {
      const goal = levelOf(run, view, cut.has(n))
      if (now === null) {
        this.to[n] = goal
        this.moving.delete(n)
        changed = levels.set(n, goal) || changed
      } else if (goal !== this.to[n]) {
        this.from[n] = Math.min(levels.levels[n]!, run.top)
        this.to[n] = goal
        this.start[n] = now
        this.moving.add(n)
      }
    })
    if (changed) levels.texture.needsUpdate = true
    if (now !== null) this.step(now)
  }

  /** The runs going up or down moved on to `now` (ms); whether some still are. */
  step(now: number): boolean {
    const levels = this.levels
    if (!levels || !this.moving.size) return false
    for (const n of this.moving) {
      const run = this.runs.runs[n]!
      const t = Math.min(1, Math.max(0, (now - this.start[n]!) / CUT_MS))
      const eased = t * t * (3 - 2 * t)
      const [from, to] = [this.from[n]!, Math.min(this.to[n]!, run.top)]
      levels.set(n, t >= 1 ? this.to[n]! : from + (to - from) * eased)
      if (t >= 1) this.moving.delete(n)
    }
    levels.texture.needsUpdate = true
    return this.moving.size > 0
  }

  dispose(): void {
    this.levels?.dispose()
    this.outline?.dispose()
  }

  private newRun(primitive: Primitive, geometry: THREE.BufferGeometry): number {
    const { min, max } = box(geometry)
    const wall = primitive.properties.wall
    return this.runs.add({
      id: primitive.id,
      wall: typeof wall === 'string' ? wall : primitive.id,
      layer: primitive.layer,
      kind: primitive.kind,
      base: min.y,
      top: max.y,
      line: lineOf(primitive),
      keepWhole: primitive.properties.keep_whole === true,
      alwaysLow: primitive.properties.always_low === true,
      axis: axisOf(primitive),
    })
  }
}

/**
 * A run's segments: its line's, or, for a wall drawn before walls said their line (from a
 * drawing), its outline's long axis: along its longest edge, through its middle.
 */
function axisOf(primitive: Primitive): (readonly [Pt, Pt])[] {
  const line = lineOf(primitive)
  if (line)
    return line
      .slice(1)
      .map((b, n) => [[line[n]![0]!, line[n]![1]!] as const, [b[0]!, b[1]!] as const])
  if (primitive.type !== 'extrusion' || primitive.shape.length < 3) return []
  const ring = primitive.shape.map((p) => [p[0]!, p[1]!] as const)
  let [dx, dy, longest] = [1, 0, 0]
  for (let n = 1; n < ring.length; n++) {
    const [ex, ey] = [ring[n]![0] - ring[n - 1]![0], ring[n]![1] - ring[n - 1]![1]]
    const length = Math.hypot(ex, ey)
    if (length > longest) [dx, dy, longest] = [ex / length, ey / length, length]
  }
  const along = ring.map(([x, y]) => x * dx + y * dy)
  const across = ring.map(([x, y]) => -x * dy + y * dx)
  const middle = (Math.min(...across) + Math.max(...across)) / 2
  const at = (t: number): Pt => [t * dx - middle * dy, t * dy + middle * dx]
  return [[at(Math.min(...along)), at(Math.max(...along))]]
}

/** The edges of a part's whole volume, its run on each vertex: the outline of its cut. */
function edgesOf(geometry: THREE.BufferGeometry): THREE.BufferGeometry {
  const edges = new THREE.EdgesGeometry(geometry, 10)
  const run = geometry.getAttribute('_run').getX(0)
  const count = edges.getAttribute('position').count
  edges.setAttribute('_run', new THREE.BufferAttribute(new Float32Array(count).fill(run), 1))
  return edges
}

/** The outline of what is cut off a floor's walls: drawn above each run's level only. */
function outlineMaterial(levels: THREE.DataTexture): THREE.LineBasicNodeMaterial {
  const material = new THREE.LineBasicNodeMaterial({
    color: new THREE.Color(OUTLINE),
    transparent: true,
    opacity: OUTLINE_OPACITY,
    depthWrite: false,
  })
  const run = int(round(attribute<'float'>('_run', 'float')))
  const level = textureLoad(levels, ivec2(run.mod(int(ROW)), run.div(int(ROW)))).r
  material.opacityNode = select(
    positionLocal.y.greaterThan(level.add(0.005)),
    materialOpacity,
    float(0),
  )
  material.alphaTest = 0.01
  return material
}

/** An extrusion's outline and holes, to find where a ray crosses its cut; `null` else. */
function outlinesOf(primitive: Primitive): Pt[][] | null {
  if (primitive.type !== 'extrusion') return null
  return [primitive.shape, ...primitive.holes].map((ring) =>
    ring.map((p) => [p[0]!, p[1]!] as const),
  )
}

/**
 * `material` with no vertex above its run's level (`_run`, read in `levels`), in its shadow
 * too; a part wholly above it, as a lintel over a door when its wall is cut down, folded
 * into a point (all its vertices on one, `_bottom` being the part's).
 */
export function cutDown<M extends THREE.NodeMaterial>(material: M, levels: THREE.DataTexture): M {
  const run = int(round(attribute<'float'>('_run', 'float')))
  const level = textureLoad(levels, ivec2(run.mod(int(ROW)), run.div(int(ROW)))).r
  const bottom = attribute<'float'>('_bottom', 'float')
  const lowered = vec3(positionLocal.x, min(positionLocal.y, level), positionLocal.z)
  material.positionNode = select<'vec3'>(
    level.lessThanEqual(bottom.add(0.001)),
    vec3(0, bottom, 0),
    lowered,
  )
  return material
}

/** A face of a wall's run (iteration 19): its top, the face on the left or on the right of
 * its line as drawn, or an end. */
export type FaceKind = 'top' | 'left' | 'right' | 'end'

/** A face of a run, and the segment of its axis it lies along (site metres). */
export interface RunFace {
  run: WallRun3D
  face: FaceKind
  along: readonly [Pt, Pt]
}

/**
 * Which face of `run` a surface facing `normal` (site, z up) at `point` (site metres, in
 * plan) is on, by the nearest segment of its axis: `null` for its bottom, or a run with no
 * axis.
 */
export function faceOf(
  run: WallRun3D,
  normal: readonly number[],
  point: readonly number[],
): { face: FaceKind; along: readonly [Pt, Pt] } | null {
  const [nx, ny, nz] = normal as [number, number, number]
  let along: readonly [Pt, Pt] | null = null
  let best = Infinity
  for (const segment of run.axis) {
    const d = distanceToSegment(point, segment)
    if (d < best) [along, best] = [segment, d]
  }
  if (!along || nz < -0.7) return null
  if (nz > 0.7) return { face: 'top', along }
  const [[ax, ay], [bx, by]] = along
  const length = Math.hypot(bx - ax, by - ay) * Math.hypot(nx, ny)
  const left = length > 0 ? (-(by - ay) * nx + (bx - ax) * ny) / length : 0
  return { face: left > 0.7 ? 'left' : left < -0.7 ? 'right' : 'end', along }
}

function distanceToSegment(p: readonly number[], [[ax, ay], [bx, by]]: readonly [Pt, Pt]): number {
  const [dx, dy] = [bx - ax, by - ay]
  const t = Math.max(
    0,
    Math.min(1, ((p[0]! - ax) * dx + (p[1]! - ay) * dy) / (dx * dx + dy * dy || 1)),
  )
  return Math.hypot(p[0]! - (ax + t * dx), p[1]! - (ay + t * dy))
}

/** The face of a floor's walls a ray's hit (as `cutHit` gives it) is on; `null` for
 * anything else, or a run's bottom. */
export function runFaceOf(hit: THREE.Intersection): RunFace | null {
  const cut = cuts.get(hit.object)
  if (!cut || !hit.face || hit.faceIndex === undefined || hit.faceIndex === null) return null
  const geometry = (hit.object as THREE.Mesh).geometry
  const run = cut.runs[Math.round(geometry.getAttribute('_run').getX(hit.faceIndex * 3))]
  if (!run) return null
  // Walls are drawn in the world's axes, their layer moved up to its floor: site (x, -z, y).
  const n = hit.face.normal.clone().transformDirection(hit.object.matrixWorld)
  const at = hit.object.worldToLocal(hit.point.clone())
  const found = faceOf(run, [n.x, -n.z, n.y], [at.x, -at.z])
  return found ? { run, ...found } : null
}

/**
 * The triangles of a floor's walls mesh on face `face` of the runs of `wall`, those along
 * one of `lines` (site metres: a wall's segment, its chords for an arc): their world
 * positions, nine numbers a triangle.
 */
export function faceTriangles(
  mesh: THREE.Object3D,
  wall: string,
  face: FaceKind,
  lines: readonly (readonly [Pt, Pt])[],
): number[] {
  const cut = cuts.get(mesh)
  if (!cut) return []
  const geometry = (mesh as THREE.Mesh).geometry
  const position = geometry.getAttribute('position')
  const runOf = geometry.getAttribute('_run')
  mesh.updateWorldMatrix(true, false)
  const [a, b, c] = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()]
  const [n, e] = [new THREE.Vector3(), new THREE.Vector3()]
  const found: number[] = []
  const onLine = (along: readonly [Pt, Pt]) =>
    lines.some((line) => along.every((p) => distanceToSegment(p, line) < 1e-3))
  cut.starts.forEach((start, k) => {
    const end = cut.starts[k + 1] ?? position.count
    const run = cut.runs[Math.round(runOf.getX(start))]
    if (!run || run.wall !== wall) return
    for (let v = start; v + 2 < end; v += 3) {
      a.fromBufferAttribute(position, v)
      b.fromBufferAttribute(position, v + 1)
      c.fromBufferAttribute(position, v + 2)
      n.subVectors(b, a).cross(e.subVectors(c, a)) // counter-clockwise: outwards
      if (n.lengthSq() < 1e-18) continue
      n.normalize()
      const centre = [(a.x + b.x + c.x) / 3, -(a.z + b.z + c.z) / 3]
      const on = faceOf(run, [n.x, -n.z, n.y], centre)
      if (on?.face !== face || !onLine(on.along)) continue
      for (const p of [a, b, c]) {
        p.applyMatrix4(mesh.matrixWorld)
        found.push(p.x, p.y, p.z)
      }
    }
  })
  return found
}

/** Whether an object is a floor's merged walls, which `WallBatches.hides` tests in plan. */
export function isWallBatch(object: THREE.Object3D): boolean {
  return cuts.has(object)
}

/**
 * The material to draw `object` with in `material`'s place: a copy cut down as it is when it
 * is a floor's walls (a ghost floor's walls go down with the others, iteration 19), else
 * `material` itself.
 */
export function cutLike(object: THREE.Object3D, material: THREE.NodeMaterial): THREE.Material {
  return cuts.get(object)?.levels.read(material) ?? material
}

/**
 * A ray's hit on a floor's walls as they are drawn cut down: the hit itself below its run's
 * level; above it, where the ray then crosses the cut's top inside the part's outline, its
 * face up; `null` where the ray goes on past the wall (a part folded away, or the ray
 * passing over the cut). A hit on anything else comes back as it is.
 */
export function cutHit(hit: THREE.Intersection, ray: THREE.Ray): THREE.Intersection | null {
  const cut = cuts.get(hit.object)
  if (!cut || hit.faceIndex === undefined || hit.faceIndex === null) return hit
  const vertex = hit.faceIndex * 3
  const geometry = (hit.object as THREE.Mesh).geometry
  const run = Math.round(geometry.getAttribute('_run').getX(vertex))
  const bottom = geometry.getAttribute('_bottom').getX(vertex)
  const level = cut.levels.levels[run] ?? WHOLE
  if (level <= bottom + 0.001) return null
  if (hit.object.worldToLocal(hit.point.clone()).y <= level + 1e-4) return hit
  const top = hit.object.localToWorld(new THREE.Vector3(0, level, 0)).y
  const along = ray.direction.y ? (top - ray.origin.y) / ray.direction.y : -1
  if (along < 0) return null
  const point = ray.at(along, new THREE.Vector3())
  const local = hit.object.worldToLocal(point.clone())
  const site: Pt = [local.x, -local.z]
  const outlines = cut.outlines[partOf(cut.starts, vertex)]
  if (!outlines || !pointInRing(site, outlines[0]!)) return null
  if (outlines.slice(1).some((hole) => pointInRing(site, hole))) return null
  return {
    ...hit,
    point,
    distance: ray.origin.distanceTo(point),
    face: hit.face && { ...hit.face, normal: new THREE.Vector3(0, 1, 0) },
  }
}

/** The part a vertex of a merged buffer is in: the last whose first vertex is not after it. */
function partOf(starts: Uint32Array, vertex: number): number {
  let low = 0
  let high = starts.length - 1
  while (low < high) {
    const middle = (low + high + 1) >> 1
    if (starts[middle]! <= vertex) low = middle
    else high = middle - 1
  }
  return low
}

/** The line a wall is drawn on: its run's (`line`), or its own centre line. */
function lineOf(primitive: Primitive): readonly Point[] | null {
  if (primitive.type === 'polyline') return primitive.points.length > 1 ? primitive.points : null
  const line = primitive.properties.line
  if (!Array.isArray(line) || line.length < 2) return null
  const points = line.filter(
    (p): p is number[] =>
      Array.isArray(p) && p.length >= 2 && p.every((v) => typeof v === 'number'),
  )
  return points.length === line.length ? points : null
}

/**
 * Which of a volume's faces show its bricks: 1 on each of their vertices, 0 elsewhere. Its
 * vertical faces, all of them for `both` (or with no line to tell the sides apart), else
 * those facing that side of the segment of `line` nearest to them; never its top or bottom.
 */
function brickFaces(
  geometry: THREE.BufferGeometry,
  line: readonly Point[] | null,
  on: 'left' | 'right' | 'both',
): Float32Array {
  if (!geometry.getAttribute('normal')) geometry.computeVertexNormals()
  const position = geometry.getAttribute('position')
  const normal = geometry.getAttribute('normal')
  const faces = new Float32Array(position.count)
  const sided = on !== 'both' && line !== null && line.length > 1
  for (let i = 0; i + 2 < position.count; i += 3) {
    const nx = normal.getX(i) + normal.getX(i + 1) + normal.getX(i + 2)
    const ny = normal.getY(i) + normal.getY(i + 1) + normal.getY(i + 2)
    const nz = normal.getZ(i) + normal.getZ(i + 1) + normal.getZ(i + 2)
    const size = Math.hypot(nx, ny, nz)
    if (!size || Math.abs(ny / size) > 0.5) continue // a top or a bottom
    if (sided) {
      // Site (x, y) is world (x, -y): the centre of the face on the site.
      const x = (position.getX(i) + position.getX(i + 1) + position.getX(i + 2)) / 3
      const y = -(position.getZ(i) + position.getZ(i + 1) + position.getZ(i + 2)) / 3
      const [dx, dy] = nearestDirection(line, x, y)
      // The segment's left in world x and z is (-dy, -dx).
      const left = (nx * -dy + nz * -dx) / size
      if (on === 'left' ? left < 0.9 : left > -0.9) continue
    }
    faces.fill(1, i, i + 3)
  }
  return faces
}

/** The direction, a unit vector, of the segment of `line` nearest to (x, y). */
function nearestDirection(line: readonly Point[], x: number, y: number): [number, number] {
  let best: [number, number] = [1, 0]
  let nearest = Infinity
  for (let n = 1; n < line.length; n++) {
    const [ax, ay] = line[n - 1] as [number, number]
    const [bx, by] = line[n] as [number, number]
    const length = Math.hypot(bx - ax, by - ay)
    if (!length) continue
    const [dx, dy] = [(bx - ax) / length, (by - ay) / length]
    const t = Math.min(Math.max((x - ax) * dx + (y - ay) * dy, 0), length)
    const distance = Math.hypot(ax + dx * t - x, ay + dy * t - y)
    if (distance < nearest) [nearest, best] = [distance, [dx, dy]]
  }
  return best
}

/** A geometry ready to merge: its run and its own bottom on every vertex. */
function tag(geometry: THREE.BufferGeometry, run: number): void {
  const count = geometry.getAttribute('position').count
  const bottom = box(geometry).min.y
  geometry.setAttribute('_run', new THREE.BufferAttribute(new Float32Array(count).fill(run), 1))
  geometry.setAttribute(
    '_bottom',
    new THREE.BufferAttribute(new Float32Array(count).fill(bottom), 1),
  )
}

/** A volume's geometry as the batches take it. */
export function wallGeometry(geometry: THREE.BufferGeometry): THREE.BufferGeometry {
  const flat = geometry.index ? geometry.toNonIndexed() : geometry
  if (flat !== geometry) geometry.dispose()
  flat.deleteAttribute('uv')
  return flat
}

function box(geometry: THREE.BufferGeometry): THREE.Box3 {
  if (!geometry.boundingBox) geometry.computeBoundingBox()
  return geometry.boundingBox!
}

function merged(batch: Part[]): THREE.Mesh {
  // A batch of bricks, all of its parts with the attribute (no bricks on a part without it).
  if (batch.some((p) => p.geometry.getAttribute('_brick')))
    for (const { geometry } of batch)
      if (!geometry.getAttribute('_brick')) {
        const count = geometry.getAttribute('position').count
        geometry.setAttribute('_brick', new THREE.BufferAttribute(new Float32Array(count), 1))
      }
  const ids: string[] = []
  const starts: number[] = []
  let vertices = 0
  for (const { primitive, geometry } of batch) {
    ids.push(primitive.id)
    starts.push(vertices)
    vertices += geometry.getAttribute('position').count
  }
  const geometry = mergeGeometries(batch.map((p) => p.geometry))
  for (const part of batch) part.geometry.dispose()
  const { primitive, material } = batch[0]!
  const mesh = new THREE.Mesh(geometry, material)
  mesh.name = `walls:${primitive.layer}:${primitive.kind}:${material.uuid.slice(0, 8)}`
  mesh.castShadow = true
  mesh.receiveShadow = true
  mesh.userData = {
    layer: primitive.layer,
    kind: primitive.kind,
    ids,
    starts: Uint32Array.from(starts),
    primitives: batch.length,
  }
  return mesh
}
