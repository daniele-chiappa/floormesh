/**
 * Dragging entities in a live map (ADR-0017): pointer input, the entity drawn
 * where it is dragged, allowed zones highlighted, and the move sent to the
 * host, which asks the server. Until the server's update arrives the entity
 * stays where it was dropped; a refused move slides it back.
 */

import * as THREE from 'three/webgpu'

import type { LiveEntity } from '@floormesh/contracts'
import { siteToWorld } from '../core/coords'
import { allowedZones, DragSession, type DragZone, type Point } from './drag'
import type { Engine, InputHandler } from './engine'
import { ENTITY_ORDER } from '../core/order'

export interface EntityMoveRequest {
  entityId: string
  x: number
  y: number
  /** Radians; `null` when the widget does not turn. */
  theta: number | null
  floor: string
}

export interface DraggingOptions {
  /** Whether the user may move entities now (the view's `can_move`). */
  /** Whether this entity may be moved now. */
  canMove: (entity: LiveEntity) => boolean
  /** Ask the server; reject (with a message) to roll the entity back. */
  onMove: (move: EntityMoveRequest) => Promise<void>
  /** A move the client or the server refused, with why. */
  onRefused?: (entityId: string, message: string) => void
}

const DRAG_PX = 4
const ROLLBACK_MS = 300
const CONFIRM_TIMEOUT_MS = 4000
const HANDLE_PX = 26
const OK = '#2f9e6e'
const BAD = '#e24b4a'

interface Pending {
  target: { x: number; y: number; theta: number | null; floor: string }
  until: number
}

interface Rollback {
  from: { x: number; y: number; theta: number | null }
  floor: string
  start: number
}

/** Plug dragging into an engine; returns a function that unplugs it. */
export function enableDragging(engine: Engine, options: DraggingOptions): () => void {
  const overlay = new DragOverlay()
  engine.addOverlay(overlay.group)
  let session: DragSession | null = null
  let start: { x: number; y: number } | null = null
  /**
   * In 3D, how high above the floor the entity was grabbed: the pointer moves on
   * that level, so that what was grabbed (a cabinet's top) stays under it.
   */
  let level = 0
  let dragging = false
  const pending = new Map<string, Pending>()
  const rollbacks = new Map<string, Rollback>()

  const interactionOf = (entity: LiveEntity | undefined) => entity?.widget.interaction ?? null

  /** The rotation handle of the selected entity, when it can be turned. */
  const handle = (): { id: string; at: Point; centre: Point } | null => {
    const id = engine.selectedId
    const entity = id ? engine.entity(id) : undefined
    const pose = id ? engine.drawnPose(id) : undefined
    const interaction = interactionOf(entity)
    if (!id || !pose || !interaction?.rotatable || !options.canMove(entity!)) return null
    const reach = HANDLE_PX / engine.pixelScale() + Math.max(...entity!.widget.view2d.size) / 2
    return {
      id,
      centre: [pose.x, pose.y],
      at: [pose.x + Math.cos(pose.theta) * reach, pose.y + Math.sin(pose.theta) * reach],
    }
  }

  const handler: InputHandler = {
    down(input) {
      // In 3D, the overlay lies on the current floor, at its height.
      overlay.group.position.y = engine.floorHeight()
      const site: Point = [input.site.x, input.site.y]
      const floor = engine.floorId
      if (!floor) return false
      const turning = handle()
      level = 0
      if (
        turning &&
        Math.hypot(site[0] - turning.at[0], site[1] - turning.at[1]) * engine.pixelScale() < 10
      ) {
        const entity = engine.entity(turning.id)!
        const pose = engine.drawnPose(turning.id)!
        session = new DragSession(
          turning.id,
          interactionOf(entity)!,
          floor,
          { x: pose.x, y: pose.y, theta: pose.theta },
          site,
          engine.zones,
          'rotate',
        )
      } else {
        const hit = engine.entityHitAt(input.screen.x, input.screen.y)
        const id = hit?.id ?? null
        const entity = id ? engine.entity(id) : undefined
        const interaction = interactionOf(entity)
        const pose = id ? engine.drawnPose(id) : undefined
        if (!id || !interaction?.draggable || !pose || !options.canMove(entity!)) return false
        const theta = entity!.position.theta
        level = hit!.z
        const grab = engine.siteAt(input.screen.x, input.screen.y, level)
        session = new DragSession(
          id,
          interaction,
          floor,
          { x: pose.x, y: pose.y, theta },
          [grab.x, grab.y],
          engine.zones,
        )
      }
      start = input.screen
      dragging = false
      return true
    },
    move(input) {
      if (!session || !start) {
        overlay.handle(handle(), engine.pixelScale())
        return
      }
      if (!dragging && Math.hypot(input.screen.x - start.x, input.screen.y - start.y) < DRAG_PX)
        return
      if (!dragging) overlay.zones(allowedZones(session.interaction, engine.zones))
      dragging = true
      const at = level ? engine.siteAt(input.screen.x, input.screen.y, level) : input.site
      const placed = session.update([at.x, at.y], input.shift)
      engine.setPoseOverride(session.entityId, {
        x: placed.x,
        y: placed.y,
        z: 0,
        theta: placed.theta ?? session.origin.theta,
        floor: session.floor,
      })
      overlay.target([placed.x, placed.y], placed.problem === null, engine.pixelScale())
    },
    up(input) {
      const current = session
      session = null
      overlay.clear()
      if (!current) return
      if (!dragging || !current.moved) {
        engine.setPoseOverride(current.entityId, null)
        if (!dragging) engine.pickAt(input.screen.x, input.screen.y) // a click: open its popup
        return
      }
      const placed = current.current
      if (placed.problem) {
        rollback(current.entityId, placed, current.floor)
        options.onRefused?.(current.entityId, placed.problem)
        return
      }
      const target = { x: placed.x, y: placed.y, theta: placed.theta, floor: current.floor }
      pending.set(current.entityId, { target, until: Date.now() + CONFIRM_TIMEOUT_MS })
      options.onMove({ entityId: current.entityId, ...target }).catch((error: unknown) => {
        pending.delete(current.entityId)
        rollback(current.entityId, placed, current.floor)
        options.onRefused?.(
          current.entityId,
          error instanceof Error ? error.message : String(error),
        )
      })
    },
  }

  function rollback(
    id: string,
    from: { x: number; y: number; theta: number | null },
    floor: string,
  ) {
    rollbacks.set(id, {
      from: { x: from.x, y: from.y, theta: from.theta },
      floor,
      start: Date.now(),
    })
  }

  const stopFrame = engine.on('frame', () => {
    const now = Date.now()
    // The dropped entity stays put until the server's update reaches it.
    for (const [id, wait] of pending) {
      const latest = engine.model.entities.get(id)?.motion.latest
      const arrived =
        latest && Math.hypot(latest.x - wait.target.x, latest.y - wait.target.y) < 0.01
      if (arrived || now > wait.until) {
        pending.delete(id)
        engine.setPoseOverride(id, null)
      }
    }
    // A refused move slides back to where the data puts the entity.
    for (const [id, back] of rollbacks) {
      const latest = engine.model.entities.get(id)?.motion.latest
      const t = Math.min(1, (now - back.start) / ROLLBACK_MS)
      if (!latest || t >= 1) {
        rollbacks.delete(id)
        engine.setPoseOverride(id, null)
        continue
      }
      const ease = 1 - (1 - t) ** 3
      engine.setPoseOverride(id, {
        x: back.from.x + (latest.x - back.from.x) * ease,
        y: back.from.y + (latest.y - back.from.y) * ease,
        z: 0,
        theta: latest.theta,
        floor: back.floor,
      })
    }
    if (!session) overlay.handle(handle(), engine.pixelScale())
  })

  engine.setInputHandler(handler)
  return () => {
    stopFrame()
    engine.setInputHandler(null)
    for (const id of [...pending.keys(), ...rollbacks.keys()]) engine.setPoseOverride(id, null)
    engine.removeOverlay(overlay.group)
    overlay.dispose()
  }
}

/** Allowed zones, the drop point (green or red) and the rotation handle. */
class DragOverlay {
  readonly group = new THREE.Group()
  private readonly fill: THREE.Mesh
  private readonly edges: THREE.LineSegments
  private readonly ring: THREE.Line
  private readonly knob: THREE.Line
  private readonly ringMaterial: THREE.LineBasicNodeMaterial

  constructor() {
    this.fill = new THREE.Mesh(
      new THREE.BufferGeometry(),
      new THREE.MeshBasicNodeMaterial({
        color: new THREE.Color(OK),
        transparent: true,
        opacity: 0.3,
        depthTest: false,
        depthWrite: false,
        side: THREE.DoubleSide,
      }),
    )
    this.fill.renderOrder = ENTITY_ORDER - 5
    this.edges = new THREE.LineSegments(
      new THREE.BufferGeometry(),
      new THREE.LineBasicNodeMaterial({
        color: new THREE.Color(OK),
        depthTest: false,
        depthWrite: false,
      }),
    )
    this.edges.renderOrder = ENTITY_ORDER - 4
    this.ringMaterial = new THREE.LineBasicNodeMaterial({
      color: new THREE.Color(OK),
      depthTest: false,
      depthWrite: false,
      transparent: true,
    })
    this.ring = new THREE.Line(circle(), this.ringMaterial)
    this.ring.renderOrder = ENTITY_ORDER + 5
    this.knob = new THREE.Line(
      circle(),
      new THREE.LineBasicNodeMaterial({
        color: new THREE.Color('#1f6feb'),
        depthTest: false,
        depthWrite: false,
      }),
    )
    this.knob.renderOrder = ENTITY_ORDER + 6
    for (const object of [this.fill, this.edges, this.ring, this.knob]) {
      object.frustumCulled = false
      object.visible = false
      this.group.add(object)
    }
  }

  zones(zones: readonly DragZone[]): void {
    this.fill.geometry.dispose()
    const shapes = zones.map((z) => {
      const [outline, ...holes] = z.rings
      const shape = new THREE.Shape(outline!.map(([x, y]) => new THREE.Vector2(x, y)))
      for (const hole of holes)
        shape.holes.push(new THREE.Path(hole.map(([x, y]) => new THREE.Vector2(x, y))))
      return shape
    })
    this.fill.geometry = shapes.length
      ? new THREE.ShapeGeometry(shapes).rotateX(-Math.PI / 2)
      : new THREE.BufferGeometry()
    this.fill.visible = shapes.length > 0
    // Outlines too, so that allowed zones stand out from zones of the same colour.
    const points: THREE.Vector3[] = []
    for (const zone of zones) {
      for (const ring of zone.rings) {
        ring.forEach(([x, y], i) => {
          const [nx, ny] = ring[(i + 1) % ring.length]!
          points.push(new THREE.Vector3(x, 0.04, -y), new THREE.Vector3(nx, 0.04, -ny))
        })
      }
    }
    this.edges.geometry.dispose()
    this.edges.geometry = new THREE.BufferGeometry().setFromPoints(points)
    this.edges.visible = points.length > 0
  }

  target([x, y]: Point, ok: boolean, scale: number): void {
    const [wx, wy, wz] = siteToWorld(x, y, 0.03)
    const radius = 12 / scale
    this.ring.position.set(wx, wy, wz)
    this.ring.scale.set(radius, 1, radius)
    this.ringMaterial.color.set(ok ? OK : BAD)
    this.ring.visible = true
  }

  handle(handle: { at: Point } | null, scale: number): void {
    this.knob.visible = handle !== null
    if (!handle) return
    const [wx, wy, wz] = siteToWorld(handle.at[0], handle.at[1], 0.03)
    const radius = 6 / scale
    this.knob.position.set(wx, wy, wz)
    this.knob.scale.set(radius, 1, radius)
  }

  clear(): void {
    this.fill.visible = false
    this.edges.visible = false
    this.ring.visible = false
  }

  dispose(): void {
    this.fill.geometry.dispose()
    ;(this.fill.material as THREE.Material).dispose()
    this.edges.geometry.dispose()
    ;(this.edges.material as THREE.Material).dispose()
    this.ring.geometry.dispose()
    this.ringMaterial.dispose()
    this.knob.geometry.dispose()
    ;(this.knob.material as THREE.Material).dispose()
  }
}

/** A unit circle in the floor plane, closed (WebGPU has no line loops). */
function circle(segments = 40): THREE.BufferGeometry {
  const points: THREE.Vector3[] = []
  for (let i = 0; i <= segments; i++) {
    const angle = (i / segments) * Math.PI * 2
    points.push(new THREE.Vector3(Math.cos(angle), 0, Math.sin(angle)))
  }
  return new THREE.BufferGeometry().setFromPoints(points)
}
