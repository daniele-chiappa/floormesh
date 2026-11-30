/**
 * The entities the engine draws, fed by the WebSocket protocol's messages.
 *
 * A snapshot replaces everything (entities it lacks are removed) but keeps the
 * movement history of those that stay, so a resync does not make them jump.
 * Deltas add or replace entities; `removed` drops them.
 */

import type { LiveEntity, WsDelta, WsRemoved, WsSnapshot } from '@floormesh/contracts'
import { MotionBuffer, type Pose } from '../core/motion'

export interface TrackedEntity {
  entity: LiveEntity
  motion: MotionBuffer
}

export interface EntityChanges {
  added: string[]
  updated: string[]
  removed: string[]
}

export function poseOf(entity: LiveEntity): Pose {
  const p = entity.position
  return { x: p.x, y: p.y, z: p.z, theta: p.theta, floor: p.floor }
}

export class EntityModel {
  readonly entities = new Map<string, TrackedEntity>()

  applySnapshot(message: Pick<WsSnapshot, 'entities'>, now: number): EntityChanges {
    const incoming = new Set(message.entities.map((e) => e.id))
    const removed = [...this.entities.keys()].filter((id) => !incoming.has(id))
    for (const id of removed) this.entities.delete(id)
    const changes = this.upsert(message.entities, now)
    return { ...changes, removed }
  }

  applyDelta(message: Pick<WsDelta, 'entities'>, now: number): EntityChanges {
    return { ...this.upsert(message.entities, now), removed: [] }
  }

  applyRemoved(message: Pick<WsRemoved, 'ids'>): EntityChanges {
    const removed = message.ids.filter((id) => this.entities.delete(id))
    return { added: [], updated: [], removed }
  }

  clear(): string[] {
    const ids = [...this.entities.keys()]
    this.entities.clear()
    return ids
  }

  private upsert(entities: readonly LiveEntity[], now: number): Omit<EntityChanges, 'removed'> {
    const added: string[] = []
    const updated: string[] = []
    for (const entity of entities) {
      let tracked = this.entities.get(entity.id)
      if (tracked) {
        tracked.entity = entity
        updated.push(entity.id)
      } else {
        tracked = { entity, motion: new MotionBuffer() }
        this.entities.set(entity.id, tracked)
        added.push(entity.id)
      }
      tracked.motion.push(Date.parse(entity.position.ts_source), now, poseOf(entity))
    }
    return { added, updated }
  }
}
