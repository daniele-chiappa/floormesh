import * as THREE from 'three/webgpu'
import { describe, expect, it } from 'vitest'

import type { FloorScene, Primitive } from '@floormesh/contracts'

import {
  openingObject,
  openingOf,
  setLeafColor,
  setOpenness,
  type OpeningPrimitive,
} from '../openings'
import { createPrimitiveRenderer } from '../primitives'

function opening(fields: Partial<OpeningPrimitive> = {}): OpeningPrimitive {
  return {
    id: 'd1',
    floor: 'A1',
    layer: 'openings',
    kind: 'door',
    tags: [],
    properties: {},
    style: { fill: '#b08d57', stroke: '#5d6773', stroke_width: null, opacity: 1, pattern: null },
    draw_order: 32,
    type: 'opening',
    center: [5.5, 0],
    theta: 0,
    width: 1,
    depth: 0.6,
    sill: 0,
    head: 2.1,
    motion: 'swing',
    leaves: 1,
    hinge: 'left',
    leaf: 0.05,
    panels: 1,
    columns: 1,
    rows: 1,
    sources: [],
    timeout: 30,
    ...fields,
  }
}

/** Where a point of a leaf (in its pivot's frame) is in the opening's frame. */
function at(group: THREE.Group, leaf: number, point: [number, number, number]): THREE.Vector3 {
  group.updateMatrixWorld(true)
  const pivot = openingOf(group)!.leaves[leaf]!.pivot
  const world = pivot.localToWorld(new THREE.Vector3(...point))
  return group.worldToLocal(world)
}

describe('openings', () => {
  it('stand where they are, turned along their wall', () => {
    const group = openingObject(opening({ center: [5.5, 2], theta: Math.PI / 2 }), '3d')
    expect(group.position.x).toBeCloseTo(5.5)
    expect(group.position.z).toBeCloseTo(-2) // site y is world -z
    expect(group.rotation.y).toBeCloseTo(Math.PI / 2)
    expect(openingOf(group)).toMatchObject({ opening: 'd1', openness: 0 })
  })

  it('swing their leaves towards their front, from the hinges', () => {
    const left = openingObject(opening(), '3d')
    setOpenness(left, 1)
    // The leaf's far edge (1 m from its hinge) ends up in front, at the left jamb.
    const edge = at(left, 0, [1, 1, 0])
    expect(edge.x).toBeCloseTo(-0.5)
    expect(edge.z).toBeCloseTo(1) // the front is +z
    const right = openingObject(opening({ hinge: 'right' }), '3d')
    setOpenness(right, 1)
    const other = at(right, 0, [-1, 1, 0])
    expect(other.x).toBeCloseTo(0.5)
    expect(other.z).toBeCloseTo(1)

    const double = openingObject(opening({ leaves: 2, width: 2 }), '3d')
    setOpenness(double, 0.5)
    const [a, b] = openingOf(double)!.leaves
    expect(a!.pivot.rotation.y).toBeCloseTo(-Math.PI / 4)
    expect(b!.pivot.rotation.y).toBeCloseTo(Math.PI / 4)
  })

  it('slide, roll up and tilt', () => {
    const gate = openingObject(opening({ kind: 'gate', motion: 'slide', width: 4 }), '3d')
    setOpenness(gate, 0.75)
    expect(openingOf(gate)!.leaves[0]!.pivot.position.x).toBeCloseTo(-2 - 3) // 3 m to its left
    setOpenness(gate, 0)
    expect(openingOf(gate)!.leaves[0]!.pivot.position.x).toBeCloseTo(-2)

    const bay = openingObject(
      opening({ kind: 'sectional_door', motion: 'roll', width: 4, head: 4 }),
      '3d',
    )
    setOpenness(bay, 1)
    expect(openingOf(bay)!.leaves[0]!.pivot.scale.y).toBeCloseTo(0.04) // a rolled-up edge stays
    setOpenness(bay, 2) // clamped
    expect(openingOf(bay)!.openness).toBe(1)

    const window = openingObject(
      opening({ kind: 'window', motion: 'tilt', sill: 1, head: 2.2 }),
      '3d',
    )
    setOpenness(window, 1)
    expect(openingOf(window)!.leaves[0]!.pivot.rotation.x).toBeCloseTo(Math.PI / 12)
  })

  it('fold like an accordion towards the jamb, or from the middle with two leaves', () => {
    const door = openingObject(opening({ motion: 'fold', panels: 4, width: 1.6 }), '3d')
    const [leaf] = openingOf(door)!.leaves
    expect(leaf!.joints).toHaveLength(4)
    setOpenness(door, 1)
    // The first panel turns towards the front, the next back, and so on: a zigzag.
    expect(leaf!.joints!.map((j) => j.rotation.y / ((Math.PI * 80) / 180))).toEqual([-1, 2, -2, 2])
    door.updateMatrixWorld(true)
    const end = door.worldToLocal(
      new THREE.Vector3(1.6 / 4, 0, 0).applyMatrix4(leaf!.joints![3]!.matrixWorld),
    )
    expect(end.x).toBeCloseTo(-0.8 + 1.6 * Math.cos((Math.PI * 80) / 180)) // folded up at its jamb

    const pair = openingObject(opening({ motion: 'fold', panels: 3, leaves: 2 }), '2d')
    expect(openingOf(pair)!.leaves.map((l) => [l.closed, l.joints!.length])).toEqual([
      [-0.5, 3],
      [0.5, 3],
    ])
  })

  it('slide into the wall, faded into a dashed pocket seen from above', () => {
    const pocket = openingObject(opening({ motion: 'pocket' }), '2d')
    const outline = pocket.children.find(
      (c) => c instanceof THREE.Line && c.material instanceof THREE.LineDashedNodeMaterial,
    )
    expect(outline).toBeDefined()
    setOpenness(pocket, 1)
    const [leaf] = openingOf(pocket)!.leaves
    expect(leaf!.pivot.position.x).toBeCloseTo(-1.5) // its whole width into the wall
    expect(leaf!.fade!.opacity).toBeCloseTo(0.3)
  })

  it('divide windows into panes, and sectional doors into sections', () => {
    const window = opening({
      kind: 'window',
      leaves: 2,
      width: 1.8,
      columns: 3,
      rows: 2,
      sill: 1,
      head: 2.2,
    })
    const solid = openingObject(window, '3d')
    // Each leaf: the bar of a column crossing it, and the bar of its row.
    expect(openingOf(solid)!.leaves.map((l) => l.pivot.children.length)).toEqual([3, 3])
    const flat = openingObject(window, '2d')
    const ticks = flat.children.find((c) => c instanceof THREE.LineSegments) as THREE.LineSegments
    expect(ticks.geometry.getAttribute('position').count).toBe(4) // two ticks across its line

    const bay = openingObject(
      opening({ kind: 'sectional_door', motion: 'roll', width: 4, head: 4, panels: 5 }),
      '3d',
    )
    expect(openingOf(bay)!.leaves[0]!.pivot.children).toHaveLength(1 + 4) // its panel, 4 grooves
  })

  it('in 2D, sweep an arc and fade a rolled-up door', () => {
    const door = openingObject(opening(), '2d', 320)
    const lines = door.children.filter((c) => c instanceof THREE.Line)
    expect(lines).toHaveLength(2) // the arc, and the hairline across the opening
    expect(door.children.every((c) => c.renderOrder === 320)).toBe(true)

    const bay = openingObject(opening({ kind: 'sectional_door', motion: 'roll' }), '2d')
    setOpenness(bay, 1)
    const band = openingOf(bay)!.leaves[0]!.pivot.children[0] as THREE.Mesh
    expect((band.material as THREE.Material).opacity).toBeCloseTo(0.15)
  })

  it('take the colour of a state, and give it back', () => {
    const group = openingObject(opening(), '3d')
    const leaf = openingOf(group)!.leaves[0]!.pivot.children[0] as THREE.Mesh
    const material = leaf.material as THREE.MeshStandardNodeMaterial
    setLeafColor(group, '#e24b4a')
    expect(material.color.getHexString()).toBe(new THREE.Color('#e24b4a').getHexString())
    setLeafColor(group, null)
    expect(material.color.getHexString()).toBe(new THREE.Color('#b08d57').getHexString())
  })

  it('are drawn by both renderers, with their layer and kind; lintels only in 3D', () => {
    const lintel = {
      id: 'd1:lintel',
      floor: 'A1',
      layer: 'walls',
      kind: 'lintel',
      tags: [],
      properties: { opening: 'd1', wall: 'w1' },
      style: { fill: '#3a414b', stroke: null, stroke_width: null, opacity: 1, pattern: null },
      draw_order: 30,
      type: 'extrusion',
      shape: [
        [5, -0.1],
        [6, -0.1],
        [6, 0.1],
        [5, 0.1],
      ],
      holes: [],
      base_z: 2.1,
      height: 0.9,
    } satisfies Extract<Primitive, { type: 'extrusion' }>
    const scene: FloorScene = {
      schema_version: 1,
      north: null,
      site: 's',
      floor: { id: 'A1', name: null, elevation: 0, height: null, slab: 0.25, ceiling: null },
      bounds: { min: [0, 0], max: [10, 10] },
      primitives: [opening(), lintel],
    }
    for (const mode of ['2d', '3d'] as const) {
      const layer = createPrimitiveRenderer(mode).build(scene)
      // In 2D an object of its own; in 3D the instances of its layer and kind.
      const child = layer.group.getObjectByName(mode === '2d' ? 'd1' : 'door:openings')!
      expect(child.userData).toMatchObject({ layer: 'openings', kind: 'door' })
      const drawn =
        mode === '2d' ? [openingOf(child)?.opening] : Object.keys(layer.openings!.inspect())
      expect(drawn).toEqual(['d1'])
      // A plan is cut below the lintel: in 2D the door shows its gap in the wall.
      expect(layer.skipped).toEqual(mode === '2d' ? ['d1:lintel'] : [])
      layer.setLayers({ show: [], hide: ['openings'] })
      expect(child.visible).toBe(false)
      layer.dispose()
    }
  })
})

describe('openings in 3D, instanced (iteration 21)', () => {
  const window = opening({
    id: 'w1',
    kind: 'window',
    leaves: 2,
    width: 1.8,
    columns: 3,
    rows: 2,
    sill: 1,
    head: 2.2,
    center: [2, 0],
  })
  const scene: FloorScene = {
    schema_version: 1,
    north: null,
    site: 's',
    floor: { id: 'A1', name: null, elevation: 0, height: null, slab: 0.25, ceiling: null },
    bounds: { min: [0, 0], max: [10, 10] },
    primitives: [opening(), opening({ id: 'd2', center: [8, 0] }), window],
  }

  /** Where an instance's box is, and its colour. */
  function instance(mesh: THREE.InstancedMesh, index: number) {
    const matrix = new THREE.Matrix4()
    mesh.getMatrixAt(index, matrix)
    const at = new THREE.Vector3()
    const size = new THREE.Vector3()
    matrix.decompose(at, new THREE.Quaternion(), size)
    const color = new THREE.Color()
    mesh.getColorAt(index, color)
    return { at, size, color: color.getHexString() }
  }

  it('are a box instanced a layer and kind, opaque and glass, each knowing its opening', () => {
    const layer = createPrimitiveRenderer('3d').build(scene)
    const doors = layer.group.getObjectByName('door:openings')!
    const windows = layer.group.getObjectByName('window:openings')!

    expect(doors.userData).toMatchObject({ layer: 'openings', kind: 'door', primitives: 2 })
    const [boxes] = doors.children as [THREE.InstancedMesh]
    expect(doors.children).toHaveLength(1) // doors have no glass
    expect(boxes.count).toBe(2 * 4) // two jambs, a head and a leaf each
    expect(boxes.userData.ids).toEqual([...Array(4).fill('d1'), ...Array(4).fill('d2')])
    const [frames, glass] = windows.children as [THREE.InstancedMesh, THREE.InstancedMesh]
    expect([frames.count, glass.count]).toEqual([3 + 2 * 2, 2]) // its frame and bars; its panes
    expect((glass.material as THREE.Material).transparent).toBe(true)
    expect(layer.group.children.filter((c) => c.userData.kind !== 'lintel')).toHaveLength(2)
    layer.dispose()
  })

  it('move and take the colour of their entity, their leaves alone', () => {
    const layer = createPrimitiveRenderer('3d').build(scene)
    const [boxes] = layer.group.getObjectByName('door:openings')!.children as [THREE.InstancedMesh]
    const [frames, glass] = layer.group.getObjectByName('window:openings')!.children as [
      THREE.InstancedMesh,
      THREE.InstancedMesh,
    ]
    const leaf = 3 // d1's: after its two jambs and its head
    expect(instance(boxes, leaf).at.x).toBeCloseTo(5.5)

    const said: Record<string, { openness: number; color: string | null }> = {
      d1: { openness: 1, color: '#e24b4a' },
      w1: { openness: 0, color: '#3c8ce7' },
    }
    layer.openings!.update((id) => said[id] ?? { openness: 0, color: null })
    // Swung open towards its front: its middle half its width in front of its hinge.
    const open = instance(boxes, leaf)
    expect(open.at.x).toBeCloseTo(5.0)
    expect(open.at.z).toBeCloseTo(0.5)
    expect(open.color).toBe(new THREE.Color('#e24b4a').getHexString())
    expect(instance(boxes, 0).color).toBe(new THREE.Color('#5d6773').getHexString()) // its jamb
    expect(instance(boxes, 4 + leaf).at.x).toBeCloseTo(8) // d2 stays shut
    expect(instance(glass, 0).color).toBe(new THREE.Color('#3c8ce7').getHexString())
    expect(instance(frames, 3).color).toBe(new THREE.Color('#5d6773').getHexString()) // a bar
    expect(layer.openings!.inspect()).toMatchObject({
      d1: { kind: 'door', openness: 1, color: '#e24b4a' },
      d2: { openness: 0, color: null },
    })
    // Its own colour back.
    layer.openings!.update(() => ({ openness: 1, color: null }))
    expect(instance(boxes, leaf).color).toBe(new THREE.Color('#b08d57').getHexString())
    // A ghost floor's: no colours.
    layer.openings!.ghost()
    expect(boxes.instanceColor).toBeNull()
    layer.dispose()
  })
})
