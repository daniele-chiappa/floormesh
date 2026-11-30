import * as THREE from 'three/webgpu'
import { describe, expect, it } from 'vitest'

import { fade } from '../engine'

describe('fading the floor scene', () => {
  it("scales each material's own opacity, and gives it back", () => {
    const solid = new THREE.MeshBasicNodeMaterial()
    const glass = new THREE.MeshBasicNodeMaterial({ opacity: 0.5, transparent: true })
    const group = new THREE.Group()
    group.add(new THREE.Mesh(new THREE.BufferGeometry(), solid))
    group.add(new THREE.Mesh(new THREE.BufferGeometry(), [glass]))

    fade(group, 0.4)
    expect([solid.opacity, solid.transparent]).toEqual([0.4, true])
    expect(glass.opacity).toBeCloseTo(0.2)

    fade(group, 1)
    expect([solid.opacity, solid.transparent]).toEqual([1, false])
    expect([glass.opacity, glass.transparent]).toEqual([0.5, true])
  })
})
