import { describe, expect, it } from 'vitest'

import type { FloorScene, WidgetEntry } from '@floormesh/contracts'
import { fieldOf, kindChoices, layerState, listOf, sceneChoices, tickLayer } from '../view-editor'

function widget(
  id: string,
  kind: string | null,
  name: string | null,
  type = 'entity',
): WidgetEntry {
  return {
    id,
    name,
    kind,
    type: type as WidgetEntry['type'],
    system: true,
    custom: false,
    published: null,
    draft: null,
    updated_at: null,
  }
}

function scene(
  primitives: { id: string; layer: string; kind: string; name?: string }[],
): FloorScene {
  return {
    schema_version: 1,
    site: 'hall',
    floor: { id: 'g', name: 'Ground', elevation: 0 } as FloorScene['floor'],
    bounds: { min: [0, 0], max: [10, 10] } as unknown as FloorScene['bounds'],
    north: null,
    primitives: primitives.map((p) => ({
      id: p.id,
      floor: 'g',
      layer: p.layer,
      kind: p.kind,
      tags: [],
      properties: p.name ? { name: p.name } : {},
      style: { fill: null, stroke: null, stroke_width: null, opacity: 1, pattern: null },
      draw_order: 0,
      type: 'polygon',
      shape: [],
      holes: [],
    })) as unknown as FloorScene['primitives'],
  }
}

describe('what the view editor offers to pick', () => {
  it('kinds of entity from the widget library, by name, a kind once', () => {
    expect(
      kindChoices([
        widget('forklift', 'forklift', 'Forklift'),
        widget('agv-generic', 'agv', 'AGV'),
        widget('agv-heavy', 'agv', 'Heavy AGV'),
        widget('ethernet-cable', 'ethernet', 'Cable', 'link'),
        widget('draft', null, 'Not yet'),
        widget('sensor', 'sensor', null),
      ]),
    ).toEqual([
      { kind: 'agv', names: ['AGV', 'Heavy AGV'] },
      { kind: 'forklift', names: ['Forklift'] },
      { kind: 'sensor', names: ['sensor'] },
    ])
  })

  it("layers and zones from the maps' scenes, each once", () => {
    const { layers, zones } = sceneChoices([
      scene([
        { id: 'w1', layer: 'walls', kind: 'wall' },
        { id: 'picking', layer: 'zone:picking', kind: 'zone', name: 'Picking' },
        { id: 'a1', layer: 'anchors', kind: 'anchor' },
      ]),
      scene([
        { id: 'w2', layer: 'walls', kind: 'column' },
        { id: 'danger', layer: 'zone:danger', kind: 'zone' },
        { id: 'picking', layer: 'zone:picking', kind: 'zone', name: 'Picking' },
      ]),
    ])
    expect(layers).toEqual([
      { layer: 'anchors', kinds: ['anchor'] },
      { layer: 'walls', kinds: ['column', 'wall'] },
      { layer: 'zone:danger', kinds: ['zone'] },
      { layer: 'zone:picking', kinds: ['zone'] },
    ])
    expect(zones).toEqual([
      { id: 'danger', name: null },
      { id: 'picking', name: 'Picking' },
    ])
  })
})

describe("a layer's tick", () => {
  const anchors = { layer: 'anchors', kinds: ['anchor'] }
  const picking = { layer: 'zone:picking', kinds: ['zone'] }

  it('hides it by its name, and shows it again', () => {
    const hidden = tickLayer({ show: [], hide: [] }, anchors, false)
    expect(hidden).toEqual({ show: [], hide: ['anchors'] })
    expect(layerState(hidden, anchors)).toBe('hidden')
    expect(tickLayer(hidden, anchors, true)).toEqual({ show: [], hide: [] })
  })

  it('joins `show` when `show` lists what is drawn without it', () => {
    const only = { show: ['walls'], hide: [] }
    expect(layerState(only, anchors)).toBe('hidden')
    expect(tickLayer(only, anchors, true)).toEqual({ show: ['walls', 'anchors'], hide: [] })
  })

  it("matches patterns as views do, on a layer's name or its kinds", () => {
    expect(layerState({ show: ['zone:*'], hide: [] }, picking)).toBe('shown')
    expect(layerState({ show: [], hide: ['zone'] }, picking)).toBe('locked')
    expect(layerState({ show: [], hide: ['zone:*'] }, picking)).toBe('locked')
    expect(layerState({ show: [], hide: ['zone:picking'] }, picking)).toBe('hidden')
  })
})

describe('the fields of the view editor', () => {
  it("says which field a problem's path is about", () => {
    expect(fieldOf('title')).toBe('title')
    expect(fieldOf('maps')).toBe('maps')
    expect(fieldOf('privacy.min_count')).toBe('minCount')
    expect(fieldOf('walls.plinth')).toBe('plinth')
    expect(fieldOf('filters.where')).toBe('where')
    expect(fieldOf('filters.kinds.0')).toBe('kinds')
    expect(fieldOf('widget_overrides.agv')).toBeNull()
  })

  it('reads a list as people write it', () => {
    expect(listOf(' agv, forklift,, agv ')).toEqual(['agv', 'forklift'])
    expect(listOf('')).toEqual([])
  })
})
