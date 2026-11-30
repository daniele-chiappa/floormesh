/**
 * The site frame (ADR-0002) and Three.js's world frame.
 *
 * The site is z-up: metres, `x` east-ish, `y` north-ish, `z` up from the floor,
 * yaw counter-clockwise from `+x` seen from above. Three.js is y-up, so a site
 * point `(x, y, z)` is the world point `(x, z, -y)`. A site yaw is then a
 * rotation of the same angle about the world's `+y` axis.
 */

export interface SitePoint {
  x: number
  y: number
}

export type WorldPoint = [x: number, y: number, z: number]

export function siteToWorld(x: number, y: number, z = 0): WorldPoint {
  return [x, z, -y]
}

export function worldToSite(
  worldX: number,
  worldY: number,
  worldZ: number,
): SitePoint & { z: number } {
  return { x: worldX, y: -worldZ, z: worldY }
}

/** Shortest signed difference `b - a` between two angles, in `(-π, π]`. */
export function angleDelta(a: number, b: number): number {
  let delta = (b - a) % (2 * Math.PI)
  if (delta <= -Math.PI) delta += 2 * Math.PI
  if (delta > Math.PI) delta -= 2 * Math.PI
  return delta
}

export function lerp(a: number, b: number, f: number): number {
  return a + (b - a) * f
}

/** Interpolate angles the short way round. */
export function lerpAngle(a: number, b: number, f: number): number {
  return a + angleDelta(a, b) * f
}
