import * as THREE from 'three/webgpu'
import { describe, expect, it } from 'vitest'

import type { FloorScene, PolygonPrimitive, SketchFeature, Style } from '@floormesh/contracts'
import shared from '../../../../../../contracts/presets.json'
import { SketchModel } from '../editor'
import { FLOOR_USES, sketchPrimitives } from '../editor/preview'
import { patterned } from '../patterns'
import { createPrimitiveRenderer } from '../primitives'

const STYLE: Style = {
  fill: null,
  stroke: '#5c6370',
  stroke_width: 0.05,
  opacity: 1,
  pattern: null,
}

function room(id: string, width: number, label?: string): PolygonPrimitive {
  return {
    id,
    floor: 'A1',
    layer: 'rooms',
    kind: 'zone',
    tags: [],
    properties: label ? { type: 'room', label, label_at: [width / 2, 2] } : { type: 'room' },
    style: STYLE,
    draw_order: 10,
    type: 'polygon',
    shape: [
      [0, 0],
      [width, 0],
      [width, 4],
      [0, 4],
    ],
    holes: [],
  } as unknown as PolygonPrimitive
}

function scene(...primitives: PolygonPrimitive[]): FloorScene {
  return {
    schema_version: 1,
    north: null,
    site: 'demo',
    floor: { id: 'A1', name: null, elevation: 0, height: null, slab: 0.25, ceiling: null },
    bounds: { min: [0, 0], max: [100, 10] },
    primitives,
  }
}

const labelsOf = (group: THREE.Group) =>
  group.children.filter((c) => c.name.startsWith('label:')).map((c) => c.children[0]!)

describe('areas’ labels (ADR-0062)', () => {
  it('labels a room with its number and name where the build says, while it can hold it', () => {
    const layer = createPrimitiveRenderer('2d').build(
      scene(room('big', 12, '1.01 Offices'), room('plain', 12)),
    )
    const [label] = labelsOf(layer.group)

    expect(labelsOf(layer.group)).toHaveLength(1)
    expect((label as unknown as { element: HTMLElement }).element.textContent).toBe('1.01 Offices')
    expect(label!.position.toArray()).toEqual([6, 0, -2]) // the floor plane, y up
    layer.setScale!(20) // 240 px across, 80 px high: room enough
    expect(label!.visible).toBe(true)
    layer.setScale!(4) // 16 px high
    expect(label!.visible).toBe(false)
    layer.setScale!(7) // 28 px high, but 84 px for 72 px of text
    expect(label!.visible).toBe(true)
    layer.setScale!(5.5) // 66 px for 72 px of text
    expect(label!.visible).toBe(false)
  })

  it('hides a label with its layer, and takes it off the page when disposed', () => {
    const layer = createPrimitiveRenderer('2d').build(scene(room('big', 12, '1.01')))
    const holder = layer.group.children.find((c) => c.name === 'label:big')!
    const element = (holder.children[0] as unknown as { element: HTMLElement }).element
    document.body.append(element) // as the label renderer puts it

    layer.setLayers({ show: [], hide: ['rooms'] })
    expect(holder.visible).toBe(false)
    layer.dispose()
    expect(element.isConnected).toBe(false)
  })

  it('places the labels of the sketch’s rooms as the build does', () => {
    const model = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          geometry: {
            type: 'Polygon',
            coordinates: [
              [
                [0, 0],
                [10, 0],
                [10, 2],
                [2, 2],
                [2, 10],
                [0, 10],
                [0, 0],
              ],
            ],
          },
          properties: {
            layer: 'rooms',
            generator: 'zone',
            type: 'room',
            id: 'r',
            number: '1.02',
            name: 'Offices',
          },
        },
        {
          type: 'Feature',
          geometry: {
            type: 'Polygon',
            coordinates: [
              [
                [0, 0],
                [4, 0],
                [4, 4],
                [0, 0],
              ],
            ],
          },
          properties: { layer: 'zone:agv', generator: 'zone', type: 'agv', id: 'agv' },
        },
      ],
    })
    const [labelled, agv] = sketchPrimitives(model, 'A1')

    expect(labelled!.properties).toEqual({
      type: 'room',
      label: '1.02 Offices',
      label_at: [1.172, 1.172], // in the corner of the L, as `labels.json` says
    })
    expect(agv!.properties).toEqual({})
  })
})

describe('a building’s areas outside its walls (ADR-0062)', () => {
  const area = (properties: Record<string, unknown>): SketchFeature =>
    ({
      type: 'Feature',
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [0, 0],
            [6, 0],
            [6, 6],
            [0, 0],
          ],
        ],
      },
      properties: { layer: 'outdoor', generator: 'floor', ...properties },
    }) as unknown as SketchFeature

  it('colours a floor after its use, a lawn with grass, its own colour first', () => {
    const model = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        area({ id: 'lawn', use: 'Lawn', building: 'b1', name: 'Garden' }),
        area({ id: 'own', use: 'lawn', color: '#33AA33' }),
        area({ id: 'plain', color: 'green', name: 'Hall A' }),
      ],
    })
    const [lawn, own, plain] = sketchPrimitives(model, 'A1')

    expect(lawn).toMatchObject({
      properties: { use: 'lawn', name: 'Garden', building: 'b1' },
      style: { fill: '#8db86b', pattern: 'grass' },
    })
    expect(own!.style).toMatchObject({ fill: '#33aa33', pattern: 'grass' })
    expect(plain).toMatchObject({ style: { fill: '#e8e6e1', pattern: null } })
    expect(plain!.properties).toEqual({}) // a plain floor keeps no name, as before
  })

  it('knows the uses the server colours floors after', () => {
    expect(
      Object.entries(FLOOR_USES).map(([id, { color, pattern }]) => ({ id, color, pattern })),
    ).toEqual(shared.floor_uses)
  })

  it('draws grass over the colour of the fill, and only for a pattern', () => {
    const material = () => new THREE.MeshBasicNodeMaterial()

    expect(
      patterned(material(), { ...STYLE, fill: '#8db86b', pattern: 'grass' }).colorNode,
    ).not.toBeNull()
    expect(patterned(material(), { ...STYLE, fill: '#8db86b' }).colorNode).toBeNull()
    const layer = createPrimitiveRenderer('2d').build(
      scene(
        {
          ...room('lawn', 6),
          kind: 'floor',
          style: { ...STYLE, fill: '#8db86b', pattern: 'grass' },
        } as PolygonPrimitive,
        {
          ...room('floor', 6),
          kind: 'floor',
          style: { ...STYLE, fill: '#8db86b' },
        } as PolygonPrimitive,
      ),
    )
    const fills = new Set<THREE.Material>()
    layer.group.traverse((o) => {
      if (o instanceof THREE.Mesh) fills.add(o.material as THREE.Material)
    })
    expect(fills.size).toBe(2) // the lawn's and the plain floor's, though the same green
  })
})
