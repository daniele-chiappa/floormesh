import { describe, expect, it } from 'vitest'

import type { FloorScene, SketchFeature, SketchGeometry } from '@floormesh/contracts'
import {
  commands,
  convertToSketch,
  formatAngle,
  formatArea,
  formatLength,
  geometry,
  hitItem,
  hitVertex,
  History,
  itemsInRect,
  measure,
  referenceItems,
  Selection,
  shapes,
  SketchModel,
  DEFAULT_SNAP,
  Snapper,
  type EditorItem,
} from '../editor'

const rect = (x0: number, y0: number, x1: number, y1: number): SketchGeometry => ({
  type: 'Polygon',
  coordinates: [
    [
      [x0, y0],
      [x1, y0],
      [x1, y1],
      [x0, y1],
      [x0, y0],
    ],
  ],
})

function feature(layer: string, g: SketchGeometry, extra: Record<string, unknown> = {}) {
  return { type: 'Feature', geometry: g, properties: { layer, ...extra } } as SketchFeature
}

function model(): SketchModel {
  return SketchModel.from({
    type: 'FeatureCollection',
    features: [
      feature('floor', rect(0, 0, 60, 30), { id: 'floor', generator: 'floor' }),
      feature('zone:danger', rect(26, 3, 34, 9), { id: 'press', generator: 'zone' }),
      feature(
        'walls',
        {
          type: 'LineString',
          coordinates: [
            [0, 10],
            [20, 10],
          ],
        },
        { id: 'w1' },
      ),
      feature(
        'fixtures',
        { type: 'Point', coordinates: [30, 6, 1.2] },
        { id: 'fx', widget: 'extinguisher' },
      ),
    ],
  })
}

function snapshot(doc: SketchModel): string {
  return JSON.stringify(doc.toDocument())
}

describe('plane geometry', () => {
  it('measures distances, areas, lengths and angles', () => {
    const ring: geometry.Pt[] = [
      [0, 0],
      [4, 0],
      [4, 3],
      [0, 3],
      [0, 0],
    ]
    const hole: geometry.Pt[] = [
      [1, 1],
      [2, 1],
      [2, 2],
      [1, 2],
      [1, 1],
    ]

    expect(geometry.polygonArea([ring, hole])).toBeCloseTo(11)
    expect(geometry.signedArea([...ring].reverse())).toBeCloseTo(-12)
    expect(geometry.pathLength(geometry.openRing(ring), true)).toBeCloseTo(14)
    expect(geometry.pointInPolygon([0.5, 0.5], [ring, hole])).toBe(true)
    expect(geometry.pointInPolygon([1.5, 1.5], [ring, hole])).toBe(false)
    expect(geometry.closestOnSegment([2, 5], [0, 0], [4, 0])).toEqual({
      point: [2, 0],
      t: 0.5,
      distance: 5,
    })
    expect(geometry.heading([0, 0], [0, -1])).toBeCloseTo(270)
    expect(geometry.angleAt([1, 0], [0, 0], [0, 1])).toBeCloseTo(90)
    const box = geometry.rectFrom([1, 1], [3, 3])
    expect(geometry.segmentTouchesRect([0, 2], [5, 2], box)).toBe(true)
    expect(geometry.segmentTouchesRect([0, 5], [5, 5], box)).toBe(false)
  })
})

describe('shape editing', () => {
  it('keeps polygon rings closed and positions z', () => {
    const square = rect(0, 0, 4, 4)

    expect(shapes.vertices(square)).toHaveLength(4) // the closing copy is not a vertex
    const moved = shapes.setVertex(square, { ring: 0, index: 0 }, [-1, -1])
    expect(moved.coordinates).toEqual([
      [
        [-1, -1],
        [4, 0],
        [4, 4],
        [0, 4],
        [-1, -1],
      ],
    ])
    const inserted = shapes.insertVertex(square, { ring: 0, index: 1 }, [2, -1])
    expect(shapes.vertices(inserted).map((v) => v.point)[1]).toEqual([2, -1])
    const triangle = shapes.removeVertex(square, { ring: 0, index: 0 })!
    expect(shapes.vertices(triangle)).toHaveLength(3)
    expect(shapes.removeVertex(triangle, { ring: 0, index: 0 })).toBeNull() // at least 3
    expect(shapes.translate({ type: 'Point', coordinates: [1, 2, 1.5] }, 1, 1).coordinates).toEqual(
      [2, 3, 1.5],
    )
    const turned = shapes.rotate(
      {
        type: 'LineString',
        coordinates: [
          [1, 0],
          [2, 0],
        ],
      },
      [0, 0],
      Math.PI / 2,
    )
    expect((turned.coordinates as number[][]).flat().map((v) => Math.round(v * 1e9) / 1e9)).toEqual(
      [0, 1, 0, 2],
    )
  })

  it('finds where to insert a vertex on an edge', () => {
    const found = shapes.nearestEdge(rect(0, 0, 4, 4), [2, 0.1], 0.2)

    expect(found?.path).toEqual({ ring: 0, index: 1 })
    expect(found?.point).toEqual([2, 0])
    expect(shapes.nearestEdge(rect(0, 0, 4, 4), [2, 2], 0.2)).toBeNull()
  })
})

describe('sketch model', () => {
  it('gives every feature a unique id and round-trips', () => {
    const doc = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        feature('zone:danger', rect(0, 0, 1, 1)),
        feature('zone:danger', rect(0, 0, 1, 1), { id: 'a' }),
        feature('zone:danger', rect(0, 0, 1, 1), { id: 'a' }),
        feature('Racks A', rect(0, 0, 1, 1), { id: 'not valid!' }),
      ],
    })

    expect(doc.ids()).toEqual(['zone-danger-1', 'a', 'zone-danger-2', 'racks-a-1'])
    expect(doc.toDocument().features?.map((f) => f.properties.id)).toEqual(doc.ids())
    expect(SketchModel.from(doc.toDocument()).toDocument()).toEqual(doc.toDocument())

    doc.reserve(['zone-danger-3']) // used by the drawings
    expect(doc.newId('zone-danger')).toBe('zone-danger-4')
  })
})

describe('commands and history', () => {
  it('undoes and redoes every operation exactly', () => {
    const doc = model()
    const history = new History(doc)
    const initial = snapshot(doc)
    const states = [initial]

    const zone: EditorItem = {
      id: doc.newId('zone-picking'),
      geometry: rect(40, 20, 50, 28),
      properties: { layer: 'zone:picking', generator: 'zone', type: 'picking' },
    }
    // Commands record the items as they are when built: build each one just before it runs.
    const steps = [
      () => new commands.Add([zone]),
      () => commands.translate(doc, ['press', 'fx'], 2, -1),
      () => commands.rotate(doc, ['fx'], [32, 5], 90),
      () => commands.setVertex(doc, 'w1', { ring: 0, index: 1 }, [25, 10]),
      () => commands.insertVertex(doc, 'press', { ring: 0, index: 1 }, [30, 1]),
      () => commands.setProperties(doc, ['w1'], { height: 4.5 }),
      () => new commands.Remove(['press', 'floor']),
    ]
    for (const step of steps) {
      expect(history.execute(step())).toBe(true)
      states.push(snapshot(doc))
    }

    expect(doc.ids()).toEqual(['w1', 'fx', 'zone-picking-1'])
    expect(doc.get('fx')?.properties.rotation).toBe(90)
    for (let i = states.length - 2; i >= 0; i--) {
      history.undo()
      expect(snapshot(doc)).toBe(states[i])
    }
    expect(history.canUndo).toBe(false)
    for (let i = 1; i < states.length; i++) {
      history.redo()
      expect(snapshot(doc)).toBe(states[i])
    }
  })

  it('merges the steps of a drag into one undo entry', () => {
    const doc = model()
    const history = new History(doc)
    const before = snapshot(doc)

    for (let i = 0; i < 10; i++) history.execute(commands.translate(doc, ['press'], 0.5, 0, 'drag'))
    history.seal()
    history.execute(commands.translate(doc, ['press'], 1, 0, 'drag'))

    expect(history.undoLabels).toEqual(['Move', 'Move'])
    history.undo()
    history.undo()
    expect(snapshot(doc)).toBe(before)
  })

  it('tells of a command once, with every item it changed', () => {
    const doc = model()
    const history = new History(doc)
    const heard: string[][] = []
    doc.on('change', ({ ids }) => heard.push([...ids]))

    history.execute(commands.translate(doc, ['press', 'w1', 'fx'], 1, 0))
    history.undo()
    history.redo()
    expect(heard).toEqual([
      ['press', 'w1', 'fx'],
      ['press', 'w1', 'fx'],
      ['press', 'w1', 'fx'],
    ])

    doc.batch(() => {
      doc.remove('fx')
      doc.batch(() => doc.replace({ ...doc.get('w1')!, properties: { layer: 'walls' } }))
    })
    expect(heard[heard.length - 1]).toEqual(['fx', 'w1']) // nested: one change
  })

  it('knows when the document is back to what was saved', () => {
    const doc = model()
    const history = new History(doc)
    history.execute(commands.translate(doc, ['w1'], 1, 0))
    history.markSaved()
    expect(history.dirty).toBe(false)

    history.execute(commands.setProperties(doc, ['w1'], { name: 'North' }))
    expect(history.dirty).toBe(true)
    history.undo()
    expect(history.dirty).toBe(false)
    history.execute(commands.setProperties(doc, ['w1'], { name: undefined, height: 3 }))
    expect(history.canRedo).toBe(false) // a new edit drops the redo stack
    expect(doc.get('w1')?.properties).not.toHaveProperty('name')
  })

  it('renames items in place, undoably, refusing clashes and invalid ids', () => {
    const doc = model()
    const history = new History(doc)

    expect(commands.renameProblem(doc, 'press', 'w1')).toMatch(/already used/)
    expect(commands.renameProblem(doc, 'press', 'bad id')).toMatch(/letters, digits/)
    expect(history.execute(commands.rename(doc, 'press', 'press-area-2'))).toBe(true)
    expect(doc.ids()).toEqual(['floor', 'press-area-2', 'w1', 'fx'])
    expect(doc.get('press-area-2')?.properties.id).toBe('press-area-2')
    history.undo()
    expect(doc.ids()).toEqual(['floor', 'press', 'w1', 'fx'])
  })

  it('ignores edits that change nothing', () => {
    const doc = model()
    const history = new History(doc)

    expect(history.execute(commands.translate(doc, ['press'], 0, 0))).toBe(false)
    expect(history.execute(commands.translate(doc, ['missing'], 1, 1))).toBe(false)
    expect(history.execute(commands.removeVertex(doc, 'fx', { ring: 0, index: 0 }))).toBe(false)
    expect(history.canUndo).toBe(false)
  })
})

describe('hit-testing and selection', () => {
  it('prefers points, then lines and outlines, then the smallest area', () => {
    const doc = model()

    expect(hitItem(doc, [30, 6], 0.2)?.id).toBe('fx')
    expect(hitItem(doc, [31, 7], 0.2)).toMatchObject({ id: 'press', part: 'body' })
    expect(hitItem(doc, [10, 10.1], 0.2)).toMatchObject({ id: 'w1', part: 'edge' })
    expect(hitItem(doc, [26.05, 5], 0.2)).toMatchObject({ id: 'press', part: 'edge' })
    expect(hitItem(doc, [50, 20], 0.2)).toMatchObject({ id: 'floor', part: 'body' })
    expect(hitItem(doc, [70, 70], 0.2)).toBeNull()
    expect(hitItem(doc, [31, 7], 0.2, { skip: (i) => i.id === 'press' })?.id).toBe('floor')
    expect(hitItem(doc, [30.4, 6], 0.1, { pointRadius: () => 0.5 })?.id).toBe('fx')
    expect(hitVertex(doc.get('press')!, [34.05, 9.02], 0.1)?.path).toEqual({ ring: 0, index: 2 })
  })

  it('picks a thin wall on the floor’s outline, and a zone from just outside it', () => {
    const doc = model()
    doc.insert({
      id: 'south',
      geometry: rect(0, -0.15, 60, 0.15),
      properties: { layer: 'walls', generator: 'wall', mode: 'solid' },
    })

    expect(hitItem(doc, [10, 0.05], 0.4)?.id).toBe('south') // the floor's edge is closer
    expect(hitItem(doc, [25.8, 5], 0.4)?.id).toBe('press') // outside the zone, near its edge
    expect(hitItem(doc, [24, 5], 0.4)?.id).toBe('floor')
  })

  it('selects by box, containing or touching', () => {
    const doc = model()
    const box = geometry.rectFrom([25, 2], [35, 10])

    expect(itemsInRect(doc, box, 'contain')).toEqual(['press', 'fx'])
    expect(itemsInRect(doc, box, 'touch')).toEqual(['floor', 'press', 'fx'])

    const selection = new Selection()
    const seen: string[][] = []
    selection.on('change', ({ ids }) => seen.push([...ids]))
    selection.set(['press'])
    selection.toggle('fx')
    selection.toggle('press')
    selection.set(['fx']) // unchanged: no event
    selection.retain((id) => id !== 'fx')
    expect(seen).toEqual([['press'], ['press', 'fx'], ['fx'], []])
  })
})

describe('snapping', () => {
  const snapper = (): Snapper => {
    const s = new Snapper({ ...new Snapper().options })
    s.index(model())
    return s
  }

  it('prefers vertices, then midpoints, then edges, then the grid', () => {
    const s = snapper()

    expect(s.snap([26.1, 3.1], { tolerance: 0.3 })).toMatchObject({
      point: [26, 3],
      kind: 'vertex',
      target: 'press',
    })
    expect(s.snap([30.1, 9.1], { tolerance: 0.3 })).toMatchObject({
      point: [30, 9],
      kind: 'midpoint',
    })
    expect(s.snap([12.3, 10.2], { tolerance: 0.3 })).toMatchObject({
      point: [12.3, 10],
      kind: 'edge',
      target: 'w1',
    })
    expect(s.snap([12.3, 14.2], { tolerance: 0.3 })).toMatchObject({
      point: [12.5, 14],
      kind: 'grid',
    })
    // What is being moved does not snap to itself.
    expect(s.snap([26.1, 3.1], { tolerance: 0.3, exclude: new Set(['press']) }).kind).not.toBe(
      'vertex',
    )
  })

  it('keeps directions from the previous point when asked, with grid lengths', () => {
    const s = snapper()
    s.options = { ...s.options, angleStep: 45 }

    expect(s.snap([45.2, 12.3], { tolerance: 0.3, anchor: [40, 12] }).point).toEqual([45, 12])
    expect(s.snap([43.1, 15.2], { tolerance: 0.3, anchor: [40, 12] })).toMatchObject({
      kind: 'angle',
      point: [43.182, 15.182], // 45°, length rounded to the 0.5 m grid (4.5 m)
    })
  })

  it('aligns with vertices elsewhere on the floor', () => {
    const s = snapper()
    s.options = { ...s.options, grid: null }

    const result = s.snap([34.1, 20.37], { tolerance: 0.3 })

    expect(result.kind).toBe('align')
    expect(result.point).toEqual([34, 20.37])
    expect(result.guides[0]?.from[0]).toBe(34)
  })

  it('finds where edges cross, of the sketch and of the drawings', () => {
    const s = new Snapper({ ...DEFAULT_SNAP, grid: null })
    const cad: SketchGeometry = {
      type: 'LineString',
      coordinates: [
        [5, 4],
        [5, 13],
      ],
    }
    s.index(model(), [{ id: 'cad-line', geometry: cad }])

    expect(s.snap([5.2, 10.1], { tolerance: 0.3 })).toMatchObject({
      point: [5, 10],
      kind: 'intersection',
    })
    expect(s.snap([0.1, 10.1], { tolerance: 0.3 }).kind).toBe('vertex') // ends meeting
    s.options = { ...s.options, intersections: false }
    expect(s.snap([5.2, 10.1], { tolerance: 0.3 }).kind).toBe('edge')
  })

  it('drops a perpendicular from the previous point onto an edge', () => {
    const s = snapper()

    const found = s.snap([12.2, 10.1], { tolerance: 0.3, anchor: [12, 4] })

    expect(found).toMatchObject({ point: [12, 10], kind: 'perpendicular', target: 'w1' })
    expect(found.guides).toEqual([{ from: [12, 4], to: [12, 10] }])
    // From a point on the edge itself there is no perpendicular to it: a point on the edge.
    expect(s.snap([12.2, 10.1], { tolerance: 0.3, anchor: [3, 10] }).kind).toBe('edge')
  })

  it('snaps to reference geometry from the drawings', () => {
    const s = new Snapper()
    s.index(null, [{ id: 'cad-wall', geometry: rect(10, 10, 12, 20) }])

    expect(s.snap([12.1, 19.9], { tolerance: 0.3 })).toMatchObject({
      point: [12, 20],
      target: 'cad-wall',
    })
  })
})

describe('measures', () => {
  it('are metres within a centimetre', () => {
    const zone = measure(rect(0, 0, 12.345, 6.789))
    const wall = measure({
      type: 'LineString',
      coordinates: [
        [0, 0],
        [3, 4],
        [3, 10],
      ],
    })

    expect(formatArea(zone.area!)).toBe('83.81 m²')
    expect(formatLength(zone.length)).toBe('38.27 m')
    expect(formatLength(wall.length)).toBe('11.00 m')
    expect(measure({ type: 'Point', coordinates: [1, 1] })).toEqual({ length: 0, area: null })
    expect(formatAngle(44.96)).toBe('45.0°')
  })
})

describe('reference geometry', () => {
  it('turns scene primitives into read-only shapes', () => {
    const base = { floor: 'A1', layer: 'A-WALL', tags: [], properties: {}, draw_order: 0 }
    const style = { fill: null, stroke: null, stroke_width: null, opacity: 1, pattern: null }
    const scene = {
      schema_version: 1,
      north: null,
      site: 's',
      floor: { id: 'A1', name: null, elevation: 0 },
      bounds: { min: [0, 0], max: [1, 1] },
      primitives: [
        {
          ...base,
          id: 'w',
          kind: 'wall',
          style,
          type: 'extrusion',
          shape: [
            [0, 0],
            [1, 0],
            [1, 1],
          ],
          holes: [],
          base_z: 0,
          height: 3,
        },
        {
          ...base,
          id: 'l',
          kind: 'line',
          style,
          type: 'polyline',
          points: [
            [0, 0],
            [2, 0],
          ],
          width: 0,
          closed: false,
        },
      ],
    } as unknown as FloorScene

    const items = referenceItems(scene)

    expect(items.map((i) => [i.id, i.geometry.type])).toEqual([
      ['w', 'Polygon'],
      ['l', 'LineString'],
    ])
    expect(shapes.vertices(items[0]!.geometry)).toHaveLength(3)

    // Converted to the sketch: same id and layer, a solid wall of the same height.
    expect(convertToSketch(items[0]!)).toMatchObject({
      id: 'w',
      properties: { layer: 'A-WALL', generator: 'wall', mode: 'solid', height: 3, id: 'w' },
    })
    expect(convertToSketch(items[1]!)?.properties.generator).toBe('passthrough')
  })

  it('converts a pillar to a solid wall that stays a column', () => {
    const pillar = {
      floor: 'A1',
      layer: 'A-COLS',
      tags: [],
      properties: {},
      draw_order: 0,
      id: 'c',
      kind: 'column',
      style: { fill: null, stroke: null, stroke_width: null, opacity: 1, pattern: null },
      type: 'extrusion',
      shape: [
        [0, 0],
        [0.5, 0],
        [0.5, 0.5],
        [0, 0.5],
      ],
      holes: [],
      base_z: 0,
      height: 4.5,
    }
    const scene = {
      schema_version: 1,
      north: null,
      site: 's',
      floor: { id: 'A1', name: null, elevation: 0 },
      bounds: { min: [0, 0], max: [1, 1] },
      primitives: [pillar],
    } as unknown as FloorScene

    const [item] = referenceItems(scene)

    expect(convertToSketch(item!)).toMatchObject({
      id: 'c',
      properties: { layer: 'A-COLS', generator: 'wall', mode: 'solid', kind: 'column' },
    })
  })

  it('converts a location drawn by hand with its code (ADR-0040)', () => {
    const scene = {
      schema_version: 1,
      north: null,
      site: 's',
      floor: { id: 'A1', name: null, elevation: 0 },
      bounds: { min: [0, 0], max: [5, 5] },
      primitives: [
        {
          id: 'dock',
          floor: 'A1',
          layer: 'locations',
          tags: [],
          draw_order: 12,
          kind: 'location',
          style: { fill: null, stroke: null, stroke_width: null, opacity: 1, pattern: null },
          type: 'polygon',
          shape: [
            [0, 0],
            [1, 0],
            [1, 1],
            [0, 1],
          ],
          holes: [],
          properties: { code: 'DOCK-1', base_z: 3.2 },
        },
      ],
    } as unknown as FloorScene

    expect(convertToSketch(referenceItems(scene)[0]!)?.properties).toEqual({
      layer: 'locations',
      id: 'dock',
      generator: 'location',
      code: 'DOCK-1',
      base_z: 3.2,
    })
  })

  it('converts a rack with its levels, its base and its bays (ADR-0040)', () => {
    const style = { fill: null, stroke: null, stroke_width: null, opacity: 1, pattern: null }
    const structure = {
      type: 'pallet',
      origin: [0, 0],
      theta: 0,
      length: 28,
      depth: 2.2,
      bays: 10,
      slots: 3,
      sides: 2,
      levels: [0, 1.5, 2.7],
    }
    const scene = {
      schema_version: 1,
      north: null,
      site: 's',
      floor: { id: 'A1', name: null, elevation: 0 },
      bounds: { min: [0, 0], max: [30, 3] },
      primitives: [
        {
          id: 'r',
          floor: 'A1',
          layer: 'racks',
          tags: [],
          draw_order: 20,
          kind: 'rack',
          style,
          type: 'extrusion',
          shape: [
            [0, 0],
            [28, 0],
            [28, 2.2],
            [0, 2.2],
          ],
          holes: [],
          base_z: 3.2,
          height: 3.9,
          properties: {
            levels: 3,
            structure,
            code_pattern: '{aisle}-{column}',
            aisle: '7',
            numbering: 'reverse',
            codes: ['1/2/1/1=TOP'],
          },
        },
      ],
    } as unknown as FloorScene

    const converted = convertToSketch(referenceItems(scene)[0]!)

    expect(converted?.properties).toEqual({
      layer: 'racks',
      id: 'r',
      generator: 'rack',
      levels: 3,
      base_z: 3.2,
      type: 'pallet',
      bay_width: 2.8,
      slots_per_bay: 3,
      double_sided: true,
      level_heights: [1.5, 1.2, 1.2],
      code_pattern: '{aisle}-{column}',
      aisle: '7',
      numbering: 'reverse',
      codes: ['1/2/1/1=TOP'],
      depth: 2.2,
    })
    // Its centre line from its start: the same run, numbered the same way.
    expect(converted?.geometry).toEqual({
      type: 'LineString',
      coordinates: [
        [0, 1.1],
        [28, 1.1],
      ],
    })
  })
})
