/**
 * A heatmap on the floor (ADR-0023): one texel a cell, coloured by the
 * metric's colour map, laid over the floor plan under the entities, in 2D and
 * in 3D. Cells with nothing stay clear.
 */

import * as THREE from 'three/webgpu'

import type { Heatmap, HeatmapMetric } from '@floormesh/contracts'
import { siteToWorld } from '../core/coords'
import { ENTITY_ORDER } from '../core/order'
import { parseColor } from './palette'

/** Colour stops of each metric, from its low end to its high end. */
export const COLOUR_MAPS: Record<HeatmapMetric, readonly string[]> = {
  occupancy: ['#ffffb2', '#fecc5c', '#fd8d3c', '#f03b20', '#bd0026'],
  // Weak to strong: red to green.
  rssi: ['#d7191c', '#fdae61', '#ffffbf', '#a6d96a', '#1a9641'],
  // Never dead to always dead.
  dead_zones: ['#1a9641', '#ffffbf', '#d7191c'],
  roaming: ['#f2f0f7', '#cbc9e2', '#9e9ac8', '#756bb1', '#54278f'],
  // Places by the electricity they use a square metre (ADR-0048): one hue, light to dark.
  energy: ['#feedde', '#fdbe85', '#fd8d3c', '#e6550d', '#a63603'],
  power: ['#feedde', '#fdbe85', '#fd8d3c', '#e6550d', '#a63603'],
  // Places and machines by their OEE (ADR-0055): poor to good, red to green.
  oee: ['#d7191c', '#fdae61', '#ffffbf', '#a6d96a', '#1a9641'],
}

/** A WiFi signal's usual span: the same colours from one range to the next. */
export const RSSI_SCALE = [-90, -40] as const

export interface HeatmapScale {
  min: number
  max: number
  /** Square root: long-tailed counts (time, roams) keep their quiet places visible. */
  curve: 'linear' | 'sqrt'
}

export function scaleOf(heatmap: Pick<Heatmap, 'metric' | 'high'>): HeatmapScale {
  switch (heatmap.metric) {
    case 'rssi':
      return { min: RSSI_SCALE[0], max: RSSI_SCALE[1], curve: 'linear' }
    case 'dead_zones':
    case 'oee': // one scale from a range to the next: 100 % and over is the top
      return { min: 0, max: 1, curve: 'linear' }
    case 'energy':
    case 'power':
      // Places by intensity: a linear scale reads as "twice as much" (ADR-0048).
      return { min: 0, max: Math.max(heatmap.high ?? 1, 1e-9), curve: 'linear' }
    default:
      return { min: 0, max: Math.max(heatmap.high ?? 1, 1e-9), curve: 'sqrt' }
  }
}

/** Where a value sits on the scale, 0 to 1. */
export function fractionOf(value: number, scale: HeatmapScale): number {
  const f = Math.min(1, Math.max(0, (value - scale.min) / (scale.max - scale.min || 1)))
  return scale.curve === 'sqrt' ? Math.sqrt(f) : f
}

/** The value at a fraction of the scale (the legend's ticks). */
export function valueAt(fraction: number, scale: HeatmapScale): number {
  const f = scale.curve === 'sqrt' ? fraction * fraction : fraction
  return scale.min + f * (scale.max - scale.min)
}

/** The colour at `fraction` of a colour map. */
export function colourAt(stops: readonly string[], fraction: number): [number, number, number] {
  const colours = stops.map((s) => parseColor(s) ?? [0, 0, 0])
  const at = Math.min(1, Math.max(0, fraction)) * (colours.length - 1)
  const i = Math.min(colours.length - 2, Math.floor(at))
  const [a, b] = [colours[i]!, colours[i + 1]!]
  const t = at - i
  return [0, 1, 2].map((c) => Math.round(a[c]! + (b[c]! - a[c]!) * t)) as [number, number, number]
}

/** RGBA texels, row by row from the heatmap's origin; clear where there is nothing. */
export function heatmapPixels(heatmap: Heatmap): Uint8Array {
  const scale = scaleOf(heatmap)
  const stops = COLOUR_MAPS[heatmap.metric]
  const pixels = new Uint8Array(heatmap.columns * heatmap.rows * 4)
  heatmap.values.forEach((value, i) => {
    if (value === null) return
    const [r, g, b] = colourAt(stops, fractionOf(value, scale))
    pixels.set([r, g, b, 255], i * 4)
  })
  return pixels
}

/** The heatmap's value at a site point: `undefined` off the grid, `null` where nothing was. */
export function heatmapValue(heatmap: Heatmap, x: number, y: number): number | null | undefined {
  const column = Math.floor((x - heatmap.origin[0]) / heatmap.cell)
  const row = Math.floor((y - heatmap.origin[1]) / heatmap.cell)
  if (column < 0 || row < 0 || column >= heatmap.columns || row >= heatmap.rows) return undefined
  return heatmap.values[row * heatmap.columns + column] ?? null
}

/** Height above its floor: over the slab, under what stands on it. */
const LIFT = 0.03

export class HeatmapLayer {
  readonly mesh: THREE.Mesh
  private readonly texture: THREE.DataTexture

  constructor(
    readonly heatmap: Heatmap,
    mode: '2d' | '3d',
    opacity = 0.7,
  ) {
    const { columns, rows, cell, origin } = heatmap
    this.texture = new THREE.DataTexture(heatmapPixels(heatmap), columns, rows, THREE.RGBAFormat)
    this.texture.colorSpace = THREE.SRGBColorSpace
    this.texture.magFilter = THREE.NearestFilter // one square a cell
    this.texture.minFilter = THREE.LinearFilter
    this.texture.needsUpdate = true
    const material = new THREE.MeshBasicNodeMaterial({
      map: this.texture,
      transparent: true,
      opacity,
      depthTest: mode === '3d', // in 2D nothing is: the draw order stacks it
      depthWrite: false,
      side: THREE.DoubleSide,
    })
    // A plane in x/y, laid down: its +y becomes the site's +y (the world's -z).
    const geometry = new THREE.PlaneGeometry(columns * cell, rows * cell)
    geometry.rotateX(-Math.PI / 2)
    this.mesh = new THREE.Mesh(geometry, material)
    const [x, , z] = siteToWorld(origin[0] + (columns * cell) / 2, origin[1] + (rows * cell) / 2)
    this.mesh.position.set(x, LIFT, z)
    this.mesh.renderOrder = ENTITY_ORDER - 20 // over the plan, under trails and entities
    this.mesh.userData = { kind: 'heatmap' }
    this.mesh.raycast = () => {} // never picked
  }

  /** Put it on its floor's level (world height). */
  setBase(height: number): void {
    this.mesh.position.y = height + LIFT
  }

  dispose(): void {
    this.mesh.geometry.dispose()
    ;(this.mesh.material as THREE.Material).dispose()
    this.texture.dispose()
  }
}
