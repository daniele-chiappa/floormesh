/**
 * Draws the editor overlay (`OverlayModel`) with Three.js: selection and ghost
 * lines, handles of a constant size in pixels, the snap marker, and measure
 * labels as DOM elements. Everything is above the plan and the entities.
 */

import * as THREE from 'three/webgpu'
import { CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js'

import { siteToWorld } from '../../core/coords'
import { ENTITY_ORDER } from '../../core/order'
import type { Pt } from '../../core/editor/geometry'
import type { LineStyle, OverlayHandle, OverlayLabel, OverlayModel } from './overlay-model'
import { texts } from '../texts'

const ORDER = ENTITY_ORDER + 50

const LINE_COLORS: Record<LineStyle, { color: string; opacity: number }> = {
  selection: { color: '#1f6feb', opacity: 1 },
  hover: { color: '#1f6feb', opacity: 0.45 },
  ghost: { color: '#e8710a', opacity: 1 },
  guide: { color: '#e8710a', opacity: 0.55 },
  box: { color: '#1f6feb', opacity: 0.8 },
  drawing: { color: '#8250df', opacity: 1 },
  touched: { color: '#00b341', opacity: 1 },
  gone: { color: '#e5262f', opacity: 0.85 },
}

const HANDLE_PX: Record<OverlayHandle['kind'], number> = { vertex: 9, midpoint: 6, rotate: 11 }
const SNAP_PX = 12
/** Pixels between what a revision touched and the frame round it. */
const FRAME_PX = 5

export class EditorOverlay {
  readonly group = new THREE.Group()
  private readonly lines = new Map<LineStyle, THREE.LineSegments>()
  private readonly handleFill: THREE.Mesh
  private readonly handleEdge: THREE.LineSegments
  private readonly snapMarker: THREE.LineSegments
  private readonly labels: CSS2DObject[] = []

  /** The labels shown, for a click on a dimension. */
  private shown: OverlayLabel[] = []

  constructor(
    private readonly document: Document = globalThis.document,
    /** A dimension clicked (a wall's segment's length): the host asks for another. */
    private readonly onDimension?: (label: OverlayLabel) => void,
  ) {
    this.group.name = 'editor-overlay'
    for (const [style, { color, opacity }] of Object.entries(LINE_COLORS) as [
      LineStyle,
      { color: string; opacity: number },
    ][]) {
      const line = new THREE.LineSegments(empty(), material(color, opacity))
      line.renderOrder = ORDER
      line.frustumCulled = false
      this.lines.set(style, line)
      this.group.add(line)
    }
    this.handleFill = new THREE.Mesh(
      empty(),
      new THREE.MeshBasicNodeMaterial({
        color: new THREE.Color('#ffffff'),
        transparent: true,
        depthTest: false,
        depthWrite: false,
        side: THREE.DoubleSide,
      }),
    )
    this.handleFill.renderOrder = ORDER + 1
    this.handleFill.frustumCulled = false
    this.handleEdge = new THREE.LineSegments(empty(), material('#1f6feb', 1))
    this.handleEdge.renderOrder = ORDER + 2
    this.handleEdge.frustumCulled = false
    this.snapMarker = new THREE.LineSegments(empty(), material('#e8710a', 1))
    this.snapMarker.renderOrder = ORDER + 3
    this.snapMarker.frustumCulled = false
    this.group.add(this.handleFill, this.handleEdge, this.snapMarker)
    for (const child of this.group.children) child.visible = false
  }

  /** How much of their colour lines of `style` keep, from 1 (all) to 0 (none): to fade
   * what a revision touched. */
  fade(style: LineStyle, factor: number): void {
    const line = this.lines.get(style)
    if (!line) return
    const material = line.material as THREE.LineBasicNodeMaterial
    material.opacity = LINE_COLORS[style].opacity * Math.min(1, Math.max(0, factor))
  }

  /** Draw `model`; `scale` is the zoom (pixels per metre), for handle sizes. */
  update(model: OverlayModel, scale: number): void {
    const px = 1 / Math.max(1e-6, scale)
    const byStyle = new Map<LineStyle, number[]>()
    for (const line of model.lines) {
      const out = byStyle.get(line.style) ?? []
      segments(line.points, line.closed, out)
      // What a revision touched is framed too, a few pixels out: a line is 1 px wide, and
      // on a shape's own edge it would not be seen.
      if (line.style === 'touched' || line.style === 'gone') {
        segments(framed(line.points, FRAME_PX * px), true, out)
        segments(framed(line.points, (FRAME_PX + 1) * px), true, out)
      }
      byStyle.set(line.style, out)
    }
    for (const [style, object] of this.lines) setPositions(object, byStyle.get(style) ?? [])

    const fill: number[] = []
    const edge: number[] = []
    for (const handle of model.handles) {
      const half = (HANDLE_PX[handle.kind] * px) / 2
      const corners = square(handle.point, half, handle.kind === 'rotate')
      for (const i of [0, 1, 2, 0, 2, 3]) pushPoint(fill, corners[i]!)
      segments(corners, true, edge)
    }
    setPositions(this.handleFill, fill)
    setPositions(this.handleEdge, edge)

    const marker: number[] = []
    if (model.snap) {
      const half = (SNAP_PX * px) / 2
      const [x, y] = model.snap.point
      // As in CAD: a diamond for points, an × where edges cross, ⟂ for a perpendicular,
      // a + for the rest (edges, grid, directions, alignment).
      const kind = model.snap.kind
      if (kind === 'vertex' || kind === 'midpoint') {
        segments(
          [
            [x - half, y],
            [x, y - half],
            [x + half, y],
            [x, y + half],
          ],
          true,
          marker,
        )
      } else if (kind === 'intersection') {
        segments(
          [
            [x - half, y - half],
            [x + half, y + half],
          ],
          false,
          marker,
        )
        segments(
          [
            [x - half, y + half],
            [x + half, y - half],
          ],
          false,
          marker,
        )
      } else if (kind === 'perpendicular') {
        segments(
          [
            [x - half, y - half],
            [x + half, y - half],
          ],
          false,
          marker,
        )
        segments(
          [
            [x, y - half],
            [x, y + half],
          ],
          false,
          marker,
        )
      } else {
        segments(
          [
            [x - half, y],
            [x + half, y],
          ],
          false,
          marker,
        )
        segments(
          [
            [x, y - half],
            [x, y + half],
          ],
          false,
          marker,
        )
      }
    }
    setPositions(this.snapMarker, marker)

    while (this.labels.length < model.labels.length) {
      const element = this.document.createElement('div')
      element.className = 'fm-editor-measure'
      Object.assign(element.style, {
        padding: '1px 5px',
        font: '11px/1.4 system-ui, sans-serif',
        color: '#1b1f24',
        background: 'rgba(255, 255, 255, 0.92)',
        border: '1px solid #d0d7de',
        borderRadius: '4px',
        whiteSpace: 'nowrap',
        pointerEvents: 'none',
        transform: 'translateY(-16px)',
      })
      const index = this.labels.length
      element.addEventListener('pointerdown', (event) => {
        const data = this.shown[index]
        if (!data?.dimension || !this.onDimension) return
        event.stopPropagation()
        event.preventDefault()
        this.onDimension(data)
      })
      const label = new CSS2DObject(element)
      this.labels.push(label)
      this.group.add(label)
    }
    this.shown = model.labels
    this.labels.forEach((label, i) => {
      const data = model.labels[i]
      label.visible = !!data
      if (!data) return
      label.element.textContent = data.text
      label.element.style.color = data.warning ? '#b42318' : ''
      label.element.style.borderColor = data.warning ? '#f04438' : ''
      const clickable = !!data.dimension && !!this.onDimension
      label.element.style.pointerEvents = clickable ? 'auto' : 'none'
      label.element.style.cursor = clickable ? 'pointer' : ''
      label.element.title = clickable ? texts().typeLength() : ''
      const [wx, wy, wz] = siteToWorld(data.at[0], data.at[1], 0)
      label.position.set(wx, wy, wz)
    })
  }

  dispose(): void {
    for (const line of this.lines.values()) disposeObject(line)
    disposeObject(this.handleFill)
    disposeObject(this.handleEdge)
    disposeObject(this.snapMarker)
    for (const label of this.labels) label.element.remove()
    this.group.clear()
  }
}

/** An empty geometry that still has a `position` attribute (the renderer expects one). */
function empty(): THREE.BufferGeometry {
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(24), 3))
  geometry.setDrawRange(0, 0)
  return geometry
}

function material(color: string, opacity: number): THREE.LineBasicNodeMaterial {
  return new THREE.LineBasicNodeMaterial({
    color: new THREE.Color(color),
    opacity,
    transparent: true,
    depthTest: false,
    depthWrite: false,
  })
}

/** The box round `points`, `margin` out. */
function framed(points: readonly Pt[], margin: number): Pt[] {
  let [minX, minY, maxX, maxY] = [Infinity, Infinity, -Infinity, -Infinity]
  for (const [x, y] of points) {
    minX = Math.min(minX, x)
    minY = Math.min(minY, y)
    maxX = Math.max(maxX, x)
    maxY = Math.max(maxY, y)
  }
  if (!Number.isFinite(minX)) return []
  return [
    [minX - margin, minY - margin],
    [maxX + margin, minY - margin],
    [maxX + margin, maxY + margin],
    [minX - margin, maxY + margin],
  ]
}

function pushPoint(out: number[], [x, y]: Pt): void {
  const [wx, wy, wz] = siteToWorld(x, y, 0)
  out.push(wx, wy, wz)
}

/** Line segment pairs for `LineSegments`. */
export function segments(points: readonly Pt[], closed: boolean, out: number[] = []): number[] {
  for (let i = 1; i < points.length; i++) {
    pushPoint(out, points[i - 1]!)
    pushPoint(out, points[i]!)
  }
  if (closed && points.length > 2) {
    pushPoint(out, points[points.length - 1]!)
    pushPoint(out, points[0]!)
  }
  return out
}

function square([x, y]: Pt, half: number, diamond: boolean): Pt[] {
  return diamond
    ? [
        [x - half, y],
        [x, y - half],
        [x + half, y],
        [x, y + half],
      ]
    : [
        [x - half, y - half],
        [x + half, y - half],
        [x + half, y + half],
        [x - half, y + half],
      ]
}

function setPositions(object: THREE.Mesh | THREE.LineSegments, positions: number[]): void {
  const geometry = object.geometry
  const current = geometry.getAttribute('position') as THREE.BufferAttribute | undefined
  if (
    current &&
    current.array.length >= positions.length &&
    current.array.length <= positions.length * 4
  ) {
    ;(current.array as Float32Array).set(positions)
    current.needsUpdate = true
    geometry.setDrawRange(0, positions.length / 3)
  } else {
    // Room to grow, so that dragging does not reallocate at every move.
    const array = new Float32Array(Math.max(24, positions.length * 2))
    array.set(positions)
    geometry.setAttribute('position', new THREE.BufferAttribute(array, 3))
    geometry.setDrawRange(0, positions.length / 3)
  }
  object.visible = positions.length > 0
}

function disposeObject(object: THREE.Mesh | THREE.LineSegments): void {
  object.geometry.dispose()
  ;(object.material as THREE.Material).dispose()
}
