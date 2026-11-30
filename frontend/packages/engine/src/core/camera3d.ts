/**
 * The perspective camera of the 3D mode (ADR-0019), as pure math.
 *
 * A 3D camera is a position and a target in site coordinates (metres, z up)
 * and a vertical field of view. Switching from 2D starts from the top-down
 * camera that shows what the orthographic view showed, then tilts to an
 * oblique view looking north; switching back does the reverse.
 */

import type { SitePoint } from './coords'

export type SiteVec3 = [x: number, y: number, z: number]

export interface Camera3D {
  position: SiteVec3
  target: SiteVec3
  /** Vertical field of view, degrees. */
  fov: number
}

export const DEFAULT_FOV = 45
/** How far the oblique camera leans from vertical, radians. */
export const TILT = (55 * Math.PI) / 180

/** The distance at which a camera of `fov` sees `visibleHeight` metres across, vertically. */
export function distanceFor(visibleHeight: number, fov = DEFAULT_FOV): number {
  return visibleHeight / 2 / Math.tan((fov * Math.PI) / 360)
}

/** The metres a camera of `fov` sees across, vertically, at `distance`. */
export function visibleHeightAt(distance: number, fov = DEFAULT_FOV): number {
  return 2 * distance * Math.tan((fov * Math.PI) / 360)
}

/**
 * Looking straight down at `center` (on the floor at `elevation`), seeing `visibleHeight`
 * metres, the site turned by `heading` on the screen as the 2D view turns it (ADR-0059).
 */
export function topDown(
  center: SitePoint,
  visibleHeight: number,
  elevation = 0,
  fov = DEFAULT_FOV,
  heading = 0,
): Camera3D {
  const distance = distanceFor(visibleHeight, fov)
  // A hair behind vertical (south, unturned), so that what is up on the screen stays
  // defined for the camera.
  const [ux, uy] = up(heading)
  return {
    position: [
      center.x - ux * distance * 1e-4,
      center.y - uy * distance * 1e-4,
      elevation + distance,
    ],
    target: [center.x, center.y, elevation],
    fov,
  }
}

/** Leaning `tilt` from vertical, from the side the camera already leans to (the south
 * for one looking straight down unturned), at the same distance from the target. */
export function oblique(camera: Camera3D, tilt = TILT): Camera3D {
  const [tx, ty, tz] = camera.target
  const distance = Math.hypot(
    camera.position[0] - tx,
    camera.position[1] - ty,
    camera.position[2] - tz,
  )
  const [ux, uy] = up(heading(camera))
  return {
    position: [
      tx - ux * distance * Math.sin(tilt),
      ty - uy * distance * Math.sin(tilt),
      tz + distance * Math.cos(tilt),
    ],
    target: [tx, ty, tz],
    fov: camera.fov,
  }
}

/** The top-down camera above a 3D camera's target, at the same distance, turned by
 * `turned` (the camera's own heading by default). */
export function straightDown(camera: Camera3D, turned = heading(camera)): Camera3D {
  const [tx, ty, tz] = camera.target
  const distance = Math.hypot(
    camera.position[0] - tx,
    camera.position[1] - ty,
    camera.position[2] - tz,
  )
  return topDown({ x: tx, y: ty }, visibleHeightAt(distance, camera.fov), tz, camera.fov, turned)
}

/** How far a camera turns the site on the screen, as the 2D view's rotation: from where it
 * looks, across the floor (unturned when it looks straight down from right above). */
export function heading(camera: Camera3D): number {
  const dx = camera.target[0] - camera.position[0]
  const dy = camera.target[1] - camera.position[1]
  return Math.hypot(dx, dy) < 1e-12 ? 0 : Math.atan2(dx, dy)
}

/** The site direction up on a screen turned by `heading`. */
function up(heading: number): [number, number] {
  return [Math.sin(heading), Math.cos(heading)]
}

/** Between two cameras, `f` from 0 to 1 (eased by the caller). */
export function lerpCamera(a: Camera3D, b: Camera3D, f: number): Camera3D {
  const mix = (p: SiteVec3, q: SiteVec3): SiteVec3 => [
    p[0] + (q[0] - p[0]) * f,
    p[1] + (q[1] - p[1]) * f,
    p[2] + (q[2] - p[2]) * f,
  ]
  return {
    position: mix(a.position, b.position),
    target: mix(a.target, b.target),
    fov: a.fov + (b.fov - a.fov) * f,
  }
}

/** Smooth start and end. */
export function ease(f: number): number {
  const t = Math.min(1, Math.max(0, f))
  return t * t * (3 - 2 * t)
}

/** The pixels per metre a top-down camera shows on a viewport `height` pixels tall. */
export function scaleOf(camera: Camera3D, height: number): number {
  const distance = Math.hypot(
    camera.position[0] - camera.target[0],
    camera.position[1] - camera.target[1],
    camera.position[2] - camera.target[2],
  )
  return height / visibleHeightAt(distance, camera.fov)
}
