/**
 * The vertical handles of the 3D editor, drawn (ADR-0020): for each handle a
 * ball where it stands, a stem down to what it is measured from, and its value
 * in metres. Drawn over everything, so that walls never hide them.
 */

import * as THREE from 'three/webgpu'
import { CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js'

import { describe, type VerticalHandle } from './vertical'

const COLOR = '#1f6feb'

export class VerticalHandleOverlay {
  readonly group = new THREE.Group()
  private readonly ball = new THREE.SphereGeometry(1, 16, 12)
  private readonly material = new THREE.MeshBasicNodeMaterial({
    color: new THREE.Color(COLOR),
    depthTest: false,
    depthWrite: false,
    transparent: true,
  })
  private readonly stemMaterial = new THREE.LineBasicNodeMaterial({
    color: new THREE.Color(COLOR),
    depthTest: false,
    depthWrite: false,
    transparent: true,
    opacity: 0.8,
  })
  private readonly labels: CSS2DObject[] = []

  constructor(private readonly document: Document = globalThis.document) {
    this.group.name = 'vertical-handles'
    this.group.renderOrder = 1000
  }

  /** Show these handles, `size` metres across, on a floor standing `base` metres up. */
  update(
    handles: readonly VerticalHandle[],
    base: number,
    size: number,
    active?: VerticalHandle,
  ): void {
    this.clear()
    this.group.position.y = base
    for (const handle of handles) {
      const [x, y, z] = handle.at
      const ball = new THREE.Mesh(this.ball, this.material)
      ball.position.set(x, z, -y)
      ball.scale.setScalar(size / 2)
      ball.renderOrder = 1001
      const stem = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints([
          new THREE.Vector3(x, handle.from, -y),
          new THREE.Vector3(x, z, -y),
        ]),
        this.stemMaterial,
      )
      stem.renderOrder = 1000
      const text = this.document.createElement('div')
      text.className = 'floormesh-handle-label'
      text.textContent = describe(handle)
      Object.assign(text.style, {
        font: '11px/1.2 system-ui, sans-serif',
        color: '#fff',
        background: active === handle ? '#0b4bb3' : COLOR,
        padding: '1px 4px',
        borderRadius: '3px',
        whiteSpace: 'nowrap',
        transform: 'translate(12px, 0)',
      })
      const label = new CSS2DObject(text)
      label.position.set(x, z, -y)
      label.center.set(0, 0.5)
      this.labels.push(label)
      this.group.add(ball, stem, label)
    }
  }

  private clear(): void {
    // Removing children while iterating them would skip some: take them from the end.
    for (let i = this.group.children.length - 1; i >= 0; i--) {
      const child = this.group.children[i]!
      if (child instanceof THREE.Line) child.geometry.dispose()
      this.group.remove(child)
    }
    for (const label of this.labels) label.element.remove()
    this.labels.length = 0
  }

  dispose(): void {
    this.clear()
    this.ball.dispose()
    this.material.dispose()
    this.stemMaterial.dispose()
  }
}

/** A wall's top being pulled (iteration 19): its height, or what is typed, by the pointer,
 * and the guide of the top it is caught by, along the segment. */
export interface PullShown {
  /** Where the label stands: site x, y, and its height above the floor. */
  at: [number, number, number]
  text: string
  /** The chords the guide runs along, at `guide` metres above the floor; none when free. */
  chords: readonly (readonly [readonly number[], readonly number[]])[]
  guide: number | null
}

/** Draws a pulled top's label and guide, over everything, on the floor shown. */
export class PullOverlay {
  readonly group = new THREE.Group()
  private readonly material = new THREE.LineDashedNodeMaterial({
    color: new THREE.Color(COLOR),
    depthTest: false,
    depthWrite: false,
    transparent: true,
    dashSize: 0.2,
    gapSize: 0.1,
  })
  private label: CSS2DObject | null = null

  constructor(private readonly document: Document = globalThis.document) {
    this.group.name = 'pull'
    this.group.renderOrder = 1000
  }

  update(shown: PullShown | null, base: number): void {
    this.clear()
    if (!shown) return
    this.group.position.y = base
    const [x, y, z] = shown.at
    const text = this.document.createElement('div')
    text.className = 'floormesh-pull-label'
    text.textContent = shown.text
    Object.assign(text.style, {
      font: '11px/1.2 system-ui, sans-serif',
      color: '#fff',
      background: '#0b4bb3',
      padding: '1px 4px',
      borderRadius: '3px',
      whiteSpace: 'nowrap',
      transform: 'translate(12px, -16px)',
    })
    this.label = new CSS2DObject(text)
    this.label.position.set(x, z, -y)
    this.label.center.set(0, 0.5)
    this.group.add(this.label)
    if (shown.guide === null) return
    const h = shown.guide
    const points = shown.chords.flatMap(([a, b]) => [
      new THREE.Vector3(a[0], h, -a[1]!),
      new THREE.Vector3(b[0], h, -b[1]!),
    ])
    const guide = new THREE.LineSegments(
      new THREE.BufferGeometry().setFromPoints(points),
      this.material,
    )
    guide.computeLineDistances()
    guide.renderOrder = 1000
    this.group.add(guide)
  }

  private clear(): void {
    for (let i = this.group.children.length - 1; i >= 0; i--) {
      const child = this.group.children[i]!
      if (child instanceof THREE.Line) child.geometry.dispose()
      this.group.remove(child)
    }
    this.label?.element.remove()
    this.label = null
  }

  dispose(): void {
    this.clear()
    this.material.dispose()
  }
}
