/**
 * Fixtures on surfaces, in 3D (ADR-0020): what the pointer's ray hits says
 * where a fixture goes and how it faces. On a wall, at the height of the point
 * and facing away from the wall (into the room); under a ceiling, hanging from
 * it; on a floor or on top of something, standing on it.
 */

import type { Pt } from './geometry'

export type Mount = 'floor' | 'wall' | 'ceiling'

export interface Surface {
  /** Site metres; z above the floor. */
  point: [number, number, number]
  /** The surface's normal, site frame (z up). */
  normal: [number, number, number]
}

export interface Placement {
  point: Pt
  z: number
  mount: Mount
  /** Degrees, counter-clockwise from +x; only on walls. */
  rotation?: number
}

/** Normals steeper than this (cosine) count as floors or ceilings. */
const FLAT = 0.7

export function mountOn(surface: Surface): Placement {
  const [x, y, z] = surface.point
  const [nx, ny, nz] = surface.normal
  const round = (v: number) => Math.round(v * 1000) / 1000
  if (nz > FLAT) return { point: [round(x), round(y)], z: round(Math.max(0, z)), mount: 'floor' }
  if (nz < -FLAT) return { point: [round(x), round(y)], z: round(z), mount: 'ceiling' }
  const heading = (Math.atan2(ny, nx) * 180) / Math.PI
  return {
    point: [round(x), round(y)],
    z: round(Math.max(0, z)),
    mount: 'wall',
    rotation: Math.round(((heading % 360) + 360) % 360),
  }
}

/** The properties a placement gives a fixture (its point is the geometry). */
export function mountProperties(placement: Placement): Record<string, unknown> {
  return {
    z: placement.z,
    mount: placement.mount === 'floor' ? undefined : placement.mount,
    ...(placement.rotation !== undefined ? { rotation: placement.rotation } : {}),
  }
}
