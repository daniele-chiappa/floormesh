import * as THREE from 'three/webgpu'
import { describe, expect, it } from 'vitest'

import { InstanceGroup } from '../instances'

function geometry(): THREE.BufferGeometry {
  const g = new THREE.BufferGeometry()
  g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(9), 3))
  g.setAttribute('color', new THREE.BufferAttribute(new Float32Array(9), 3))
  g.setAttribute('_part', new THREE.BufferAttribute(new Float32Array([0, 1, 1]), 1))
  return g
}

describe('instance groups', () => {
  it('in 3D, are lit and move parts of each instance on their own', () => {
    const group = new InstanceGroup('3d:agv/fallback', geometry(), ['body', 'fork'], {
      capacity: 2,
      lit: true,
    })
    group.add('a')
    group.add('b')
    group.setOffsets('b', new Map([[1, [0, 0.5, 0]]]))

    expect(group.offset('a', 1)).toEqual([0, 0, 0])
    expect(group.offset('b', 1)).toEqual([0, 0.5, 0])
    const mesh = group.root.children[0] as THREE.InstancedMesh
    expect((mesh.material as THREE.Material).type).toContain('Standard')
    expect(mesh.castShadow).toBe(true)

    // Removing an instance moves the last one into its slot, with its offsets.
    group.remove('a')
    expect(group.offset('b', 1)).toEqual([0, 0.5, 0])
    // Growing keeps them too.
    for (const id of ['c', 'd', 'e']) group.add(id)
    expect(group.capacity).toBeGreaterThanOrEqual(4)
    expect(group.offset('b', 1)).toEqual([0, 0.5, 0])
    expect(group.offset('e', 1)).toEqual([0, 0, 0])
  })

  it('in 3D, move parts along the model’s axes, turned with it', () => {
    const group = new InstanceGroup('3d:elevator/fallback', geometry(), ['body', 'door_left'], {
      lit: true,
    })
    const at = (theta: number) => ({ x: 0, y: 0, z: 0, theta, scaleLength: 1, scaleWidth: 1 })
    const drawn = () => group.offset('car', 1).map((v) => Math.round(v * 1e6) / 1e6 + 0)
    group.add('car')
    group.place('car', at(Math.PI / 2))
    // Its left leaf slides to its left: the model's +y, glTF's -z.
    group.setOffsets('car', new Map([[1, [0, 0, -0.45]]]))

    // Facing the site's +y (the mesh's -z), its left is the site's -x.
    expect(drawn()).toEqual([-0.45, 0, 0])
    group.place('car', at(0))
    expect(drawn()).toEqual([0, 0, -0.45])
    group.setOffsets('car', new Map())
    expect(drawn()).toEqual([0, 0, 0])
  })

  it('in 2D, are flat and have no offsets', () => {
    const group = new InstanceGroup('2d:agv/icon.svg', geometry(), ['body', 'fork'])
    group.add('a')
    group.setOffsets('a', new Map([[1, [0, 1, 0]]]))

    expect(group.offset('a', 1)).toEqual([0, 0, 0])
    const mesh = group.root.children[0] as THREE.InstancedMesh
    expect((mesh.material as THREE.Material).type).toContain('Basic')
    expect((mesh.material as THREE.Material).depthTest).toBe(false)
  })
})
