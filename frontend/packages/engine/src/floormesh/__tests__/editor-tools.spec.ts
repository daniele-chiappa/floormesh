import * as THREE from 'three/webgpu'
import { describe, expect, it } from 'vitest'

import type { SketchGeometry } from '@floormesh/contracts'
import {
  EditorController,
  EditorOverlay,
  measure,
  rectangle,
  SketchModel,
  type DrawKind,
  type ToolInput,
} from '../editor'
import type { Pt } from '../../core/editor/geometry'

/** 20 px per metre: the 8 px tolerance is 0.4 m. */
const SCALE = 20

function setup(options: { grid?: number | null; locked?: string[] } = {}) {
  const document = SketchModel.from({
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        geometry: rectangle([0, 0], [60, 30]),
        properties: { layer: 'floor', generator: 'floor', id: 'floor' },
      },
      {
        type: 'Feature',
        geometry: rectangle([26, 3], [34, 9]),
        properties: { layer: 'zone:danger', generator: 'zone', id: 'press' },
      },
    ],
  })
  const layers: Record<DrawKind, string> = {
    polygon: 'zone:picking',
    line: 'walls',
    point: 'fixtures',
  }
  const editor = new EditorController({
    document,
    scale: () => SCALE,
    create: (kind: DrawKind, geometry: SketchGeometry) => ({
      geometry,
      properties: { layer: layers[kind], generator: kind === 'line' ? 'wall' : 'zone' },
    }),
    locked: (item) => (options.locked ?? []).includes(item.id),
    snap: { grid: options.grid === undefined ? 0.5 : options.grid },
  })
  return { document, editor }
}

let clock = 0

function at(point: Pt, mods: Partial<ToolInput> = {}): ToolInput {
  clock += 1000 // no accidental double clicks
  return { point, shift: false, alt: false, mod: false, time: clock, ...mods }
}

function click(editor: EditorController, point: Pt, mods: Partial<ToolInput> = {}): void {
  editor.move(at(point, mods))
  editor.down(at(point, mods))
  editor.up(at(point, mods))
}

function drag(
  editor: EditorController,
  from: Pt,
  to: Pt,
  mods: Partial<ToolInput> = {},
  steps = 4,
): void {
  editor.down(at(from, mods))
  for (let i = 1; i <= steps; i++) {
    const t = i / steps
    editor.move(at([from[0] + (to[0] - from[0]) * t, from[1] + (to[1] - from[1]) * t], mods))
  }
  editor.up(at(to, mods))
}

/** The outline of an item's polygon, as plain numbers. */
function ring(document: SketchModel, id: string): number[][] {
  return (document.get(id)!.geometry.coordinates as number[][][])[0]!
}

function newest(document: SketchModel) {
  return document.get(document.ids()[document.ids().length - 1]!)!
}

describe('drawing tools', () => {
  it('draws rectangles by dragging or with two clicks, snapped to the grid', () => {
    const { document, editor } = setup()
    editor.setTool('rectangle')

    drag(editor, [10.1, 10.2], [14.2, 12.9])
    const first = newest(document)
    expect(first.id).toBe('zone-picking-1')
    expect(measure(first.geometry).area).toBeCloseTo(4 * 3) // 10,10 → 14,13
    expect(editor.selection.ids).toEqual(['zone-picking-1'])

    click(editor, [40, 20])
    editor.move(at([45, 22]))
    expect(editor.overlay.labels.map((l) => l.text)).toContain('5.00 m × 2.00 m · 10.00 m²')
    click(editor, [45, 22])
    expect(measure(newest(document).geometry).area).toBeCloseTo(10)

    editor.undo()
    editor.undo()
    expect(document.ids()).toEqual(['floor', 'press'])
  })

  it('draws polygons vertex by vertex, closing on the first one', () => {
    const { document, editor } = setup({ grid: null })
    editor.setTool('polygon')

    click(editor, [40, 20])
    click(editor, [50, 20])
    editor.move(at([50, 25]))
    expect(editor.overlay.lines.some((l) => l.style === 'ghost')).toBe(true)
    expect(editor.overlay.labels[0]?.text).toBe('5.00 m · 90.0°')
    click(editor, [50, 25])
    click(editor, [47, 27])
    editor.key({ key: 'Backspace', shift: false, alt: false, mod: false }) // drop the last one
    click(editor, [40.1, 20.1]) // on the first vertex: closes

    const polygon = newest(document)
    expect(polygon.geometry.type).toBe('Polygon')
    expect(measure(polygon.geometry).area).toBeCloseTo(25)
  })

  it('draws walls as polylines, straight with Shift, finished by a double click', () => {
    const { document, editor } = setup()
    editor.setTool('polyline')

    click(editor, [2, 12])
    click(editor, [9.7, 12.8], { shift: true }) // 45° steps from the last point: horizontal
    editor.down({ point: [9.7, 20], shift: false, alt: false, mod: false, time: 1 })
    editor.up({ point: [9.7, 20], shift: false, alt: false, mod: false, time: 1 })
    editor.down({ point: [9.7, 20], shift: false, alt: false, mod: false, time: 100 })

    const wall = newest(document)
    expect(wall.properties.layer).toBe('walls')
    expect(wall.geometry.coordinates).toEqual([
      [2, 12],
      [9.5, 12],
      [9.5, 20],
    ])
  })

  it('places points, and Escape goes back to selecting', () => {
    const { document, editor } = setup()
    editor.setTool('point')

    click(editor, [5.2, 5.1])
    expect(newest(document).geometry).toEqual({ type: 'Point', coordinates: [5, 5] })
    expect(editor.key({ key: 'Escape', shift: false, alt: false, mod: false })).toBe(true)
    expect(editor.tool).toBe('select')
  })
})

describe('the select tool', () => {
  it('selects the smallest area under the pointer and shows its handles and measures', () => {
    const { editor } = setup()

    click(editor, [30, 6])

    expect(editor.selection.ids).toEqual(['press'])
    const kinds = editor.overlay.handles.map((h) => h.kind)
    expect(kinds.filter((k) => k === 'vertex')).toHaveLength(4)
    expect(kinds.filter((k) => k === 'midpoint')).toHaveLength(4)
    expect(kinds).toContain('rotate')
    expect(editor.overlay.labels.map((l) => l.text)).toContain('48.00 m² · 28.00 m')
    click(editor, [70, 70]) // empty space
    expect(editor.selection.size).toBe(0)
  })

  it('moves the selection in one undo step, snapping the pointer', () => {
    const { document, editor } = setup()
    click(editor, [30, 6])

    drag(editor, [30, 6], [33.2, 7.9], {}, 10)

    expect(ring(document, 'press')[0]).toEqual([29, 5]) // +3, +2
    expect(editor.history.undoLabels).toEqual(['Move'])
    editor.key({ key: 'z', shift: false, alt: false, mod: true })
    expect(ring(document, 'press')[0]).toEqual([26, 3])
    editor.key({ key: 'y', shift: false, alt: false, mod: true })
    expect(ring(document, 'press')[0]).toEqual([29, 5])
  })

  it('edits vertices: drag, insert from a midpoint, remove with Alt', () => {
    const { document, editor } = setup()
    click(editor, [30, 6])

    drag(editor, [34, 9], [36, 10]) // a corner
    expect(ring(document, 'press')[2]).toEqual([36, 10])
    drag(editor, [30, 3], [30, 1]) // the bottom edge's midpoint: a new vertex
    expect(ring(document, 'press')).toHaveLength(6)
    expect(ring(document, 'press')[1]).toEqual([30, 1])
    click(editor, [30, 1], { alt: true })
    expect(ring(document, 'press')).toHaveLength(5)
  })

  it('rotates with the handle, in 15° steps with Shift', () => {
    const { document, editor } = setup({ grid: null })
    click(editor, [30, 6])
    const handle = editor.overlay.handles.find((h) => h.kind === 'rotate')!.point

    // From above the centre (30, 6) to its left: a quarter turn counter-clockwise.
    drag(editor, handle, [22, 6.3], { shift: true })

    const turned = ring(document, 'press').map(([x, y]) => [
      Math.round(x! * 1000) / 1000,
      Math.round(y! * 1000) / 1000,
    ])
    expect(turned[0]).toEqual([33, 2]) // (26, 3) turned by 90° about (30, 6)
    expect(editor.history.undoLabels).toEqual(['Rotate'])
  })

  it('selects with a box: left to right contains, right to left touches', () => {
    const { editor } = setup()

    drag(editor, [25, 2], [35, 10])
    expect(editor.selection.ids).toEqual(['press'])
    drag(editor, [35, 10], [33, 8])
    expect(editor.selection.ids).toEqual(['floor', 'press'])
    expect(editor.overlay.lines.filter((l) => l.style === 'box')).toEqual([])
  })

  it('deletes the selection and leaves locked items alone', () => {
    const { document, editor } = setup({ locked: ['floor'] })

    click(editor, [50, 20]) // only the locked floor is there
    expect(editor.selection.size).toBe(0)
    click(editor, [30, 6])
    editor.key({ key: 'Delete', shift: false, alt: false, mod: false })
    expect(document.ids()).toEqual(['floor'])
  })

  it('switches tools and snapping from the keyboard', () => {
    const { editor } = setup()
    const key = (k: string) => editor.key({ key: k, shift: false, alt: false, mod: false })

    key('r')
    expect(editor.tool).toBe('rectangle')
    key('l')
    expect(editor.tool).toBe('polyline')
    key('g')
    expect(editor.snapping).toBe(false)
    key('v')
    expect(editor.tool).toBe('select')
  })
})

describe('elements of the drawings', () => {
  it('are picked by a click on nothing in the sketch, and highlighted', () => {
    const { editor } = setup()
    const wall = {
      id: 'cad-wall',
      layer: 'A-WALL',
      kind: 'wall',
      geometry: rectangle([10, 40], [20, 40.3]),
      primitive: {} as never,
    }
    editor.setDrawings([wall])
    const seen: (string | null)[] = []
    editor.on('drawing', ({ item }) => seen.push(item?.id ?? null))

    click(editor, [15, 40.1]) // outside the sketch's floor, on the drawing's wall
    expect(editor.drawing?.id).toBe('cad-wall')
    expect(editor.overlay.lines.some((l) => l.style === 'drawing')).toBe(true)
    click(editor, [30, 6]) // a sketch item: the drawing element is let go
    expect(editor.drawing).toBeNull()
    expect(seen).toEqual(['cad-wall', null])
  })
})

describe('several elements of the drawings', () => {
  it('are picked by Shift one at a time, or by a box over no shape of the sketch', () => {
    const { editor } = setup()
    const element = (id: string, x: number) => ({
      id,
      layer: id.startsWith('rack') ? 'RACKS' : 'A-WALL',
      kind: 'shape',
      geometry: rectangle([x, 40], [x + 2, 41]),
      primitive: {} as never,
    })
    editor.setDrawings([element('rack-1', 10), element('rack-2', 14), element('wall-1', 18)])
    const picked = () => editor.drawingSelection.map((d) => d.id)

    click(editor, [11, 40.5])
    click(editor, [15, 40.5], { shift: true })
    expect(picked()).toEqual(['rack-1', 'rack-2'])
    click(editor, [11, 40.5], { shift: true }) // taken away again
    expect(picked()).toEqual(['rack-2'])

    drag(editor, [9, 39], [21, 42]) // left to right: what lies wholly inside
    expect(picked()).toEqual(['rack-1', 'rack-2', 'wall-1'])
    expect(editor.selection.ids).toEqual([]) // nothing of the sketch
    expect(editor.overlay.lines.filter((l) => l.style === 'drawing').length).toBeGreaterThanOrEqual(
      3,
    )

    editor.setDrawings([element('rack-2', 14)]) // drawn again without the others
    expect(picked()).toEqual(['rack-2'])
  })
})

describe('the overlay renderer', () => {
  it('draws lines, handles, the snap marker and labels', () => {
    const { editor } = setup()
    click(editor, [30, 6])
    const overlay = new EditorOverlay()

    overlay.update(editor.overlay, SCALE)

    const visible = overlay.group.children.filter((c) => c.visible)
    const selection = visible.find(
      (c) => c instanceof THREE.LineSegments && (c.geometry.drawRange.count ?? 0) === 8,
    )
    expect(selection).toBeDefined() // the 4 edges of the zone, 2 points each
    const labels = overlay.group.children.filter((c) => c.visible && 'element' in c)
    expect(labels).toHaveLength(1)
    overlay.update({ lines: [], handles: [], labels: [], snap: null }, SCALE)
    expect(overlay.group.children.filter((c) => c.visible && !('element' in c))).toHaveLength(0)
    overlay.dispose()
  })
})

describe('the select tool in 3D', () => {
  it('selects what the ray hits, whatever the floor point says, and moves it', () => {
    const { document, editor } = setup()
    // The pointer's floor point is inside the danger zone, but the ray hit the floor first.
    click(editor, [30, 6], { hit: 'floor', orbit: true })
    expect(editor.selection.ids).toEqual(['floor'])
    click(editor, [5, 5], { hit: 'press', orbit: true })
    expect(editor.selection.ids).toEqual(['press'])

    editor.down(at([30, 6], { hit: 'press', orbit: true }))
    editor.move(at([32, 6], { hit: 'press', orbit: true }))
    editor.up(at([32, 6], { hit: 'press', orbit: true }))
    const moved = document.get('press')!.geometry as { coordinates: number[][][] }
    expect(moved.coordinates[0]![0]).toEqual([28, 3])
  })

  it('leaves drags from empty space to the orbiting camera', () => {
    const { editor } = setup()
    click(editor, [30, 6], { hit: 'press', orbit: true })

    expect(editor.down(at([100, 100], { hit: null, orbit: true }))).toBe(false)
    expect(editor.selection.ids).toEqual(['press']) // a click on nothing in 3D keeps it
    // A locked item is as good as nothing.
    const locked = setup({ locked: ['press'] }).editor
    expect(locked.down(at([30, 6], { hit: 'press', orbit: true }))).toBe(false)
  })
})

describe('fixtures on surfaces in 3D', () => {
  function fixtures() {
    const document = SketchModel.from({ type: 'FeatureCollection', features: [] })
    const editor = new EditorController({
      document,
      scale: () => SCALE,
      create: (_kind: DrawKind, geometry: SketchGeometry) => ({
        geometry,
        properties: { layer: 'fixtures', generator: 'fixture', widget: 'camera' },
      }),
      snap: { grid: 0.5 },
    })
    editor.setTool('point')
    return { document, editor }
  }

  it('are placed on the wall under the pointer, facing the room', () => {
    const { document, editor } = fixtures()
    const wall = {
      point: [5, 0.15, 2.8] as [number, number, number],
      normal: [0, 1, 0] as [number, number, number],
    }

    click(editor, [5, 3], { surface: wall, hit: 'w', orbit: true })

    const [camera] = document.ids().map((id) => document.get(id)!)
    expect(camera!.geometry).toEqual({ type: 'Point', coordinates: [5, 0.15] })
    expect(camera!.properties).toMatchObject({
      z: 2.8,
      mount: 'wall',
      rotation: 90,
      widget: 'camera',
    })
  })

  it('stay on walls when moved, in one undo step, and stand on floors otherwise', () => {
    const { document, editor } = fixtures()
    click(editor, [5, 3], {
      surface: { point: [5, 0.15, 2.8], normal: [0, 1, 0] },
      orbit: true,
    })
    const id = document.ids()[0]!
    editor.setTool('select')

    // Along the south wall, then round the corner onto the east wall.
    editor.down(
      at([5, 3], { hit: id, orbit: true, surface: { point: [5, 0.15, 2.8], normal: [0, 1, 0] } }),
    )
    editor.move(
      at([8, 3], { hit: id, orbit: true, surface: { point: [8, 0.15, 2.5], normal: [0, 1, 0] } }),
    )
    editor.move(
      at([19, 3], {
        hit: id,
        orbit: true,
        surface: { point: [19.85, 3, 2.5], normal: [-1, 0, 0] },
      }),
    )
    editor.up(at([19, 3], { hit: id, orbit: true }))

    expect(document.get(id)!.geometry).toEqual({ type: 'Point', coordinates: [19.85, 3] })
    expect(document.get(id)!.properties).toMatchObject({ z: 2.5, mount: 'wall', rotation: 180 })
    editor.history.undo()
    expect(document.get(id)!.properties).toMatchObject({ z: 2.8, rotation: 90 })

    // A fixture placed on the floor keeps moving on the floor plane.
    click(editor, [2, 2])
    editor.setTool('point')
    click(editor, [10, 10], { surface: { point: [10, 10, 0], normal: [0, 0, 1] }, orbit: true })
    const standing = document.get(document.ids()[1]!)!
    expect(standing.properties.mount).toBeUndefined()
    expect(standing.properties.z).toBe(0)
  })
})

describe('the fill tool', () => {
  const room: Pt[] = [
    [10, 5],
    [14, 5],
    [14, 9],
    [10, 9],
  ]

  it('asks for the area under a click and shows it with its measure', () => {
    const { document, editor } = setup()
    const asked: Pt[] = []
    editor.on('fill', ({ point }) => asked.push(point))

    editor.key({ key: 'f', shift: false, alt: false, mod: false })
    click(editor, [12.13, 7.07])
    editor.showFill(room, '16 m²')

    expect(editor.tool).toBe('fill')
    expect(asked).toEqual([[12.13, 7.07]]) // where it was clicked: no snapping
    expect(document.ids()).toEqual(['floor', 'press']) // nothing drawn by the click
    expect(editor.overlay.lines).toContainEqual({ points: room, closed: true, style: 'ghost' })
    expect(editor.overlay.labels).toContainEqual({ at: [12, 7], text: '16 m²' })
  })

  it('gives the area up with Escape, then goes back to selecting', () => {
    const { editor } = setup()
    const escape = () => editor.key({ key: 'Escape', shift: false, alt: false, mod: false })
    const shown: (readonly Pt[] | null)[] = []
    editor.on('area', ({ ring }) => shown.push(ring))
    editor.setTool('fill')
    editor.showFill(room)

    expect(escape()).toBe(true)
    expect(editor.fillArea).toBeNull()
    expect(shown).toEqual([room, null]) // the host lets its panel go
    expect(editor.tool).toBe('fill')
    escape()
    expect(editor.tool).toBe('select')
    editor.setTool('fill')
    editor.showFill(room)
    editor.setTool('rectangle') // another tool: the area goes too
    expect(editor.fillArea).toBeNull()
    expect(editor.overlay.lines.some((l) => l.style === 'ghost')).toBe(false)
  })
})

describe('the measure tool', () => {
  const texts = (editor: EditorController) => editor.overlay.labels.map((l) => l.text)

  it('measures a path, its total and the area it encloses, drawing nothing', () => {
    const { document, editor } = setup({ grid: null })
    editor.key({ key: 'm', shift: false, alt: false, mod: false })

    click(editor, [40, 10])
    click(editor, [43, 14])
    click(editor, [43, 20])
    editor.key({ key: 'Enter', shift: false, alt: false, mod: false })
    editor.move(at([50, 25])) // ended: the pointer no longer adds a segment

    expect(editor.tool).toBe('measure')
    // Open: the area is the one the path would enclose, closed straight back.
    expect(texts(editor)).toEqual(['5.00 m', '6.00 m', 'total 11.00 m', '9.00 m²'])
    expect(document.ids()).toEqual(['floor', 'press'])
  })

  it('closes on the first point, starts again on the next click, clears with Escape', () => {
    const { editor } = setup({ grid: null })
    editor.setTool('measure')

    for (const point of [
      [40, 10],
      [44, 10],
      [44, 13],
      [40.1, 10.1],
    ] as Pt[])
      click(editor, point)

    expect(texts(editor)).toEqual(['4.00 m', '3.00 m', '5.00 m', 'total 12.00 m', '6.00 m²'])
    click(editor, [50, 20]) // a new measure
    expect(texts(editor)).toEqual([])
    click(editor, [52, 20])
    expect(texts(editor)[0]).toMatch(/^2\.00 m/)
    expect(editor.key({ key: 'Escape', shift: false, alt: false, mod: false })).toBe(true)
    expect(texts(editor)).toEqual([])
  })
})

describe('what a revision of the draft touched (ADR-0071)', () => {
  it('is drawn until cleared, where what it took away was too, and fades', () => {
    const { document, editor } = setup()
    const gone = { ...document.get('press')!, id: 'old-rack' }
    const fades: number[] = []
    editor.on('fade', ({ factor }) => fades.push(factor))
    editor.markTouched(['press', 'nowhere'], [gone])
    expect(editor.touchedIds).toEqual(['press'])
    const styles = editor.overlay.lines.map((line) => line.style)
    expect(styles.filter((s) => s === 'touched')).toHaveLength(1)
    expect(styles.filter((s) => s === 'gone')).toHaveLength(1)
    editor.fadeTouched(0.5)
    expect(fades).toEqual([0.5])
    editor.clearTouched()
    expect(editor.touchedIds).toEqual([])
    expect(editor.overlay.lines.some((l) => l.style === 'touched' || l.style === 'gone')).toBe(
      false,
    )
  })

  it('leaves nothing to change while the history is locked', () => {
    const { document, editor } = setup()
    editor.history.locked = true
    click(editor, [30, 6])
    drag(editor, [30, 6], [40, 20])
    expect(editor.history.undo()).toBe(false)
    expect(document.get('press')!.geometry).toEqual(rectangle([26, 3], [34, 9]))
    editor.history.locked = false
    drag(editor, [30, 6], [40, 20])
    expect(document.get('press')!.geometry).not.toEqual(rectangle([26, 3], [34, 9]))
  })

  it('fades in the overlay', () => {
    const overlay = new EditorOverlay()
    overlay.fade('touched', 0.25)
    const line = overlay.group.children.find(
      (child) => (child as THREE.LineSegments).material !== undefined,
    )
    expect(line).toBeDefined()
  })
})
