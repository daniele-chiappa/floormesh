/**
 * The entities that share a mesh, drawn as one `InstancedMesh` (one draw call).
 *
 * Slots are packed: removing an entity moves the last one into its slot. When
 * the slots run out, the mesh, its palette texture and its material are
 * rebuilt with twice the room.
 */

import * as THREE from 'three/webgpu'

import type { PartStyle } from '@floormesh/contracts'
import { siteToWorld } from '../core/coords'
import type { Offset } from '../core/bindings'
import { offsetTexture, partMaterial, paletteTexture } from './material'
import { MAX_PARTS, Palette } from './palette'
import { ENTITY_ORDER } from '../core/order'

const INITIAL_CAPACITY = 32
const matrix = new THREE.Matrix4()
const position = new THREE.Vector3()
const rotation = new THREE.Quaternion()
const scale = new THREE.Vector3()
const up = new THREE.Vector3(0, 1, 0)
const HIDDEN = new THREE.Matrix4().makeScale(0, 0, 0)

export interface Placement {
  x: number
  y: number
  z: number
  /** Radians, counter-clockwise from +x; 0 when the icon does not turn. */
  theta: number
  /** Scale along the heading and across it, relative to the mesh. */
  scaleLength: number
  scaleWidth: number
  /** Vertical scale (3D models); 1 by default. */
  scaleHeight?: number
}

export interface InstanceGroupOptions {
  capacity?: number
  renderOrder?: number
  /** Lit and depth-tested, for 3D models. */
  lit?: boolean
}

export class InstanceGroup {
  readonly root = new THREE.Group()
  private mesh!: THREE.InstancedMesh
  private palette: Palette
  private texture!: THREE.DataTexture
  private opacity!: THREE.InstancedBufferAttribute
  private material!: THREE.MeshBasicNodeMaterial | THREE.MeshStandardNodeMaterial
  private readonly renderOrder: number
  private readonly lit: boolean
  /** Per-part offsets (lit groups only): `MAX_PARTS` RGBA float texels per slot. */
  private offsets: Float32Array | null = null
  private offsetMap: THREE.DataTexture | null = null
  private readonly slots: string[] = []
  private readonly index = new Map<string, number>()
  /** Offsets as the bindings give them, along the model's axes, and each instance's heading:
   * the texture holds them turned with it (the instance's matrix comes first). */
  private readonly bound = new Map<string, ReadonlyMap<number, Offset>>()
  private readonly headings = new Map<string, number>()
  private uploaded = -1

  constructor(
    readonly key: string,
    private readonly geometry: THREE.BufferGeometry,
    readonly parts: readonly string[],
    options: InstanceGroupOptions = {},
  ) {
    const capacity = options.capacity ?? INITIAL_CAPACITY
    this.renderOrder = options.renderOrder ?? ENTITY_ORDER
    this.lit = options.lit ?? false
    this.palette = new Palette(capacity)
    this.build(capacity)
  }

  get size(): number {
    return this.slots.length
  }

  get capacity(): number {
    return this.palette.capacity
  }

  has(id: string): boolean {
    return this.index.has(id)
  }

  ids(): readonly string[] {
    return this.slots
  }

  add(id: string): void {
    if (this.index.has(id)) return
    if (this.slots.length >= this.palette.capacity) this.grow(this.palette.capacity * 2)
    this.index.set(id, this.slots.length)
    this.slots.push(id)
    this.mesh.count = this.slots.length
  }

  remove(id: string): void {
    const slot = this.index.get(id)
    if (slot === undefined) return
    const last = this.slots.length - 1
    if (slot !== last) {
      const moved = this.slots[last]!
      this.mesh.getMatrixAt(last, matrix)
      this.mesh.setMatrixAt(slot, matrix)
      this.opacity.setX(slot, this.opacity.getX(last))
      this.palette.move(last, slot)
      if (this.offsets) {
        const row = MAX_PARTS * 4
        this.offsets.copyWithin(slot * row, last * row, (last + 1) * row)
        this.offsets.fill(0, last * row, (last + 1) * row)
        this.offsetMap!.needsUpdate = true
      }
      this.slots[slot] = moved
      this.index.set(moved, slot)
    }
    this.slots.pop()
    this.index.delete(id)
    this.bound.delete(id)
    this.headings.delete(id)
    this.mesh.count = this.slots.length
    this.mesh.instanceMatrix.needsUpdate = true
    this.opacity.needsUpdate = true
  }

  setStyle(
    id: string,
    parts: Readonly<Record<string, PartStyle | undefined>>,
    opacity: number,
  ): void {
    const slot = this.index.get(id)
    if (slot === undefined) return
    this.palette.set(slot, parts, this.parts)
    if (this.opacity.getX(slot) !== opacity) {
      this.opacity.setX(slot, opacity)
      this.opacity.needsUpdate = true
    }
  }

  /** Move parts of an instance (bindings, 3D): offsets by part index, metres along the
   * model's axes, turned with it; the others stay. */
  setOffsets(id: string, offsets: ReadonlyMap<number, Offset>): void {
    if (!this.index.has(id) || !this.offsets) return
    if (offsets.size) this.bound.set(id, offsets)
    else this.bound.delete(id)
    this.writeOffsets(id)
  }

  private writeOffsets(id: string): void {
    const slot = this.index.get(id)
    if (slot === undefined || !this.offsets) return
    const offsets = this.bound.get(id)
    // Turned about up as the instance is (`place`): x' = x cos + z sin, z' = z cos - x sin.
    const heading = this.headings.get(id) ?? 0
    const cos = Math.cos(heading)
    const sin = Math.sin(heading)
    const row = slot * MAX_PARTS * 4
    let changed = false
    for (let part = 0; part < MAX_PARTS; part++) {
      const [x, y, z] = offsets?.get(part) ?? [0, 0, 0]
      const turned = [x * cos + z * sin, y, z * cos - x * sin]
      for (let axis = 0; axis < 3; axis++) {
        const i = row + part * 4 + axis
        const value = Math.fround(turned[axis]!) // what the float texture stores
        if (this.offsets[i] !== value) {
          this.offsets[i] = value
          changed = true
        }
      }
    }
    if (changed) this.offsetMap!.needsUpdate = true
  }

  /** The offset of a part of an instance as drawn, turned with it (zeros when none, or in
   * 2D). */
  offset(id: string, part: number): Offset {
    const slot = this.index.get(id)
    if (slot === undefined || !this.offsets) return [0, 0, 0]
    const i = (slot * MAX_PARTS + part) * 4
    return [this.offsets[i]!, this.offsets[i + 1]!, this.offsets[i + 2]!]
  }

  place(id: string, placement: Placement | null): void {
    const slot = this.index.get(id)
    if (slot === undefined) return
    if (placement === null) {
      this.mesh.setMatrixAt(slot, HIDDEN)
    } else {
      const [wx, wy, wz] = siteToWorld(placement.x, placement.y, placement.z)
      position.set(wx, wy, wz)
      rotation.setFromAxisAngle(up, placement.theta)
      scale.set(placement.scaleLength, placement.scaleHeight ?? 1, placement.scaleWidth)
      this.mesh.setMatrixAt(slot, matrix.compose(position, rotation, scale))
      const before = this.headings.get(id)
      this.headings.set(id, placement.theta)
      if (before !== placement.theta && this.bound.has(id)) this.writeOffsets(id)
    }
    this.mesh.instanceMatrix.needsUpdate = true
  }

  /** Push palette changes to the GPU (once per frame at most). */
  flush(): void {
    if (this.palette.version !== this.uploaded) {
      this.texture.needsUpdate = true
      this.uploaded = this.palette.version
    }
  }

  dispose(): void {
    this.root.remove(this.mesh)
    this.mesh.dispose()
    this.texture.dispose()
    this.material.dispose()
    this.offsetMap?.dispose()
  }

  private build(capacity: number): void {
    this.texture = paletteTexture(this.palette)
    this.opacity = new THREE.InstancedBufferAttribute(new Float32Array(capacity).fill(1), 1)
    this.opacity.setUsage(THREE.DynamicDrawUsage)
    if (this.lit) {
      const grown = new Float32Array(capacity * MAX_PARTS * 4)
      if (this.offsets) grown.set(this.offsets.subarray(0, grown.length))
      this.offsets = grown
      this.offsetMap?.dispose()
      this.offsetMap = offsetTexture(grown, capacity)
    }
    this.material = partMaterial(this.texture, this.opacity, {
      lit: this.lit,
      offsets: this.offsetMap ?? undefined,
    })
    this.mesh = new THREE.InstancedMesh(this.geometry, this.material, capacity)
    this.mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
    this.mesh.count = this.slots.length
    this.mesh.frustumCulled = false
    this.mesh.renderOrder = this.renderOrder
    this.mesh.castShadow = this.lit
    this.mesh.receiveShadow = this.lit
    this.mesh.name = this.key
    this.root.add(this.mesh)
  }

  private grow(capacity: number): void {
    const old = {
      mesh: this.mesh,
      texture: this.texture,
      material: this.material,
      opacity: this.opacity,
    }
    this.palette.reserve(capacity)
    this.build(this.palette.capacity)
    for (let slot = 0; slot < this.slots.length; slot++) {
      old.mesh.getMatrixAt(slot, matrix)
      this.mesh.setMatrixAt(slot, matrix)
      this.opacity.setX(slot, old.opacity.getX(slot))
    }
    this.root.remove(old.mesh)
    old.mesh.dispose()
    old.texture.dispose()
    old.material.dispose()
    this.uploaded = -1
  }
}
