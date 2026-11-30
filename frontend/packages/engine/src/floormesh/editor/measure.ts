/** Lengths, areas and angles of editor items, and how they are written (metres, ± 1 cm). */

import type { SketchGeometry } from '@floormesh/contracts'
import { openRing, pathLength, polygonArea } from '../../core/editor/geometry'
import { ringsOf } from './shapes'
import { texts } from '../texts'

export interface Measures {
  /** Lines: their length; areas: their perimeter. */
  length: number
  area: number | null
}

export function measure(geometry: SketchGeometry): Measures {
  const rings = ringsOf(geometry)
  switch (geometry.type) {
    case 'Point':
      return { length: 0, area: null }
    case 'LineString':
      return { length: pathLength(rings[0]!), area: null }
    case 'Polygon':
      return { length: pathLength(openRing(rings[0]!), true), area: polygonArea(rings) }
  }
}

export function formatLength(metres: number): string {
  return `${texts().number(Math.round(metres * 100) / 100, 2)} m`
}

export function formatArea(square: number): string {
  return `${texts().number(Math.round(square * 100) / 100, 2)} m²`
}

export function formatAngle(degrees: number): string {
  return `${texts().number(Math.round(degrees * 10) / 10, 1)}°`
}
