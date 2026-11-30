/** Which entity is under the pointer: footprints in site coordinates, no GPU involved. */

export interface Footprint {
  id: string
  x: number
  y: number
  /** Heading in radians (0 when the icon does not turn). */
  theta: number
  /** Metres along the heading. */
  length: number
  /** Metres across it. */
  width: number
}

/**
 * The entity whose footprint (grown by `tolerance` metres) contains the site
 * point `(x, y)`, the closest to its centre when several do; `null` otherwise.
 */
export function pick(
  footprints: Iterable<Footprint>,
  x: number,
  y: number,
  tolerance = 0,
): string | null {
  let best: string | null = null
  let bestDistance = Infinity
  for (const f of footprints) {
    const dx = x - f.x
    const dy = y - f.y
    const cos = Math.cos(-f.theta)
    const sin = Math.sin(-f.theta)
    const along = dx * cos - dy * sin
    const across = dx * sin + dy * cos
    if (Math.abs(along) > f.length / 2 + tolerance || Math.abs(across) > f.width / 2 + tolerance) {
      continue
    }
    const distance = Math.hypot(dx, dy)
    if (distance < bestDistance) {
      best = f.id
      bestDistance = distance
    }
  }
  return best
}

/** An entity as a box in the site frame (metres, z up), for picking in 3D. */
export interface Solid {
  id: string
  /** Where its model's origin stands: site x, y and the world height z. */
  x: number
  y: number
  z: number
  /** Heading about +z, radians. */
  theta: number
  /** The model's bounds around its origin, before turning: along, across, up. */
  min: [number, number, number]
  max: [number, number, number]
}

export interface Ray {
  /** Site coordinates (z up). */
  origin: [number, number, number]
  direction: [number, number, number]
}

/**
 * The entity whose box the ray enters first (grown by `tolerance` metres);
 * `null` when it enters none. Each box is turned into the ray's frame, so
 * that the test is a slab test on an axis-aligned box.
 */
export function pickSolid(solids: Iterable<Solid>, ray: Ray, tolerance = 0): string | null {
  return hitSolid(solids, ray, tolerance)?.id ?? null
}

/** As `pickSolid`, with where along the ray it enters that box (in units of `direction`). */
export function hitSolid(
  solids: Iterable<Solid>,
  ray: Ray,
  tolerance = 0,
): { id: string; distance: number } | null {
  let best: string | null = null
  let bestDistance = Infinity
  for (const solid of solids) {
    const cos = Math.cos(-solid.theta)
    const sin = Math.sin(-solid.theta)
    const ox = ray.origin[0] - solid.x
    const oy = ray.origin[1] - solid.y
    const origin = [ox * cos - oy * sin, ox * sin + oy * cos, ray.origin[2] - solid.z]
    const [dx, dy, dz] = ray.direction
    const direction = [dx * cos - dy * sin, dx * sin + dy * cos, dz]
    let near = -Infinity
    let far = Infinity
    for (let axis = 0; axis < 3; axis++) {
      const lo = solid.min[axis]! - tolerance
      const hi = solid.max[axis]! + tolerance
      const o = origin[axis]!
      const d = direction[axis]!
      if (Math.abs(d) < 1e-12) {
        if (o < lo || o > hi) {
          near = Infinity
          break
        }
        continue
      }
      const t1 = (lo - o) / d
      const t2 = (hi - o) / d
      near = Math.max(near, Math.min(t1, t2))
      far = Math.min(far, Math.max(t1, t2))
    }
    if (near > far || far < 0) continue
    const distance = Math.max(near, 0)
    if (distance < bestDistance) {
      best = solid.id
      bestDistance = distance
    }
  }
  return best === null ? null : { id: best, distance: bestDistance }
}
