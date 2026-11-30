/**
 * A floor's doors, gates, sectional doors and windows in 3D, instanced (iteration 21,
 * ADR-0069).
 *
 * Every part of an opening is a box: its frame's jambs and head, its leaves, a window's bars
 * and a sectional door's grooves. A floor's openings are drawn as instances of one box, a
 * group a layer and kind holding two `InstancedMesh`es, one opaque and one of glass, each
 * instance with its matrix and its colour: a building's doors, windows and elevators'
 * landing doors are a few objects a floor, not five or more each.
 *
 * Each opening keeps its rig, the group `openingObject` builds, never drawn: when its live
 * entity's `openness` changes, `setOpenness` moves the rig as it always moved an opening,
 * and its boxes' matrices are written into their instances. A state of its widget colours
 * its leaves' instances (a window's glass), nothing else. Picking goes by instance: each
 * mesh lists the opening each instance is part of.
 */

import * as THREE from 'three/webgpu'

import {
  type OpeningPrimitive,
  openingColors,
  openingObject,
  openingOf,
  setOpenness,
} from './openings'

/** Doors, gates and windows of a floor, as open as their live entities say (the engine's). */
export interface OpeningInstances {
  /** Moves and colours each opening as `state` says of it; no change, no work. */
  update(state: (id: string) => { openness: number; color: string | null }): void
  inspect(): Record<string, { kind: string; openness: number; color: string | null }>
  /** A ghost floor's (the 3D editor's other floors): no colours, the ghosts' material. */
  ghost(): void
}

/** Materials a rig's boxes are tagged with, its leaves' and its frame's: never drawn. */
const LEAF = new THREE.MeshBasicNodeMaterial()
const FRAME = new THREE.MeshBasicNodeMaterial()

/** A box of an opening: where it is in its rig, how big, and its instance. */
interface Part {
  box: THREE.Object3D
  size: THREE.Vector3
  leaf: boolean
  glass: boolean
  own: THREE.Color
  index: number
}

interface Rig {
  id: string
  kind: string
  root: THREE.Group
  parts: Part[]
  color: string | null
  batch: Batch
}

interface Batch {
  layer: string
  kind: string
  rigs: Rig[]
  opaque: THREE.InstancedMesh | null
  glass: THREE.InstancedMesh | null
}

const scale = new THREE.Matrix4()
const matrix = new THREE.Matrix4()
const tint = new THREE.Color()

export class OpeningBatches implements OpeningInstances {
  private readonly batches = new Map<string, Batch>()
  private readonly rigs = new Map<string, Rig>()
  private readonly opaque = new THREE.MeshStandardNodeMaterial({
    roughness: 0.7,
    metalness: 0,
    side: THREE.DoubleSide,
  })
  private readonly glass = new THREE.MeshStandardNodeMaterial({
    roughness: 0.1,
    metalness: 0,
    transparent: true,
    opacity: 0.45,
    depthWrite: false,
    side: THREE.DoubleSide,
  })
  private ghosted = false

  get drawn(): number {
    return this.rigs.size
  }

  add(primitive: OpeningPrimitive): void {
    const root = openingObject(primitive, '3d', 0, { leaf: LEAF, frame: FRAME })
    const colors = openingColors(primitive)
    const key = `${primitive.layer}\u0000${primitive.kind}`
    let batch = this.batches.get(key)
    if (!batch) {
      batch = { layer: primitive.layer, kind: primitive.kind, rigs: [], opaque: null, glass: null }
      this.batches.set(key, batch)
    }
    const parts: Part[] = []
    root.traverse((object) => {
      if (!(object instanceof THREE.Mesh)) return
      const { width, height, depth } = (object.geometry as THREE.BoxGeometry).parameters
      object.geometry.dispose() // the rig's boxes are never drawn: their size is enough
      const leaf = object.material === LEAF
      parts.push({
        box: object,
        size: new THREE.Vector3(width, height, depth),
        leaf,
        glass: leaf && primitive.kind === 'window',
        own: leaf ? colors.leaf : colors.frame,
        index: -1,
      })
    })
    const rig = { id: primitive.id, kind: primitive.kind, root, parts, color: null, batch }
    batch.rigs.push(rig)
    this.rigs.set(primitive.id, rig)
  }

  /** A group a layer and kind: its opaque boxes and its glass, each instance placed. */
  build(): THREE.Group[] {
    const groups: THREE.Group[] = []
    for (const batch of this.batches.values()) {
      const group = new THREE.Group()
      group.name = `${batch.kind}:${batch.layer}`
      for (const glass of [false, true]) {
        const parts = batch.rigs.flatMap((rig) =>
          rig.parts.filter((part) => part.glass === glass).map((part) => [rig, part] as const),
        )
        if (!parts.length) continue
        const mesh = new THREE.InstancedMesh(
          new THREE.BoxGeometry(1, 1, 1),
          glass ? this.glass : this.opaque,
          parts.length,
        )
        mesh.name = glass ? 'glass' : 'boxes'
        const ids: string[] = []
        parts.forEach(([rig, part], index) => {
          part.index = index
          ids.push(rig.id)
          mesh.setColorAt(index, part.own)
        })
        mesh.userData = { ids } // the opening each instance is part of, for picking
        if (glass) batch.glass = mesh
        else batch.opaque = mesh
        group.add(mesh)
      }
      for (const rig of batch.rigs) this.place(rig)
      group.userData = { layer: batch.layer, kind: batch.kind, primitives: batch.rigs.length }
      groups.push(group)
    }
    return groups
  }

  update(state: (id: string) => { openness: number; color: string | null }): void {
    for (const rig of this.rigs.values()) {
      const { openness, color } = state(rig.id)
      const data = openingOf(rig.root)!
      const before = data.openness
      setOpenness(rig.root, openness)
      if (data.openness !== before) this.place(rig)
      if (color !== rig.color) this.colour(rig, color)
    }
  }

  inspect(): Record<string, { kind: string; openness: number; color: string | null }> {
    const found: Record<string, { kind: string; openness: number; color: string | null }> = {}
    for (const rig of this.rigs.values())
      found[rig.id] = { kind: rig.kind, openness: openingOf(rig.root)!.openness, color: rig.color }
    return found
  }

  ghost(): void {
    this.ghosted = true
    for (const batch of this.batches.values())
      for (const mesh of [batch.opaque, batch.glass]) if (mesh) mesh.instanceColor = null
  }

  dispose(): void {
    for (const batch of this.batches.values())
      for (const mesh of [batch.opaque, batch.glass]) {
        mesh?.geometry.dispose()
        mesh?.dispose()
      }
    this.opaque.dispose()
    this.glass.dispose()
  }

  /** Its boxes' matrices, as its rig stands, into their instances. */
  private place(rig: Rig): void {
    rig.root.updateMatrixWorld(true)
    const { opaque, glass } = rig.batch
    for (const part of rig.parts) {
      const mesh = part.glass ? glass : opaque
      if (!mesh || part.index < 0) continue
      const { x, y, z } = part.size
      mesh.setMatrixAt(
        part.index,
        matrix.multiplyMatrices(part.box.matrixWorld, scale.makeScale(x, y, z)),
      )
    }
    for (const mesh of [opaque, glass]) {
      if (!mesh) continue
      mesh.instanceMatrix.needsUpdate = true
      mesh.boundingSphere = null // worked out again when next needed, the leaves moved
      mesh.boundingBox = null
    }
  }

  /** Its leaves' instances in a state's colour, or back in their own. */
  private colour(rig: Rig, color: string | null): void {
    rig.color = color
    const data = openingOf(rig.root)!
    data.color = color
    if (this.ghosted) return
    const { opaque, glass } = rig.batch
    for (const part of rig.parts) {
      const mesh = part.glass ? glass : opaque
      if (!part.leaf || !mesh || part.index < 0) continue
      mesh.setColorAt(part.index, color === null ? part.own : tint.set(color))
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true
    }
  }
}
