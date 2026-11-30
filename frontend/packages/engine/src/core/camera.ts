/**
 * The top-down view: which part of the site the screen shows, at what scale.
 *
 * Pure math, in site coordinates and screen pixels (origin top-left, `y` down).
 * The engine turns it into an orthographic camera; a perspective camera for 3D
 * can later be driven by the same state.
 */

import type { SitePoint } from './coords'

export interface Viewport {
  width: number
  height: number
}

export interface SiteBounds {
  min: [number, number]
  max: [number, number]
}

export const MIN_SCALE = 0.5
/** Pixels per metre when zoomed out the most. */
export const MAX_SCALE = 2000

export class ViewState {
  /** Site point at the centre of the screen. */
  center: SitePoint = { x: 0, y: 0 }
  /** Pixels per metre. */
  scale = 10
  /** How far the site is turned on the screen, radians counter-clockwise (ADR-0059): 0
   * draws its `+y` up, minus the site's north draws north up. */
  rotation = 0

  fit(bounds: SiteBounds, viewport: Viewport, margin = 0.05): void {
    const width = Math.max(bounds.max[0] - bounds.min[0], 1e-3)
    const height = Math.max(bounds.max[1] - bounds.min[1], 1e-3)
    this.center = { x: (bounds.min[0] + bounds.max[0]) / 2, y: (bounds.min[1] + bounds.max[1]) / 2 }
    // The bounds as the turned screen sees them.
    const cos = Math.abs(Math.cos(this.rotation))
    const sin = Math.abs(Math.sin(this.rotation))
    const across = width * cos + height * sin
    const up = width * sin + height * cos
    const usable = 1 - 2 * margin
    this.scale = clamp(
      Math.min((viewport.width * usable) / across, (viewport.height * usable) / up),
    )
  }

  screenToSite(px: number, py: number, viewport: Viewport): SitePoint {
    const [x, y] = this.unturn(
      (px - viewport.width / 2) / this.scale,
      -(py - viewport.height / 2) / this.scale,
    )
    return { x: this.center.x + x, y: this.center.y + y }
  }

  siteToScreen(x: number, y: number, viewport: Viewport): { x: number; y: number } {
    const cos = Math.cos(this.rotation)
    const sin = Math.sin(this.rotation)
    const dx = x - this.center.x
    const dy = y - this.center.y
    return {
      x: viewport.width / 2 + (dx * cos - dy * sin) * this.scale,
      y: viewport.height / 2 - (dx * sin + dy * cos) * this.scale,
    }
  }

  /** Move the view by a drag of `dx`, `dy` pixels (the content follows the pointer). */
  panBy(dx: number, dy: number): void {
    const [x, y] = this.unturn(-dx / this.scale, dy / this.scale)
    this.center = { x: this.center.x + x, y: this.center.y + y }
  }

  /** A vector of the screen (x right, y up, metres) in the site frame. */
  private unturn(x: number, y: number): [number, number] {
    const cos = Math.cos(this.rotation)
    const sin = Math.sin(this.rotation)
    return [x * cos + y * sin, -x * sin + y * cos]
  }

  /** Zoom by `factor` keeping the site point under the pixel `(px, py)` in place. */
  zoomAt(factor: number, px: number, py: number, viewport: Viewport): void {
    const anchor = this.screenToSite(px, py, viewport)
    this.scale = clamp(this.scale * factor)
    const moved = this.screenToSite(px, py, viewport)
    this.center = {
      x: this.center.x + anchor.x - moved.x,
      y: this.center.y + anchor.y - moved.y,
    }
  }

  /** Half extents of the visible area, in metres (for an orthographic frustum). */
  halfExtents(viewport: Viewport): { halfWidth: number; halfHeight: number } {
    return {
      halfWidth: viewport.width / 2 / this.scale,
      halfHeight: viewport.height / 2 / this.scale,
    }
  }
}

function clamp(scale: number): number {
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, scale))
}
