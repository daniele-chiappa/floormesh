import * as THREE from 'three/webgpu'
import { describe, expect, it } from 'vitest'

import type { FloorScene, Primitive } from '@floormesh/contracts'
import { createPrimitiveRenderer } from '../primitives'
import {
  bandWidth,
  CUT_MS,
  cutHit,
  cutLike,
  faceOf,
  faceTriangles,
  isWallBatch,
  lookedPast,
  runFaceOf,
  levelOf,
  WallBatches,
  WHOLE,
  type WallRun3D,
} from '../walls3d'

const style = { fill: '#cccccc', stroke: '#333333', stroke_width: 0.05, opacity: 1, pattern: null }

function scene(...primitives: Primitive[]): FloorScene {
  return {
    schema_version: 1,
    north: null,
    site: 'demo',
    floor: { id: 'A1', name: null, elevation: 0, height: 3, slab: 0.25, ceiling: 3 },
    bounds: { min: [0, 0], max: [10, 10] },
    primitives,
  }
}

/** A volume from `x0` to `x1` along x, 20 cm thick, from `base` up to `top`. */
function volume(id: string, x0: number, x1: number, more: Record<string, unknown> = {}) {
  return {
    id,
    floor: 'A1',
    layer: 'A-WALL',
    kind: 'wall',
    tags: [],
    draw_order: 0,
    style,
    type: 'extrusion',
    shape: [
      [x0, 0],
      [x1, 0],
      [x1, 0.2],
      [x0, 0.2],
      [x0, 0],
    ],
    holes: [],
    base_z: 0,
    height: 3,
    properties: {},
    ...more,
  } as unknown as Primitive
}

const run = (flags: Partial<WallRun3D> = {}): WallRun3D => ({
  id: 'w',
  wall: 'w',
  layer: 'A-WALL',
  kind: 'wall',
  base: 0,
  top: 3,
  line: null,
  keepWhole: false,
  alwaysLow: false,
  axis: [],
  ...flags,
})

/** A run along a straight segment, from `a` to `b` (site metres). */
const along = (a: [number, number], b: [number, number], flags: Partial<WallRun3D> = {}) =>
  run({ axis: [[a, b]], ...flags })

/** What a ray from `origin` along `direction` (world) hits on the walls as drawn. */
function drawnHit(group: THREE.Object3D, origin: number[], direction: number[]) {
  group.updateMatrixWorld(true)
  const ray = new THREE.Ray(
    new THREE.Vector3(...origin),
    new THREE.Vector3(...direction).normalize(),
  )
  const raycaster = new THREE.Raycaster(ray.origin, ray.direction)
  for (const hit of raycaster.intersectObject(group, true)) {
    const drawn = cutHit(hit, ray)
    if (drawn) return { y: +drawn.point.y.toFixed(3), up: drawn.face?.normal.y }
  }
  return null
}

describe('walls cut down (iteration 19)', () => {
  it('stand whole, at the plinth, or as their flags say', () => {
    const view = (mode: 'high' | 'cut' | 'low') => ({ mode, plinth: 0.3 })

    expect(levelOf(run(), view('high'))).toBe(WHOLE)
    expect(levelOf(run(), view('low'))).toBe(0.3)
    expect(levelOf(run(), view('cut'))).toBe(WHOLE) // the camera looks past none
    expect(levelOf(run(), view('cut'), true)).toBe(0.3)
    expect(levelOf(run({ keepWhole: true }), view('low'))).toBe(WHOLE)
    expect(levelOf(run({ alwaysLow: true }), view('cut'))).toBe(0.3)
    expect(levelOf(run({ alwaysLow: true }), view('high'))).toBe(WHOLE)
    // Selected in the editor: whole, every run of the wall.
    const selected = { ...view('low'), whole: new Set(['w']) }
    expect(levelOf(run({ id: 'w:r2' }), selected)).toBe(WHOLE)
    expect(levelOf(run({ id: 'v', wall: 'v' }), selected)).toBe(0.3)
  })

  it('cut a floor’s walls in their material, not its racks', () => {
    const rack = { ...volume('rack', 6, 8), kind: 'rack', layer: 'RACKS' } as Primitive
    const layer = createPrimitiveRenderer('3d').build(scene(volume('w', 0, 4), rack))
    const walls = layer.group.children.find((c) => c.name.startsWith('walls:')) as THREE.Mesh
    const racks = layer.group.getObjectByName('rack') as THREE.Mesh

    expect((walls.material as THREE.NodeMaterial).positionNode).not.toBeNull()
    expect((racks.material as THREE.NodeMaterial).positionNode).toBeNull()
    expect(walls.geometry.getAttribute('_bottom').getX(0)).toBe(0)
  })

  it('say how many runs and meshes they have, and which stand lower than their top', () => {
    const glass = volume('g', 8, 9, { style: { ...style, opacity: 0.35 } })
    const layer = createPrimitiveRenderer('3d').build(
      scene(volume('a', 0, 4), volume('b', 4, 8, { properties: { keep_whole: true } }), glass),
    )
    const inspect = () => layer.inspectWalls!()

    expect(inspect()).toEqual({ runs: 3, down: [], meshes: 2 }) // a material each, glass apart
    layer.setWalls!({ mode: 'low', plinth: 0.3 })
    expect(inspect().down).toEqual(['a', 'g'])
    layer.setWalls!({ mode: 'high', plinth: 0.3 })
    expect(inspect().down).toEqual([])
  })

  it('are picked as they are drawn: below the cut, on its top, or not at all', () => {
    const wall = volume('w', 0, 4)
    // A lintel, over a door, of the wall's run: down with it, folded away below its bottom.
    const lintel = volume('w:lintel', 5, 6, { kind: 'lintel', base_z: 2.1, height: 0.9 })
    ;(lintel as { properties: object }).properties = { wall: 'w' }
    const layer = createPrimitiveRenderer('3d').build(scene(wall, lintel))
    const down = [0, -1, 0]
    // Site (x, y) is world (x, -y): the wall's middle is at world z = -0.1.
    const fromAbove = (x: number) => drawnHit(layer.group, [x, 10, -0.1], down)
    const level = (y: number) => drawnHit(layer.group, [2, y, 5], [0, 0, -1])

    expect(fromAbove(2)).toEqual({ y: 3, up: 1 })
    expect(fromAbove(5.5)?.y).toBeCloseTo(3) // the lintel's top
    layer.setWalls!({ mode: 'low', plinth: 0.3 })
    expect(fromAbove(2)).toEqual({ y: 0.3, up: 1 }) // the top of what is left
    expect(level(2)).toBeNull() // over it
    expect(level(0.2)?.y).toBeCloseTo(0.2) // against it
    expect(fromAbove(5.5)).toBeNull() // the lintel folded away
    layer.setWalls!({ mode: 'high', plinth: 0.3 })
    expect(fromAbove(2)).toEqual({ y: 3, up: 1 })
    // Selected in the editor, the wall stands whole, its lintel with it.
    layer.setWalls!({ mode: 'low', plinth: 0.3, whole: new Set(['w']) })
    expect(fromAbove(2)).toEqual({ y: 3, up: 1 })
    expect(fromAbove(5.5)?.y).toBeCloseTo(3)
  })

  it('have faces: a top, one on either side of their line as drawn, and ends', () => {
    const r = along([0, 0], [10, 0])
    const face = (normal: number[], at: number[] = [5, 0]) => faceOf(r, normal, at)?.face

    expect(face([0, 0, 1])).toBe('top')
    expect(face([0, 1, 0])).toBe('left') // walking from (0, 0) to (10, 0), y is on the left
    expect(face([0, -1, 0])).toBe('right')
    expect(face([1, 0, 0], [10, 0])).toBe('end')
    expect(face([0, 0, -1])).toBeUndefined() // its bottom
  })

  it('light up a face of a wall’s segment, its runs on it, the one under a ray', () => {
    // Wall w: from (0, 0) to (10, 0) in two runs (a node at 4), then up to (10, 5).
    const run = (id: string, x0: number, x1: number, line: number[][]) =>
      volume(id, x0, x1, { properties: { wall: 'w', line } })
    const up = {
      ...volume('w:r3', 10, 10.2),
      shape: [
        [10, 0],
        [10.2, 0],
        [10.2, 5],
        [10, 5],
        [10, 0],
      ],
      properties: {
        wall: 'w',
        line: [
          [10.1, 0],
          [10.1, 5],
        ],
      },
    } as unknown as Primitive
    const layer = createPrimitiveRenderer('3d').build(
      scene(
        run('w', 0, 4, [
          [0, 0.1],
          [4, 0.1],
        ]),
        run('w:r2', 4, 10, [
          [4, 0.1],
          [10, 0.1],
        ]),
        up,
      ),
    )
    const mesh = layer.group.children.find((c) => c.name.startsWith('walls:'))!
    const segment = [
      [
        [0, 0.1],
        [10, 0.1],
      ],
    ] as const
    const left = faceTriangles(mesh, 'w', 'left', segment)

    expect(left).toHaveLength(2 * 2 * 9) // two runs, two triangles each
    expect(new Set(left.filter((_, i) => i % 3 === 2).map((z) => +z.toFixed(3)))).toEqual(
      new Set([-0.2]),
    ) // site y 0.2
    expect(faceTriangles(mesh, 'w', 'top', segment)).toHaveLength(2 * 2 * 9)
    expect(faceTriangles(mesh, 'other', 'top', segment)).toEqual([])
    // A ray down on the second run's top: its face, along its line.
    layer.group.updateMatrixWorld(true)
    const raycaster = new THREE.Raycaster(
      new THREE.Vector3(7, 10, -0.1),
      new THREE.Vector3(0, -1, 0),
    )
    const [hit] = raycaster.intersectObject(layer.group, true)
    const found = runFaceOf(hit!)
    expect([found?.run.id, found?.face, found?.along]).toEqual([
      'w:r2',
      'top',
      [
        [4, 0.1],
        [10, 0.1],
      ], // its own line, on the wall's segment
    ])
  })

  it('go down in a ghost floor as they do on the floor, its material theirs to dispose of', () => {
    const rack = { ...volume('rack', 6, 8), kind: 'rack', layer: 'RACKS' } as Primitive
    const layer = createPrimitiveRenderer('3d').build(scene(volume('w', 0, 4), rack))
    const walls = layer.group.children.find((c) => c.name.startsWith('walls:'))!
    const ghost = new THREE.MeshBasicNodeMaterial({ transparent: true, opacity: 0.15 })

    const cut = cutLike(walls, ghost) as THREE.NodeMaterial
    expect(cut).not.toBe(ghost)
    expect(cut.positionNode).not.toBeNull()
    expect(cut.opacity).toBe(0.15)
    expect(cutLike(layer.group.getObjectByName('rack')!, ghost)).toBe(ghost)
    let disposed = false
    cut.addEventListener('dispose', () => (disposed = true))
    layer.dispose()
    expect(disposed).toBe(true)
  })

  it('go down where the camera looks past them, in a band widening to the target', () => {
    // The camera south of the target, 20 m off: the band is ±5 m wide at the target.
    const eye = { camera: [10, -10] as const, target: [10, 10] as const }
    const runs = [
      along([0, 0], [20, 0]), // across the line of sight, between them
      along([0, 15], [20, 15]), // behind the target
      along([13, 8], [20, 8]), // beside the line of sight, in the band
      along([16, 8], [20, 8]), // beside it, out of the band
      along([10, -5], [10, 5]), // along the line of sight: never in the way
      along([0, 0], [20, 0], { keepWhole: true }),
      run({
        axis: [
          [
            [5, 3],
            [8, 3],
          ],
          [
            [8, 3],
            [12, 3],
          ],
        ],
      }), // a line of segments, one across
    ]

    expect(bandWidth(eye)).toBe(5)
    expect([...lookedPast(runs, eye)]).toEqual([0, 2, 6])
    expect(bandWidth({ camera: [0, 0], target: [0, 8] })).toBe(4) // never under 4 m
    expect(lookedPast(runs, { camera: [10, 10], target: [10, 10] }).size).toBe(0) // from above
  })

  it('go down to their plinth and back up in a moment, the outline of the cut above it', () => {
    const batches = new WallBatches()
    const geometry = (x: number) =>
      new THREE.BoxGeometry(1, 3, 0.2).translate(x, 1.5, 0).toNonIndexed()
    batches.add(volume('w', 0, 1), geometry(0.5), new THREE.MeshStandardNodeMaterial())
    const [mesh] = batches.build()
    const level = () => batches.levels!.levels[0]
    const view = { mode: 'low' as const, plinth: 0.3 }

    batches.apply(view, undefined, 1000)
    expect(level()).toBeCloseTo(3) // setting off from its top
    batches.step(1000 + CUT_MS / 2)
    expect(level()).toBeCloseTo(1.65) // half way, eased
    expect(batches.step(1000 + CUT_MS)).toBe(false) // there
    expect(level()).toBeCloseTo(0.3)
    batches.apply({ ...view, mode: 'high' }, undefined, 2000)
    batches.step(2000 + CUT_MS)
    expect(level()).toBe(WHOLE) // back up, whole
    const outline = mesh!.getObjectByName('cut') as THREE.LineSegments
    expect(outline.geometry.getAttribute('_run').getX(0)).toBe(0)
    expect(new THREE.Raycaster().intersectObject(outline)).toEqual([]) // never picked
  })

  it('stand between two points as they are drawn, their base to their level', () => {
    const batches = new WallBatches()
    const geometry = () => new THREE.BoxGeometry(4, 3, 0.2).translate(2, 1.5, 0).toNonIndexed()
    // From x 0 to 4 along y 0, 3 m high; the line of sight from the south to the north.
    const wall = volume('w', 0, 4, {
      properties: {
        line: [
          [0, 0],
          [4, 0],
        ],
      },
    })
    batches.add(wall, geometry(), new THREE.MeshStandardNodeMaterial())
    const [mesh] = batches.build()
    const sight = (z: number) => batches.hides([2, -5, z], [2, 5, 0.5])

    expect(sight(1.5)).toBe(true) // through the wall
    expect(sight(8)).toBe(false) // over it: 4.25 m up where it crosses
    expect(batches.hides([2, -5, 1], [2, -1, 0.5])).toBe(false) // short of it
    expect(batches.hides([-5, 0, 1], [9, 0, 1])).toBe(false) // along its line
    batches.apply({ mode: 'low', plinth: 0.3 })
    expect(sight(1.5)).toBe(false) // cut down below the line
    expect(batches.hides([2, -5, 0.2], [2, 5, 0.2])).toBe(true) // the plinth still there
    // The engine's labels test them so, not against their triangles (iteration 20).
    expect([isWallBatch(mesh!), isWallBatch(new THREE.Mesh())]).toEqual([true, false])
  })
})
