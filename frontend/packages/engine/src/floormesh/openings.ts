/**
 * Doors, gates, sectional doors and windows (ADR-0022), drawn from their
 * `opening` primitives. The walls around them are already cut by the server;
 * here are their frames and leaves, which move with how open they are
 * (`openness`, 0 closed to 1 open, from the live entity of the same id).
 *
 * An opening is built in its own frame: along its width is `+x` (left jamb at
 * `-width/2`), up is `+y`, and its front, where swinging leaves open, is `+z`
 * (the site normal `theta - 90°`). The group is then turned by `theta` about
 * the vertical. Each leaf hangs from a pivot (its hinge, its top for a
 * rolling door) that `setOpenness` turns, slides or folds.
 *
 * In 2D the same pivots turn flat leaves, seen from above, over the arc of
 * their swing; in 3D leaves are boxes, windows glass. A floor's openings in 3D are drawn as
 * instances of a box (`openings3d.ts`, iteration 21): this group is then their rig, never
 * drawn, whose boxes say where each instance is.
 */

import * as THREE from 'three/webgpu'

import type { Primitive } from '@floormesh/contracts'

import { siteToWorld } from '../core/coords'

export type OpeningPrimitive = Extract<Primitive, { type: 'opening' }>

type Motion = OpeningPrimitive['motion']

/** How a leaf moves: about its pivot, `sign` choosing the side. */
interface Leaf {
  pivot: THREE.Object3D
  motion: Motion
  /** +1 or -1: the direction it swings or slides. */
  sign: number
  width: number
  /** Where its pivot is when closed, along the width. */
  closed: number
  /** A rolling door in 2D: its band fades as it rolls up; a pocket door's as it goes in. */
  fade?: THREE.Material
  /** A folding door's joints, the first at its jamb (ADR-0062). */
  joints?: THREE.Object3D[]
}

interface OpeningData {
  opening: string
  leaves: Leaf[]
  openness: number
  color: string | null
}

const SWING = Math.PI / 2
const TILT = Math.PI / 12
/** How far a folding door's panels turn when it is open: they stack, a little apart. */
const FOLD = (Math.PI * 80) / 180
/** A rolled-up door keeps this much of its panel showing. */
const ROLLED = 0.04
const FRAME = 0.06
/** The gap between two sliding leaves closed: they read as two (an elevator's landing door). */
export const SEAM = 0.01

/** An opening's own colours: its leaves' (its fill) and its frame's (its stroke). */
export function openingColors(primitive: OpeningPrimitive): {
  leaf: THREE.Color
  frame: THREE.Color
} {
  return {
    leaf: new THREE.Color(primitive.style.fill ?? '#b08d57'),
    frame: new THREE.Color(primitive.style.stroke ?? '#5d6773'),
  }
}

function material(color: THREE.Color, mode: '2d' | '3d', glass = false): THREE.Material {
  if (mode === '2d') {
    return new THREE.MeshBasicNodeMaterial({
      color,
      transparent: true,
      depthTest: false,
      depthWrite: false,
      side: THREE.DoubleSide,
    })
  }
  return new THREE.MeshStandardNodeMaterial({
    color,
    roughness: glass ? 0.1 : 0.7,
    metalness: 0,
    transparent: glass,
    opacity: glass ? 0.45 : 1,
    depthWrite: !glass,
    side: THREE.DoubleSide,
  })
}

/** A box `sx × sy × sz` whose corner at `(0, 0, 0)` is its pivot's side (`dx` of +1 or -1). */
function box(sx: number, sy: number, sz: number, dx: number, y0: number, m: THREE.Material) {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(sx, sy, sz), m)
  mesh.position.set((dx * sx) / 2, y0 + sy / 2, 0)
  return mesh
}

/** The leaves of an opening: one or two, hinged or sliding from the jambs. */
function leaves(p: OpeningPrimitive): { x: number; sign: number; width: number }[] {
  const w = p.width
  if (p.leaves === 2) {
    const sliding = p.motion === 'slide' || p.motion === 'pocket'
    const half = sliding ? (w - SEAM) / 2 : w / 2
    return [
      { x: -w / 2, sign: 1, width: half },
      { x: w / 2, sign: -1, width: half },
    ]
  }
  return p.hinge === 'right'
    ? [{ x: w / 2, sign: -1, width: w }]
    : [{ x: -w / 2, sign: 1, width: w }]
}

/**
 * The Three.js group of an opening, closed; `setOpenness` moves it. With `given`, its
 * leaves and its frame are drawn with those materials instead of their own.
 */
export function openingObject(
  primitive: OpeningPrimitive,
  mode: '2d' | '3d',
  order = 0,
  given?: { leaf: THREE.Material; frame: THREE.Material },
): THREE.Group {
  const group = new THREE.Group()
  group.name = primitive.id
  const [x, y, z] = siteToWorld(primitive.center[0], primitive.center[1], 0)
  group.position.set(x, mode === '2d' ? 0.004 : y, z)
  group.rotation.y = primitive.theta
  const { leaf: leafColor, frame: frameColor } = openingColors(primitive)
  const glass = primitive.kind === 'window'
  const leafMaterial = given?.leaf ?? material(leafColor, mode, glass && mode === '3d')
  const frameMaterial = given?.frame ?? material(frameColor, mode)
  const sill = primitive.sill
  const height = primitive.head - primitive.sill
  const data: OpeningData = { opening: primitive.id, leaves: [], openness: 0, color: null }

  if (mode === '3d' && primitive.kind !== 'gate') {
    // The frame: two jambs and the head, inside the wall's cut.
    for (const side of [-1, 1]) {
      const jamb = new THREE.Mesh(new THREE.BoxGeometry(FRAME, height, FRAME), frameMaterial)
      jamb.position.set(side * (primitive.width / 2 - FRAME / 2), sill + height / 2, 0)
      group.add(jamb)
    }
    const head = new THREE.Mesh(new THREE.BoxGeometry(primitive.width, FRAME, FRAME), frameMaterial)
    head.position.set(0, primitive.head - FRAME / 2, 0)
    group.add(head)
  }

  for (const { x: at, sign, width } of leaves(primitive)) {
    const pivot = new THREE.Object3D()
    if (primitive.motion === 'fold') {
      // An accordion (ADR-0062): its panels on a chain of joints from the jamb, each at the
      // end of the panel before; they fold towards the jamb.
      pivot.position.set(at, 0, 0)
      const count = Math.max(1, primitive.panels)
      const panel = width / count
      const joints: THREE.Object3D[] = []
      let parent: THREE.Object3D = pivot
      for (let k = 0; k < count; k++) {
        const joint = new THREE.Object3D()
        joint.position.set(k === 0 ? 0 : sign * panel, 0, 0)
        if (mode === '3d') {
          joint.add(box(panel, height, primitive.leaf, sign, sill, leafMaterial))
        } else {
          const band = new THREE.Mesh(
            new THREE.PlaneGeometry(panel, Math.max(primitive.leaf, 0.03)),
            leafMaterial,
          )
          band.rotation.x = -Math.PI / 2
          band.position.set((sign * panel) / 2, 0, 0)
          joint.add(band)
        }
        parent.add(joint)
        joints.push(joint)
        parent = joint
      }
      group.add(pivot)
      data.leaves.push({ pivot, motion: 'fold', sign, width, closed: at, joints })
      continue
    }
    if (primitive.motion === 'roll') {
      // Rolls up from its top: the panel hangs below the head.
      pivot.position.set(0, primitive.head, 0)
      const panel =
        mode === '3d'
          ? new THREE.Mesh(
              new THREE.BoxGeometry(primitive.width, height, primitive.leaf),
              leafMaterial,
            )
          : new THREE.Mesh(
              new THREE.PlaneGeometry(primitive.width, primitive.leaf * 2),
              leafMaterial,
            )
      if (mode === '3d') panel.position.set(0, -height / 2, 0)
      else panel.rotation.x = -Math.PI / 2
      pivot.add(panel)
      if (mode === '3d')
        // A sectional door's sections: a groove between each two, rolling up with them.
        for (let k = 1; k < primitive.panels; k++) {
          const groove = new THREE.Mesh(
            new THREE.BoxGeometry(primitive.width, 0.012, primitive.leaf + 0.004),
            frameMaterial,
          )
          groove.position.set(0, -height + (k * height) / primitive.panels, 0)
          pivot.add(groove)
        }
      group.add(pivot)
      data.leaves.push({
        pivot,
        motion: 'roll',
        sign,
        width: primitive.width,
        closed: 0,
        ...(mode === '2d' ? { fade: leafMaterial } : {}),
      })
      break
    }
    pivot.position.set(at, primitive.motion === 'tilt' ? sill : 0, 0)
    const bottom = primitive.motion === 'tilt' ? 0 : sill
    if (mode === '3d') {
      const leaf = box(width, height, primitive.leaf, sign, bottom, leafMaterial)
      pivot.add(leaf)
      // A window's panes (ADR-0062): its bars, on the leaf they cross, moving with it.
      if (glass)
        for (const bar of panes(primitive, at, sign, width, bottom)) pivot.add(bar(frameMaterial))
    } else {
      // Seen from above: the leaf as a band, `leaf` thick (at least 3 cm, to be seen).
      const band = new THREE.Mesh(
        new THREE.PlaneGeometry(width, Math.max(primitive.leaf, 0.03)),
        leafMaterial,
      )
      band.rotation.x = -Math.PI / 2
      band.position.set((sign * width) / 2, 0, 0)
      pivot.add(band)
      if (primitive.motion === 'swing') {
        // The arc the leaf sweeps, towards the front.
        const points: THREE.Vector3[] = []
        for (let i = 0; i <= 16; i++) {
          const a = (SWING * i) / 16
          points.push(new THREE.Vector3(at + sign * width * Math.cos(a), 0, width * Math.sin(a)))
        }
        const arc = new THREE.Line(
          new THREE.BufferGeometry().setFromPoints(points),
          new THREE.LineBasicNodeMaterial({
            color: frameColor,
            transparent: true,
            opacity: 0.6,
            depthTest: false,
            depthWrite: false,
          }),
        )
        arc.renderOrder = order
        group.add(arc)
      }
    }
    group.add(pivot)
    const fades = mode === '2d' && primitive.motion === 'pocket'
    data.leaves.push({
      pivot,
      motion: primitive.motion,
      sign,
      width,
      closed: at,
      ...(fades ? { fade: leafMaterial } : {}),
    })
    if (fades) group.add(pocketOutline(primitive, at, sign, width, frameColor))
  }
  if (mode === '2d' && glass && primitive.columns > 1) {
    // A window's panes, seen from above: a tick across its line at each bar.
    const ticks: THREE.Vector3[] = []
    for (let k = 1; k < primitive.columns; k++) {
      const x = -primitive.width / 2 + (k * primitive.width) / primitive.columns
      ticks.push(new THREE.Vector3(x, 0, -0.06), new THREE.Vector3(x, 0, 0.06))
    }
    group.add(
      new THREE.LineSegments(
        new THREE.BufferGeometry().setFromPoints(ticks),
        new THREE.LineBasicNodeMaterial({
          color: frameColor,
          transparent: true,
          depthTest: false,
          depthWrite: false,
        }),
      ),
    )
  }
  if (mode === '2d') {
    // The opening itself: a hairline across it, where the wall was.
    const across = new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(-primitive.width / 2, 0, 0),
        new THREE.Vector3(primitive.width / 2, 0, 0),
      ]),
      new THREE.LineBasicNodeMaterial({
        color: frameColor,
        transparent: true,
        opacity: 0.5,
        depthTest: false,
        depthWrite: false,
      }),
    )
    group.add(across)
  }
  group.traverse((object) => {
    object.renderOrder = order
  })
  group.userData = { layer: primitive.layer, kind: primitive.kind, opening: data }
  return group
}

/**
 * A window leaf's bars (ADR-0062): the columns' that cross it, upright, and its rows', across
 * it; in its pivot's frame. Each a function of the material, which the window owns.
 */
function panes(
  p: OpeningPrimitive,
  at: number,
  sign: number,
  width: number,
  bottom: number,
): ((m: THREE.Material) => THREE.Mesh)[] {
  const height = p.head - p.sill
  const from = Math.min(at, at + sign * width)
  const to = Math.max(at, at + sign * width)
  const bars: ((m: THREE.Material) => THREE.Mesh)[] = []
  for (let k = 1; k < p.columns; k++) {
    const x = -p.width / 2 + (k * p.width) / p.columns
    if (x <= from + 1e-6 || x >= to - 1e-6) continue // on another leaf, or where two meet
    bars.push((m) => {
      const bar = new THREE.Mesh(new THREE.BoxGeometry(FRAME / 2, height, p.leaf + 0.01), m)
      bar.position.set(x - at, bottom + height / 2, 0)
      return bar
    })
  }
  for (let k = 1; k < p.rows; k++) {
    bars.push((m) => {
      const bar = new THREE.Mesh(new THREE.BoxGeometry(width, FRAME / 2, p.leaf + 0.01), m)
      bar.position.set((sign * width) / 2, bottom + (k * height) / p.rows, 0)
      return bar
    })
  }
  return bars
}

/** Where a pocket door goes when open, seen from above: a dashed outline in the wall beside
 * its jamb (ADR-0062). */
function pocketOutline(
  p: OpeningPrimitive,
  at: number,
  sign: number,
  width: number,
  color: THREE.Color,
): THREE.Line {
  const half = Math.max(p.leaf, 0.03) / 2 + 0.01
  const end = at - sign * width
  const points = [
    new THREE.Vector3(at, 0, -half),
    new THREE.Vector3(end, 0, -half),
    new THREE.Vector3(end, 0, half),
    new THREE.Vector3(at, 0, half),
    new THREE.Vector3(at, 0, -half),
  ]
  const outline = new THREE.Line(
    new THREE.BufferGeometry().setFromPoints(points),
    new THREE.LineDashedNodeMaterial({
      color,
      dashSize: 0.08,
      gapSize: 0.05,
      transparent: true,
      opacity: 0.8,
      depthTest: false,
      depthWrite: false,
    }),
  )
  outline.computeLineDistances()
  return outline
}

/** Free what an opening's group holds (its materials are its own). */
export function disposeOpening(group: THREE.Object3D): void {
  group.traverse((object) => {
    if (object instanceof THREE.Mesh || object instanceof THREE.Line) {
      object.geometry.dispose()
      ;(object.material as THREE.Material).dispose()
    }
  })
}

/** Colour an opening's leaves (a state of its widget), or give them back their own. */
export function setLeafColor(group: THREE.Object3D, color: string | null): void {
  const data = openingOf(group)
  if (!data || data.color === color) return
  data.color = color
  for (const leaf of data.leaves) {
    leaf.pivot.traverse((object) => {
      if (!(object instanceof THREE.Mesh)) return
      const material = object.material as THREE.MeshBasicNodeMaterial
      material.userData.own ??= material.color.getHex()
      material.color.set(color ?? (material.userData.own as number))
    })
  }
}

/** The opening a group draws, if it draws one. */
export function openingOf(object: THREE.Object3D): OpeningData | undefined {
  return (object.userData as { opening?: OpeningData }).opening
}

/** Move an opening's leaves: `openness` 0 is closed, 1 fully open. */
export function setOpenness(group: THREE.Object3D, openness: number): void {
  const data = openingOf(group)
  if (!data) return
  const amount = Math.min(1, Math.max(0, Number.isFinite(openness) ? openness : 0))
  if (amount === data.openness) return
  data.openness = amount
  for (const leaf of data.leaves) {
    switch (leaf.motion) {
      case 'swing':
        // Towards the front (+z): a leaf reaching +x turns clockwise seen from above.
        leaf.pivot.rotation.y = -leaf.sign * SWING * amount
        break
      case 'slide':
        // Along the wall, away from the middle, out of the way.
        leaf.pivot.position.x = leaf.closed - leaf.sign * leaf.width * amount
        break
      case 'pocket':
        // Into the wall beside its jamb; seen from above, it fades into its pocket.
        leaf.pivot.position.x = leaf.closed - leaf.sign * leaf.width * amount
        if (leaf.fade) leaf.fade.opacity = 1 - 0.7 * amount
        break
      case 'fold':
        // Its panels zigzag towards the jamb: the first towards the front, the next back.
        leaf.joints?.forEach((joint, k) => {
          const turn = k === 0 ? -1 : k % 2 === 1 ? 2 : -2
          joint.rotation.y = turn * leaf.sign * FOLD * amount
        })
        break
      case 'roll':
        leaf.pivot.scale.y = Math.max(ROLLED, 1 - amount)
        if (leaf.fade) leaf.fade.opacity = 1 - 0.85 * amount
        break
      case 'tilt':
        leaf.pivot.rotation.x = TILT * amount
        break
    }
  }
}
