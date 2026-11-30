import * as THREE from 'three/webgpu'
import { describe, expect, it } from 'vitest'

import type { Heatmap } from '@floormesh/contracts'

import {
  colourAt,
  COLOUR_MAPS,
  fractionOf,
  HeatmapLayer,
  heatmapPixels,
  heatmapValue,
  scaleOf,
  valueAt,
} from '../heatmap'

function heatmap(fields: Partial<Heatmap> = {}): Heatmap {
  return {
    floor: 'A1',
    metric: 'occupancy',
    since: '2026-09-28T10:00:00Z',
    until: '2026-09-28T11:00:00Z',
    origin: [10, 20],
    cell: 2,
    columns: 3,
    rows: 2,
    // Row 0 (y 20 to 22), then row 1 (y 22 to 24).
    values: [null, 100, 400, null, null, 25],
    low: 25,
    high: 400,
    unit: 's',
    threshold: null,
    positions: 12,
    ...fields,
  }
}

describe('heatmap', () => {
  it('scales each metric its own way', () => {
    const time = scaleOf(heatmap())
    expect(time).toEqual({ min: 0, max: 400, curve: 'sqrt' })
    expect(fractionOf(100, time)).toBeCloseTo(0.5) // square root: quiet places stay visible
    expect(valueAt(0.5, time)).toBeCloseTo(100)
    const signal = scaleOf(heatmap({ metric: 'rssi', low: -70, high: -60 }))
    expect(signal).toEqual({ min: -90, max: -40, curve: 'linear' }) // the same from range to range
    expect(fractionOf(-65, signal)).toBeCloseTo(0.5)
    expect(fractionOf(-100, signal)).toBe(0)
    expect(scaleOf(heatmap({ metric: 'dead_zones' }))).toEqual({ min: 0, max: 1, curve: 'linear' })
  })

  it('colours along the stops', () => {
    expect(colourAt(['#000000', '#ffffff'], 0.5)).toEqual([128, 128, 128])
    expect(colourAt(COLOUR_MAPS.rssi, 1)).toEqual([0x1a, 0x96, 0x41]) // strong: green
    expect(colourAt(COLOUR_MAPS.rssi, 0)).toEqual([0xd7, 0x19, 0x1c]) // weak: red
  })

  it('makes a texel a cell, clear where nothing was', () => {
    const pixels = heatmapPixels(heatmap())
    expect(pixels).toHaveLength(3 * 2 * 4)
    expect(pixels.slice(0, 4)).toEqual(new Uint8Array([0, 0, 0, 0]))
    expect(pixels.slice(8, 12)).toEqual(new Uint8Array([0xbd, 0x00, 0x26, 255])) // the most: dark red
    expect(pixels[1 * 4 + 3]).toBe(255)
  })

  it('reads the value under a point', () => {
    const map = heatmap()
    expect(heatmapValue(map, 13, 21)).toBe(100)
    expect(heatmapValue(map, 15.9, 23.9)).toBe(25)
    expect(heatmapValue(map, 10.5, 20.5)).toBeNull()
    expect(heatmapValue(map, 9, 21)).toBeUndefined()
  })

  it('lies on the floor over its cells', () => {
    const layer = new HeatmapLayer(heatmap(), '3d')
    const box = new THREE.Box3().setFromObject(layer.mesh)
    // Site x 10 to 16 and y 20 to 24: world x 10 to 16, z -24 to -20.
    expect([box.min.x, box.max.x, box.min.z, box.max.z]).toEqual([10, 16, -24, -20])
    expect(box.max.y - box.min.y).toBeCloseTo(0)
    layer.setBase(3)
    expect(layer.mesh.position.y).toBeCloseTo(3.03)
    expect((layer.mesh.material as THREE.Material).depthTest).toBe(true)
    expect((new HeatmapLayer(heatmap(), '2d').mesh.material as THREE.Material).depthTest).toBe(
      false,
    )
    layer.dispose()
  })
})
